"""Command-line interface for hearing, dispatched with `cw`.

Surfaces the Python facades (`transcribe`, `summarize`) as subcommands — it does
not reimplement them (the facades are the SSOT; see the ``python-dispatching``
and ``hearing-architecture`` skills). Installed as the ``hearing`` console
script::

    hearing transcribe meeting.wav
    hearing transcribe meeting.wav --model small --out notes.json
    hearing transcribe meeting.wav --no-split          # one mix, no "me" and "them"
    hearing transcribe meeting.wav --engine deepgram   # or openai / mlx / parakeet / whisperx
    hearing summarize meeting.wav            # transcribe + AI meeting notes
    hearing info                             # check what's installed/available
"""

from __future__ import annotations

import argparse
import dataclasses
import inspect
import json
import re
import sys
from pathlib import Path
from typing import Optional

import cw


def _channel_options(text: Optional[str]) -> dict[str, tuple[int, ...]]:
    """A ``--channels MIC:SYSTEM`` value as the pipeline's channel options.

    >>> _channel_options("0:1,2")
    {'mic_channels': (0,), 'system_channels': (1, 2)}
    >>> _channel_options(None)
    {}
    """
    if text is None:
        return {}
    if not re.fullmatch(r"\d+(,\d+)*:\d+(,\d+)*", text):
        raise SystemExit(
            "Channels are MIC:SYSTEM, numbers from 0 with commas between them, "
            f"such as 0:1 or 0,1:2,3; got {text!r}"
        )
    mic, system = (tuple(map(int, side.split(","))) for side in text.split(":"))
    return {"mic_channels": mic, "system_channels": system}


def transcribe(
    path: str,
    *,
    engine: str = "whisper",
    model: Optional[str] = None,
    language: Optional[str] = None,
    split: bool = True,
    channels: Optional[str] = None,
    diarize: bool = True,
    out: Optional[str] = None,
    fmt: str = "text",
    save: Optional[str] = None,
) -> Optional[str]:
    """Transcribe an audio file to text or JSON.

    Args:
        path: audio file (wav/flac/aiff/...; convert mp3/m4a with ffmpeg first).
        engine: STT engine — "whisper" (local faster-whisper, default), "openai"
            (cloud), "deepgram" (cloud, Nova-3), "mlx" (Whisper on Apple Silicon),
            "parakeet" (Parakeet-TDT on Apple Silicon), or "whisperx" (aligned words).
        model: engine model override — a whisper size (tiny/base/small/large-v3/...)
            for whisper/mlx/whisperx, a model name for cloud engines (e.g.
            "nova-3"); omit for the engine's default.
        language: force a language code (e.g. "en"); omit to auto-detect.
        split: split mic/system channels for multi-channel files (me vs them).
        channels: which channels are you and which the others, as MIC:SYSTEM, e.g.
            "0:1,2". Default: 0:1; in a file of four or more channels, 0,1:2,3.
        diarize: label each side "me" or "them" (needs the split).
        out: write to this path (.json -> JSON, else formatted text); else stdout.
        fmt: stdout/text format — "text" or "json".
        save: persist the transcript to this store/folder (keyed by the file stem),
            so post-meeting agents can load the full transcript later.
    """
    sides = _channel_options(channels)

    from hearing import transcribe as _transcribe
    from hearing.storage import MeetingStore
    from hearing.stt import get_engine

    stt = get_engine(engine, model_size=model)
    # Opened first: a folder that cannot be made fails before the long part.
    store = MeetingStore(save) if save else None
    transcript = _transcribe(
        path,
        engine=stt,
        diarizer=None if diarize else False,
        language=language,
        split=split,
        **sides,
    )

    if store is not None:
        key = store.save(Path(path).stem, transcript)
        print(f"saved transcript as {key} in {save}", file=sys.stderr)

    if out:
        out_path = Path(out)
        if out_path.suffix == ".json":
            out_path.write_text(json.dumps(transcript.to_jsonable(), indent=2))
        else:
            out_path.write_text(transcript.formatted())
        print(f"Wrote {len(transcript)} segments to {out_path}", file=sys.stderr)
        return None

    if fmt == "json":
        return json.dumps(transcript.to_jsonable(), indent=2)
    return transcript.formatted()


