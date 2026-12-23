"""Diarization and speaker labelling for the hearing pipeline.

Two ideas, one interface (:class:`~hearing.interfaces.Diarizer`):

1. **The channel trick (default, free).** Because capture keeps the mic and the
   system audio on *separate channels*, we already know who is local: the
   ``MIC`` channel is "me", the ``SYSTEM`` channel is the remote participants.
   :class:`ChannelTrickDiarizer` just maps channel -> speaker. No model, no
   audio, no error from overlap on the local side. This beats voice
   fingerprinting for the "is it me?" question.

2. **Real diarization (the upgrade).** To separate *multiple remote* speakers
   you need acoustic diarization. :class:`PyannoteDiarizer` wraps
   ``pyannote.audio`` and runs only on the system channel. A diarized transcript
   is standoff interval annotation with a speaker tier — see the
   ``annotation-systems`` skill.

See the ``hearing-diarization`` skill for the full landscape (pyannote vs NeMo
vs WhisperX vs SpeechBrain, DER numbers, enrollment).
"""

from __future__ import annotations

import os
import threading
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Optional

import numpy as np

from hearing.types import ME, THEM, Channel, SpeakerLabel, TranscriptSegment


@dataclass
class ChannelTrickDiarizer:
    """Label speakers from the capture channel — the free, reliable default.

    ``MIC`` -> ``me_label`` (the local user), ``SYSTEM`` -> ``them_label`` (a
    remote participant). Segments already carrying a speaker, or coming from a
    ``MIXED`` channel, are passed through unchanged (there is nothing to infer).

    This is the architecture's default diarizer whenever channel information is
    present. To distinguish *individual* remote speakers, compose this with (or
    replace it by) :class:`PyannoteDiarizer`.
    """

    me_label: SpeakerLabel = ME
    them_label: SpeakerLabel = THEM

    def assign_speakers(
        self,
        segments: Iterable[TranscriptSegment],
        *,
        audio: Optional[np.ndarray] = None,  # unused; kept for interface parity
        sample_rate: Optional[int] = None,
    ) -> Iterable[TranscriptSegment]:
        """Yield segments with ``.speaker`` set from their ``.channel``."""
        for seg in segments:
            if seg.speaker is not None:
                yield seg
            elif seg.channel is Channel.MIC:
                yield seg.with_speaker(self.me_label)
            elif seg.channel is Channel.SYSTEM:
                yield seg.with_speaker(self.them_label)
            else:
                yield seg  # MIXED: unknown, leave for a real diarizer


