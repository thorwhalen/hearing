"""Pipeline assembly — compose the four concerns by dependency injection.

This is where progressive disclosure lives: ``transcribe("meeting.wav")`` is a
one-liner with smart defaults, while the engine, diarizer, agent, channel
routing, and persistence are all optional keyword-only arguments. The same
shape powers the live path (``live_transcribe``); only the *source* and the
*trigger cadence* differ (milestone 2).

See the ``hearing-architecture`` skill — this module is the thin orchestrator it
describes; swapping any one component touches only the assembly call.
"""

from __future__ import annotations

import asyncio
import inspect
from pathlib import Path
from typing import Literal, Optional, Sequence, Union

import numpy as np

from hearing.capture import ChannelSplitFileCapture, to_mono
from hearing.diarize import ChannelTrickDiarizer
from hearing.interfaces import AgentConsumer, CaptureSource, Diarizer, STTEngine
from hearing.types import Channel, Transcript, TranscriptSegment, merge_segments


def transcribe(
    source: str | Path | CaptureSource,
    *,
    engine: Optional[STTEngine] = None,
    diarizer: Union[Diarizer, Literal[False], None] = None,
    agent: Optional[AgentConsumer] = None,
    language: Optional[str] = None,
    split: bool = True,
    mic_channels: Optional[Sequence[int]] = None,
    system_channels: Optional[Sequence[int]] = None,
    record=None,
    record_audio: bool = False,
) -> Transcript:
    """Transcribe an audio source to a :class:`~hearing.types.Transcript`.

    The one-liner ``transcribe("meeting.wav")`` works with all defaults: the
    default local engine (faster-whisper), automatic channel splitting when the
    file is multi-channel, and the free "me vs them" channel-trick diarizer.

    Args:
        source: a file path or any :class:`~hearing.interfaces.CaptureSource`.
        engine: STT engine (default: faster-whisper). Inject any ``STTEngine``.
        diarizer: speaker labeller. ``None`` -> the channel trick is applied
            automatically when channel info is present (mic="me", system="them").
            Inject a ``PyannoteDiarizer`` to separate individual remote speakers.
            ``False`` -> hearing adds no labels (segments still carry their channel).
        agent: optional ``AgentConsumer`` run over the finished transcript
            (batch). Its output is stored under ``transcript.meta['insight']``.
        language: force a language code (e.g. "en"); ``None`` = auto-detect.
        split: split mic/system channels when the source is multi-channel.
        mic_channels / system_channels: column indices for the channel split.
            Default: 0 and 1; in a file of four or more channels, 0-1 and 2-3 (an
            Aggregate Device of a microphone and BlackHole).
        record: optional ``MutableMapping`` store (e.g. a dol store) or
            :class:`~hearing.storage.MeetingStore` to persist the transcript JSON
            (with the agent's insight) under key ``"<source>.transcript.json"``,
            i.e. meeting id ``<source file name>``; ``hearing.context.meeting_retriever``
            reads those back as the next meeting's context.
        record_audio: also keep the source file's audio bytes, in ``record``'s
            separate recordings store (a :class:`~hearing.storage.MeetingStore` made
            with ``recordings=``), read back with ``record.recording(meeting_id)``.

    Returns:
        A :class:`Transcript` (iterable/len-able, so it stands in for a sequence
        of segments). Segments carry text, span, channel, and speaker.
    """
    if record_audio:
        _check_can_record_audio(source, record)
    _check_diarizer(diarizer)
    engine = engine or _default_engine()
    channels, native_sr = _source_channels(
        source, split=split, mic_channels=mic_channels, system_channels=system_channels
    )

    groups: list[list[TranscriptSegment]] = []
    for channel, samples in channels.items():
        segs = list(
            engine.transcribe(samples, sample_rate=native_sr, language=language)
        )
        groups.append([s.with_channel(channel) for s in segs])
    segments = merge_segments(*groups)

    # Default diarization: the free channel trick whenever channels are known.
    if diarizer is None and any(s.channel is not Channel.MIXED for s in segments):
        diarizer = ChannelTrickDiarizer()
    if diarizer is not None and diarizer is not False:
        # Acoustic diarizers run on the remote side only: hand them the system channel
        # (or the mixed audio when the source was not split).
        diar_audio = channels.get(Channel.SYSTEM, channels.get(Channel.MIXED))
        segments = list(
            diarizer.assign_speakers(segments, audio=diar_audio, sample_rate=native_sr)
        )
        # What the diarizer left unlabelled still has a side ("me" or "them").
        segments = list(ChannelTrickDiarizer().assign_speakers(segments))

    transcript = Transcript(
        tuple(segments),
        sample_rate=native_sr,
        meta={
            "source": str(getattr(source, "path", source)),
            "channels": [c.value for c in channels],
        },
    )

    if agent is not None:
        insight = asyncio.run(agent.on_window(transcript.segments))
        transcript = transcript.with_meta(insight=insight)

    if record is not None:
        _persist(transcript, source, record)
    if record_audio:
        path = Path(str(getattr(source, "path", source)))
        record.save_recording(path.name, path.read_bytes(), ext=path.suffix)

    return transcript


