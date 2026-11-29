import contextlib
import io
import json
import random
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import benchmark


class BenchmarkTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.addCleanup(self.temp.cleanup)
        self.audio = self.root / "audio.wav"
        self.audio.write_bytes(b"explicit test audio")
        self.profile_path = self.root / "profiles.json"
        self.profile_path.write_text(json.dumps([{"name": "baseline"}, {"name": "candidate", "beam_size": 1}]))
        self.profiles = benchmark.load_profiles(self.profile_path)

    def request(self):
        return {"audio": str(self.audio), "output": str(self.root), "profile": self.profiles[0],
                "trial": 1, "stt_only": False}

    def production(self, **overrides):
        production = types.SimpleNamespace(InferenceSettings=lambda **settings: settings,
                                           configure_inference=Mock(), get_whisper_model=Mock(),
                                           run_stt=Mock(return_value="안녕하세요"),
                                           run_summary=Mock(return_value="인사함"))
        for field, value in overrides.items():
            setattr(production, field, value)
        return production

    def args(self, output="results", trials=2):
        return benchmark.parser().parse_args(["--audio", str(self.audio), "--profiles", str(self.profile_path),
                                              "--output", str(self.root / output), "--trials", str(trials)])

    def test_profiles_reject_invalid_config_before_inference(self):
        invalid = [[], {}, [{"name": "same"}, {"name": "same"}], [{"name": "../unsafe"}],
                   [{"name": "a", "unknown": 1}], [{"name": "a", "cpu_threads": True}],
                   [{"name": "a", "cpu_threads": 257}], [{"name": "a", "beam_size": 0}],
                   [{"name": "a", "ollama_keep_alive_seconds": -1}], [{"name": "a", "whisper_model": ""}]]
        for value in invalid:
            with self.subTest(value=value):
                self.profile_path.write_text(json.dumps(value))
                with self.assertRaises(ValueError):
                    benchmark.load_profiles(self.profile_path)
        self.assertEqual(self.profiles[0]["beam_size"], 5)

    def test_worker_calls_production_each_pass_and_saves_full_outputs(self):
        production = self.production()
        result = benchmark.run_worker(self.request(), production)
        self.assertEqual(production.get_whisper_model.call_count, 1)
        self.assertEqual(production.run_stt.call_count, 2)
        self.assertEqual(production.run_summary.call_count, 2)
        self.assertEqual([p["status"] for p in result["passes"]], ["complete", "complete"])
        self.assertTrue(all(p["total_seconds"] >= p["stt_seconds"] for p in result["passes"]))
        self.assertEqual((self.root / "warm-transcript.txt").read_text(encoding="utf-8"), "안녕하세요")
        self.assertEqual(json.loads((self.root / "result.json").read_text(encoding="utf-8"))["errors"], [])

    def test_failures_are_retained_and_warm_pass_still_runs(self):
        production = self.production(run_stt=Mock(side_effect=[RuntimeError("stt failed"), "recovered"]))
        result = benchmark.run_worker(self.request(), production)
        self.assertEqual([p["status"] for p in result["passes"]], ["error", "complete"])
        self.assertEqual(result["passes"][0]["errors"][0]["stage"], "stt")
        self.assertIn("stt failed", result["passes"][0]["errors"][0]["traceback"])
        summary = benchmark.aggregate([result], self.profiles[:1], 1, False)
        self.assertEqual(summary["errors"], 1)
        self.assertEqual(summary["groups"][0]["attempted"], 1)
        self.assertEqual(summary["groups"][0]["total_seconds"]["count"], 0)
        self.assertEqual(summary["groups"][0]["all_attempts_total_seconds"]["count"], 1)
        self.assertEqual(summary["repetition_gate"], "insufficient_trials")

    def test_initialization_failure_and_summary_failure_have_stages(self):
        failed = benchmark.run_worker(self.request(), self.production(get_whisper_model=Mock(side_effect=MemoryError("oom"))))
        self.assertEqual(failed["errors"][0]["stage"], "initialization")
        self.assertEqual([p["status"] for p in failed["passes"]], ["not_run", "not_run"])
        summary_failed = benchmark.run_worker(self.request(), self.production(run_summary=Mock(side_effect=RuntimeError("offline"))))
        self.assertEqual([p["errors"][0]["stage"] for p in summary_failed["passes"]], ["summary", "summary"])
        self.assertTrue(all(p["stt_seconds"] is not None for p in summary_failed["passes"]))

    def test_silence_and_stt_only_never_call_summary(self):
        silence = self.production(run_stt=Mock(return_value=" \n"))
        result = benchmark.run_worker(self.request(), silence)
        silence.run_summary.assert_not_called()
        self.assertEqual(result["passes"][0]["status"], "no_retained_speech")
        request = self.request() | {"stt_only": True}
        production = self.production()
        result = benchmark.run_worker(request, production)
        production.run_summary.assert_not_called()
        self.assertEqual(result["passes"][0]["status"], "stt_only")
        self.assertFalse(benchmark.aggregate([result], self.profiles[:1], 5, True)["end_to_end_claim"])

    def test_reference_and_agreement_are_quality_indicators_not_verdicts(self):
        baseline = benchmark.run_worker(self.request(), self.production())
        candidate = benchmark.run_worker(self.request() | {"profile": self.profiles[1]}, self.production(run_stt=Mock(return_value="안녕하세요!")))
        summary = benchmark.aggregate([baseline, candidate], self.profiles, 5, False, "안녕하세요")
        self.assertEqual(candidate["passes"][0]["reference_normalized_cer"], 0.0)
        self.assertFalse(candidate["passes"][0]["baseline_exact_agreement"])
        self.assertEqual(summary["verdict"], "inconclusive")
        self.assertEqual(benchmark.normalized_cer("abc", "abcdef"), 1.0)
        self.assertIsNone(benchmark.normalized_cer("", "abc"))

    def test_cer_matches_dynamic_programming_on_random_strings(self):
        rng = random.Random(7)
        for _ in range(100):
            expected = "".join(rng.choices("abc", k=rng.randrange(1, 15)))
            actual = "".join(rng.choices("abc", k=rng.randrange(15)))
            row = list(range(len(actual) + 1))
            for i, a in enumerate(expected, 1):
                next_row = [i]
                for j, b in enumerate(actual, 1):
                    next_row.append(min(next_row[-1] + 1, row[j] + 1, row[j - 1] + (a != b)))
                row = next_row
            self.assertEqual(benchmark.normalized_cer(expected, actual), row[-1] / len(expected))

    def test_existing_output_and_bad_reference_rejected_without_child(self):
        (self.root / "results").mkdir()
        with patch.object(benchmark.subprocess, "run") as child:
            with self.assertRaises(FileExistsError):
                benchmark.run_benchmark(self.args())
            args = self.args("new-results")
            args.reference = self.root / "reference.txt"
            args.reference.write_text("...")
            with self.assertRaisesRegex(ValueError, "normalized"):
                benchmark.run_benchmark(args)
            child.assert_not_called()

    def test_parent_interleaves_and_counts_child_crash(self):
        order = []
        def child(command, stdout, stderr, env):
            request = json.loads(Path(command[-1]).read_text(encoding="utf-8"))
            order.append(request["profile"]["name"])
            stderr.write("full diagnostic\n" * 2000)
            if len(order) == 2:
                return types.SimpleNamespace(returncode=9)
            benchmark.run_worker(request, self.production())
            return types.SimpleNamespace(returncode=0)
        with patch.object(benchmark.subprocess, "run", side_effect=child), patch.object(benchmark, "environment", return_value={"source_sha256": "stable"}), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(benchmark.run_benchmark(self.args()), 1)
        self.assertEqual(order, ["baseline", "candidate", "candidate", "baseline"])
        summary = json.loads((self.root / "results/summary.json").read_text(encoding="utf-8"))
        samples = json.loads((self.root / "results/samples.json").read_text(encoding="utf-8"))
        self.assertEqual(len(samples), 4)
        self.assertEqual(summary["errors"], 2)
        self.assertEqual(samples[1]["returncode"], 9)
        self.assertEqual(Path(samples[1]["artifacts"], "stderr.log").read_text(encoding="utf-8").count("full diagnostic"), 2000)
        self.assertTrue(json.loads((self.root / "results/manifest.json").read_text(encoding="utf-8"))["inputs_unchanged"])

    def test_worker_subprocess_smoke_with_fake_production_module(self):
        request_path = self.root / "request.json"
        benchmark.save_json(request_path, self.request())
        bootstrap = '''import runpy,sys,types
main=types.ModuleType("main")
main.InferenceSettings=lambda **kw: kw
main.configure_inference=lambda settings: None
main.get_whisper_model=lambda: None
main.run_stt=lambda path: "smoke transcript"
main.run_summary=lambda text,name: "smoke summary"
sys.modules["main"]=main
sys.argv=[sys.argv[1],"--worker",sys.argv[2]]
runpy.run_path(sys.argv[0],run_name="__main__")'''
        process = subprocess.run([sys.executable, "-c", bootstrap, benchmark.__file__, str(request_path)],
                                 capture_output=True, text=True)
        self.assertEqual(process.returncode, 0, process.stderr)
        result = json.loads((self.root / "result.json").read_text(encoding="utf-8"))
        self.assertEqual([p["summary"] for p in result["passes"]], ["smoke summary", "smoke summary"])


if __name__ == "__main__":
    unittest.main()
