# For AI agents

`hearing` ships artifacts for coding agents alongside its code. This page lists
them, says where each lives in the repository, and points at the
machine-readable copies of this documentation.

## Skills

Skills are folders holding a `SKILL.md` (the [Agent Skills](https://agentskills.io) format): a description that tells an agent when to use it and a body with the procedure. Install one into your agent with `gh skill` (any host: `--agent claude-code`, `copilot`, `cursor`, `codex`, `gemini`), or use the copy bundled in the wheel.

### `hearing`

The project-manager / orchestrator ENTRY POINT for the “hearing” project (thorwhalen/hearing, the pluggable macOS meeting-transcription + context-connected AI-agent library). Owns the vision, the milestone roadmap (batch first, live additive), the GitHub-as-memory workflow and project status, and ROUTES every task to the right hearing-\* sub-skill or global skill. Triggers on PM / orchestration / routing questions (“which skill owns this”, “which part do I work on”, “route this task”, “how does the hearing project fit together”, “what should I build next”, “where do I start”), the roadmap and batch-vs-live ordering, project status, scaffolding the package, the repo’s issues / discussions / ROADMAP, and any top-level “work on the hearing project” framing. Deep design contracts (layer wiring, the shared segment model, Protocol seams) go to [[hearing-architecture]]; it routes to hearing-architecture, -audio-capture, -stt, -diarization, -agents, -live-pipeline and -frontend rather than duplicating them.

Source: [`.claude/skills/hearing`](https://github.com/thorwhalen/hearing/tree/HEAD/.claude/skills/hearing).

### `hearing-agents`

Use when building the agent / “copilot” layer of the hearing meeting-transcription project — the thing that consumes a transcript and produces feedback (summaries, action items, decisions, follow-up research in batch; running notes, suggested questions, relevant docs, fact-checks live). Triggers on agent layer, meeting copilot, post-meeting summary, action items, decision extraction, follow-up research, live notes, suggested questions, real-time RAG, fact-check, queue consumer, asyncio.Queue of utterances, finalized segments, FrameProcessor, Pipecat, LiveKit Agents, RealTimeAgentPipeline, non-blocking transcript intercept, backpressure / decoupling the LLM from capture, feeding me/them + diarization labels into the prompt, vector store over meeting context, LlamaIndex, Qdrant, web search during a meeting, deep-research follow-up, SimpleLLMAgent, pluggable LLM backend, batch-vs-live unification. The agent defaults to Claude but stays pluggable.

Source: [`.claude/skills/hearing-agents`](https://github.com/thorwhalen/hearing/tree/HEAD/.claude/skills/hearing-agents).

### `hearing-architecture`

Use when designing, wiring, or modifying the hearing project’s pipeline architecture — the SSOT for HOW the four layers (audio capture, STT, diarization/speaker-ID, agents) compose by dependency injection. Triggers on capture source, channel split, mic vs system audio, STT engine facade, transcribe(audio)->segments, streaming transcription, diarization interface, speaker label, TranscriptSegment, agent consumer, pipeline assembly, batch vs live, recipe-style composition, swap/substitute a component, Protocol/dataclass contracts, asyncio.Queue between stages, backpressure/decoupling, progressive disclosure of the pipeline, and any “how do the hearing-\* skills fit together” or “what’s the shared data model” question. This is the contract every other hearing-\* skill (hearing-audio-capture, hearing-stt, hearing-diarization, hearing-agents) implements against.

Source: [`.claude/skills/hearing-architecture`](https://github.com/thorwhalen/hearing/tree/HEAD/.claude/skills/hearing-architecture).

### `hearing-audio-capture`

Use when capturing audio for meeting transcription on macOS (and the iOS limits) — getting BOTH the microphone AND system audio (the other participants coming out of your speakers) into a Python pipeline. Triggers on system audio capture, loopback, BlackHole, Aggregate Device, Multi-Output Device, Audio MIDI Setup, Core Audio taps, AudioHardwareCreateProcessTap, AudioTee, ScreenCaptureKit, SCStream, PyObjC SCK -3805, sounddevice InputStream, soundcard, PyAudio, ffmpeg avfoundation, channel slicing / mapping, “record what I hear”, “capture the meeting audio”, separate mic vs system channels, the “me vs them” channel trick, virtual audio driver, sample-rate / clock / drift mismatch, screen-recording permission for audio, and iOS/iPhone call/app audio recording restrictions (ReplayKit, iOS 18.1 call recording).

Source: [`.claude/skills/hearing-audio-capture`](https://github.com/thorwhalen/hearing/tree/HEAD/.claude/skills/hearing-audio-capture).

### `hearing-diarization`

Use when working on speaker attribution in the “hearing” meeting-transcription library — turning a transcript into a who-spoke-when, speaker-labeled (diarized) transcript, separating remote participants, and deciding which library to run. Triggers on diarization, speaker diarization, who spoke when, speaker labels, Speaker 1/Speaker 2, speaker turns, speaker segmentation, speaker attribution, “me vs them”, local vs remote speaker, channel energy / channel trick, dual VAD, speaker identification, voice fingerprinting, voice enrollment, speaker embedding, pyannote.audio, pyannote community-1, speaker-diarization-3.1, NVIDIA NeMo Sortformer/MSDD, WhisperX diarize, SpeechBrain ECAPA/x-vector, DER (diarization error rate), or feeding speaker labels into the agent prompt. Distinguish from raw transcription (that is hearing-stt) and from audio capture/channel layout (that is hearing-audio-capture).

Source: [`.claude/skills/hearing-diarization`](https://github.com/thorwhalen/hearing/tree/HEAD/.claude/skills/hearing-diarization).

### `hearing-frontend`

Use when building or designing the TypeScript/React frontend for the “hearing” meeting-transcription project: the transcript viewer, the live AI-copilot overlay, the agent-feedback panel (notes, suggested questions, surfaced docs, fact-checks), or the meeting/project-context UI. Covers schema-driven UI with zodal (defineCollection, Zod v4, content-metadata bifurcation: transcript metadata to a DB, audio to object storage), command-dispatch with acture (one command → palette + hotkeys + AI tool + MCP + tests), how the Python backend (argh CLI + HTTP) feeds the UI, and how finalized utterances stream to the client. Triggers on transcript view, copilot overlay, agent panel, feedback panel, suggested questions, surfaced docs, fact-check, meeting collection, segment schema, me-vs-them labels, zodal collection, acture command, bifurcation, lk.transcription, SSE/WebSocket transcript stream, declarative/schema UI for hearing. Explain JS/TS decisions for a frontend novice.

Source: [`.claude/skills/hearing-frontend`](https://github.com/thorwhalen/hearing/tree/HEAD/.claude/skills/hearing-frontend).

### `hearing-live-pipeline`

Use when building the streaming / live / real-time milestone of the hearing meeting-transcription library — turning the batch (record-then-transcribe) path into a low-latency loop that emits transcript segments as people speak. Triggers on streaming STT, real-time transcription, live captions, RealtimeSTT, whisper_streaming, SimulStreaming, WhisperLive, OpenAI Realtime API (gpt-realtime-whisper), Pipecat, LiveKit Agents, VAD / voice activity detection, silero-vad, webrtcvad, utterance / turn finalization, partial vs final segments, word-level timestamps for keyword triggers, feed_audio, asyncio.Queue decoupling, backpressure between capture/STT/diarization/agent stages, latency budget (VAD + STT + LLM TTFT + tool/RAG + transport), semantic turn detection, mid-sentence pause handling, and any task that adds a streaming capture/sink without changing the STT or agent interfaces.

Source: [`.claude/skills/hearing-live-pipeline`](https://github.com/thorwhalen/hearing/tree/HEAD/.claude/skills/hearing-live-pipeline).

### `hearing-stt`

Use when choosing, wiring, swapping, or benchmarking a speech-to-text (STT/ASR) engine behind the hearing project’s transcription facade, the pluggable layer that turns audio into segments so nothing else names an engine. Triggers on transcribe(audio)->segments, ASR engine selection, Whisper / whisper.cpp / faster-whisper / WhisperX / distil-whisper, NVIDIA Parakeet-TDT / Canary, Moonshine, Apple-Silicon MLX paths (lightning-whisper-mlx, mlx-audio, Lightning-SimulWhisper), cloud STT APIs (OpenAI gpt-4o-transcribe / -mini / gpt-realtime-whisper / -diarize, Deepgram Nova-3, AssemblyAI, Google Chirp, Azure Speech, Speechmatics, Rev), per-minute STT pricing, local vs cloud, WER tolerance, concurrency, self-hosting break-even (~100k min/month), CTranslate2 / int8, model-name versioning and the ~June-2026 OpenAI transcribe retirements, and “which engine for meeting transcription”. Diarization (who-spoke-when) is separate: see hearing-diarization.

Source: [`.claude/skills/hearing-stt`](https://github.com/thorwhalen/hearing/tree/HEAD/.claude/skills/hearing-stt).

## Machine-readable documentation

This site publishes the same documentation in forms that fit an agent’s context window:

- [`llms.txt`](https://thorwhalen.github.io/hearing/llms.txt): an index of every page with a one-line description ([llms.txt](https://llmstxt.org) format)
- [`hearing.md`](https://thorwhalen.github.io/hearing/hearing.md): the whole documentation as one Markdown file
- `<page>.html.md`: a rendered Markdown twin of every page, advertised from each page’s `<head>` with `<link rel="alternate" type="text/markdown">`
- [`objects.inv`](https://thorwhalen.github.io/hearing/objects.inv): the Sphinx inventory: a symbol-to-URL index (`sphobjinv convert plain objects.inv -`)