@dataclass
class PyannoteDiarizer:
    """Acoustic diarization via ``pyannote.audio`` (the upgrade path).

    Runs the pretrained pipeline over the audio, then assigns each segment the
    speaker who talks most in it (or the nearest close one). It runs on the *system* channel
    only: ``MIC`` segments are labelled ``me_label`` for free (the channel trick),
    and the model is not run at all when there is nothing left to diarize. Pass
    the system-channel audio as ``audio`` (``transcribe`` does).

    By default the model runs in **scribed's isolated pyannote environment**
    (``scribed.diarize``: built on first use, one per pipeline, fastest device, nothing
    installed into hearing's own environment): ``pip install hearing[diarize]``
    (scribed's ``diarize`` extra, which needs ``uv``), a Hugging Face token in
    ``HF_TOKEN`` and the pyannote model licenses accepted. ``model`` is a pyannote
    pipeline scribed knows (3.1, or community-1 with pyannote 4). Each segment takes the
    speaker whose turns cover most of it together, else the nearest one within
    ``nearest_s`` seconds (``scribed.diarize.turn_for``), else it stays unlabelled.

    Two seams: ``diarizer`` is scribed's ``(wav_path, **options) -> turns`` (default
    ``scribed.diarize.pyannote_diarizer(model=model)``), and ``pipeline`` is the
    in-process pyannote form, any callable ``({"waveform", "sample_rate"}) ->
    annotation`` (an object with ``itertracks(yield_label=True)``), which takes over
    when given (the way to run pyannote in hearing's own environment). ``hf_token``,
    when set, else ``HUGGINGFACE_TOKEN`` (hearing's old name), takes the place of
    ``HF_TOKEN`` for the diarization call; scribed reads it when it starts the worker
    for a model, and later calls reuse that worker. Calls with a token run one at a
    time in a process. Tests use either seam, with no model and no token.

    ``identify`` names the voices it recognises (off by default): scribed's
    ``(wav_path, turns) -> {cluster: {"label", ...}}``, or a ``"module:factory"``
    reference such as ``"voxy.voiceprints:identifier"``. A matched cluster's segments
    carry the person's name, the others stay ``spk_*`` (as does a name that reads,
    whatever its case, as "me", ``me_label``, "them", a channel or a ``spk_`` label). Needs ``pip install 'voxy[who]'`` for
    voxy's. Names then go wherever the transcript does (a cloud agent included). An
    ``identify`` that raises fails the call. It cannot be combined with ``pipeline``.
    """

    model: str = "pyannote/speaker-diarization-3.1"
    hf_token: Optional[str] = field(default=None, repr=False)  # a secret
    speaker_prefix: str = "spk_"
    me_label: SpeakerLabel = ME
    pipeline: Optional[Callable[[dict], Any]] = None
    diarizer: Optional[Callable[..., Any]] = None
    identify: Any = None
    nearest_s: Optional[float] = None  # None: scribed's default (one second)

    def check_config(self) -> None:
        """Raise on options that cannot work (``transcribe`` asks before it starts)."""
        self._check_no_pipeline_with_identify()
        if self.pipeline is not None:
            return
        try:
            from scribed.diarize import pyannote_diarizer, resolve_identify
        except ImportError:  # the call says how to install it
            return
        if isinstance(self.identify, str):
            resolve_identify(self.identify)
        if self.diarizer is None:
            # Starts nothing, and refuses a model it does not know.
            pyannote_diarizer(model=self.model)

    def _check_no_pipeline_with_identify(self) -> None:
        if self.pipeline is not None and self.identify is not None:
            raise ValueError("identify needs scribed's runner, not pipeline=")

    def _turns(self, audio: np.ndarray, sample_rate: int) -> list[tuple[int, int, str]]:
        """``(start_ms, end_ms, label)`` turns of ``audio``, from the pipeline in use."""
        self._check_no_pipeline_with_identify()
        if self.pipeline is not None:
            diarization = self.pipeline(
                {"waveform": _as_torch(audio), "sample_rate": sample_rate}
            )
            return [
                (
                    round(t.start * 1000),
                    round(t.end * 1000),
                    f"{self.speaker_prefix}{label}",
                )
                for t, _, label in diarization.itertracks(yield_label=True)
            ]
        try:
            from scribed.diarize import (
                diarize,
                mono_16k_wav,
                pyannote_diarizer,
                resolve_identify,
            )
        except ImportError as e:  # pragma: no cover - guidance path
            raise ImportError(
                "PyannoteDiarizer needs scribed's diarization (scribed>=0.0.29). "
                "Install with:\n    pip install 'hearing[diarize]'\n"
                "and accept the model license at hf.co, setting HF_TOKEN.\n"
                "Tip: the ChannelTrickDiarizer needs none of this and already "
                "gives you 'me vs them' for free."
            ) from e
        identify = resolve_identify(self.identify)  # before the model runs

        def turns_of(source, **options):
            with _hf_token_env(self.hf_token):  # for scribed's worker only
                diarizer = self.diarizer or pyannote_diarizer(model=self.model)
                return diarize(source, diarizer=diarizer, **options)

        names: dict = {}
        if identify is None:
            turns = turns_of(audio, sample_rate=sample_rate)
        else:  # one 16 kHz copy, read by the diarizer and then the identifier
            with mono_16k_wav(audio, sample_rate=sample_rate) as wav:
                turns = turns_of(wav)
                names = identify(wav, turns) if turns else {}
        clusters = {t.cluster for t in turns}
        return [
            (
                round(t.start * 1000),
                round(t.end * 1000),
                self._speaker(t.cluster, names, clusters=clusters),
            )
            for t in turns
        ]

    def _speaker(self, cluster: str, names: dict, *, clusters: set) -> str:
        """The enrolled name, else ``spk_*``; a name that would read as another speaker is not used."""
        name = (names.get(cluster) or {}).get("label")
        own = f"{self.speaker_prefix}{cluster}"
        if not name or not name.strip():
            return own
        key = name.strip().casefold()
        reserved = {ME, self.me_label, THEM, *(c.value for c in Channel)}
        # A prefix ending in "_" (the default "spk_") is reserved whole; any other
        # one only as the labels of this recording's clusters, so "S" leaves "Sam".
        prefix = self.speaker_prefix.casefold()
        reads_as_cluster = key in {
            f"{prefix}{str(c).casefold()}" for c in clusters
        } or (prefix.endswith("_") and key.startswith(prefix))
        if reads_as_cluster or key in {r.strip().casefold() for r in reserved if r}:
            return own
        return name

    def assign_speakers(
        self,
        segments: Iterable[TranscriptSegment],
        *,
        audio: Optional[np.ndarray] = None,
        sample_rate: Optional[int] = None,
    ) -> Iterable[TranscriptSegment]:
        """Yield segments labelled: mic -> me, others -> who talks most in them (else nearest)."""
        segments = [
            s.with_speaker(self.me_label)
            if s.speaker is None and s.channel is Channel.MIC
            else s
            for s in segments
        ]
        todo = [s for s in segments if s.speaker is None]
        if not todo or audio is None or sample_rate is None:
            # Nothing to diarize, or nothing to run on: the channel trick for the rest.
            yield from ChannelTrickDiarizer(me_label=self.me_label).assign_speakers(
                segments
            )
            return

        try:
            from scribed.diarize import DFLT_NEAREST_TURN_S, Turn, turn_for
        except ImportError as e:  # pragma: no cover - guidance path
            raise ImportError(
                "PyannoteDiarizer needs scribed>=0.0.29:\n    pip install -U scribed"
            ) from e

        # Milliseconds throughout (turn_for only compares numbers): integers keep ties
        # and the exact limit exact, which float seconds do not.
        nearest_s = DFLT_NEAREST_TURN_S if self.nearest_s is None else self.nearest_s
        turns = [Turn(*turn) for turn in self._turns(audio, sample_rate)]
        for seg in segments:
            if seg.speaker is not None:
                yield seg
                continue
            start, end = seg.span.start_ms, seg.span.end_ms
            speaker = _main_speaker(start, end, turns)
            if speaker is None:
                near = turn_for(start, end, turns, nearest_s=nearest_s * 1000)
                speaker = near.cluster if near else None
            yield seg if speaker is None else seg.with_speaker(speaker)


