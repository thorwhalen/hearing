"""Audio capture and channel handling for the hearing pipeline.

This module owns turning an audio *source* into per-channel float arrays, and the
all-important **channel split**: mic and system audio are kept on separate channels
so that "who is local" is known for free (see the ``hearing-diarization`` skill for
what we do with that, and ``hearing-audio-capture`` for the macOS mechanics —
BlackHole + Aggregate Device, or Core Audio taps).

The generic, channel-agnostic conditioning (decode, down-mix, resample, energy) now
lives in :mod:`scribed.audio` and is re-exported here for backward compatibility —
hearing owns only the multi-channel / "me vs them" concerns.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import AsyncIterator, Callable, Iterator, Optional, Sequence

import numpy as np

# Generic audio conditioning is centralized in scribed; re-exported for callers
# that still import these names from hearing.capture.
from scribed.audio import (  # noqa: F401
    STT_SAMPLE_RATE,
    load_audio,
    resample,
    rms_energy,
    to_mono,
    to_mono_16k,
)

from hearing.types import Channel


#: ``(mic, system)`` columns of an Aggregate Device of a microphone and BlackHole 2ch.
AGGREGATE_LAYOUT = ((0, 1), (2, 3))
#: ``(mic, system)`` columns of a file with fewer channels than that.
STEREO_LAYOUT = ((0,), (1,))


def default_layout(n_channels: int) -> tuple[Sequence[int], Sequence[int]]:
    """The ``(mic, system)`` columns assumed for a recording of ``n_channels``.

    >>> default_layout(2), default_layout(4)
    (((0,), (1,)), ((0, 1), (2, 3)))
    """
    aggregate_size = sum(map(len, AGGREGATE_LAYOUT))
    return AGGREGATE_LAYOUT if n_channels >= aggregate_size else STEREO_LAYOUT


def _the_other_side(
    named: Sequence[int], default: Sequence[int], n_channels: int
) -> tuple[int, ...]:
    """Columns of the side left out: its default ones not ``named``, else all the rest.

    >>> _the_other_side((1,), (2, 3), 4), _the_other_side((1,), (1,), 2)
    ((2, 3), (0,))
    """
    rest = [i for i in range(n_channels) if i not in named]
    return tuple(i for i in rest if i in default) or tuple(rest)


def _check_channels(data: np.ndarray, *named: Optional[Sequence[int]]) -> None:
    """Refuse named channels that a multi-channel file does not have."""
    n_ch = data.shape[1] if data.ndim > 1 else 1
    absent = sorted(
        {i for side in named if side is not None for i in side if not 0 <= i < n_ch}
    )
    if absent and n_ch > 1:  # a mono file has no sides to name
        raise ValueError(
            f"No channel {absent} in a file of {n_ch} channels, counted from 0"
        )


def split_channels(
    data: np.ndarray,
    *,
    mic_channels: Optional[Sequence[int]] = None,
    system_channels: Optional[Sequence[int]] = None,
) -> dict[Channel, np.ndarray]:
    """Split a multi-channel array into per-:class:`Channel` mono arrays.

    An aggregate device *does not mix* — mic lands on one set of channels and
    system audio on another — so we can slice the columns apart. A mono file
    (or single-column) has no split; it is returned as ``{Channel.MIXED: ...}``.

    Args:
        data: shape ``(n_samples,)`` or ``(n_samples, n_channels)``.
        mic_channels: column indices carrying the local microphone.
        system_channels: column indices carrying captured system audio.
            Both left out come from :func:`default_layout`; one left out is its
            default without the channels named for the other.

    Returns:
        Mapping from :class:`Channel` to a mono float32 array. Channels whose
        indices are out of range are silently omitted.
    """
    if data.ndim == 1 or data.shape[1] == 1:
        return {Channel.MIXED: to_mono(data)}

    n_ch = data.shape[1]
    default_mic, default_system = default_layout(n_ch)
    if mic_channels is None:
        named = () if system_channels is None else system_channels
        mic_channels = _the_other_side(named, default_mic, n_ch)
    if system_channels is None:
        system_channels = _the_other_side(mic_channels, default_system, n_ch)
    out: dict[Channel, np.ndarray] = {}
    mic_idx = [i for i in mic_channels if 0 <= i < n_ch]
    sys_idx = [i for i in system_channels if 0 <= i < n_ch]
    if mic_idx:
        out[Channel.MIC] = data[:, mic_idx].mean(axis=1).astype("float32", copy=False)
    if sys_idx:
        out[Channel.SYSTEM] = (
            data[:, sys_idx].mean(axis=1).astype("float32", copy=False)
        )
    # If neither mapping matched (unexpected channel layout), fall back to mixed.
    if not out:
        out[Channel.MIXED] = to_mono(data)
    return out


@dataclass
class ChannelSplitFileCapture:
    """A batch :class:`~hearing.interfaces.CaptureSource` over an audio file.

    Reads the file once and yields ``(channel, mono_frames)`` for each channel
    present. The live counterpart (device/tap) implements the same interface;
    swapping it in is the *only* change needed to go live — see the
    ``hearing-live-pipeline`` skill.

    Typical use (needs a real audio file, so it is not run as a doctest)::

        ChannelSplitFileCapture("meeting.wav").frames()
    """

    path: str | Path
    mic_channels: Optional[Sequence[int]] = None
    system_channels: Optional[Sequence[int]] = None
    sample_rate: int = field(init=False, default=STT_SAMPLE_RATE)

    def __post_init__(self) -> None:
        self._data, self._native_sr = load_audio(self.path)
        _check_channels(self._data, self.mic_channels, self.system_channels)
        self.sample_rate = self._native_sr

    def channels(self) -> dict[Channel, np.ndarray]:
        """The per-channel mono arrays at the file's native sample rate."""
        return split_channels(
            self._data,
            mic_channels=self.mic_channels,
            system_channels=self.system_channels,
        )

    def frames(self) -> Iterator[tuple[Channel, np.ndarray]]:
        """Yield ``(channel, mono_frames)`` once per channel (whole clip)."""
        for channel, samples in self.channels().items():
            yield channel, samples

    async def astream(self) -> AsyncIterator[tuple[Channel, np.ndarray]]:
        """Stream the file's channels in one shot (whole clip per channel).

        Provided so a file satisfies the async ``CaptureSource`` too; for a
        realistic block-by-block live simulation use :class:`StreamingFileCapture`.
        """
        for channel, samples in self.channels().items():
            yield channel, samples


