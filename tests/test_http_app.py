"""Tests for the HTTP layer (FastAPI TestClient + an injected fake STT engine)."""

import io
import json
import sys
import types

import numpy as np
import pytest

pytest.importorskip("fastapi")
soundfile = pytest.importorskip("soundfile")

from fastapi.testclient import TestClient  # noqa: E402

from hearing.http_app import create_app, transcript_to_payload  # noqa: E402
from hearing.types import ME, Channel, TimeSpan, Transcript, TranscriptSegment  # noqa: E402


class FakeSTT:
    """Deterministic engine: one segment per call, text encodes loudness."""

    def transcribe(self, audio, *, sample_rate, language=None):
        loud = float(np.sqrt(np.mean(np.square(audio)))) if len(audio) else 0.0
        return [TranscriptSegment(f"e={loud:.2f}", TimeSpan(0, 1000))]

    async def stream_transcribe(self, frames, *, sample_rate):  # pragma: no cover
        raise NotImplementedError
        yield


class FakeStreamingSTT:
    """Streaming engine: one finalized segment per VAD utterance."""

    def transcribe(self, audio, *, sample_rate, language=None):
        return [TranscriptSegment("x", TimeSpan(0, 500))]

    async def stream_transcribe(self, frames, *, sample_rate):
        from hearing.vad import segment_utterances

        async for utt, start_ms in segment_utterances(frames, sample_rate=sample_rate):
            yield TranscriptSegment(
                f"utt@{start_ms}", TimeSpan(start_ms, start_ms + len(utt) * 1000 // sample_rate), meta={"final": True}
            )


def _stereo_wav_bytes() -> bytes:
    sr = 16_000
    stereo = np.zeros((sr, 2), dtype="float32")
    stereo[:, 0] = 0.5  # mic = me (loud)
    stereo[:, 1] = 0.1  # system = them (quiet)
    buf = io.BytesIO()
    soundfile.write(buf, stereo, sr, format="WAV")
    return buf.getvalue()


def test_health():
    client = TestClient(create_app(engine=FakeSTT()))
    r = client.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok" and "version" in body


def test_transcribe_endpoint_returns_frontend_shape():
    client = TestClient(create_app(engine=FakeSTT()))
    files = {"file": ("meeting.wav", _stereo_wav_bytes(), "audio/wav")}
    r = client.post("/api/transcribe", files=files, data={"title": "Sync"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["meeting"]["title"] == "Sync"
    assert body["meeting"]["segmentCount"] == 2
    sides = {s["side"] for s in body["segments"]}
    assert sides == {"me", "them"}  # channel split -> me/them lanes
    fields = set(body["segments"][0])
    assert {"id", "meetingId", "speaker", "side", "startMs", "endMs", "text", "isFinal"} <= fields


def test_transcribe_with_summary_uses_injected_agent():
    from hearing.agents import ExtractiveAgent

    client = TestClient(create_app(engine=FakeSTT(), agent=ExtractiveAgent()))
    files = {"file": ("meeting.wav", _stereo_wav_bytes(), "audio/wav")}
    r = client.post("/api/transcribe", files=files, data={"summarize": "true"})
    assert r.status_code == 200, r.text
    body = r.json()
    assert "summary" in body and "Summary" in body["summary"]


def test_transcribe_stream_emits_ndjson_segments():
    client = TestClient(create_app(engine=FakeStreamingSTT()))
    files = {"file": ("meeting.wav", _stereo_wav_bytes(), "audio/wav")}
    with client.stream("POST", "/api/transcribe/stream", files=files) as r:
        assert r.status_code == 200
        msgs = [json.loads(line) for line in r.iter_lines() if line.strip()]
    types = [m["type"] for m in msgs]
    assert types[0] == "meeting" and types[-1] == "done"
    segs = [m["segment"] for m in msgs if m["type"] == "segment"]
    assert len(segs) >= 2  # mic + system channels each finalize an utterance
    assert {s["side"] for s in segs} == {"me", "them"}
    assert all(s["isFinal"] for s in segs)


class _AlwaysFeedbackAgent:
    async def on_segment(self, seg):
        return f"note about: {seg.text}"

    async def on_window(self, window):  # pragma: no cover
        return None


def test_transcribe_stream_emits_feedback():
    client = TestClient(create_app(engine=FakeStreamingSTT(), agent=_AlwaysFeedbackAgent()))
    files = {"file": ("meeting.wav", _stereo_wav_bytes(), "audio/wav")}
    with client.stream("POST", "/api/transcribe/stream", files=files) as r:
        msgs = [json.loads(line) for line in r.iter_lines() if line.strip()]
    fb = [m["feedback"] for m in msgs if m["type"] == "feedback"]
    assert len(fb) >= 2  # one per finalized segment (mic + system)
    assert all({"id", "meetingId", "kind", "atMs", "title", "body"} <= set(f) for f in fb)
    assert all(f["kind"] in ("note", "suggested_question") for f in fb)


def test_transcript_to_payload_unit():
    t = Transcript([TranscriptSegment("hi", TimeSpan(0, 1000), Channel.MIC, ME)])
    payload = transcript_to_payload(t, meeting_id="m1", title="T")
    seg = payload["segments"][0]
    assert seg["side"] == "me" and seg["meetingId"] == "m1" and seg["isFinal"] is True
    assert payload["meeting"]["durationMs"] == 1000


def test_split_form_field_defaults_on_and_can_be_turned_off():
    client = TestClient(create_app(engine=FakeSTT()))
    files = {"file": ("meeting.wav", _stereo_wav_bytes(), "audio/wav")}
    on = client.post("/api/transcribe", files=files).json()
    off = client.post("/api/transcribe", files=files, data={"split": "false"}).json()
    assert on["meeting"]["segmentCount"] == 2 and off["meeting"]["segmentCount"] == 1


def test_shutdown_stops_the_diarization_workers(monkeypatch):
    closed = []
    fake = types.SimpleNamespace(close_diarizers=lambda: closed.append(True))
    monkeypatch.setitem(sys.modules, "scribed.diarize", fake)
    with TestClient(create_app(engine=FakeSTT())):
        assert not closed
    assert closed == [True]


def test_shutdown_without_scribed_imports_nothing(monkeypatch):
    monkeypatch.delitem(sys.modules, "scribed.diarize", raising=False)
    with TestClient(create_app(engine=FakeSTT())):
        pass
    assert "scribed.diarize" not in sys.modules


class FakeDiarizer:
    def __init__(self):
        self.got_audio = []

    def assign_speakers(self, segments, *, audio=None, sample_rate=None):
        self.got_audio.append(audio is not None)
        return [s.with_speaker("Ada") for s in segments]


def test_both_transcribe_endpoints_use_the_injected_diarizer():
    diarizer = FakeDiarizer()
    client = TestClient(create_app(engine=FakeStreamingSTT(), diarizer=diarizer))
    files = {"file": ("meeting.wav", _stereo_wav_bytes(), "audio/wav")}
    body = client.post("/api/transcribe", files=files).json()
    lines = client.post("/api/transcribe/stream", files=files).text.splitlines()
    streamed = [r["segment"] for r in map(json.loads, lines) if r["type"] == "segment"]
    for segments in (body["segments"], streamed):
        assert segments and {s["speaker"] for s in segments} == {"Ada"}
        assert "me" in {s["side"] for s in segments}  # the mic keeps its lane
    assert diarizer.got_audio[0] and not any(diarizer.got_audio[1:])


def test_an_unlabelled_system_segment_is_them():
    t = Transcript([TranscriptSegment("hi", TimeSpan(0, 1000), Channel.SYSTEM)])
    assert transcript_to_payload(t, meeting_id="m", title="T")["meeting"]["participants"] == ["them"]


def test_one_failing_closer_does_not_skip_the_next(monkeypatch):
    closed = []

    def boom():
        raise RuntimeError("stuck")

    monkeypatch.setitem(sys.modules, "scribed.diarize", types.SimpleNamespace(close_diarizers=boom))
    fake = types.SimpleNamespace(close_speaker=lambda: closed.append(True))
    monkeypatch.setitem(sys.modules, "voxy.speakers", fake)
    with pytest.warns(UserWarning, match="close_diarizers"):
        with TestClient(create_app(engine=FakeSTT())):
            pass
    assert closed == [True]


def test_shutdown_stops_the_speaker_embedder_too(monkeypatch):
    closed = []
    fake = types.SimpleNamespace(close_speaker=lambda: closed.append(True))
    monkeypatch.setitem(sys.modules, "voxy.speakers", fake)
    with TestClient(create_app(engine=FakeSTT())):
        pass
    assert closed == [True]


def _post(client, *, origin, host="localhost:8000"):
    files = {"file": ("meeting.wav", _stereo_wav_bytes(), "audio/wav")}
    headers = {"Origin": origin, "Host": host}
    return client.post("/api/transcribe", files=files, headers=headers)


@pytest.mark.parametrize(
    "origin, host",
    [
        ("https://elsewhere.example", "localhost:8000"),
        ("null", "localhost:8000"),
        ("http://localhost:9999", "localhost:8000"),
        ("http://[", "localhost:8000"),
        ("http://rebound.example:8000", "rebound.example:8000"),
    ],
)
def test_a_foreign_origin_is_refused_before_any_work(origin, host):
    class Untouched(FakeSTT):
        def transcribe(self, *args, **kwargs):  # pragma: no cover
            raise AssertionError("the engine must not run")

    client = TestClient(create_app(engine=Untouched()))
    r = _post(client, origin=origin, host=host)
    assert r.status_code == 403
    assert "access-control-allow-origin" not in r.headers


@pytest.mark.parametrize(
    "origin, host",
    [
        ("https://thorwhalen.com", "localhost:8000"),  # the hosted UI
        ("http://localhost:5173", "127.0.0.1:8000"),  # the Vite dev proxy
        ("http://localhost:8123", "localhost:8123"),  # its own page, any port
        ("http://192.168.1.20:8000", "192.168.1.20:8000"),  # its own page, by IP
    ],
)
def test_an_allowed_origin_is_answered(origin, host):
    client = TestClient(create_app(engine=FakeSTT()))
    assert _post(client, origin=origin, host=host).status_code == 200


def test_preflight_follows_the_same_rule():
    client = TestClient(create_app(engine=FakeSTT()))

    def preflight(origin):
        headers = {"Origin": origin, "Access-Control-Request-Method": "POST"}
        return client.options("/api/transcribe", headers=headers)

    ok = preflight("https://thorwhalen.com")
    assert ok.status_code == 200
    assert ok.headers["access-control-allow-origin"] == "https://thorwhalen.com"
    assert ok.headers["access-control-allow-private-network"] == "true"
    refused = preflight("https://elsewhere.example")
    assert refused.status_code == 403
    assert "access-control-allow-private-network" not in refused.headers


def test_more_origins_can_be_set(monkeypatch):
    monkeypatch.setenv("HEARING_ALLOWED_ORIGINS", "https://ui.example.com/, ")
    client = TestClient(create_app(engine=FakeSTT()))
    r = _post(client, origin="https://ui.example.com")
    assert r.status_code == 200
    assert r.headers["access-control-allow-origin"] == "https://ui.example.com"
    assert _post(client, origin="https://thorwhalen.com").status_code == 200
