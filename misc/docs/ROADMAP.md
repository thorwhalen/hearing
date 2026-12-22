# hearing — Roadmap

The deliberate ordering: **build the batch path first** (it is high-value,
achievable, and exercises the whole component stack except live streaming), then
add the **live path** as a purely *additive* layer (swap a batch capture/sink
for a streaming one; attach the same agents to a live queue; the batch machinery
keeps working unchanged).

The architecture (four swappable concerns wired by dependency injection) is the
single source of truth — see the `hearing-architecture` skill. Each concern has
its own development skill under `.claude/skills/`.

## Milestone 1 — Batch path  ·  *in progress (core working)*

> Reliably transcribe a meeting to a speaker-labelled file, optionally keep the
> recording, and run context-connected agents over the result post-meeting.

| Concern | Status | Notes |
|---|---|---|
| Shared data model (`TranscriptSegment` spine, integer-ms `TimeSpan`, `Channel`) | ✅ done | `hearing/types.py`, `hearing/interfaces.py` |
| Channel handling (load multi-channel file, split mic/system, resample) | ✅ done | `hearing/capture.py` |
| STT facade + default local engine (faster-whisper) | ✅ done | `hearing/stt.py` |
| Cloud STT engine (OpenAI) behind the same facade | ✅ done | `OpenAISTT` (whisper-1 / gpt-4o-transcribe); `get_engine()`; `transcribe --engine openai`; verified live. |
| More engines: Deepgram, Apple-Silicon MLX (mlx-whisper, parakeet-mlx), WhisperX | ✅ done | `DeepgramSTT`, `MLXSTT`, `WhisperXSTT`; `--engine deepgram\|mlx\|parakeet\|whisperx` (#3). MLX/WhisperX are scribed backends (scribed 0.0.8+); hearing only maps the engine names |
| "Me vs them" channel-trick diarizer | ✅ done | `hearing/diarize.py` (`ChannelTrickDiarizer`) |
| Batch agents — Claude (default, pluggable) + offline extractive fallback | ✅ done | `hearing/agents.py` |
| Pipeline facade `transcribe(...)` + `summarize(...)` (composition/DI) | ✅ done | `hearing/pipeline.py` |
| `cw` CLI (`transcribe` / `summarize` / `info`) | ✅ done | `hearing/cli.py` |
| Tests + runnable demo | ✅ done | `tests/`, `examples/demo_meeting.py` |
| **Acoustic diarization** (pyannote) for *individual* remote speakers | 🔬 built | `PyannoteDiarizer` runs scribed's isolated runner; tested with fakes, not yet with a real model (needs HF token) |
| **Live macOS capture source** (BlackHole / Core Audio taps → channels) | 🔬 partial | `DeviceCapture` (sounddevice) implemented but needs hardware to verify; `StreamingFileCapture` streams a file today |
| Transcript persistence (`MeetingStore` over a dol/filesystem store) | ✅ done | `hearing/storage.py`; `transcribe --save`, `hearing meetings`; JSON round-trip |
| Context-connected agents — RAG over project/meeting context | ✅ done | `hearing/context.py`: `Retriever`/`WebSearch` Protocols + `KeywordRetriever` (TF-IDF, offline) **and** `EmbeddingRetriever` (OpenAI semantic, verified live); `ClaudeAgent(retriever=, web_search=)`; `summarize --context-dir [--retriever keyword|embedding]`. Verified: summaries pull in facts only present in the context docs. |
| Web search during analysis (bring outside info in) | ✅ done | `WebSearch` Protocol + `ClaudeAgent.web_search`; `WikipediaSearch` (key-free, stdlib, verified live) + `CallableWebSearch` adapter; `summarize --web-search`. (LLM-decides-via-tool-use and deep-research mode are richer follow-ons.) |

## Milestone 2 — Live path  ·  *core working*

> Streaming STT, VAD-based utterance finalization, low-latency in-meeting agent
> feedback. Additive on top of Milestone 1 — same STT/diarizer/agent interfaces.

| Piece | Status | Notes |
|---|---|---|
| `STTEngine.stream_transcribe` (VAD → utterance → finalized segment) | ✅ done | `hearing/stt.py`; reuses the batch `transcribe` per utterance |
| VAD + utterance segmentation | ✅ done | `hearing/vad.py`: `EnergyVAD` (default, dep-free) + `SileroVAD` (optional); `segment_utterances` |
| `live_transcribe(...)` orchestrator (decoupled async stages, bounded queues) | ✅ done | `hearing/pipeline.py`; per-channel demux preserves "me vs them"; fire-and-forget agent |
| Streaming source for testing/demo | ✅ done | `StreamingFileCapture` (+ `hearing live FILE` CLI) |
| Tests (VAD, live orchestration, real-whisper live integration) | ✅ done | `tests/test_vad.py`, `tests/test_live_pipeline.py` |
| Native streaming engines (Deepgram websocket, OpenAI Realtime, WhisperLive) | 📋 todo | behind the same `STTEngine` facade |
| Semantic turn detection (beats naive VAD on mid-sentence pauses) | 📋 todo | see the skill's latency section |
| Live mic/device capture verified on hardware | 📋 todo | `DeviceCapture` written; needs a BlackHole + Aggregate Device to confirm |

See the `hearing-live-pipeline` skill.

## Milestone 3 — Frontend  ·  *static view working*

> Schema-driven TypeScript/React UI: a transcript viewer and (later) a live
> copilot overlay (agent feedback panel: notes, suggested questions, surfaced
> docs, fact-checks).

| Piece | Status | Notes |
|---|---|---|
| HTTP layer over the facades (FastAPI) | ✅ done | `hearing/http_app.py`; `GET /api/health`, `POST /api/transcribe`; `hearing serve`; tested with TestClient |
| zodal schema-driven collections (Segment/Meeting/Feedback) | ✅ done | `frontend/src/schema.ts` — the SSOT; UI reads searchable/visible fields off the collection |
| Static transcript viewer (me/them lanes, search) + AI-notes panel | ✅ done | `frontend/` (Vite+React+TS); builds clean; verified in-browser end-to-end |
| Schema-as-contract API client (Zod-validated responses) | ✅ done | `frontend/src/api.ts` |
| `zodal-ui-shadcn` renderer registry | 📋 todo | not yet published to npm; current renderer is a thin custom view (swap in when available) |
| acture command layer (⌘K palette + AI/MCP tool projection) | ✅ done | `frontend/src/commands.ts` (hand-written registry, no acture dep): one command def → palette rows (enum params expand) + `toAITools()` AI/MCP schema. Commands: export (md/srt/json), search, clear. Browser-verified; +6 vitest tests |
| Live transcript streaming (server→client push) | ✅ done | `POST /api/transcribe/stream` (NDJSON) + a "Live" toggle in the UI that appends finalized segments as they arrive |
| Streamed agent-feedback panel (the live copilot) | ✅ done | the stream also pushes `{"type":"feedback",...}` from the live agent's `on_segment`; the UI's `FeedbackPanel` renders notes/suggested-questions live |
| Always-on-top overlay shell (floating copilot window) | 📋 todo | study Pluely/Glass for the overlay window; current UI is an in-page panel |

See the `hearing-frontend` skill. (The HTTP layer also advances Milestone 1's
"interfaces to the outside".)

## Tracking

Work is tracked in GitHub issues (one epic + one per concern) and design
rationale in Discussions. This file is the human-readable plan of record.