def _check_diarizer(diarizer: Union[Diarizer, Literal[False], None]) -> None:
    """Fail on a diarizer's bad configuration before any speech-to-text is spent."""
    getattr(diarizer, "check_config", lambda: None)()


async def live_transcribe(
    *,
    source: CaptureSource,
    engine: Optional[STTEngine] = None,
    diarizer: Union[Diarizer, Literal[False], None] = None,
    agent: Optional[AgentConsumer] = None,
    audio_queue_max: int = 50,
    segment_queue_max: int = 100,
    on_insight=None,
):
    """Stream FINALIZED segments as a meeting unfolds (the live path).

    Same components as :func:`transcribe` — only the *source* (a streaming
    :class:`~hearing.interfaces.CaptureSource` instead of a file) and the trigger
    cadence (VAD utterance turn-ends instead of run-once) change. The
    ``STTEngine`` and ``AgentConsumer`` interfaces are unchanged.

    Each channel is demuxed onto its own bounded queue and driven through
    ``engine.stream_transcribe`` as an independent async task, so a slow agent
    never stalls capture (backpressure) and the channel "me vs them" label rides
    every segment. Diarization defaults to the free channel trick (``diarizer=False``:
    no labels); the agent's
    ``on_segment`` is fired fire-and-forget; whatever it returns goes to
    ``on_insight(insight, segment)`` (sync or async), and is dropped without one.
    Yields segments as utterances finalize. A failure of the source, the engine or
    the diarizer is raised to the consumer (as a ``RuntimeError`` where it cancelled
    itself). An engine that ends before the audio does ends its channel only; the
    stream ends with the source.

    See the ``hearing-live-pipeline`` skill.
    """
    engine = engine or _default_engine()
    seg_q: asyncio.Queue = asyncio.Queue(maxsize=segment_queue_max)
    chan_queues: dict[Channel, asyncio.Queue] = {}
    ended: set[Channel] = set()  # channels whose engine reads no more audio
    works: list[asyncio.Future] = []  # what the tasks below run, each in its own task
    stt_tasks: list[asyncio.Task] = []
    agent_tasks: list[asyncio.Task] = []
    sample_rate = int(getattr(source, "sample_rate", 16_000))

    diarizer_lock = asyncio.Lock()  # one call at a time: it may keep state

    def _diarize_one(seg: TranscriptSegment) -> TranscriptSegment:
        # A StopIteration cannot cross back from the thread (before Python 3.12.x the
        # await never completes): unpacked, not next(), and the diarizer's own renamed.
        try:
            (labelled,) = diarizer.assign_speakers([seg], sample_rate=sample_rate)
        except StopIteration as error:
            raise RuntimeError("the diarizer raised StopIteration") from error
        (labelled,) = ChannelTrickDiarizer().assign_speakers([labelled])
        return labelled

    def _emptied(q: asyncio.Queue):
        last = ...  # nothing was in it
        while not q.empty():
            last = q.get_nowait()
        return last

    async def _channel_frames(q: asyncio.Queue):
        while True:
            blk = await q.get()
            if blk is None:  # end-of-channel sentinel
                return
            yield blk

    async def _reporting_failure(work) -> None:
        # Hand the error to the consumer, which would wait for ever on a dead task. The
        # work has its own task to tell a CancelledError it raises itself (reported)
        # from a cancellation of this one (passed on); 3.10 has no Task.cancelling().
        task = asyncio.ensure_future(work)
        task.add_done_callback(lambda t: t.cancelled() or t.exception())  # retrieved
        works.append(task)
        await asyncio.wait(
            {task}
        )  # whoever cancels this one cancels ``task`` too, once
        if task.cancelled():
            await seg_q.put(
                RuntimeError("the source, the engine or the diarizer cancelled itself")
            )
        elif task.exception() is not None:
            await seg_q.put(task.exception())

    async def _run_channel(channel: Channel, q: asyncio.Queue) -> None:
        try:
            await _reporting_failure(_stt_for_channel(channel, q))
        finally:
            # The engine may have ended before the audio: free the router if it waits on
            # a full queue, and have it skip this channel from now on.
            ended.add(channel)
            last = _emptied(q)
            if (
                last is None
            ):  # the end of the channel: a reader left behind waits for it
                q.put_nowait(None)

    async def _stt_for_channel(channel: Channel, q: asyncio.Queue) -> None:
        default_diar = ChannelTrickDiarizer()
        async for seg in engine.stream_transcribe(
            _channel_frames(q), sample_rate=sample_rate
        ):
            if not seg.meta.get("final"):  # downstream acts only on finalized turns
                continue
            seg = seg.with_channel(channel)
            if diarizer is None:
                seg = next(iter(default_diar.assign_speakers([seg])))
            elif diarizer is not False:  # injected code: off the event loop
                async with diarizer_lock:
                    seg = await asyncio.to_thread(_diarize_one, seg)
            if agent is not None:
                agent_tasks.append(
                    asyncio.create_task(_safe_on_segment(agent, seg, on_insight))
                )
            await seg_q.put(seg)

    async def _router() -> None:
        async for channel, frames in source.astream():
            q = chan_queues.get(channel)
            if q is None:  # spin up a per-channel STT task on first sight
                q = asyncio.Queue(maxsize=audio_queue_max)
                chan_queues[channel] = q
                stt_tasks.append(asyncio.create_task(_run_channel(channel, q)))
            if channel not in ended:
                await q.put(np.asarray(frames))  # backpressure to the source
        for channel, q in chan_queues.items():  # sentinel each channel
            if channel not in ended:
                await q.put(None)
            else:  # for a reader the engine may have left behind
                _emptied(q)
                q.put_nowait(None)

    async def _supervisor() -> None:
        await _router()
        if stt_tasks:
            await asyncio.gather(*stt_tasks, return_exceptions=True)
        if agent_tasks:
            await asyncio.gather(*agent_tasks, return_exceptions=True)
        await seg_q.put(None)  # final sentinel

    sup = asyncio.create_task(_reporting_failure(_supervisor()))
    try:
        while True:
            seg = await seg_q.get()
            if seg is None:
                break
            if isinstance(seg, BaseException):
                raise seg
            yield seg
    finally:
        # The works by themselves: one step later the router could start a new one, and a
        # second cancellation would cut short what an engine does to close.
        for t in [sup, *works, *stt_tasks, *agent_tasks]:
            t.cancel()
        for q in chan_queues.values():  # what an engine reads with outside its own task
            _emptied(q)
            q.put_nowait(None)


