"""DeviceCapture against a fake stream, and the capture requirements (hearing#2). No hardware."""

import asyncio

import numpy as np
import pytest

from hearing.capture import DeviceCapture
from hearing.requirements import (
    Requirement,
    capture_requirements,
    format_requirements,
)
from hearing.types import Channel

RATE = 1000  # 200 ms blocks are 200 frames


class _FakeStream:
    """What sounddevice.InputStream looks like from outside: a context manager with read()."""

    def __init__(self, blocks, seen):
        self._blocks, self._seen = list(blocks), seen

    def __enter__(self):
        self._seen["opened"] = True
        return self

    def __exit__(self, *exc):
        self._seen["closed"] = True

    def read(self, n):
        self._seen["reads"] = self._seen.get("reads", 0) + 1
        return (
            self._blocks.pop(0)
            if self._blocks
            else (np.zeros((n, 4), "float32"), False)
        )


def _four_channel_block(n=200):
    """mic on columns 0-1 (0.5, 0.1), system on 2-3 (-0.25, 0.75): distinguishable means."""
    data = np.empty((n, 4), dtype="float32")
    data[:, 0], data[:, 1], data[:, 2], data[:, 3] = 0.5, 0.1, -0.25, 0.75
    return data, False


def _capture(blocks, **kw):
    seen = {}

    def factory(**options):
        seen.update(options)
        return _FakeStream(blocks, seen)

    return DeviceCapture(stream_factory=factory, sample_rate=RATE, **kw), seen


def test_blocks_are_split_into_a_mic_and_a_system_channel():
    capture, seen = _capture([_four_channel_block(), _four_channel_block()])

    async def run():
        out = []
        async for item in capture.astream():
            out.append(item)
            if len(out) == 4:
                break
        return out

    items = asyncio.run(run())
    assert [c for c, _ in items] == [Channel.MIC, Channel.SYSTEM] * 2
    for channel, frames in items:
        assert (
            frames.shape == (200,) and frames.dtype == np.float32
        )  # mono, 200 ms at 1 kHz
        want = (
            0.3 if channel is Channel.MIC else 0.25
        )  # means of (0.5, 0.1) and (-0.25, 0.75)
        assert frames == pytest.approx(want)
    # the options reach the device as the aggregate device wants them
    assert seen["channels"] == 4 and seen["samplerate"] == RATE
    assert seen["blocksize"] == 200 and seen["dtype"] == "float32"


def test_channel_mapping_and_block_size_are_options():
    capture, seen = _capture(
        [_four_channel_block(100)],
        mic_channels=(2,),
        system_channels=(3,),
        block_ms=100,
    )

    async def run():
        agen = capture.astream()
        got = [await agen.__anext__(), await agen.__anext__()]
        await agen.aclose()
        return got

    (mic, mic_frames), (system, system_frames) = asyncio.run(run())
    assert mic is Channel.MIC and mic_frames == pytest.approx(-0.25)
    assert system is Channel.SYSTEM and system_frames == pytest.approx(0.75)
    assert seen["blocksize"] == 100


def test_the_stream_is_closed_when_the_consumer_stops():
    capture, seen = _capture([_four_channel_block()])

    async def run():
        agen = capture.astream()
        await agen.__anext__()
        assert seen.get("opened") and not seen.get("closed")
        await agen.aclose()

    asyncio.run(run())
    assert seen["closed"] is True


def test_cancelling_the_task_closes_the_stream_and_stops_reading():
    capture, seen = _capture([])

    async def run():
        async def consume():
            async for _ in capture.astream():
                await asyncio.sleep(0)

        task = asyncio.ensure_future(consume())
        for _ in range(5):
            await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert seen["closed"] is True


