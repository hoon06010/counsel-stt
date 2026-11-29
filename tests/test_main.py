from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import queue
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

import main


@pytest.fixture(autouse=True)
def isolated_state(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "_whisper_model", None)
    monkeypatch.setattr(main, "_inference_settings", main.InferenceSettings())
    monkeypatch.setattr(main, "_in_progress", set())
    monkeypatch.setattr(main, "_failures", {})
    monkeypatch.setattr(main, "_work_queue", queue.Queue())
    monkeypatch.setattr(main, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(main, "PROCESSED_FILE", tmp_path / "processed.json")


def test_default_settings_preserve_library_policies():
    settings = main.load_inference_settings({})
    assert settings == main.InferenceSettings(
        whisper_model="large-v3", cpu_threads=0, beam_size=5,
        ollama_keep_alive_seconds=None,
    )
    with pytest.raises(AttributeError):
        settings.beam_size = 1


def test_environment_settings_are_explicit_and_validated():
    settings = main.load_inference_settings({
        "COUNSEL_STT_MODEL": " small ",
        "COUNSEL_STT_CPU_THREADS": "8",
        "COUNSEL_STT_BEAM_SIZE": "1",
        "COUNSEL_STT_OLLAMA_KEEP_ALIVE": "0",
    })
    assert settings == main.InferenceSettings("small", 8, 1, 0)


@pytest.mark.parametrize("name,value", [
    ("COUNSEL_STT_MODEL", "  "),
    ("COUNSEL_STT_CPU_THREADS", "-1"),
    ("COUNSEL_STT_CPU_THREADS", "257"),
    ("COUNSEL_STT_CPU_THREADS", "1.5"),
    ("COUNSEL_STT_CPU_THREADS", ""),
    ("COUNSEL_STT_BEAM_SIZE", "0"),
    ("COUNSEL_STT_BEAM_SIZE", "fast"),
    ("COUNSEL_STT_OLLAMA_KEEP_ALIVE", "-1"),
    ("COUNSEL_STT_OLLAMA_KEEP_ALIVE", "5m"),
    ("COUNSEL_STT_OLLAMA_KEEP_ALIVE", ""),
])
def test_invalid_environment_fails_before_inference(name, value):
    with pytest.raises(ValueError, match=name):
        main.load_inference_settings({name: value})


@pytest.mark.parametrize("values", [
    {"whisper_model": ""},
    {"whisper_model": None},
    {"cpu_threads": -1},
    {"cpu_threads": 257},
    {"cpu_threads": True},
    {"beam_size": 0},
    {"beam_size": 1.5},
    {"ollama_keep_alive_seconds": -1},
    {"ollama_keep_alive_seconds": "60"},
])
def test_direct_settings_construction_rejects_invalid_values(values):
    with pytest.raises(ValueError):
        main.InferenceSettings(**values)


def test_configured_model_is_loaded_once_and_cannot_be_reconfigured(monkeypatch):
    model = Mock()
    constructor = Mock(return_value=model)
    monkeypatch.setattr(main, "WhisperModel", constructor)
    main.configure_inference(main.InferenceSettings("small", 8, 1, 60))
    with ThreadPoolExecutor(max_workers=4) as pool:
        models = list(pool.map(lambda _: main.get_whisper_model(), range(8)))
    assert all(item is model for item in models)
    constructor.assert_called_once_with("small", device="cpu", compute_type="int8", cpu_threads=8)
    with pytest.raises(RuntimeError):
        main.configure_inference(main.InferenceSettings())


def test_default_model_arguments_preserve_cpu_int8(monkeypatch):
    constructor = Mock()
    monkeypatch.setattr(main, "WhisperModel", constructor)
    main.get_whisper_model()
    constructor.assert_called_once_with("large-v3", device="cpu", compute_type="int8", cpu_threads=0)


def test_stt_consumes_lazy_segments_and_times_all_of_them(monkeypatch, capsys):
    clock = [100.0]
    monkeypatch.setattr(main.time, "perf_counter", lambda: clock[0])

    def segments():
        clock[0] = 110.0
        yield SimpleNamespace(text=" first sentence ", no_speech_prob=0.1)
        yield SimpleNamespace(text=" invented speech ", no_speech_prob=0.9)
        yield SimpleNamespace(text="   ", no_speech_prob=0.0)
        clock[0] = 140.0
        yield SimpleNamespace(text="second sentence", no_speech_prob=0.6)
        clock[0] = 170.0

    model = Mock()
    model.transcribe.return_value = segments(), None
    monkeypatch.setattr(main, "get_whisper_model", lambda: model)
    main.configure_inference(main.InferenceSettings(beam_size=1))
    assert main.run_stt(Path("recording.m4a")) == "first sentence\nsecond sentence"
    model.transcribe.assert_called_once_with(
        "recording.m4a", language="ko", beam_size=1, vad_filter=True,
        condition_on_previous_text=False,
    )
    output = capsys.readouterr().out
    assert "70.000초" in output
    assert "1개 제외" in output
    assert "first sentence" not in output
    assert "invented speech" not in output


def test_lazy_stt_failure_does_not_log_success(monkeypatch, capsys):
    def segments():
        yield SimpleNamespace(text="partial", no_speech_prob=0.0)
        raise RuntimeError("decoder failed")

    model = Mock()
    model.transcribe.return_value = segments(), None
    monkeypatch.setattr(main, "get_whisper_model", lambda: model)
    with pytest.raises(RuntimeError, match="decoder failed"):
        main.run_stt(Path("recording.m4a"))
    assert "[STT] 완료" not in capsys.readouterr().out


@pytest.mark.parametrize("keep_alive", [None, 0, 60])
def test_summary_preserves_prompt_and_only_sends_configured_keep_alive(monkeypatch, keep_alive):
    chat = Mock(return_value=SimpleNamespace(message=SimpleNamespace(content=" summary ")))
    monkeypatch.setattr(main.ollama, "chat", chat)
    main.configure_inference(main.InferenceSettings(ollama_keep_alive_seconds=keep_alive))
    assert main.run_summary("source transcript", "recording.m4a") == "summary"
    expected = {
        "model": "exaone3.5:7.8b",
        "messages": [
            {"role": "system", "content": main.SYSTEM_PROMPT},
            {"role": "user", "content": "다음 상담 내용을 요약해 주세요:\n\nsource transcript"},
        ],
    }
    if keep_alive is not None:
        expected["keep_alive"] = keep_alive
    chat.assert_called_once_with(**expected)
    assert "텍스트에 없는 내용은 절대 추가하거나 추론하지 마세요" in expected["messages"][0]["content"]


def test_summary_logs_optional_ollama_durations_without_transcript(monkeypatch, capsys):
    response = SimpleNamespace(
        message=SimpleNamespace(content="summary"),
        load_duration=2_000_000_000,
        prompt_eval_duration=500_000_000,
        eval_duration=None,
    )
    monkeypatch.setattr(main.ollama, "chat", Mock(return_value=response))
    assert main.run_summary("private transcript", "recording.m4a") == "summary"
    output = capsys.readouterr().out
    assert "load_duration=2.000초" in output
    assert "prompt_eval_duration=0.500초" in output
    assert "eval_duration=None" not in output
    assert "private transcript" not in output


def test_empty_transcript_cannot_reach_summary_model(monkeypatch):
    chat = Mock()
    monkeypatch.setattr(main.ollama, "chat", chat)
    with pytest.raises(ValueError):
        main.run_summary(" \n", "recording.m4a")
    chat.assert_not_called()


def test_empty_summary_is_not_reported_as_completed(monkeypatch, capsys):
    monkeypatch.setattr(main.ollama, "chat", Mock(return_value=SimpleNamespace(
        message=SimpleNamespace(content=" \n"),
    )))
    with pytest.raises(RuntimeError):
        main.run_summary("transcript", "recording.m4a")
    assert "[요약] 완료" not in capsys.readouterr().out


def test_summary_retry_reuses_saved_transcript_and_finishes_only_on_success(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(main, "wait_for_stable", lambda _: True)
    stt = Mock(return_value="original transcript")
    monkeypatch.setattr(main, "run_stt", stt)
    chat = Mock(side_effect=[
        RuntimeError("Ollama unavailable"),
        SimpleNamespace(message=SimpleNamespace(content="completed summary")),
    ])
    monkeypatch.setattr(main.ollama, "chat", chat)
    processed = set()
    audio = tmp_path / "recording.m4a"
    main.process_file(audio, processed)
    assert processed == set()
    assert (tmp_path / "recording.txt").read_text() == "original transcript"
    assert not (tmp_path / "recording_요약.txt").exists()
    assert "전체 소요" not in capsys.readouterr().out
    main.process_file(audio, processed)
    assert processed == {"recording.m4a"}
    assert main.load_processed() == processed
    assert (tmp_path / "recording_요약.txt").read_text() == "completed summary"
    stt.assert_called_once_with(audio)
    assert chat.call_count == 2
    assert "전체 소요" in capsys.readouterr().out


def test_silent_recording_is_skipped_without_summary(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(main, "wait_for_stable", lambda _: True)
    model = Mock()
    model.transcribe.return_value = iter([
        SimpleNamespace(text="hallucination", no_speech_prob=0.99),
    ]), None
    monkeypatch.setattr(main, "get_whisper_model", lambda: model)
    chat = Mock()
    monkeypatch.setattr(main.ollama, "chat", chat)
    processed = set()
    main.process_file(tmp_path / "silent.m4a", processed)
    assert processed == {"silent.m4a"}
    assert main.load_processed() == processed
    chat.assert_not_called()
    assert not (tmp_path / "silent.txt").exists()
    assert not (tmp_path / "silent_요약.txt").exists()
    output = capsys.readouterr().out
    assert "[건너뜀]" in output
    assert "전체 소요" not in output


def test_empty_summary_retains_transcript_for_retry(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "wait_for_stable", lambda _: True)
    monkeypatch.setattr(main, "run_stt", Mock(return_value="transcript"))
    monkeypatch.setattr(main.ollama, "chat", Mock(return_value=SimpleNamespace(
        message=SimpleNamespace(content=None),
    )))
    processed = set()
    main.process_file(tmp_path / "recording.m4a", processed)
    assert processed == set()
    assert main._failures == {"recording.m4a": 1}
    assert (tmp_path / "recording.txt").read_text() == "transcript"
    assert not (tmp_path / "recording_요약.txt").exists()


def test_worker_processes_queue_in_order_and_releases_duplicates(monkeypatch):
    class StopWorker(BaseException):
        pass

    handler = main.RecordingHandler(set())
    other_handler = main.RecordingHandler(handler.processed)
    first, second = Path("first.m4a"), Path("second.m4a")
    assert handler._try_queue_and_put(first)
    assert not other_handler._try_queue_and_put(first)
    assert handler._try_queue_and_put(second)
    work_queue = main._work_queue
    original_get = work_queue.get
    calls = []

    def next_item():
        if work_queue.empty():
            raise StopWorker
        return original_get()

    def process(path, processed):
        calls.append(path.name)
        assert not other_handler._try_queue_and_put(path)
        if path == first:
            raise RuntimeError("first file failed")
        processed.add(path.name)

    monkeypatch.setattr(work_queue, "get", next_item)
    monkeypatch.setattr(main, "process_file", process)
    with pytest.raises(StopWorker):
        main.worker_loop()
    assert calls == ["first.m4a", "second.m4a"]
    assert work_queue.unfinished_tasks == 0
    assert main._in_progress == set()
    assert handler.processed == {"second.m4a"}
    assert main._failures == {"first.m4a": 1}
    assert other_handler._try_queue_and_put(first)


def test_main_logs_invalid_config_and_stops_before_starting_worker(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(main, "RECORDINGS_DIR", tmp_path / "recordings")
    monkeypatch.setattr(main, "RESULTS_DIR", tmp_path / "results")
    logging = Mock()
    thread = Mock()
    monkeypatch.setattr(main, "setup_logging", logging)
    monkeypatch.setattr(main.threading, "Thread", thread)
    monkeypatch.setenv("COUNSEL_STT_CPU_THREADS", "-1")
    main.main()
    logging.assert_called_once_with()
    thread.assert_not_called()
    assert "[설정 오류]" in capsys.readouterr().out