async def _safe_on_segment(
    agent: AgentConsumer, seg: TranscriptSegment, on_insight=None
) -> None:
    """Run ``agent.on_segment`` and hand its insight to ``on_insight``, never crashing the stream."""
    try:
        insight = await agent.on_segment(seg)
        if insight and on_insight is not None:
            delivered = on_insight(insight, seg)
            if inspect.isawaitable(delivered):
                await delivered
    except Exception:  # noqa: BLE001 - agent/RAG/sink failure must not kill capture
        pass


def summarize(
    source: str | Path | CaptureSource | Transcript,
    *,
    agent: Optional[AgentConsumer] = None,
    context: Optional[str] = None,
    model: Optional[str] = None,
    **transcribe_kwargs,
) -> Optional[str]:
    """Transcribe (if needed) then run an agent to produce meeting notes.

    Accepts an audio source or an already-built :class:`Transcript`. Builds the
    default agent (Claude if available, else the offline extractive fallback)
    when none is injected.
    """
    from hearing.agents import summarize_transcript

    if not isinstance(source, Transcript):
        source = transcribe(source, **transcribe_kwargs)
    return summarize_transcript(source, agent=agent, context=context, model=model)


# ── internals ────────────────────────────────────────────────────────────────
def _default_engine() -> STTEngine:
    """The project default STT engine (lazy import keeps package import light)."""
    from hearing.stt import default_engine

    return default_engine()