@dataclass
class StreamingFileCapture:
    """A *streaming* :class:`~hearing.interfaces.CaptureSource` over a file.

    Yields ``(channel, block)`` in ``block_ms`` chunks, time-ordered across
    channels, so the live pipeline can be exercised end-to-end without a mic or
    BlackHole. With ``realtime=True`` it paces playback in real time (for demos);
    the default streams as fast as possible (for tests).
    """

    path: str | Path
    block_ms: int = 200
    realtime: bool = False
    mic_channels: Optional[Sequence[int]] = None
    system_channels: Optional[Sequence[int]] = None
    sample_rate: int = field(init=False, default=STT_SAMPLE_RATE)

    def __post_init__(self) -> None:
        data, sr = load_audio(self.path)
        _check_channels(data, self.mic_channels, self.system_channels)
        self.sample_rate = sr
        self._channels = split_channels(
            data, mic_channels=self.mic_channels, system_channels=self.system_channels
        )

    def channels(self) -> dict[Channel, np.ndarray]:
        """The per-channel mono arrays at the file's native sample rate."""
        return self._channels

    def frames(self) -> Iterator[tuple[Channel, np.ndarray]]:
        """Batch view: whole clip per channel."""
        yield from self._channels.items()

    async def astream(self) -> AsyncIterator[tuple[Channel, np.ndarray]]:
        """Yield ``(channel, block)`` blocks, all channels per time step."""
        block = max(1, int(self.block_ms / 1000 * self.sample_rate))
        n = max((len(a) for a in self._channels.values()), default=0)
        for start in range(0, n, block):
            for channel, samples in self._channels.items():
                blk = samples[start : start + block]
                if blk.size:
                    yield channel, blk
            if self.realtime:
                await asyncio.sleep(self.block_ms / 1000)


