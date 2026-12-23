# hearing.capture

Audio capture and channel handling for the hearing pipeline.

This module owns turning an audio *source* into per-channel float arrays, and the
all-important **channel split**: mic and system audio are kept on separate channels
so that “who is local” is known for free (see the `hearing-diarization` skill for
what we do with that, and `hearing-audio-capture` for the macOS mechanics —
BlackHole + Aggregate Device, or Core Audio taps).

The generic, channel-agnostic conditioning (decode, down-mix, resample, energy) now
lives in `scribed.audio` and is re-exported here for backward compatibility —
hearing owns only the multi-channel / “me vs them” concerns.

### Module Attributes

| [`AGGREGATE_LAYOUT`](#hearing.capture.AGGREGATE_LAYOUT)   | `(mic, system)` columns of an Aggregate Device of a microphone and BlackHole 2ch.   |
|---------------------------------------------------------------------|-------------------------------------------------------------------------------------|
| [`STEREO_LAYOUT`](#hearing.capture.STEREO_LAYOUT)      | `(mic, system)` columns of a file with fewer channels than that.                    |

### Functions

| [`default_layout`](#hearing.capture.default_layout)(n_channels)                    | The `(mic, system)` columns assumed for a recording of `n_channels`.   |
|------------------------------------------------------------------------------------------------|------------------------------------------------------------------------|
| [`split_channels`](#hearing.capture.split_channels)(data, \*[, mic_channels, ...]) | Split a multi-channel array into per-`Channel` mono arrays.            |

### Classes

| [`ChannelSplitFileCapture`](#hearing.capture.ChannelSplitFileCapture)(path[, ...])              | A batch [`CaptureSource`](hearing.interfaces.html.md#hearing.interfaces.CaptureSource) over an audio file.   |
|----------------------------------------------------------------------------------------------------|-------------------------------------------------------------------------------------------------------------------------------|
| [`DeviceCapture`](#hearing.capture.DeviceCapture)([device, block_ms, ...])            | Live macOS capture from an audio *device* (the milestone-2 capture source).                                                   |
| [`ProcessTapCapture`](#hearing.capture.ProcessTapCapture)([app, pid, exclude, mute, ...]) | Live macOS capture of what *apps play*, with no virtual device (pcmtap).                                                      |
| [`StreamingFileCapture`](#hearing.capture.StreamingFileCapture)(path[, block_ms, ...])       | A *streaming* [`CaptureSource`](hearing.interfaces.html.md#hearing.interfaces.CaptureSource) over a file.    |

### hearing.capture.AGGREGATE_LAYOUT *= ((0, 1), (2, 3))*

`(mic, system)` columns of an Aggregate Device of a microphone and BlackHole 2ch.

### *class* hearing.capture.ChannelSplitFileCapture(path, mic_channels=None, system_channels=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A batch [`CaptureSource`](hearing.interfaces.html.md#hearing.interfaces.CaptureSource) over an audio file.

Reads the file once and yields `(channel, mono_frames)` for each channel
present. The live counterpart (device/tap) implements the same interface;
swapping it in is the *only* change needed to go live — see the
`hearing-live-pipeline` skill.

Typical use (needs a real audio file, so it is not run as a doctest):

```default
ChannelSplitFileCapture("meeting.wav").frames()
```

#### *async* astream()

Stream the file’s channels in one shot (whole clip per channel).

Provided so a file satisfies the async `CaptureSource` too; for a
realistic block-by-block live simulation use [`StreamingFileCapture`](#hearing.capture.StreamingFileCapture).

* **Return type:**
  [`AsyncIterator`](https://docs.python.org/3/library/typing.html#typing.AsyncIterator)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Channel`](hearing.types.html.md#hearing.types.Channel), `ndarray`]]

#### channels()

The per-channel mono arrays at the file’s native sample rate.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`Channel`](hearing.types.html.md#hearing.types.Channel), `ndarray`]

#### frames()

Yield `(channel, mono_frames)` once per channel (whole clip).

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/typing.html#typing.Iterator)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Channel`](hearing.types.html.md#hearing.types.Channel), `ndarray`]]

### *class* hearing.capture.DeviceCapture(device=None, block_ms=200, mic_channels=(0, 1), system_channels=(2, 3), sample_rate=48000, channels_count=4, stream_factory=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Live macOS capture from an audio *device* (the milestone-2 capture source).

Point this at an **Aggregate Device** that combines your microphone and
BlackHole (so mic and system audio land on separate, non-mixed channels —
see the `hearing-audio-capture` skill for the Audio MIDI Setup). Reads
multi-channel blocks and splits them into mic/system channels.

Requires the `capture` extra (sounddevice) and, to open a real device, audio
hardware; constructing it is cheap (the device opens in `astream`).
`stream_factory` swaps the device for a fake in tests; for a hardware-free run
of the whole live loop, use [`StreamingFileCapture`](#hearing.capture.StreamingFileCapture). What the Mac needs
(BlackHole, the Aggregate Device, the microphone permission) is listed by
[`hearing.requirements.capture_requirements()`](hearing.requirements.html.md#hearing.requirements.capture_requirements).

#### *async* astream()

Open the device and yield `(channel, block)` blocks until cancelled.

Each `block_ms` block is split into the mic and system channels (mono each).
The stream is closed when the consumer stops (`aclose()`, cancellation, or
leaving an `async for` early).

* **Return type:**
  [`AsyncIterator`](https://docs.python.org/3/library/typing.html#typing.AsyncIterator)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Channel`](hearing.types.html.md#hearing.types.Channel), `ndarray`]]

#### *static* list_devices()

Return available audio devices (helps pick the Aggregate Device).

### *class* hearing.capture.ProcessTapCapture(app=None, pid=None, exclude=False, mute=False, block_ms=200, sample_rate=48000, tap_factory=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

Live macOS capture of what *apps play*, with no virtual device (pcmtap).

Uses Core Audio process taps (macOS 14.2+) through
[pcmtap](https://github.com/thorwhalen/pcmtap): one app (`app="zoom.us"`, a
browser, …) or, with no `app`, the whole Mac. Yields the audio as the
`SYSTEM` channel (“them”); the app can be muted on
the speakers while it is recorded (`mute=True`). It carries no microphone: use
it where “them” is wanted alone, or alongside a mic source.

Needs the `tap` extra (`hearing[tap]`, i.e. pcmtap) and the System Audio
Recording permission (`pcmtap permission --request`). `sample_rate` is the
tap’s own, known once capture starts (`astream` sets it).

`tap_factory` is the seam: any callable taking `(app, pid=, exclude=, mute=)`
and returning a context manager that iterates `bytes` chunks of interleaved
float32 and has a `format` with `sample_rate` and `channels` (default
`pcmtap.Tap`). Tests pass a fake.

#### *async* astream()

Open the tap and yield `(Channel.SYSTEM, mono block)` blocks until it ends or is cancelled.

* **Return type:**
  [`AsyncIterator`](https://docs.python.org/3/library/typing.html#typing.AsyncIterator)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Channel`](hearing.types.html.md#hearing.types.Channel), `ndarray`]]

### hearing.capture.STEREO_LAYOUT *= ((0,), (1,))*

`(mic, system)` columns of a file with fewer channels than that.

### *class* hearing.capture.StreamingFileCapture(path, block_ms=200, realtime=False, mic_channels=None, system_channels=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

A *streaming* [`CaptureSource`](hearing.interfaces.html.md#hearing.interfaces.CaptureSource) over a file.

Yields `(channel, block)` in `block_ms` chunks, time-ordered across
channels, so the live pipeline can be exercised end-to-end without a mic or
BlackHole. With `realtime=True` it paces playback in real time (for demos);
the default streams as fast as possible (for tests).

#### *async* astream()

Yield `(channel, block)` blocks, all channels per time step.

* **Return type:**
  [`AsyncIterator`](https://docs.python.org/3/library/typing.html#typing.AsyncIterator)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Channel`](hearing.types.html.md#hearing.types.Channel), `ndarray`]]

#### channels()

The per-channel mono arrays at the file’s native sample rate.

* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`Channel`](hearing.types.html.md#hearing.types.Channel), `ndarray`]

#### frames()

Batch view: whole clip per channel.

* **Return type:**
  [`Iterator`](https://docs.python.org/3/library/typing.html#typing.Iterator)[[`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Channel`](hearing.types.html.md#hearing.types.Channel), `ndarray`]]

### hearing.capture.default_layout(n_channels)

The `(mic, system)` columns assumed for a recording of `n_channels`.

```pycon
>>> default_layout(2), default_layout(4)
(((0,), (1,)), ((0, 1), (2, 3)))
```

* **Return type:**
  [`tuple`](https://docs.python.org/3/builtins/stdtypes.html#tuple)[[`Sequence`](https://docs.python.org/3/library/typing.html#typing.Sequence)[[`int`](https://docs.python.org/3/builtins/functions.html#int)], [`Sequence`](https://docs.python.org/3/library/typing.html#typing.Sequence)[[`int`](https://docs.python.org/3/builtins/functions.html#int)]]

### hearing.capture.split_channels(data, `*`, mic_channels=None, system_channels=None)

Split a multi-channel array into per-`Channel` mono arrays.

An aggregate device *does not mix* — mic lands on one set of channels and
system audio on another — so we can slice the columns apart. A mono file
(or single-column) has no split; it is returned as `{Channel.MIXED: ...}`.

* **Parameters:**
  * **data** (`ndarray`) – shape `(n_samples,)` or `(n_samples, n_channels)`.
  * **mic_channels** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Sequence`](https://docs.python.org/3/library/typing.html#typing.Sequence)[[`int`](https://docs.python.org/3/builtins/functions.html#int)]]) – column indices carrying the local microphone.
  * **system_channels** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Sequence`](https://docs.python.org/3/library/typing.html#typing.Sequence)[[`int`](https://docs.python.org/3/builtins/functions.html#int)]]) – column indices carrying captured system audio.
    Both left out come from [`default_layout()`](#hearing.capture.default_layout); one left out is its
    default without the channels named for the other.
* **Return type:**
  [`dict`](https://docs.python.org/3/builtins/stdtypes.html#dict)[[`Channel`](hearing.types.html.md#hearing.types.Channel), `ndarray`]
* **Returns:**
  Mapping from `Channel` to a mono float32 array. Channels whose
  indices are out of range are silently omitted.
