"""HTTP layer over the hearing facades (FastAPI).

Surfaces the same Python facades the CLI uses (``transcribe`` / ``summarize``) as
REST endpoints, serialized to exactly the shape the TypeScript frontend's zodal
schema expects (see the ``hearing-frontend`` skill). The facades stay the SSOT;
this module only adapts transport — per the ``python-dispatching`` skill.

Run it with ``hearing serve`` (uvicorn) or ``uvicorn hearing.http_app:app``.

Endpoints:
- ``GET  /api/health``     — liveness + version.
- ``POST /api/transcribe`` — multipart audio upload -> a meeting + its diarized
  segments (and an optional AI summary).

Web pages may call it only from its own origin, the hosted UI and the dev server
(``DEFAULT_ALLOWED_ORIGINS``); set ``HEARING_ALLOWED_ORIGINS`` (comma-separated)
to add others. A request with any other ``Origin`` header gets a 403.

Note: this module imports FastAPI at import time (it is the ``http`` extra), and
deliberately does NOT use ``from __future__ import annotations`` — FastAPI needs
real annotation objects, not stringized forward refs, to build its request models.
"""

import asyncio
import ipaddress
import logging
import os
import sys
import tempfile
import uuid
import warnings
from contextlib import asynccontextmanager, contextmanager, suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional
from urllib.parse import urlsplit

from hearing.types import ME, THEM, Channel, Transcript

try:
    from fastapi import FastAPI, File, Form, UploadFile
    from fastapi.middleware.cors import CORSMiddleware
    from fastapi.responses import JSONResponse, StreamingResponse
except ImportError as e:  # pragma: no cover - guidance path
    raise ImportError(
        "The HTTP layer needs FastAPI. Install with: pip install 'hearing[http]'"
    ) from e

# Stable IDs derived deterministically from (meeting_id, index) so re-fetching the
# same transcript yields stable segment ids (handy as React list keys).
_SEGMENT_NS = uuid.UUID("e9b1c0de-0000-4000-8000-000000000000")

# Web origins (other than the server's own) whose pages may call the API.
DEFAULT_ALLOWED_ORIGINS = (
    # The hosted UI, which calls the backend running on the user's machine.
    "https://thorwhalen.com",
    "https://www.thorwhalen.com",
    "https://apps.thorwhalen.com",
    # The frontend's Vite dev server (its proxy forwards the page's Origin).
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://[::1]:5173",
)
ALLOWED_ORIGINS_ENVVAR = "HEARING_ALLOWED_ORIGINS"
_log = logging.getLogger(__name__)


def _default_allowed_origins() -> list:
    """The default origins, plus those listed in ``HEARING_ALLOWED_ORIGINS``."""
    extra = os.environ.get(ALLOWED_ORIGINS_ENVVAR, "").split(",")
    return [*DEFAULT_ALLOWED_ORIGINS, *filter(str.strip, extra)]


def _is_own_origin(origin: str, host: str) -> bool:
    """Is ``origin`` the page this server itself served under ``host``?

    Only for ``localhost`` or an IP address: any other name can be pointed at this
    machine by whoever controls its DNS, so matching ``Host`` proves nothing.

    >>> _is_own_origin("http://localhost:8000", "localhost:8000")
    True
    >>> _is_own_origin("http://evil.example:8000", "evil.example:8000")
    False
    """
    try:
        parts = urlsplit(origin)
    except ValueError:  # e.g. an unclosed IPv6 bracket
        return False
    if parts.netloc != host.lower():
        return False
    name = parts.hostname or ""
    if name == "localhost":
        return True
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


@contextmanager
def _uploaded_to_disk(data: bytes, *, suffix: str):
    """Write ``data`` to a temp file and yield its path, deleting it afterwards.

    The decoders downstream (soundfile, ffmpeg) open the file *by name*, so the
    handle must be closed first: on Windows a ``NamedTemporaryFile`` is opened
    with ``O_TEMPORARY`` and a second open of the same path fails with
    ``LibsndfileError: System error``. Hence ``delete=False`` + explicit close,
    with the unlink moved into a ``finally``.
    """
    tmp = tempfile.NamedTemporaryFile(suffix=suffix, delete=False)
    try:
        tmp.write(data)
        tmp.flush()
        tmp.close()
        yield tmp.name
    finally:
        tmp.close()
        with suppress(FileNotFoundError):
            os.unlink(tmp.name)