def summarize(
    path: str,
    *,
    agent: str = "auto",
    model: Optional[str] = None,
    context: Optional[str] = None,
    context_dir: Optional[str] = None,
    retriever: str = "keyword",
    web_search: bool = False,
    engine: str = "whisper",
    transcribe_model: Optional[str] = None,
    split: bool = True,
    channels: Optional[str] = None,
) -> Optional[str]:
    """Transcribe a meeting and produce AI notes (summary, actions, questions).

    Args:
        path: audio file to transcribe and analyze.
        agent: "auto" (Claude if available, else offline extractive), "claude",
            or "extractive" (deterministic, no API key needed).
        model: Claude model id (only used by the claude/auto agent).
        context: optional literal context string to connect the agent.
        context_dir: a folder/file of .txt/.md context docs (prior takeaways,
            project notes); the agent does RAG over it (context-connected).
        retriever: "keyword" (TF-IDF, offline) or "embedding" (OpenAI semantic;
            needs hearing[openai] + OPENAI_API_KEY). Only used with context_dir.
        web_search: also bring in Wikipedia fact context (key-free) for the agent.
        engine: STT engine (same choices as `transcribe --engine`).
        transcribe_model: STT model override (omit for the engine's default).
        split: split mic/system channels (me vs them).
        channels: which channels are you and which the others, as MIC:SYSTEM (see
            `transcribe --channels`).
    """
    sides = _channel_options(channels)

    from hearing.agents import build_default_agent
    from hearing.pipeline import summarize as _summarize
    from hearing.stt import get_engine

    retr = None
    if context_dir:
        if retriever == "embedding":
            from hearing.context import build_embedding_retriever

            retr = build_embedding_retriever(context_dir)
        else:
            from hearing.context import build_retriever

            retr = build_retriever(context_dir)
    web = None
    if web_search:
        from hearing.context import WikipediaSearch

        web = WikipediaSearch()
    chosen = build_default_agent(
        context=context, model=model, prefer=agent, retriever=retr, web_search=web
    )
    return _summarize(
        path,
        agent=chosen,
        engine=get_engine(engine, model_size=transcribe_model),
        split=split,
        **sides,
    )


def meetings(store: str, *, show: Optional[str] = None) -> str:
    """List transcripts saved in a store (or print one with --show ID).

    Args:
        store: the store/folder a transcript was saved to (`transcribe --save`).
        show: a meeting id to print (formatted transcript) instead of listing.
    """
    from hearing.storage import MeetingStore

    if not Path(store).expanduser().is_dir():  # reading must not make it
        raise SystemExit(f"No folder {store}")
    ms = MeetingStore(store)
    if show:
        return ms.load(show).formatted()
    ids = list(ms)
    return "\n".join(ids) if ids else "(no meetings stored)"


def live(
    path: Optional[str] = None,
    *,
    engine: str = "whisper",
    model: Optional[str] = None,
    device: Optional[str] = None,
    tap_app: Optional[str] = None,
    block_ms: int = 200,
    realtime: bool = False,
    channels: Optional[str] = None,
) -> None:
    """Run the LIVE streaming pipeline, printing segments as utterances finalize.

    Args:
        path: stream this audio FILE through the live loop (great for a demo /
            no hardware). Omit to capture from an audio DEVICE instead.
        engine: STT engine (same choices as `transcribe --engine`); engines
            without native streaming are fed VAD-segmented utterances.
        model: STT model override (omit for the engine's default).
        device: audio device index/name for live capture (an Aggregate Device
            with mic + BlackHole; see the hearing-audio-capture skill).
        tap_app: capture what this app plays (e.g. 'zoom.us'), with no virtual
            device (pcmtap; macOS 14.2+); use 'all' for the whole Mac.
        block_ms: streaming block size in milliseconds.
        realtime: when streaming a file, pace it in real time (else as-fast-as).
        channels: for a file or a device, which channels are you and which the
            others, as MIC:SYSTEM (see `transcribe --channels`).
    """
    sides = _channel_options(channels)
    if sides and tap_app and not path:
        raise SystemExit("--channels is for a file or a device, not for --tap-app")

    import asyncio

    from hearing.capture import DeviceCapture, ProcessTapCapture, StreamingFileCapture
    from hearing.pipeline import live_transcribe
    from hearing.stt import get_engine
    from hearing.types import _ms_to_clock

    stt = get_engine(engine, model_size=model)
    if path:
        source = StreamingFileCapture(
            path, block_ms=block_ms, realtime=realtime, **sides
        )
    elif tap_app:
        source = ProcessTapCapture(
            app=None if tap_app == "all" else tap_app, block_ms=block_ms
        )
        print("Listening (Ctrl+C to stop)…", file=sys.stderr)
    else:
        if sides:  # open as many channels as the ones named need
            sides["channels_count"] = 1 + max(
                i for side in sides.values() for i in side
            )
        source = DeviceCapture(device=device, block_ms=block_ms, **sides)
        print("Listening (Ctrl+C to stop)…", file=sys.stderr)

    async def _run() -> None:
        async for seg in live_transcribe(source=source, engine=stt):
            who = seg.speaker or seg.channel.value
            print(
                f"[{_ms_to_clock(seg.span.start_ms)}] {who}: {seg.text.strip()}",
                flush=True,
            )

    try:
        asyncio.run(_run())
    except KeyboardInterrupt:  # pragma: no cover
        print("\nstopped.", file=sys.stderr)