def test_without_sounddevice_it_says_how_to_get_it(monkeypatch):
    import builtins

    real = builtins.__import__

    def refuse(name, *args, **kw):
        if name == "sounddevice":
            raise ImportError("no sounddevice")
        return real(name, *args, **kw)

    monkeypatch.setattr(builtins, "__import__", refuse)

    async def run():
        async for _ in DeviceCapture().astream():
            pass

    with pytest.raises(ImportError, match=r"hearing\[capture\].*capture_requirements"):
        asyncio.run(run())


# -- capture_requirements ----------------------------------------------------

_DEVICES = [
    {"name": "MacBook Pro Microphone", "max_input_channels": 1},
    {"name": "BlackHole 2ch", "max_input_channels": 2},
    {"name": "Meeting Aggregate", "max_input_channels": 4},
]


def _by_name(reqs):
    return {r.name: r for r in reqs}


def test_a_ready_mac_has_nothing_to_fix_but_the_permission_it_cannot_check():
    reqs = _by_name(
        capture_requirements(
            "device", system="Darwin", has_module=lambda m: True, devices=_DEVICES
        )
    )
    assert [r.ok for r in reqs.values()] == [True, True, True, True, None]
    assert "Meeting Aggregate" in reqs["Aggregate Device"].message
    assert "System Settings" in reqs["Microphone permission"].message


def test_a_mac_without_blackhole_or_an_aggregate_device_is_told_the_steps():
    reqs = _by_name(
        capture_requirements(
            "device",
            system="Darwin",
            has_module=lambda m: True,
            devices=[{"name": "MacBook Pro Microphone", "max_input_channels": 1}],
        )
    )
    assert (
        reqs["BlackHole"].ok is False
        and reqs["BlackHole"].fix == "brew install blackhole-2ch"
    )
    assert reqs["Aggregate Device"].ok is False
    assert "Audio MIDI Setup" in reqs["Aggregate Device"].message


def test_missing_sounddevice_names_the_extra_and_leaves_the_device_checks_unknown():
    reqs = _by_name(
        capture_requirements("device", system="Darwin", has_module=lambda m: False)
    )
    assert (
        reqs["sounddevice"].ok is False
        and "hearing[capture]" in reqs["sounddevice"].fix
    )
    assert reqs["BlackHole"].ok is None and reqs["Aggregate Device"].ok is None


@pytest.mark.parametrize(
    "version, ok",
    [("13.6", False), ("14.1.2", False), ("14.2", True), ("15.0", True), ("", False)],
)
def test_the_tap_needs_macos_14_2(version, ok):
    reqs = _by_name(
        capture_requirements(
            "tap", system="Darwin", mac_version=version, has_module=lambda m: True
        )
    )
    assert reqs["macOS 14.2 or later"].ok is ok


def test_the_tap_needs_pcmtap_and_names_the_permission_command():
    reqs = _by_name(
        capture_requirements(
            "tap", system="Darwin", mac_version="14.4", has_module=lambda m: False
        )
    )
    assert reqs["pcmtap"].ok is False and "hearing[tap]" in reqs["pcmtap"].fix
    assert (
        reqs["System Audio Recording permission"].fix == "pcmtap permission --request"
    )


def test_off_a_mac_it_stops_at_the_first_requirement():
    reqs = capture_requirements("device", system="Linux")
    assert [(r.name, r.ok) for r in reqs] == [("macOS", False)]


def test_an_unknown_kind_is_refused():
    with pytest.raises(ValueError, match="unknown capture kind"):
        capture_requirements("screencapturekit")


def test_the_report_marks_met_missing_and_unknown():
    text = format_requirements(
        [
            Requirement("a", True, "fine"),
            Requirement("b", False, "missing", fix="do this"),
            Requirement("c", None, "cannot tell", fix="try that"),
        ]
    )
    assert text.splitlines() == [
        "[x] a: fine",
        "[ ] b: missing",
        "      fix: do this",
        "[?] c: cannot tell",
        "      fix: try that",
    ]


def test_info_lists_the_capture_requirements():
    from hearing.cli import info

    text = info()
    assert "live capture: BlackHole + Aggregate Device" in text
    assert "live capture: Core Audio taps" in text
