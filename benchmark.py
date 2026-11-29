"""Serial, isolated measurements of the production inference path. No watcher runs."""
import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import statistics
import subprocess
import sys
import time
import traceback
import unicodedata
from dataclasses import asdict
from pathlib import Path
from urllib.parse import urlparse

SCOPE = "Inference path only; excludes sync, file stability, queue wait and result-file writes."


def save_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_profiles(path):
    try:
        from main import InferenceSettings
    except ImportError as error:
        raise ValueError(f"production inference dependencies unavailable: {error}") from error
    defaults = asdict(InferenceSettings())
    profiles = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(profiles, list) or not profiles:
        raise ValueError("profiles must be a nonempty JSON list")
    names = set()
    result = []
    for profile in profiles:
        if not isinstance(profile, dict) or set(profile) - {"name", *defaults}:
            raise ValueError("profile must be an object containing only name and InferenceSettings fields")
        name = profile.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", name):
            raise ValueError("profile name must be 1..64 ASCII letters, digits, underscores or hyphens")
        if name in names:
            raise ValueError(f"duplicate profile name: {name}")
        names.add(name)
        settings = asdict(InferenceSettings(**{key: value for key, value in profile.items() if key != "name"}))
        result.append({"name": name, **settings})
    return result


def normalize(text):
    return "".join(char for char in unicodedata.normalize("NFKC", text).casefold()
                   if not char.isspace() and not unicodedata.category(char).startswith("P"))


def normalized_cer(reference, hypothesis):
    """Myers bit-vector edit distance avoids quadratic Python loops on long sessions."""
    reference, hypothesis = normalize(reference), normalize(hypothesis)
    if not reference:
        return None
    if reference == hypothesis:
        return 0.0
    masks = {}
    for index, char in enumerate(reference):
        masks[char] = masks.get(char, 0) | (1 << index)
    positive, negative, distance = ~0, 0, len(reference)
    last = 1 << (len(reference) - 1)
    for char in hypothesis:
        equal = masks.get(char, 0)
        vertical = equal | negative
        horizontal = (((equal & positive) + positive) ^ positive) | equal
        plus = negative | ~(horizontal | positive)
        minus = positive & horizontal
        distance += bool(plus & last) - bool(minus & last)
        plus, minus = (plus << 1) | 1, minus << 1
        positive, negative = minus | ~(vertical | plus), plus & vertical
    return distance / len(reference)


def error_record(stage, started):
    return {"stage": stage, "elapsed_seconds": time.perf_counter() - started,
            "traceback": traceback.format_exc()}


def run_worker(request, production=None):
    output = Path(request["output"])
    result = {"profile": request["profile"], "audio": request["audio"],
              "trial": request["trial"], "initialization_seconds": None,
              "errors": [], "passes": [], "ollama_cold_state": "uncontrolled"}
    started = time.perf_counter()
    stage = "import_and_configure"
    try:
        if production is None:
            import main as production
        settings = {key: value for key, value in request["profile"].items() if key != "name"}
        production.configure_inference(production.InferenceSettings(**settings))
        result["import_and_configure_seconds"] = time.perf_counter() - started
        stage = "initialization"
        started = time.perf_counter()
        production.get_whisper_model()
        result["initialization_seconds"] = time.perf_counter() - started
    except Exception:
        result["errors"].append(error_record(stage, started))
    else:
        save_json(output / "result.json", result)
        for phase in ("initial", "warm"):
            sample = {"phase": phase, "status": "error", "stt_seconds": None,
                      "summary_seconds": None, "total_seconds": None,
                      "transcript": None, "summary": None, "errors": []}
            result["passes"].append(sample)
            save_json(output / "result.json", result)
            total_started = started = time.perf_counter()
            stage = "stt"
            try:
                text = production.run_stt(Path(request["audio"]))
                sample["stt_seconds"] = time.perf_counter() - started
                sample["transcript"] = text
                if not isinstance(text, str):
                    raise TypeError("run_stt must return str")
                if not text.strip():
                    sample["status"] = "no_retained_speech"
                elif request["stt_only"]:
                    sample["status"] = "stt_only"
                else:
                    stage = "summary"
                    started = time.perf_counter()
                    summary = production.run_summary(text, Path(request["audio"]).name)
                    sample["summary_seconds"] = time.perf_counter() - started
                    sample["summary"] = summary
                    if not isinstance(summary, str) or not summary.strip():
                        raise ValueError("run_summary returned an empty or non-string summary")
                    sample["status"] = "complete"
            except Exception:
                sample["errors"].append(error_record(stage, started))
            finally:
                sample["total_seconds"] = time.perf_counter() - total_started
                save_json(output / "result.json", result)
            try:
                for key in ("transcript", "summary"):
                    if isinstance(sample[key], str):
                        (output / f"{phase}-{key}.txt").write_text(sample[key], encoding="utf-8")
            except OSError:
                sample["errors"].append(error_record("save_outputs", time.perf_counter()))
                sample["status"] = "error"
    completed = {sample["phase"] for sample in result["passes"]}
    for phase in ("initial", "warm"):
        if phase not in completed:
            result["passes"].append({"phase": phase, "status": "not_run", "errors": []})
    save_json(output / "result.json", result)
    return result


