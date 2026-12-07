"""What live capture needs on a Mac, as a pure function (``check_requirements`` guidance).

:func:`capture_requirements` answers "can this machine capture mic + system audio, and if
not, what do I do?" without opening a device: every fact about the machine is a keyword
argument with a default read from the real system, so a test (or a remote check) passes
its own. Each :class:`Requirement` is ``ok`` (``True``), missing (``False``), or
``None`` when it cannot be checked from here (the microphone permission), and carries the
fix in words and, where there is one, a command.

Two sources are covered: ``"device"`` (a BlackHole + Aggregate Device read through
``sounddevice``, :class:`hearing.capture.DeviceCapture`) and ``"tap"`` (Core Audio process
taps through ``pcmtap``, :class:`hearing.capture.ProcessTapCapture`, macOS 14.2+).
ScreenCaptureKit is deliberately not offered from Python (PyObjC SCK fails with -3805).
"""

from __future__ import annotations

import importlib.util
import platform
from dataclasses import dataclass
from typing import Callable, Iterable, Literal, Mapping, Optional, Sequence

CaptureKind = Literal["device", "tap"]

#: The macOS release that introduced Core Audio process taps.
MIN_TAP_MACOS = (14, 2)
#: Input channels an aggregate device needs: mic on 0-1, system audio (BlackHole 2ch) on 2-3.
MIN_AGGREGATE_CHANNELS = 4
BLACKHOLE_BREW = "brew install blackhole-2ch"
CAPTURE_EXTRA_FIX = "pip install 'hearing[capture]'"
TAP_EXTRA_FIX = "pip install 'hearing[tap]'"


@dataclass(frozen=True)
class Requirement:
    """One thing live capture needs: ``ok`` is ``True``/``False``, or ``None`` when unknown."""

    name: str
    ok: Optional[bool]
    message: str
    fix: Optional[str] = None  # a command to run, when there is one


def _has_module(name: str) -> bool:
    try:
        return importlib.util.find_spec(name) is not None
    except (ImportError, ValueError):
        return False


def _parse_version(text: str) -> tuple[int, ...]:
    parts = []
    for piece in str(text).split(".")[:3]:
        digits = "".join(c for c in piece if c.isdigit())
        if not digits:
            break
        parts.append(int(digits))
    return tuple(parts)


def capture_requirements(
    kind: CaptureKind = "device",
    *,
    system: Optional[str] = None,
    mac_version: Optional[str] = None,
    has_module: Callable[[str], bool] = _has_module,
    devices: Optional[Iterable[Mapping]] = None,
) -> list[Requirement]:
    """The requirements of live capture ``kind`` on this machine, in the order to fix them.

    Args:
        kind: ``"device"`` (BlackHole + Aggregate Device) or ``"tap"`` (Core Audio taps).
        system: ``platform.system()`` (default: this machine's).
        mac_version: ``platform.mac_ver()[0]`` such as ``"14.4.1"`` (default: this machine's).
        has_module: ``name -> bool``, whether a module is importable (default: ``find_spec``).
        devices: the audio devices, as ``sounddevice.query_devices()`` lists them (dicts
            with ``name`` and ``max_input_channels``). Default: ask ``sounddevice`` if it
            is installed; when unavailable the device checks report ``None`` (unknown).

    Returns:
        One :class:`Requirement` per need. Nothing is opened, installed or changed.

    >>> reqs = capture_requirements("tap", system="Linux")
    >>> [(r.name, r.ok) for r in reqs]
    [('macOS', False)]
    >>> reqs = capture_requirements(
    ...     "tap", system="Darwin", mac_version="13.6", has_module=lambda m: True
    ... )
    >>> [(r.name, r.ok) for r in reqs]
    [('macOS', True), ('macOS 14.2 or later', False), ('pcmtap', True), ('System Audio Recording permission', None)]
    """
    if kind not in ("device", "tap"):
        raise ValueError(f"unknown capture kind {kind!r} (device|tap)")
    system = platform.system() if system is None else system
    mac_version = (platform.mac_ver()[0] if mac_version is None else mac_version) or ""

    on_mac = system == "Darwin"
    out = [
        Requirement(
            "macOS",
            on_mac,
            "running on macOS"
            if on_mac
            else "live capture is macOS-only: mic and system audio come from Core Audio",
        )
    ]
    if not on_mac:
        return out
    if kind == "tap":
        out += _tap_requirements(mac_version, has_module)
    else:
        out += _device_requirements(has_module, devices)
    return out


