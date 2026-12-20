"""HTTP contract tests for the denoise server, with a stub engine (no model)."""

import importlib.util
import io
import wave
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

spec = importlib.util.spec_from_file_location("dpdfnet_server", Path(__file__).parents[1] / "server.py")
server = importlib.util.module_from_spec(spec)
spec.loader.exec_module(server)


class StubEngine:
    def enhance(self, audio, sample_rate, output_sample_rate):
        n = len(audio) * output_sample_rate // sample_rate
        return np.full(n, 0.25, dtype=np.float32)


def wav(rate=16000, channels=1, width=2, seconds=0.5):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(channels)
        w.setsampwidth(width)
        w.setframerate(rate)
        w.writeframes(b"\x01\x00" * (width // 2) * channels * int(rate * seconds))
    return buf.getvalue()


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(server, "_engine", StubEngine())
    return TestClient(server.app)


def read(body):
    with wave.open(io.BytesIO(body), "rb") as w:
        return w.getframerate(), w.getnchannels(), w.getnframes()


def test_health_reports_loaded(client):
    assert client.get("/health").json()["model_loaded"] is True


def test_health_before_load(monkeypatch):
    monkeypatch.setattr(server, "_engine", None)
    body = TestClient(server.app).get("/health").json()
    assert body["model_loaded"] is False


def test_denoise_returns_mono_wav_at_input_rate(client):
    r = client.post("/v1/audio/denoise", content=wav(rate=8000, channels=2))
    assert r.status_code == 200
    assert r.headers["content-type"] == "audio/wav"
    assert read(r.content) == (8000, 1, 4000)


def test_denoise_output_rate(client):
    r = client.post("/v1/audio/denoise?output_sample_rate=16000", content=wav(rate=8000))
    assert read(r.content) == (16000, 1, 8000)


@pytest.mark.parametrize(
    "body,status",
    [
        (b"not a wav", 400),
        (wav(rate=44100), 415),
        (wav(width=4), 415),
        (wav(seconds=0), 400),
    ],
)
def test_rejects_bad_input(client, body, status):
    assert client.post("/v1/audio/denoise", content=body).status_code == status


def test_rejects_bad_output_rate(client):
    assert client.post("/v1/audio/denoise?output_sample_rate=44100", content=wav()).status_code == 400


def test_rejects_long_audio(client, monkeypatch):
    monkeypatch.setattr(server, "MAX_SECONDS", 1)
    assert client.post("/v1/audio/denoise", content=wav(seconds=2)).status_code == 413


def test_rejects_large_body(client, monkeypatch):
    monkeypatch.setattr(server, "MAX_BODY_BYTES", 100)
    assert client.post("/v1/audio/denoise", content=wav()).status_code == 413


def test_busy_returns_429(client, monkeypatch):
    sem = server.threading.BoundedSemaphore(1)
    sem.acquire()
    monkeypatch.setattr(server, "_slots", sem)
    r = client.post("/v1/audio/denoise", content=wav())
    assert r.status_code == 429
    assert r.headers["retry-after"] == "1"


def test_not_loaded_returns_503(monkeypatch):
    monkeypatch.setattr(server, "_engine", None)
    assert TestClient(server.app).post("/v1/audio/denoise", content=wav()).status_code == 503


def test_output_length_is_exact(client, monkeypatch):
    class LongEngine:
        def enhance(self, audio, sample_rate, output_sample_rate):
            return np.zeros(len(audio) * output_sample_rate // sample_rate + 1, dtype=np.float32)

    monkeypatch.setattr(server, "_engine", LongEngine())
    r = client.post("/v1/audio/denoise?output_sample_rate=8000", content=wav(rate=16000))
    assert read(r.content) == (8000, 1, 4000)