def serve(*, host: str = "127.0.0.1", port: int = 8000, reload: bool = False) -> None:
    """Serve the HTTP API (FastAPI) the frontend talks to.

    Args:
        host: bind address.
        port: bind port.
        reload: auto-reload on code changes (dev).
    """
    try:
        import uvicorn
    except ImportError:  # pragma: no cover - guidance path
        print(
            "`hearing serve` needs the http extra: pip install 'hearing[http]'",
            file=sys.stderr,
        )
        raise SystemExit(1)
    import importlib.util
    from pathlib import Path

    spec = importlib.util.find_spec("hearing.http_app")
    dist = (
        Path(spec.origin).resolve().parents[1] / "frontend" / "dist"
        if spec and spec.origin
        else None
    )
    if dist and dist.is_dir():
        print(
            f"hearing — open the app at http://{host}:{port}  (API + UI; docs at /docs)",
            file=sys.stderr,
        )
    else:
        print(
            f"hearing API on http://{host}:{port}  (docs at /docs). UI not built — run "
            "`cd frontend && npm install && npm run build`, or use the dev server "
            "(`npm run dev`).",
            file=sys.stderr,
        )
    uvicorn.run("hearing.http_app:app", host=host, port=port, reload=reload)


def info() -> str:
    """Report which optional components are installed and what's missing."""
    lines = ["hearing — component availability:"]
    lines.append(_check("soundfile", "audio file reading"))
    lines.append(
        _check("soxr", "fast resampling; linear fallback  [hearing[fast-resample]]")
    )
    lines.append(
        _check("faster_whisper", "default local STT engine  [hearing[whisper]]")
    )
    lines.append(_check("openai", "cloud STT: OpenAI             [hearing[openai]]"))
    lines.append(
        _check("deepgram", "cloud STT: Deepgram Nova-3    [hearing[deepgram]]")
    )
    lines.append(_check("mlx_whisper", "Apple-Silicon STT (Whisper)   [hearing[mlx]]"))
    lines.append(_check("parakeet_mlx", "Apple-Silicon STT (Parakeet)  [hearing[mlx]]"))
    lines.append(
        _check("whisperx", "WhisperX STT (align+diarize)  [hearing[whisperx]]")
    )
    lines.append(_check("anthropic", "Claude agent backend          [hearing[agents]]"))
    import os
    import shutil

    # scribed.diarize ships with the core scribed; only the extra brings ``ps``.
    uv = "uv found" if shutil.which("uv") else "uv NOT found"
    lines.append(_check("ps", f"speaker diarization ({uv})  [hearing[diarize]]"))

    for env_var in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "DEEPGRAM_API_KEY"):
        key = "set" if os.getenv(env_var) else "NOT set"
        lines.append(f"  {env_var}: {key}")
    from hearing.requirements import capture_requirements, format_requirements

    for kind, title in (
        ("device", "live capture: BlackHole + Aggregate Device"),
        ("tap", "live capture: Core Audio taps"),
    ):
        lines.append(f"  {title} (see the hearing-audio-capture skill):")
        text = format_requirements(capture_requirements(kind))
        lines.extend("    " + line for line in text.splitlines())
    return "\n".join(lines)


def _check(module: str, what: str) -> str:
    """One availability line for `info`."""
    import importlib.util

    try:
        # find_spec raises (not returns None) when a parent package is missing,
        # e.g. "pyannote.audio" with no "pyannote" installed — treat as absent.
        found = importlib.util.find_spec(module.replace("-", "_")) is not None
    except ModuleNotFoundError:
        found = False
    return f"  [{'x' if found else ' '}] {module:<16} {what}"


_COMMANDS = [transcribe, summarize, live, serve, meetings, info]

# BY_NAME_IF_KWONLY: positional params stay positional (optional when they have a
# default, e.g. `hearing live [FILE]`); keyword-only params become --options. This
# is a real, load-bearing choice, not a leftover: under cw's default
# (`by_name_if_has_default`, which is argh's legacy rule) `hearing live FILE` would
# become `hearing live --path FILE`.
_CONVENTION = dataclasses.replace(cw.ARGH, naming=cw.BY_NAME_IF_KWONLY)


def _switch_pairs(func) -> dict[str, dict]:
    """``--x`` / ``--no-x`` for each option of ``func`` that is on by default.

    Left alone, such an option becomes one flag that keeps its name and turns it *off*.

    >>> list(_switch_pairs(transcribe))
    ['split', 'diarize']
    """
    return {
        name: {"action": argparse.BooleanOptionalAction}
        for name, param in inspect.signature(func).parameters.items()
        if param.kind is param.KEYWORD_ONLY and param.default is True
    }


def main(argv=None) -> None:
    """Entry point for the ``hearing`` console script.

    ``cw.run`` *returns* the exit code (argh's ``parser.dispatch`` exited by
    itself), so the ``SystemExit`` here is what makes ``hearing no-such-command``
    exit 2.
    """
    parser = cw.mk_parser(
        _COMMANDS,
        config={f.__name__: _switch_pairs(f) for f in _COMMANDS},
        convention=_CONVENTION,
        description="hearing — meeting transcription & AI agents",
    )
    raise SystemExit(cw.run(parser, argv))


if __name__ == "__main__":
    main()
