"""Live-pipeline orchestration tests (streaming a file; fake streaming STT).

Verifies the live loop end-to-end without a mic or a heavy model: per-channel
demux, "me vs them" labelling on finalized segments, and fire-and-forget agent
dispatch. A real-whisper live run lives in ``test_integration_say_whisper.py``.
"""

import asyncio

import numpy as np
import pytest

from hearing.capture import StreamingFileCapture
from hearing.pipeline import live_transcribe
from hearing.types import ME, THEM, Channel, TimeSpan, TranscriptSegment
from hearing.vad import segment_utterances

soundfile = pytest.importorskip("soundfile")


class FakeStreamingSTT:
    """STTEngine whose stream_transcribe emits one finalized segment per VAD utterance."""

    def transcribe(self, audio, *, sample_rate, language=None):
        return [TranscriptSegment("x", TimeSpan(0, 500))]

    async def stream_transcribe(self, frames, *, sample_rate):
        async for utt, start_ms in segment_utterances(frames, sample_rate=sample_rate):
            dur = int(len(utt) / sample_rate * 1000)
            yield TranscriptSegment(
                f"utt@{start_ms}", TimeSpan(start_ms, start_ms + dur), meta={"final": True}
            )


class RecordingAgent:
    def __init__(self):
        self.segs = []

    async def on_segment(self, seg):
        self.segs.append(seg)
        return None

    async def on_window(self, window):  # pragma: no cover
        return None


@pytest.fixture
def two_turn_stereo(tmp_path):
    """Stereo file: mic speaks 0.0-0.5s (ch0), system speaks 0.7-1.2s (ch1)."""
    sr = 16_000

    def tone(n):
        return (0.3 * np.sin(np.linspace(0, 60, n))).astype("float32")

    def sil(n):
        return np.zeros(n, dtype="float32")

    half = sr // 2
    mic = np.concatenate([tone(half), sil(int(1.5 * sr))])
    system = np.concatenate([sil(int(0.7 * sr)), tone(half), sil(int(0.8 * sr))])
    n = max(len(mic), len(system))
    mic = np.pad(mic, (0, n - len(mic)))
    system = np.pad(system, (0, n - len(system)))
    path = tmp_path / "meeting.wav"
    soundfile.write(str(path), np.stack([mic, system], axis=1), sr)
    return str(path)


def _run_live(source, **kw):
    async def run():
        return [seg async for seg in live_transcribe(source=source, **kw)]

    return asyncio.run(run())


def test_live_streams_finalized_me_them_and_fires_agent(two_turn_stereo):
    from hearing.capture import StreamingFileCapture

    agent = RecordingAgent()
    source = StreamingFileCapture(two_turn_stereo, block_ms=100)
    segs = _run_live(source, engine=FakeStreamingSTT(), agent=agent)

    assert len(segs) == 2
    assert all(s.meta.get("final") for s in segs)
    assert {s.channel for s in segs} == {Channel.MIC, Channel.SYSTEM}
    assert {s.speaker for s in segs} == {ME, THEM}
    # the agent was invoked (fire-and-forget) for every finalized segment
    assert len(agent.segs) == 2


def test_live_without_agent_still_yields_segments(two_turn_stereo):
    from hearing.capture import StreamingFileCapture

    source = StreamingFileCapture(two_turn_stereo, block_ms=100)
    segs = _run_live(source, engine=FakeStreamingSTT())
    assert len(segs) == 2


class EchoAgent(RecordingAgent):
    async def on_segment(self, seg):
        self.segs.append(seg)
        return f"insight for {seg.text}"


def test_live_insights_reach_the_sink_sync_or_async(two_turn_stereo):
    from hearing.capture import StreamingFileCapture

    got, got_async = [], []

    async def async_sink(insight, seg):
        got_async.append((insight, seg.speaker))

    for sink in (lambda insight, seg: got.append((insight, seg.speaker)), async_sink):
        source = StreamingFileCapture(two_turn_stereo, block_ms=100)
        _run_live(source, engine=FakeStreamingSTT(), agent=EchoAgent(), on_insight=sink)
    assert len(got) == len(got_async) == 2
    assert {who for _, who in got} == {ME, THEM}
    assert all(i.startswith("insight for utt@") for i, _ in got)


class _Raises:
    def assign_speakers(self, segments, **_):
        raise RuntimeError("diarizer broke")


class _ReturnsNothing:
    def assign_speakers(self, segments, **_):
        return []


class _SegmentPerBlock:
    async def stream_transcribe(self, frames, *, sample_rate):
        async for _ in frames:
            yield TranscriptSegment("x", TimeSpan(0, 10), meta={"final": True})


