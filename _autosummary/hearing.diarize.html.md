# hearing.diarize

Diarization and speaker labelling for the hearing pipeline.

Two ideas, one interface ([`Diarizer`](hearing.interfaces.html.md#hearing.interfaces.Diarizer)):

1. **The channel trick (default, free).** Because capture keeps the mic and the
   system audio on *separate channels*, we already know who is local: the
   `MIC` channel is “me”, the `SYSTEM` channel is the remote participants.
   [`ChannelTrickDiarizer`](#hearing.diarize.ChannelTrickDiarizer) just maps channel -> speaker. No model, no
   > audio, no error from overlap on the local side. This beats voice
   > fingerprinting for the “is it me?” question.
2. **Real diarization (the upgrade).** To separate *multiple remote* speakers
   you need acoustic diarization. [`PyannoteDiarizer`](#hearing.diarize.PyannoteDiarizer) wraps
   `pyannote.audio` and runs only on the system channel. A diarized transcript
   is standoff interval annotation with a speaker tier — see the
   `annotation-systems` skill.

See the `hearing-diarization` skill for the full landscape (pyannote vs NeMo
vs WhisperX vs SpeechBrain, DER numbers, enrollment).

### Classes

| [`ChannelTrickDiarizer`](#hearing.diarize.ChannelTrickDiarizer)([me_label, them_label])   | Label speakers from the capture channel — the free, reliable default.   |
|-------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------|
| [`PyannoteDiarizer`](#hearing.diarize.PyannoteDiarizer)([model, hf_token, ...])       | Acoustic diarization via `pyannote.audio` (the upgrade path).           |

### *class* hearing.diarize.ChannelTrickDiarizer(me_label='me', them_label='them')

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Label speakers from the capture channel — the free, reliable default.

`MIC` -> `me_label` (the local user), `SYSTEM` -> `them_label` (a
remote participant). Segments already carrying a speaker, or coming from a
`MIXED` channel, are passed through unchanged (there is nothing to infer).

This is the architecture’s default diarizer whenever channel information is
present. To distinguish *individual* remote speakers, compose this with (or
replace it by) [`PyannoteDiarizer`](#hearing.diarize.PyannoteDiarizer).

#### assign_speakers(segments, `*`, audio=None, sample_rate=None)

Yield segments with `.speaker` set from their `.channel`.

* **Return type:**
  [`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`TranscriptSegment`](hearing.types.html.md#hearing.types.TranscriptSegment)]

### *class* hearing.diarize.PyannoteDiarizer(model='pyannote/speaker-diarization-3.1', hf_token=None, speaker_prefix='spk_', me_label='me', pipeline=None, diarizer=None, identify=None, nearest_s=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Acoustic diarization via `pyannote.audio` (the upgrade path).

Runs the pretrained pipeline over the audio, then assigns each segment the
speaker who talks most in it (or the nearest close one). It runs on the *system* channel
only: `MIC` segments are labelled `me_label` for free (the channel trick),
and the model is not run at all when there is nothing left to diarize. Pass
the system-channel audio as `audio` (`transcribe` does).

By default the model runs in **scribed’s isolated pyannote environment**
(`scribed.diarize`: built on first use, one per pipeline, fastest device, nothing
installed into hearing’s own environment): `pip install hearing[diarize]`
(scribed’s `diarize` extra, which needs `uv`), a Hugging Face token in
`HF_TOKEN` and the pyannote model licenses accepted. `model` is a pyannote
pipeline scribed knows (3.1, or community-1 with pyannote 4). Each segment takes the
speaker whose turns cover most of it together, else the nearest one within
`nearest_s` seconds (`scribed.diarize.turn_for`), else it stays unlabelled.

Two seams: `diarizer` is scribed’s `(wav_path, **options) -> turns` (default
`scribed.diarize.pyannote_diarizer(model=model)`), and `pipeline` is the
in-process pyannote form, any callable `({"waveform", "sample_rate"}) ->
annotation` (an object with `itertracks(yield_label=True)`), which takes over
when given (the way to run pyannote in hearing’s own environment). `hf_token`,
when set, else `HUGGINGFACE_TOKEN` (hearing’s old name), takes the place of
`HF_TOKEN` for the diarization call; scribed reads it when it starts the worker
for a model, and later calls reuse that worker. Calls with a token run one at a
time in a process. Tests use either seam, with no model and no token.

`identify` names the voices it recognises (off by default): scribed’s
`(wav_path, turns) -> {cluster: {"label", ...}}`, or a `"module:factory"`
reference such as `"voxy.voiceprints:identifier"`. A matched cluster’s segments
carry the person’s name, the others stay `spk_*` (as does a name that reads,
whatever its case, as “me”, `me_label`, “them”, a channel or a `spk_` label). Needs `pip install 'voxy[who]'` for
voxy’s. Names then go wherever the transcript does (a cloud agent included). An
`identify` that raises fails the call. It cannot be combined with `pipeline`.

#### assign_speakers(segments, `*`, audio=None, sample_rate=None)

Yield segments labelled: mic -> me, others -> who talks most in them (else nearest).

* **Return type:**
  [`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`TranscriptSegment`](hearing.types.html.md#hearing.types.TranscriptSegment)]

#### check_config()

Raise on options that cannot work (`transcribe` asks before it starts).

* **Return type:**
  [`None`](https://docs.python.org/3/builtins/constants.html#None)