def _source_channels(
    source, *, split: bool, mic_channels, system_channels
) -> tuple[dict[Channel, np.ndarray], int]:
    """Resolve any source to ``({channel: mono_array}, native_sample_rate)``."""
    if isinstance(source, (str, Path)):
        cap = ChannelSplitFileCapture(
            source, mic_channels=mic_channels, system_channels=system_channels
        )
        chans = cap.channels()
        if not split and (Channel.MIC in chans or Channel.SYSTEM in chans):
            # Collapse the split back to a single mixed channel.
            mixed = sum(chans.values()) / max(len(chans), 1)
            return {Channel.MIXED: mixed.astype("float32")}, cap.sample_rate
        return chans, cap.sample_rate

    if hasattr(source, "channels"):  # a capture source exposing channels()
        return source.channels(), int(source.sample_rate)

    if isinstance(source, CaptureSource) or hasattr(source, "frames"):
        sr = int(getattr(source, "sample_rate", 16_000))
        collected: dict[Channel, list[np.ndarray]] = {}
        for channel, frames in source.frames():
            collected.setdefault(channel, []).append(to_mono(np.asarray(frames)))
        return {c: np.concatenate(parts) for c, parts in collected.items()}, sr

    raise TypeError(
        f"Unsupported source {type(source)!r}; pass a file path or a CaptureSource."
    )


def _check_can_record_audio(source, record) -> None:
    """Fail before any transcription when ``record_audio`` cannot be honoured."""
    if record is None or not hasattr(record, "save_recording"):
        raise ValueError(
            "record_audio=True needs record=MeetingStore(..., recordings=...): audio "
            "goes to a bytes store kept apart from the transcripts"
        )
    if record.recordings is None:
        raise ValueError(
            "record_audio=True, but the MeetingStore has no recordings store; make it "
            "with MeetingStore(..., recordings=<a bytes MutableMapping or a directory>)"
        )
    path = Path(str(getattr(source, "path", source)))
    if not path.is_file():
        raise ValueError(
            f"record_audio=True needs an audio file to keep, and {source!r} is not one"
        )


def _persist(transcript: Transcript, source, record) -> None:
    """Store the transcript JSON in a MeetingStore or a MutableMapping (e.g. a dol store)."""
    name = Path(str(getattr(source, "path", source))).name
    if hasattr(record, "save") and hasattr(record, "meeting_ids"):  # a MeetingStore
        record.save(name, transcript)
        return
    from hearing.storage import transcript_to_json

    key = f"{name}.transcript.json"
    # The round-trippable form, meta (the agent's insight) included.
    try:
        record[key] = transcript_to_json(transcript)
    except Exception:  # pragma: no cover - store may want bytes
        record[key] = transcript_to_json(transcript).encode("utf-8")