def _tap_requirements(mac_version: str, has_module) -> list[Requirement]:
    new_enough = _parse_version(mac_version) >= MIN_TAP_MACOS
    pcmtap = has_module("pcmtap")
    return [
        Requirement(
            "macOS 14.2 or later",
            new_enough,
            f"macOS {mac_version} has Core Audio process taps"
            if new_enough
            else f"Core Audio process taps need macOS 14.2+ (this is {mac_version or 'unknown'})",
            None
            if new_enough
            else "use the BlackHole device source instead (kind='device')",
        ),
        Requirement(
            "pcmtap",
            pcmtap,
            "pcmtap reads the tap" if pcmtap else "pcmtap is not installed",
            None if pcmtap else TAP_EXTRA_FIX,
        ),
        Requirement(
            "System Audio Recording permission",
            None,
            "macOS asks once; it cannot be checked from here. Grant it to the terminal or "
            "app in System Settings > Privacy & Security > System Audio Recording",
            "pcmtap permission --request",
        ),
    ]


def _device_requirements(has_module, devices) -> list[Requirement]:
    sd_ok = has_module("sounddevice")
    reqs = [
        Requirement(
            "sounddevice",
            sd_ok,
            "sounddevice reads the audio device"
            if sd_ok
            else "sounddevice is not installed",
            None if sd_ok else CAPTURE_EXTRA_FIX,
        )
    ]
    listing: Optional[list[Mapping]] = None
    if devices is not None:
        listing = list(devices)
    elif sd_ok:
        try:  # pragma: no cover - needs sounddevice and a host audio API
            import sounddevice as sd

            listing = [dict(d) for d in sd.query_devices()]
        except Exception:
            listing = None

    unknown = "device list unavailable (install sounddevice first)"
    blackhole: Optional[Sequence[Mapping]] = None
    aggregate: Optional[Sequence[Mapping]] = None
    if listing is not None:
        blackhole = [
            d for d in listing if "blackhole" in str(d.get("name", "")).lower()
        ]
        aggregate = [
            d
            for d in listing
            if int(d.get("max_input_channels", 0)) >= MIN_AGGREGATE_CHANNELS
        ]
    reqs.append(
        Requirement(
            "BlackHole",
            None if blackhole is None else bool(blackhole),
            unknown
            if blackhole is None
            else (
                "BlackHole is installed" if blackhole else "no BlackHole device found"
            ),
            None if blackhole else BLACKHOLE_BREW,
        )
    )
    reqs.append(
        Requirement(
            "Aggregate Device",
            None if aggregate is None else bool(aggregate),
            unknown
            if aggregate is None
            else (
                f"a device with {MIN_AGGREGATE_CHANNELS}+ input channels exists: "
                + ", ".join(str(d.get("name")) for d in aggregate)
                if aggregate
                else f"no input device has {MIN_AGGREGATE_CHANNELS}+ channels: open Audio MIDI "
                "Setup, add an Aggregate Device of your microphone first and BlackHole second "
                "(mic on channels 0-1, system audio on 2-3), and a Multi-Output Device of your "
                "speakers + BlackHole as the system output"
            ),
        )
    )
    reqs.append(
        Requirement(
            "Microphone permission",
            None,
            "macOS asks once; it cannot be checked from here. Allow the terminal or app in "
            "System Settings > Privacy & Security > Microphone",
        )
    )
    return reqs


def format_requirements(requirements: Iterable[Requirement]) -> str:
    """The requirements as text: ``[x]`` met, ``[ ]`` missing, ``[?]`` cannot be checked here."""
    lines = []
    for r in requirements:
        mark = {True: "x", False: " ", None: "?"}[r.ok]
        lines.append(f"[{mark}] {r.name}: {r.message}")
        if r.fix and r.ok is not True:
            lines.append(f"      fix: {r.fix}")
    return "\n".join(lines)