def _main_speaker(start: float, end: float, turns) -> Optional[SpeakerLabel]:
    """Whose turns cover most of ``[start, end]`` together; None where no turn overlaps it.

    Time covered twice by one speaker's turns counts once; a tie goes to the first to talk.

    >>> from scribed.diarize import Turn
    >>> _main_speaker(0, 9.6, [Turn(0, 3, "A"), Turn(3.4, 6.4, "A"), Turn(6.4, 9.6, "B")])
    'A'
    """
    talk: dict[SpeakerLabel, float] = {}
    counted: dict[
        SpeakerLabel, float
    ] = {}  # up to where each speaker's time is counted
    for turn in sorted(turns, key=lambda turn: turn.start):
        speaker, until = turn.cluster, min(end, turn.end)
        since = max(start, turn.start, counted.get(turn.cluster, start))
        if until > since:
            talk[speaker] = talk.get(speaker, 0) + until - since
            counted[speaker] = until
    return max(talk, key=talk.get, default=None)


# One thread at a time swaps the process-wide HF_TOKEN: overlapping swaps would restore
# each other's value and leave a token behind. Re-entrant, so that a diarizer may use
# another one; one that waits for *another thread* that swaps would still deadlock.
# Calls without a token do not take it, and can see another call's token meanwhile.
_HF_ENV_LOCK = threading.RLock()


@contextmanager
def _hf_token_env(token: Optional[str]):
    """For the block, ``HF_TOKEN`` is ``token`` (else ``HUGGINGFACE_TOKEN``, hearing's old name), then as it was."""
    token = token or os.getenv("HUGGINGFACE_TOKEN")
    if not token:
        yield
        return
    with _HF_ENV_LOCK:
        before = os.environ.get("HF_TOKEN")
        os.environ["HF_TOKEN"] = token
        try:
            yield
        finally:
            if before is None:
                os.environ.pop("HF_TOKEN", None)
            else:
                os.environ["HF_TOKEN"] = before


def _as_torch(audio: np.ndarray):
    """Shape a mono float array as the ``(1, n)`` waveform pyannote wants.

    A torch tensor when torch is installed (it is, with ``hearing[diarize]``), else the
    equivalent numpy array, so an injected ``pipeline`` can run without torch.
    """
    wave = np.ascontiguousarray(audio, dtype=np.float32)[None, :]
    try:
        import torch
    except ImportError:
        return wave
    return torch.from_numpy(wave)