def stats(values):
    values = [value for value in values if value is not None]
    return {"count": len(values), "median_seconds": statistics.median(values) if values else None,
            "min_seconds": min(values) if values else None, "max_seconds": max(values) if values else None}


def aggregate(results, profiles, trials, stt_only, reference=None):
    baseline = profiles[0]["name"]
    baseline_text = {(r["trial"], r["audio"], p["phase"]): p.get("transcript")
                     for r in results if r["profile"]["name"] == baseline for p in r["passes"]}
    groups = []
    for profile in profiles:
        for audio in dict.fromkeys(r["audio"] for r in results):
            selected = [r for r in results if r["profile"]["name"] == profile["name"] and r["audio"] == audio]
            for phase in ("initial", "warm"):
                passes = [p for r in selected for p in r["passes"] if p["phase"] == phase]
                for r in selected:
                    for sample in r["passes"]:
                        if sample["phase"] != phase or not isinstance(sample.get("transcript"), str):
                            continue
                        text = sample["transcript"]
                        expected = baseline_text.get((r["trial"], audio, phase))
                        sample["baseline_normalized_cer"] = normalized_cer(expected, text) if expected is not None else None
                        sample["baseline_exact_agreement"] = text == expected if expected is not None else None
                        if reference is not None:
                            sample["reference_normalized_cer"] = normalized_cer(reference, text)
                successful = [p for p in passes if p["status"] in ("complete", "stt_only") and not p["errors"]]
                groups.append({"profile": profile["name"], "audio": audio, "phase": phase,
                               "attempted": len(passes), "successful_nonempty": len(successful),
                               "statuses": {status: sum(p["status"] == status for p in passes)
                                            for status in sorted({p["status"] for p in passes})},
                               "errors": sum(len(p["errors"]) for p in passes),
                               "all_attempts_total_seconds": stats([p.get("total_seconds") for p in passes]),
                               **{field: stats([p.get(field) for p in successful])
                                  for field in ("stt_seconds", "summary_seconds", "total_seconds")}})
    errors = sum(len(r["errors"]) + sum(len(p["errors"]) for p in r["passes"]) for r in results)
    return {"verdict": "inconclusive", "trials_per_profile_audio": trials,
            "repetition_gate": "met" if trials >= 5 else "insufficient_trials",
            "scope": SCOPE, "stt_only": stt_only, "end_to_end_claim": False,
            "latency_population": "successful nonempty passes; all-attempt durations and errors also retained",
            "cer_normalization": "Unicode NFKC, casefold, remove whitespace and Unicode punctuation; denominator is reference characters",
            "timing_definitions": {"initialization": "Whisper model load only, measured separately",
                                   "initial": "first inference after Whisper load; excludes initialization",
                                   "warm": "second inference on same input in same child; no output reuse"},
            "ollama_cold_state": "uncontrolled; no service unloading is performed",
            "errors": errors, "groups": groups,
            "initialization": {p["name"]: stats([r["initialization_seconds"] for r in results
                                                 if r["profile"]["name"] == p["name"]]) for p in profiles},
            "review_required": ["Identify the limiter from a separate profile or system counters.",
                                "Review transcript and summary quality; agreement is not correctness.",
                                "Transcript hashes are not quality proof. Silence is not successful speech work.",
                                "Compare ranges and confirm realistic data and production configuration before adoption."]}