def _side(speaker: Optional[str], channel: Channel) -> str:
    """Map a segment to the frontend's me/them lane.

    "me" when it came from the mic channel or is labelled as the local user;
    "them" otherwise (a single MIXED channel has no real side and falls to "them").
    """
    if channel is Channel.MIC or speaker == ME:
        return "me"
    return "them"


def segment_to_dict(seg, *, meeting_id: str, index: int) -> dict:
    """Serialize one :class:`~hearing.types.TranscriptSegment` to the UI shape."""
    return {
        "id": str(uuid.uuid5(_SEGMENT_NS, f"{meeting_id}:{index}")),
        "meetingId": meeting_id,
        # A system-channel segment no diarizer turn covers is still "them".
        "speaker": seg.speaker
        or (THEM if seg.channel is Channel.SYSTEM else seg.channel.value),
        "side": _side(seg.speaker, seg.channel),
        "channel": seg.channel.value,
        "startMs": seg.span.start_ms,
        "endMs": seg.span.end_ms,
        "text": seg.text.strip(),
        "confidence": seg.confidence,
        "isFinal": bool(seg.meta.get("final", True)),
    }


def transcript_to_payload(
    transcript: Transcript, *, meeting_id: str, title: str
) -> dict:
    """Serialize a :class:`Transcript` to the frontend's meeting+segments shape."""
    segments = [
        segment_to_dict(s, meeting_id=meeting_id, index=i)
        for i, s in enumerate(transcript.segments)
    ]
    participants = sorted({seg["speaker"] for seg in segments})
    return {
        "meeting": {
            "id": meeting_id,
            "title": title,
            "startedAt": datetime.now(timezone.utc).isoformat(),
            "durationMs": transcript.duration_ms,
            "participants": participants,
            "segmentCount": len(segments),
        },
        "segments": segments,
    }


def _form_flag(value: Optional[str], *, default: bool) -> bool:
    """A form value as a bool: absent -> ``default``; 0/false/no/off -> False."""
    if value is None:
        return default
    return value.strip().lower() not in {"0", "false", "no", "off", ""}


# (module, function) stopping each kind of worker a diarizer may start: pyannote's, and
# the speaker embedder behind voxy's ``identify``.
_WORKER_CLOSERS = (
    ("scribed.diarize", "close_diarizers"),
    ("voxy.speakers", "close_speaker"),
)


@asynccontextmanager
async def _lifespan(app):
    """On shutdown, stop the diarization workers this process started (they hold a model)."""
    try:
        yield
    finally:
        for module_name, function_name in _WORKER_CLOSERS:
            # Only a module already imported can have started one; never import it here.
            close = getattr(sys.modules.get(module_name), function_name, None)
            if close is None:
                continue
            try:
                await asyncio.to_thread(close)
            except Exception as error:  # noqa: BLE001 - the other workers must still stop
                warnings.warn(f"{module_name}.{function_name} failed: {error!r}")