@dataclass
class DeviceCapture:
    """Live macOS capture from an audio *device* (the milestone-2 capture source).

    Point this at an **Aggregate Device** that combines your microphone and
    BlackHole (so mic and system audio land on separate, non-mixed channels —
    see the ``hearing-audio-capture`` skill for the Audio MIDI Setup). Reads
    multi-channel blocks and splits them into mic/system channels.

    Requires the ``capture`` extra (sounddevice) and, to open a real device, audio
    hardware; constructing it is cheap (the device opens in ``astream``).
    ``stream_factory`` swaps the device for a fake in tests; for a hardware-free run
    of the whole live loop, use :class:`StreamingFileCapture`. What the Mac needs
    (BlackHole, the Aggregate Device, the microphone permission) is listed by
    :func:`hearing.requirements.capture_requirements`.
    """

    device: Optional[int | str] = None
    block_ms: int = 200
    mic_channels: Sequence[int] = AGGREGATE_LAYOUT[0]
    system_channels: Sequence[int] = AGGREGATE_LAYOUT[1]
    sample_rate: int = 48_000
    channels_count: int = 4
    stream_factory: Optional[Callable] = None

    @staticmethod
    def list_devices():  # pragma: no cover - needs sounddevice + hardware
        """Return available audio devices (helps pick the Aggregate Device)."""
        import sounddevice as sd

        return sd.query_devices()

    def _open_stream(self, block: int):
        """The input stream: a context manager whose ``read(n)`` returns
        ``(data[n, channels], overflowed)`` like ``sounddevice.InputStream``.

        ``stream_factory`` is the seam: a callable taking ``(device=, channels=,
        samplerate=, dtype=, blocksize=)``, defaulting to ``sounddevice.InputStream``.
        """
        factory = self.stream_factory
        if factory is None:
            try:
                import sounddevice as sd
            except ImportError as e:
                raise ImportError(
                    "DeviceCapture needs sounddevice: add the 'capture' extra of hearing "
                    "(hearing[capture]) and configure a BlackHole + Aggregate Device "
                    "(see hearing-audio-capture; hearing.requirements.capture_requirements() "
                    "lists the steps). For a hardware-free run, use StreamingFileCapture."
                ) from e
            factory = sd.InputStream
        return factory(
            device=self.device,
            channels=self.channels_count,
            samplerate=self.sample_rate,
            dtype="float32",
            blocksize=block,
        )

    async def astream(self) -> AsyncIterator[tuple[Channel, np.ndarray]]:
        """Open the device and yield ``(channel, block)`` blocks until cancelled.

        Each ``block_ms`` block is split into the mic and system channels (mono each).
        The stream is closed when the consumer stops (``aclose()``, cancellation, or
        leaving an ``async for`` early).
        """
        loop = asyncio.get_running_loop()
        block = max(1, int(self.block_ms / 1000 * self.sample_rate))
        with self._open_stream(block) as stream:
            while True:
                data, _overflowed = await loop.run_in_executor(None, stream.read, block)
                chans = split_channels(
                    np.asarray(data),
                    mic_channels=self.mic_channels,
                    system_channels=self.system_channels,
                )
                for channel, samples in chans.items():
                    yield channel, samples


@dataclass
class ProcessTapCapture:
    """Live macOS capture of what *apps play*, with no virtual device (pcmtap).

    Uses Core Audio process taps (macOS 14.2+) through
    `pcmtap <https://github.com/thorwhalen/pcmtap>`_: one app (``app="zoom.us"``, a
    browser, ...) or, with no ``app``, the whole Mac. Yields the audio as the
    :attr:`~hearing.types.Channel.SYSTEM` channel ("them"); the app can be muted on
    the speakers while it is recorded (``mute=True``). It carries no microphone: use
    it where "them" is wanted alone, or alongside a mic source.

    Needs the ``tap`` extra (``hearing[tap]``, i.e. pcmtap) and the System Audio
    Recording permission (``pcmtap permission --request``). :attr:`sample_rate` is the
    tap's own, known once capture starts (``astream`` sets it).

    ``tap_factory`` is the seam: any callable taking ``(app, pid=, exclude=, mute=)``
    and returning a context manager that iterates ``bytes`` chunks of interleaved
    float32 and has a ``format`` with ``sample_rate`` and ``channels`` (default
    :class:`pcmtap.Tap`). Tests pass a fake.
    """

    app: Optional[str | Sequence[str]] = None
    pid: Optional[int | Sequence[int]] = None
    exclude: bool = False
    mute: bool = False
    block_ms: int = 200
    sample_rate: int = 48_000
    tap_factory: Optional[Callable] = None

    def _open_tap(self):
        factory = self.tap_factory
        if factory is None:
            try:
                from pcmtap import Tap as factory
            except ImportError as e:
                raise ImportError(
                    "ProcessTapCapture needs pcmtap (macOS 14.2+): add the 'tap' extra "
                    "of hearing (hearing[tap])."
                ) from e
        return factory(self.app, pid=self.pid, exclude=self.exclude, mute=self.mute)

    async def astream(self) -> AsyncIterator[tuple[Channel, np.ndarray]]:
        """Open the tap and yield ``(Channel.SYSTEM, mono block)`` blocks until it ends or is cancelled."""
        loop = asyncio.get_running_loop()
        with self._open_tap() as tap:
            fmt = tap.format
            self.sample_rate = int(fmt.sample_rate)
            block = max(1, int(self.block_ms / 1000 * self.sample_rate))
            chunks = iter(tap)
            pending = np.zeros(0, dtype=np.float32)
            while True:
                raw = await loop.run_in_executor(None, next, chunks, None)
                if raw is None:  # the tap ended: flush the partial block
                    if pending.size:
                        yield Channel.SYSTEM, pending
                    return
                data = np.frombuffer(raw, dtype="<f4").reshape(-1, int(fmt.channels))
                pending = np.concatenate([pending, to_mono(data)])
                while len(pending) >= block:
                    yield Channel.SYSTEM, pending[:block]
                    pending = pending[block:]
