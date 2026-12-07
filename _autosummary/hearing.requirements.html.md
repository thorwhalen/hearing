# hearing.requirements

What live capture needs on a Mac, as a pure function (`check_requirements` guidance).

[`capture_requirements()`](#hearing.requirements.capture_requirements) answers “can this machine capture mic + system audio, and if
not, what do I do?” without opening a device: every fact about the machine is a keyword
argument with a default read from the real system, so a test (or a remote check) passes
its own. Each [`Requirement`](#hearing.requirements.Requirement) is `ok` (`True`), missing (`False`), or
`None` when it cannot be checked from here (the microphone permission), and carries the
fix in words and, where there is one, a command.

Two sources are covered: `"device"` (a BlackHole + Aggregate Device read through
`sounddevice`, [`hearing.capture.DeviceCapture`](hearing.capture.html.md#hearing.capture.DeviceCapture)) and `"tap"` (Core Audio process
taps through `pcmtap`, [`hearing.capture.ProcessTapCapture`](hearing.capture.html.md#hearing.capture.ProcessTapCapture), macOS 14.2+).
ScreenCaptureKit is deliberately not offered from Python (PyObjC SCK fails with -3805).

### Module Attributes

| [`MIN_TAP_MACOS`](#hearing.requirements.MIN_TAP_MACOS)          | The macOS release that introduced Core Audio process taps.   |
|-------------------------------------------------------------------------|--------------------------------------------------------------|
| [`MIN_AGGREGATE_CHANNELS`](#hearing.requirements.MIN_AGGREGATE_CHANNELS) | mic on 0-1, system audio (BlackHole 2ch) on 2-3.             |

### Functions

| [`capture_requirements`](#hearing.requirements.capture_requirements)([kind, system, ...])   | The requirements of live capture `kind` on this machine, in the order to fix them.   |
|----------------------------------------------------------------------------------------------|--------------------------------------------------------------------------------------|
| [`format_requirements`](#hearing.requirements.format_requirements)(requirements)           | The requirements as text: `[x]` met, `[ ]` missing, `[?]` cannot be checked here.    |

### Classes

| [`Requirement`](#hearing.requirements.Requirement)(name, ok, message[, fix])   | One thing live capture needs: `ok` is `True`/`False`, or `None` when unknown.   |
|------------------------------------------------------------------------------------------|---------------------------------------------------------------------------------|

### hearing.requirements.MIN_AGGREGATE_CHANNELS *= 4*

mic on 0-1, system audio (BlackHole 2ch) on 2-3.

* **Type:**
  Input channels an aggregate device needs

### hearing.requirements.MIN_TAP_MACOS *= (14, 2)*

The macOS release that introduced Core Audio process taps.

### *class* hearing.requirements.Requirement(name, ok, message, fix=None)

Bases: [`object`](https://docs.python.org/3/builtins/functions.html#object)

One thing live capture needs: `ok` is `True`/`False`, or `None` when unknown.

### hearing.requirements.capture_requirements(kind='device', \*, system=None, mac_version=None, has_module=<function \_has_module>, devices=None)

The requirements of live capture `kind` on this machine, in the order to fix them.

* **Parameters:**
  * **kind** ([`Literal`](https://docs.python.org/3/library/typing.html#typing.Literal)[`'device'`, `'tap'`]) – `"device"` (BlackHole + Aggregate Device) or `"tap"` (Core Audio taps).
  * **system** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]) – `platform.system()` (default: this machine’s).
  * **mac_version** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)]) – `platform.mac_ver()[0]` such as `"14.4.1"` (default: this machine’s).
  * **has_module** ([`Callable`](https://docs.python.org/3/library/typing.html#typing.Callable)[[[`str`](https://docs.python.org/3/builtins/stdtypes.html#str)], [`bool`](https://docs.python.org/3/builtins/functions.html#bool)]) – `name -> bool`, whether a module is importable (default: `find_spec`).
  * **devices** ([`Optional`](https://docs.python.org/3/library/typing.html#typing.Optional)[[`Iterable`](https://docs.python.org/3/library/typing.html#typing.Iterable)[[`Mapping`](https://docs.python.org/3/library/typing.html#typing.Mapping)]]) – the audio devices, as `sounddevice.query_devices()` lists them (dicts
    with `name` and `max_input_channels`). Default: ask `sounddevice` if it
    is installed; when unavailable the device checks report `None` (unknown).
* **Return type:**
  [`list`](https://docs.python.org/3/builtins/stdtypes.html#list)[[`Requirement`](#hearing.requirements.Requirement)]
* **Returns:**
  One [`Requirement`](#hearing.requirements.Requirement) per need. Nothing is opened, installed or changed.

```pycon
>>> reqs = capture_requirements("tap", system="Linux")
>>> [(r.name, r.ok) for r in reqs]
[('macOS', False)]
>>> reqs = capture_requirements(
...     "tap", system="Darwin", mac_version="13.6", has_module=lambda m: True
... )
>>> [(r.name, r.ok) for r in reqs]
[('macOS', True), ('macOS 14.2 or later', False), ('pcmtap', True), ('System Audio Recording permission', None)]
```

### hearing.requirements.format_requirements(requirements)

The requirements as text: `[x]` met, `[ ]` missing, `[?]` cannot be checked here.

* **Return type:**
  [`str`](https://docs.python.org/3/builtins/stdtypes.html#str)