def environment():
    packages = {}
    for name in ("faster-whisper", "ctranslate2", "ollama", "av", "watchdog",
                 "numpy", "onnxruntime", "tokenizers", "huggingface-hub"):
        try:
            packages[name] = importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError:
            packages[name] = None
    try:
        load = os.getloadavg()
    except (AttributeError, OSError):
        load = None
    return {"platform": platform.platform(), "python": sys.version, "executable": sys.executable,
            "cpu_count": os.cpu_count(), "processor": platform.processor(), "load_average": load,
            "packages": packages, "source_sha256": sha256(Path(__file__).with_name("main.py")),
            "benchmark_sha256": sha256(Path(__file__)),
            "thread_environment": {key: os.environ.get(key) for key in
                                   ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS")}}


def parser():
    command = argparse.ArgumentParser(description=__doc__)
    command.add_argument("--audio", type=Path, action="append", help="explicit local audio; repeat for a corpus")
    command.add_argument("--profiles", type=Path)
    command.add_argument("--trials", type=int, default=5)
    command.add_argument("--output", type=Path, help="new local output directory; must not already exist")
    command.add_argument("--stt-only", action="store_true", help="skip summaries; no end-to-end claim")
    command.add_argument("--reference", type=Path, help="UTF-8 reference transcript; single audio only")
    command.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    return command


def run_benchmark(args):
    if not args.audio or args.profiles is None or args.output is None:
        raise ValueError("--audio, --profiles and --output are required")
    if args.trials < 1:
        raise ValueError("--trials must be positive; use at least 5 for comparisons")
    profiles = load_profiles(args.profiles)
    audios = [path.expanduser().resolve(strict=True) for path in args.audio]
    if any(not path.is_file() for path in audios) or len(set(audios)) != len(audios):
        raise ValueError("audio paths must be distinct local files")
    output = args.output.expanduser().resolve()
    if output.is_relative_to((Path.home() / "상담").resolve()):
        raise ValueError("benchmark output must be outside the production ~/상담 directory")
    reference = None
    if args.reference:
        if len(audios) != 1:
            raise ValueError("--reference requires exactly one --audio")
        reference = args.reference.read_text(encoding="utf-8")
        if not normalize(reference):
            raise ValueError("reference has no normalized characters")
    host = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")
    if not args.stt_only and urlparse(host if "://" in host else "http://" + host).hostname not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("summary benchmarking requires a local OLLAMA_HOST")
    output.mkdir(parents=True, exist_ok=False)
    manifest = {"scope": SCOPE, "stt_only": args.stt_only, "profiles": profiles,
                "trials": args.trials, "environment_before": environment(),
                "audio": [{"path": str(path), "size_bytes": path.stat().st_size,
                           "sha256": sha256(path)} for path in audios]}
    save_json(output / "manifest.json", manifest)
    results = []
    for trial in range(args.trials):
        ordered = profiles if trial % 2 == 0 else list(reversed(profiles))
        for index, audio in enumerate(audios):
            for profile in ordered:
                sample_dir = output / f"trial-{trial + 1:03d}-audio-{index + 1:03d}-{profile['name']}"
                sample_dir.mkdir()
                request = {"trial": trial + 1, "audio": str(audio), "profile": profile,
                           "stt_only": args.stt_only, "output": str(sample_dir)}
                save_json(sample_dir / "request.json", request)
                started = time.perf_counter()
                print(f"trial {trial + 1}/{args.trials}, audio {index + 1}, {profile['name']}", flush=True)
                with (sample_dir / "stdout.log").open("w", encoding="utf-8") as stdout, (sample_dir / "stderr.log").open("w", encoding="utf-8") as stderr:
                    try:
                        process = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--worker",
                                                  str(sample_dir / "request.json")], stdout=stdout, stderr=stderr,
                                                  env=os.environ | {"PYTHONIOENCODING": "utf-8"})
                        returncode = process.returncode
                    except OSError:
                        traceback.print_exc(file=stderr)
                        returncode = -1
                try:
                    result = json.loads((sample_dir / "result.json").read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    result = {**request, "initialization_seconds": None, "errors": [{"stage": "worker_result", "traceback": traceback.format_exc()}],
                              "passes": [{"phase": p, "status": "not_run", "errors": []} for p in ("initial", "warm")]}
                if returncode:
                    result["errors"].append({"stage": "worker_exit", "returncode": returncode})
                present = {sample["phase"] for sample in result["passes"]}
                result["passes"].extend({"phase": phase, "status": "not_run", "errors": []}
                                        for phase in ("initial", "warm") if phase not in present)
                result.update(process_seconds=time.perf_counter() - started, returncode=returncode,
                              artifacts=str(sample_dir))
                results.append(result)
                save_json(output / "samples.json", results)
    manifest["environment_after"] = environment()
    manifest["inputs_unchanged"] = all(sha256(Path(item["path"])) == item["sha256"] for item in manifest["audio"])
    save_json(output / "manifest.json", manifest)
    summary = aggregate(results, profiles, args.trials, args.stt_only, reference)
    if not manifest["inputs_unchanged"]:
        summary["errors"] += 1
        summary["review_required"].append("Input changed while benchmarking; results are invalid.")
    if manifest["environment_before"]["source_sha256"] != manifest["environment_after"]["source_sha256"]:
        summary["errors"] += 1
        summary["review_required"].append("Production source changed while benchmarking; results are invalid.")
    if manifest["environment_before"].get("benchmark_sha256") != manifest["environment_after"].get("benchmark_sha256"):
        summary["errors"] += 1
        summary["review_required"].append("Benchmark source changed while benchmarking; results are invalid.")
    save_json(output / "samples.json", results)
    save_json(output / "summary.json", summary)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 1 if summary["errors"] else 0


def main(argv=None):
    command = parser()
    args = command.parse_args(argv)
    if args.worker:
        result = run_worker(json.loads(args.worker.read_text(encoding="utf-8")))
        return int(bool(result["errors"] or any(p["errors"] for p in result["passes"])))
    try:
        return run_benchmark(args)
    except (ValueError, OSError) as error:
        command.error(str(error))


if __name__ == "__main__":
    sys.exit(main())