def create_app(
    *, engine=None, agent=None, diarizer=None, cors_origins: Optional[list] = None
) -> FastAPI:
    """Build the FastAPI app.

    Args:
        engine: an :class:`~hearing.interfaces.STTEngine` for all requests (inject
            a fake/cheap engine in tests). ``None`` -> the default faster-whisper
            engine, built lazily on first request.
        agent: an :class:`~hearing.interfaces.AgentConsumer` for ``summarize=true``
            requests. ``None`` -> the default agent (Claude if available, else the
            offline extractive fallback).
        diarizer: an :class:`~hearing.interfaces.Diarizer` for both transcription
            endpoints, e.g. ``PyannoteDiarizer()``. ``None`` -> the channel trick
            (the payload names a side for every segment, so ``False`` is not for here).
            The stream endpoint hands a diarizer no audio, so an acoustic one labels
            by channel there. A diarizer that names people sends the names to every
            client, and to the agent when a client asks for a summary: with
            ``identify=``, pass an explicit ``cors_origins`` and ``agent``.
        cors_origins: web origins allowed to call the API, besides the server's
            own. ``None`` -> ``DEFAULT_ALLOWED_ORIGINS`` plus any listed in the
            ``HEARING_ALLOWED_ORIGINS`` environment variable. ``["*"]`` -> any.
    """
    app = FastAPI(
        title="hearing", summary="Meeting transcription & AI agents", lifespan=_lifespan
    )
    if cors_origins is None:
        cors_origins = _default_allowed_origins()
    allowed_origins = [o.strip().rstrip("/").lower() for o in cors_origins]
    app.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.state.engine = engine
    app.state.agent = agent
    app.state.diarizer = diarizer
    app.state.engine_cache = {}

    def _engine(name: str = "whisper", model: str = "base"):
        # An explicitly-injected engine (tests / a pinned local engine) always wins;
        # otherwise build the requested engine, caching by (name, model) so the
        # local whisper model isn't reloaded on every request.
        if app.state.engine is not None:
            return app.state.engine
        key = (name, model)
        if key not in app.state.engine_cache:
            from hearing.stt import ENGINE_ALIASES, WHISPER_SIZED_BACKENDS, get_engine

            # The form's `model` is a whisper size: only meaningful to whisper-family
            # engines; the others (cloud, parakeet) keep their own default model.
            sized = ENGINE_ALIASES.get(name.lower(), name) in WHISPER_SIZED_BACKENDS
            kwargs = {"model_size": model} if sized else {}
            app.state.engine_cache[key] = get_engine(name, **kwargs)
        return app.state.engine_cache[key]

    @app.get("/api/health")
    def health() -> dict:
        from hearing import __version__

        return {"status": "ok", "version": __version__}

    @app.post("/api/transcribe")
    async def transcribe_endpoint(
        file: UploadFile = File(...),
        title: str = Form("Untitled meeting"),
        language: Optional[str] = Form(None),
        # A str, not a bool: recent FastAPI reads an absent ``bool`` form field as False
        # (an unchecked checkbox), which would turn splitting off by default.
        split: Optional[str] = Form(None),
        summarize: bool = Form(False),
        engine: str = Form("whisper"),
        model: str = Form("base"),
    ) -> dict:
        """Transcribe an uploaded audio file; optionally attach an AI summary."""
        from hearing.pipeline import transcribe

        suffix = Path(file.filename or "audio.wav").suffix or ".wav"
        with _uploaded_to_disk(await file.read(), suffix=suffix) as audio_path:
            # transcribe() is blocking (STT) — run it off the event loop so the
            # server stays responsive. Don't pass agent= here (its sync path uses
            # asyncio.run, which can't run inside this loop); await the agent below.
            transcript = await asyncio.to_thread(
                transcribe,
                audio_path,
                engine=_engine(engine, model),
                diarizer=app.state.diarizer,
                language=language,
                split=_form_flag(split, default=True),
            )

        meeting_id = str(uuid.uuid4())
        payload = transcript_to_payload(transcript, meeting_id=meeting_id, title=title)
        if summarize:
            from hearing.agents import build_default_agent

            agent = app.state.agent or build_default_agent()
            payload["summary"] = await agent.on_window(transcript.segments)
        return payload

    @app.post("/api/transcribe/stream")
    async def transcribe_stream(
        file: UploadFile = File(...),
        title: str = Form("Untitled meeting"),
        engine: str = Form("whisper"),
        model: str = Form("base"),
    ):
        """Stream finalized segments as NDJSON as the live pipeline produces them.

        Each line is a JSON object: ``{"type":"meeting",...}`` first, then one
        ``{"type":"segment","segment":{...}}`` per finalized utterance, then
        ``{"type":"done","count":N}``. The browser reads the response body
        incrementally (fetch + ReadableStream) and appends rows live — the
        server→client push the frontend skill calls for.
        """
        import json

        data = await file.read()
        suffix = Path(file.filename or "audio.wav").suffix or ".wav"
        meeting_id = str(uuid.uuid4())

        async def gen():
            from hearing.agents import ExtractiveAgent
            from hearing.capture import StreamingFileCapture
            from hearing.pipeline import live_transcribe

            # The live agent runs per finalized segment and may surface feedback.
            # Default to the fast, offline ExtractiveAgent so the panel populates
            # without a per-segment LLM call; inject a richer agent via create_app.
            live_agent = app.state.agent or ExtractiveAgent()

            with _uploaded_to_disk(data, suffix=suffix) as audio_path:
                yield (
                    json.dumps(
                        {
                            "type": "meeting",
                            "meeting": {"id": meeting_id, "title": title},
                        }
                    )
                    + "\n"
                )
                source = StreamingFileCapture(audio_path, block_ms=200)
                i = 0
                async for seg in live_transcribe(
                    source=source,
                    engine=_engine(engine, model),
                    diarizer=app.state.diarizer,
                ):
                    seg_dict = segment_to_dict(seg, meeting_id=meeting_id, index=i)
                    yield json.dumps({"type": "segment", "segment": seg_dict}) + "\n"
                    note = await live_agent.on_segment(seg)
                    if note:
                        kind = (
                            "suggested_question"
                            if seg.text.strip().endswith("?")
                            else "note"
                        )
                        feedback = {
                            "id": str(uuid.uuid5(_SEGMENT_NS, f"{meeting_id}:fb:{i}")),
                            "meetingId": meeting_id,
                            "kind": kind,
                            "atMs": seg.span.end_ms,
                            "triggeredBy": seg_dict["id"],
                            "title": "Suggested question"
                            if kind == "suggested_question"
                            else "Note",
                            "body": note,
                        }
                        yield (
                            json.dumps({"type": "feedback", "feedback": feedback})
                            + "\n"
                        )
                    i += 1
                yield json.dumps({"type": "done", "count": i}) + "\n"

        return StreamingResponse(gen(), media_type="application/x-ndjson")

    # Private Network Access: let an HTTPS page (e.g. thorwhalen.com/hearing) call
    # this local backend without Chrome's PNA preflight blocking the request.
    @app.middleware("http")
    async def _allow_private_network(request, call_next):
        response = await call_next(request)
        if request.method == "OPTIONS":
            response.headers["Access-Control-Allow-Private-Network"] = "true"
        return response

    # CORS headers only hide a response: a browser still sends a plain form POST
    # from any page. So refuse foreign origins outright (added last = runs first).
    # Requests without an Origin (curl, scripts) are not from a foreign page's POST.
    @app.middleware("http")
    async def _refuse_foreign_origins(request, call_next):
        origin = request.headers.get("origin")
        if (
            origin is None
            or "*" in allowed_origins
            or origin.lower() in allowed_origins
            or _is_own_origin(origin.lower(), request.headers.get("host", ""))
        ):
            return await call_next(request)
        _log.warning(
            "Refused a request from origin %r; to allow it, add it to %s",
            origin,
            ALLOWED_ORIGINS_ENVVAR,
        )
        return JSONResponse(
            {
                "detail": f"Origin {origin} is not allowed. To allow it, add it to "
                f"{ALLOWED_ORIGINS_ENVVAR} and restart `hearing serve`."
            },
            status_code=403,
        )

    # Serve the built SPA if present, so `hearing serve` IS the whole app locally:
    # open http://localhost:8000 — UI + API on one origin (no CORS, no 404 traps).
    # Mounted last so the explicit /api/* routes still match first.
    dist = Path(__file__).resolve().parents[1] / "frontend" / "dist"
    if dist.is_dir():
        from fastapi.staticfiles import StaticFiles

        app.mount("/", StaticFiles(directory=str(dist), html=True), name="ui")

    return app


# Module-level app for `uvicorn hearing.http_app:app`.
app = create_app()