class _BrokenEngine:
    async def stream_transcribe(self, frames, *, sample_rate):
        raise RuntimeError("engine broke")
        yield


class _BrokenSource:
    sample_rate = 16_000

    async def astream(self):
        raise RuntimeError("source broke")
        yield


@pytest.mark.parametrize(
    "broken, error",
    [
        ({"diarizer": _Raises()}, "diarizer broke"),
        ({"diarizer": _ReturnsNothing()}, "not enough values"),
        ({"engine": _BrokenEngine()}, "engine broke"),
        ({"source": _BrokenSource()}, "source broke"),
    ],
    ids=["diarizer", "empty-diarizer", "engine", "source"],
)
def test_a_failure_is_raised_and_never_hangs(two_turn_stereo, broken, error):
    async def run():
        stream = live_transcribe(
            **{
                "source": StreamingFileCapture(two_turn_stereo, block_ms=20),
                "engine": _SegmentPerBlock(),
                "audio_queue_max": 2,
                **broken,
            }
        )
        async for _ in stream:
            pass

    with pytest.raises((RuntimeError, ValueError), match=error):
        asyncio.run(asyncio.wait_for(run(), timeout=10))


def test_live_diarizer_false_leaves_segments_unlabelled(two_turn_stereo):
    source = StreamingFileCapture(two_turn_stereo, block_ms=100)
    segs = _run_live(source, engine=FakeStreamingSTT(), diarizer=False)
    assert {s.channel for s in segs} == {Channel.MIC, Channel.SYSTEM}
    assert {s.speaker for s in segs} == {None}


class _ReturnsEarly:
    """Ends the first channel after one block; transcribes the other whole."""

    def __init__(self):
        self.streams = 0

    async def stream_transcribe(self, frames, *, sample_rate):
        self.streams += 1
        first = self.streams == 1
        async for _ in frames:
            yield TranscriptSegment("x", TimeSpan(0, 10), meta={"final": True})
            if first:
                return


@pytest.mark.parametrize("queue_max", [1, 2, 0])
def test_an_engine_that_ends_early_ends_its_channel_only(two_turn_stereo, queue_max):
    async def run():
        source = StreamingFileCapture(two_turn_stereo, block_ms=20)
        stream = live_transcribe(
            source=source, engine=_ReturnsEarly(), audio_queue_max=queue_max
        )
        return [seg.speaker async for seg in stream]

    speakers = asyncio.run(asyncio.wait_for(run(), timeout=10))
    assert speakers.count(ME) == 1
    assert speakers.count(THEM) == 100  # every 20 ms block of the 2 seconds


class _CancelsItself:
    async def stream_transcribe(self, frames, *, sample_rate):
        async for _ in frames:
            raise asyncio.CancelledError
        yield


class _SourceCancelsItself:
    sample_rate = 16_000

    async def astream(self):
        raise asyncio.CancelledError
        yield


class _RaisesStopIteration:
    def assign_speakers(self, segments, **_):
        raise StopIteration


@pytest.mark.parametrize(
    "broken, error",
    [
        ({"engine": _CancelsItself()}, "cancelled itself"),
        ({"source": _SourceCancelsItself()}, "cancelled itself"),
        ({"diarizer": _RaisesStopIteration()}, "StopIteration"),
    ],
    ids=["engine", "source", "diarizer"],
)
def test_an_ending_that_is_not_an_error_never_hangs(two_turn_stereo, broken, error):
    test_a_failure_is_raised_and_never_hangs(two_turn_stereo, broken, error)


def test_a_consumer_that_is_cancelled_or_leaves_ends_everything(two_turn_stereo):
    """A cancellation from outside is passed on, not reported as the engine's own."""

    async def run(leave):
        before = asyncio.all_tasks()
        source = StreamingFileCapture(two_turn_stereo, block_ms=20)
        stream = live_transcribe(
            source=source, engine=_SegmentPerBlock(), segment_queue_max=1
        )
        async for _ in stream:
            if leave:
                break
            await asyncio.sleep(3600)
        await stream.aclose()
        for _ in range(10):
            await asyncio.sleep(0)
        return asyncio.all_tasks() - before

    async def cancelled():
        with pytest.raises(asyncio.TimeoutError):
            await asyncio.wait_for(run(leave=False), timeout=0.2)

    assert asyncio.run(asyncio.wait_for(run(leave=True), timeout=10)) == set()
    asyncio.run(asyncio.wait_for(cancelled(), timeout=10))
