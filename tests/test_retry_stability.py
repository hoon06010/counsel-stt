from unittest.mock import Mock
import queue

import pytest

import main


@pytest.fixture
def job(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "RESULTS_DIR", tmp_path)
    monkeypatch.setattr(main, "PROCESSED_FILE", tmp_path / "processed.json")
    monkeypatch.setattr(main, "_failures", {})
    monkeypatch.setattr(main, "_in_progress", set())
    monkeypatch.setattr(main, "_work_queue", queue.Queue())
    stabilize = Mock(return_value=True)
    transcribe = Mock(return_value="new transcript")
    summarize = Mock(return_value="summary")
    monkeypatch.setattr(main, "wait_for_stable", stabilize)
    monkeypatch.setattr(main, "run_stt", transcribe)
    monkeypatch.setattr(main, "run_summary", summarize)
    return tmp_path / "recording.m4a", stabilize, transcribe, summarize


def test_cached_transcript_retry_does_not_wait_for_audio(job):
    audio, stabilize, transcribe, summarize = job
    summarize.side_effect = [RuntimeError("summary unavailable"), "summary"]
    processed = set()
    main.process_file(audio, processed)
    assert not processed
    main.process_file(audio, processed)
    assert processed == {audio.name}
    stabilize.assert_called_once_with(audio)
    transcribe.assert_called_once_with(audio)
    assert summarize.call_count == 2


def test_cached_transcript_can_finish_after_source_audio_disappears(job):
    audio, stabilize, transcribe, summarize = job
    audio.with_suffix(".txt").write_text("saved transcript", encoding="utf-8")
    stabilize.return_value = False
    assert not audio.exists()
    processed = set()
    main.process_file(audio, processed)
    assert processed == {audio.name}
    assert audio.with_name("recording_요약.txt").read_text(encoding="utf-8") == "summary"
    stabilize.assert_not_called()
    transcribe.assert_not_called()
    summarize.assert_called_once_with("saved transcript", audio.name)


@pytest.mark.parametrize("cached", [None, "", "  \n"])
def test_no_reusable_transcript_still_requires_stable_audio(job, cached):
    audio, stabilize, transcribe, summarize = job
    if cached is not None:
        audio.with_suffix(".txt").write_text(cached, encoding="utf-8")
    stabilize.return_value = False
    processed = set()
    main.process_file(audio, processed)
    stabilize.assert_called_once_with(audio)
    transcribe.assert_not_called()
    summarize.assert_not_called()
    assert not processed
    assert main._failures[audio.name] == 1
