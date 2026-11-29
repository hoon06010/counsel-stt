import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
from types import SimpleNamespace
from pathlib import Path

import benchmark


def test_benchmark_source_change_invalidates_comparison(monkeypatch, tmp_path):
    audio = tmp_path / "audio.wav"
    audio.write_bytes(b"fixture")
    profiles = tmp_path / "profiles.json"
    profiles.write_text('[{"name": "baseline"}]')
    args = benchmark.parser().parse_args([
        "--audio", str(audio), "--profiles", str(profiles), "--trials", "1",
        "--output", str(tmp_path / "result"), "--stt-only",
    ])
    snapshots = iter([
        {"source_sha256": "same", "benchmark_sha256": "before"},
        {"source_sha256": "same", "benchmark_sha256": "after"},
    ])
    monkeypatch.setattr(benchmark, "environment", lambda: next(snapshots))

    def child(command, **kwargs):
        request = json.loads(Path(command[-1]).read_text(encoding="utf-8"))
        production = SimpleNamespace(
            InferenceSettings=lambda **settings: settings,
            configure_inference=lambda settings: None,
            get_whisper_model=lambda: None,
            run_stt=lambda path: "speech",
        )
        benchmark.run_worker(request, production)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(benchmark.subprocess, "run", child)
    with contextlib.redirect_stdout(io.StringIO()):
        status = benchmark.run_benchmark(args)
    summary = json.loads((tmp_path / "result/summary.json").read_text(encoding="utf-8"))
    assert status == 1
    assert any("Benchmark source changed" in message for message in summary["review_required"])


def test_redirected_worker_logs_are_utf8_even_if_parent_uses_cp949(tmp_path):
    shutil.copyfile(benchmark.__file__, tmp_path / "benchmark.py")
    (tmp_path / "main.py").write_text(
        'from dataclasses import dataclass\n'
        '@dataclass(frozen=True)\n'
        'class InferenceSettings:\n'
        '    whisper_model: str = "large-v3"\n'
        '    cpu_threads: int = 0\n'
        '    beam_size: int = 5\n'
        '    ollama_keep_alive_seconds: int | None = None\n'
        'def configure_inference(settings): pass\n'
        'def get_whisper_model(): print("모델 준비")\n'
        'def run_stt(path):\n'
        '    print("음성 변환 완료")\n'
        '    return "안녕하세요"\n', encoding="utf-8",
    )
    (tmp_path / "audio.wav").write_bytes(b"fixture")
    (tmp_path / "profiles.json").write_text('[{"name":"baseline"}]')
    result = subprocess.run([
        sys.executable, str(tmp_path / "benchmark.py"),
        "--audio", str(tmp_path / "audio.wav"), "--profiles", str(tmp_path / "profiles.json"),
        "--trials", "1", "--stt-only", "--output", str(tmp_path / "result"),
    ], env=os.environ | {"PYTHONIOENCODING": "cp949"}, capture_output=True)
    assert result.returncode == 0, result.stderr
    log = tmp_path / "result/trial-001-audio-001-baseline/stdout.log"
    assert "음성 변환 완료" in log.read_text(encoding="utf-8")
