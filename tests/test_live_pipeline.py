"""Live-pipeline orchestration tests (streaming a file; fake streaming STT).

Verifies the live loop end-to-end without a mic or a heavy model: per-channel
demux, "me vs them" labelling on finalized segments, and fire-and-forget agent
dispatch. A real-whisper live run lives in ``test_integration_say_whisper.py``.
"""

import asyncio
import contextlib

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


class _Stop(BaseException):
    pass


class _RaisesStop:
    async def stream_transcribe(self, frames, *, sample_rate):
        raise _Stop("not an Exception")
        yield


def test_a_failure_that_is_no_exception_is_raised_not_yielded(two_turn_stereo):
    async def run():
        source = StreamingFileCapture(two_turn_stereo, block_ms=20)
        return [s async for s in live_transcribe(source=source, engine=_RaisesStop())]

    with pytest.raises(_Stop):
        asyncio.run(asyncio.wait_for(run(), timeout=10))


class _Endless:
    """One block of the first channel, then after ``gap`` steps the other, for ever."""

    sample_rate = 16_000

    def __init__(self, gap):
        self.gap, self.closed = gap, 0

    async def astream(self):
        try:
            channel = Channel.MIC
            while True:
                yield channel, np.zeros(16, dtype="float32")
                for _ in range(self.gap):
                    await asyncio.sleep(0)
                channel = Channel.SYSTEM
        finally:
            self.closed += 1


class _CountsStreams(_SegmentPerBlock):
    open = 0

    async def stream_transcribe(self, frames, *, sample_rate):
        self.open += 1
        try:
            async for seg in super().stream_transcribe(frames, sample_rate=sample_rate):
                yield seg
        finally:
            self.open -= 1


@pytest.mark.parametrize("gap", range(8))
@pytest.mark.parametrize("ending", ["leaves", "is cancelled"])
def test_nothing_is_left_running_once_the_consumer_is_gone(gap, ending):
    """Whatever step the other channel starts in; a cancellation is not an error."""
    source, engine = _Endless(gap), _CountsStreams()

    async def consume():
        stream = live_transcribe(source=source, engine=engine)
        async for _ in stream:
            if ending == "leaves":
                break
        await stream.aclose()

    async def run():
        before = asyncio.all_tasks()
        consumer = asyncio.ensure_future(consume())
        if ending == "is cancelled":
            for _ in range(gap + 2):
                await asyncio.sleep(0)
            consumer.cancel()
        await asyncio.wait({consumer})
        assert consumer.cancelled() == (ending == "is cancelled")
        for _ in range(10):
            await asyncio.sleep(0)
        assert asyncio.all_tasks() - before == set()
        assert engine.open == 0

    asyncio.run(asyncio.wait_for(run(), timeout=10))


class _ClosesSlowly(_CountsStreams):
    closed = 0

    async def stream_transcribe(self, frames, *, sample_rate):
        try:
            async for seg in super().stream_transcribe(frames, sample_rate=sample_rate):
                yield seg
        finally:
            await asyncio.sleep(0.01)  # say, a connection's last words
            self.closed += 1


@pytest.mark.parametrize("ending", ["leaves", "is cancelled"])
def test_an_engine_may_finish_closing_once_the_consumer_is_gone(ending):
    engine = _ClosesSlowly()

    async def consume():
        async with contextlib.aclosing(
            live_transcribe(source=_Endless(1), engine=engine)
        ) as stream:
            async for _ in stream:
                if engine.open == 2 and ending == "leaves":
                    break
                await asyncio.sleep(0)

    async def run():
        consumer = asyncio.ensure_future(consume())
        await asyncio.wait({consumer}, timeout=0.05)
        consumer.cancel()  # nothing, where it left by itself
        await asyncio.wait({consumer})
        await asyncio.sleep(0.05)
        assert engine.closed == 2  # one for each channel

    asyncio.run(asyncio.wait_for(run(), timeout=10))


class _LeavesAReader:
    """Reads its audio in a task of its own, and returns after ``steps`` steps."""

    def __init__(self, steps):
        self.steps, self.readers = steps, []

    async def stream_transcribe(self, frames, *, sample_rate):
        async def read():
            async for _ in frames:
                pass

        self.readers.append(asyncio.ensure_future(read()))
        for _ in range(self.steps):
            await asyncio.sleep(0)
        return
        yield


@pytest.mark.parametrize("steps", range(12))
@pytest.mark.parametrize("queue_max", [1, 2, 64])
def test_a_reader_left_behind_by_an_engine_still_gets_the_end(
    two_turn_stereo, steps, queue_max
):
    engine = _LeavesAReader(steps)

    async def run():
        source = StreamingFileCapture(two_turn_stereo, block_ms=1000)
        async for _ in live_transcribe(
            source=source, engine=engine, audio_queue_max=queue_max
        ):
            pass
        assert len(engine.readers) == 2
        await asyncio.wait_for(asyncio.gather(*engine.readers), timeout=2)

    asyncio.run(asyncio.wait_for(run(), timeout=10))


class _WaitsForItsFeeder:
    """Hands its audio on in a task of its own, and closes once that one has ended."""

    opened = closed = 0

    async def stream_transcribe(self, frames, *, sample_rate):
        sent = asyncio.Queue()

        async def feed():
            async for block in frames:
                await sent.put(block)

        self.opened += 1
        feeder = asyncio.ensure_future(feed())
        try:
            while True:
                await sent.get()
                yield TranscriptSegment("w", TimeSpan(0, 1), meta={"final": True})
        finally:
            await asyncio.wait({feeder})
            self.closed += 1


@pytest.mark.parametrize("ending", ["leaves", "is cancelled"])
def test_an_engine_that_waits_for_its_own_reader_closes_too(ending):
    engine = _WaitsForItsFeeder()

    async def consume():
        async with contextlib.aclosing(
            live_transcribe(source=_Endless(1), engine=engine)
        ) as stream:
            async for _ in stream:
                if engine.opened == 2 and ending == "leaves":
                    break

    async def run():
        before = asyncio.all_tasks()
        consumer = asyncio.ensure_future(consume())
        await asyncio.wait({consumer}, timeout=0.05)
        consumer.cancel()  # nothing, where it left by itself
        await asyncio.wait({consumer})
        await asyncio.sleep(0.05)
        assert engine.closed == engine.opened == 2
        assert asyncio.all_tasks() - before == set()

    asyncio.run(asyncio.wait_for(run(), timeout=10))
