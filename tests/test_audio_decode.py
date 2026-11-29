import wave

import numpy as np
from faster_whisper.audio import decode_audio


def test_installed_decoder_reads_audio(tmp_path):
    path = tmp_path / "speech.wav"
    samples = (np.sin(np.arange(16000) * 2 * np.pi * 440 / 16000) * 1000).astype("<i2")
    with wave.open(str(path), "wb") as output:
        output.setnchannels(1)
        output.setsampwidth(2)
        output.setframerate(16000)
        output.writeframes(samples.tobytes())
    decoded = decode_audio(str(path), sampling_rate=16000)
    assert decoded.shape == (16000,)
    assert np.max(np.abs(decoded)) > 0.02
