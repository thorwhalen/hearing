"""Pipeline orchestration tests using an injected fake STT engine.

These verify the *composition* — channel splitting, channel tagging, the free
"me vs them" labelling, segment merging, and agent wiring — without needing a
real (heavy) STT model. A real model is exercised in
``test_integration_say_whisper.py`` (auto-skipped when unavailable).
"""

from pathlib import Path

import numpy as np
import pytest

from hearing.pipeline import transcribe
from hearing.types import ME, THEM, Channel, TimeSpan, Transcript, TranscriptSegment

soundfile = pytest.importorskip("soundfile")


class FakeSTT:
    """A deterministic STTEngine: returns one segment per call.

    The text encodes how loud the clip was, so the mic vs system segments are
    distinguishable in assertions.
    """

    def transcribe(self, audio, *, sample_rate, language=None):
        loud = float(np.sqrt(np.mean(np.square(audio)))) if len(audio) else 0.0
        return [TranscriptSegment(f"energy={loud:.2f}", TimeSpan(0, 1000))]

    async def stream_transcribe(self, frames, *, sample_rate):  # pragma: no cover
        raise NotImplementedError
        yield


@pytest.fixture
def stereo_file(tmp_path):
    """A 1s stereo wav: loud mic (ch0), quiet system (ch1)."""
    sr = 16_000
    stereo = np.zeros((sr, 2), dtype="float32")
    stereo[:, 0] = 0.5  # mic = "me", loud
    stereo[:, 1] = 0.1  # system = "them", quiet
    path = tmp_path / "meeting.wav"
    soundfile.write(str(path), stereo, sr)
    return str(path)


def test_transcribe_splits_channels_and_labels_me_them(stereo_file):
    t = transcribe(stereo_file, engine=FakeSTT())
    assert isinstance(t, Transcript)
    assert len(t) == 2
    by_channel = {s.channel: s for s in t}
    assert set(by_channel) == {Channel.MIC, Channel.SYSTEM}
    # the free channel-trick diarizer ran by default
    assert by_channel[Channel.MIC].speaker == ME
    assert by_channel[Channel.SYSTEM].speaker == THEM
    # mic was louder than system
    assert by_channel[Channel.MIC].text != by_channel[Channel.SYSTEM].text


def test_transcribe_split_false_collapses_to_mixed(stereo_file):
    t = transcribe(stereo_file, engine=FakeSTT(), split=False)
    assert len(t) == 1
    assert t[0].channel is Channel.MIXED
    assert t[0].speaker is None  # nothing to infer from a mixed channel


def test_transcribe_runs_agent_and_stores_insight(stereo_file):
    class FakeAgent:
        async def on_window(self, window):
            return f"{len(window)} segments analyzed"

        async def on_segment(self, segment):  # pragma: no cover
            return None

    t = transcribe(stereo_file, engine=FakeSTT(), agent=FakeAgent())
    assert t.meta["insight"] == "2 segments analyzed"


def test_transcribe_hands_the_system_channel_to_an_acoustic_diarizer(stereo_file):
    seen = {}

    class Spy:
        def assign_speakers(self, segments, *, audio=None, sample_rate=None):
            seen["rms"] = float(np.sqrt(np.mean(np.square(audio))))
            return segments

    transcribe(stereo_file, engine=FakeSTT(), diarizer=Spy())
    assert seen["rms"] == pytest.approx(0.1, abs=1e-3)  # the quiet system channel, not the mic


def test_record_audio_keeps_the_recording_beside_the_transcript(stereo_file, tmp_path):
    """#40: the audio goes to the MeetingStore's separate bytes store."""
    from hearing.storage import MeetingStore

    store = MeetingStore({}, recordings=tmp_path / "recordings")
    transcribe(stereo_file, engine=FakeSTT(), record=store, record_audio=True)
    name = Path(stereo_file).name
    assert name in store and store.recording(name) == Path(stereo_file).read_bytes()
    assert list(store.store) == [f"{name}.transcript.json"]  # no audio among the texts


def test_record_audio_fails_before_transcribing_without_a_recordings_store(stereo_file):
    from hearing.storage import MeetingStore

    class Boom(FakeSTT):
        def transcribe(self, *a, **k):
            raise AssertionError("must not transcribe")

    for record in (None, {}, MeetingStore({})):
        with pytest.raises(ValueError, match="recordings"):
            transcribe(stereo_file, engine=Boom(), record=record, record_audio=True)


def test_recording_lookup_by_id_and_extension():
    from hearing.storage import MeetingStore

    store = MeetingStore({}, recordings={})
    assert store.save_recording("call.wav", b"a", ext=".wav") == "call.wav"
    assert store.save_recording("m2", b"b", ext="mp3") == "m2.mp3"
    assert store.recording("call.wav") == b"a" and store.recording("m2") == b"b"
    with pytest.raises(KeyError):
        store.recording("m3")
    with pytest.raises(ValueError, match="recordings"):
        MeetingStore({}).recording("m2")


@pytest.fixture
def aggregate_file(tmp_path):
    """1s of an Aggregate Device: microphone on 0-1, system audio on 2-3."""
    sr = 16_000
    four = np.zeros((sr, 4), dtype="float32")
    four[:, :2] = 0.5
    four[:, 2:] = 0.1
    path = tmp_path / "aggregate.wav"
    soundfile.write(str(path), four, sr)
    return str(path)


def _heard(transcript):
    return {s.speaker: s.text for s in transcript}


def test_a_four_channel_file_is_read_as_the_aggregate_device(aggregate_file):
    heard = _heard(transcribe(aggregate_file, engine=FakeSTT()))
    assert heard == {ME: "energy=0.50", THEM: "energy=0.10"}


def test_channels_can_be_named(aggregate_file):
    t = transcribe(aggregate_file, engine=FakeSTT(), mic_channels=(3,))
    assert _heard(t) == {ME: "energy=0.10", THEM: "energy=0.10"}
    t = transcribe(
        aggregate_file, engine=FakeSTT(), mic_channels=(2, 3), system_channels=(0,)
    )
    assert _heard(t) == {ME: "energy=0.10", THEM: "energy=0.50"}


def test_one_named_side_leaves_the_rest_to_the_other():
    from hearing.capture import split_channels

    four = np.tile(np.float32([1, 2, 3, 4]), (10, 1))

    def sides(data, **named):
        return tuple(float(a[0]) for a in split_channels(data, **named).values())

    assert sides(four) == (1.5, 3.5)
    assert sides(four, system_channels=(1, 2, 3)) == (1.0, 3.0)
    assert sides(four, mic_channels=(2, 3)) == (3.5, 1.5)
    assert sides(four, system_channels=np.array([0, 1])) == (3.5, 1.5)
    assert sides(four[:, :2], mic_channels=(1,)) == (2.0, 1.0)


def test_a_named_channel_the_file_does_not_have_is_refused(aggregate_file, stereo_file):
    from hearing.capture import StreamingFileCapture

    with pytest.raises(ValueError, match=r"No channel \[4\] in a file of 4 channels"):
        transcribe(
            aggregate_file,
            engine=FakeSTT(),
            mic_channels=np.array([1, 2]),
            system_channels=(4,),
        )
    with pytest.raises(ValueError, match="counted from 0"):
        StreamingFileCapture(stereo_file, mic_channels=(1,), system_channels=(2,))


def test_live_names_channels(aggregate_file, monkeypatch):
    import hearing.capture
    import hearing.pipeline
    import hearing.stt
    from hearing import cli

    sources = []

    async def fake_live(*, source, engine):
        sources.append(source)
        return
        yield

    monkeypatch.setattr(hearing.stt, "get_engine", lambda *a, **k: None)
    monkeypatch.setattr(hearing.pipeline, "live_transcribe", fake_live)
    cli.live(aggregate_file, channels="3:0")
    cli.live(channels="0:1,2")
    cli.live()
    with pytest.raises(SystemExit, match="tap-app"):
        cli.live(tap_app="all", channels="1:0")
    from_file, three, four = sources
    assert from_file.channels()[Channel.MIC].max() == pytest.approx(0.1, abs=1e-3)
    assert (three.mic_channels, three.system_channels) == ((0,), (1, 2))
    assert (three.channels_count, four.channels_count) == (3, 4)


def test_a_four_channel_file_streams_the_same_way(aggregate_file):
    from hearing.capture import StreamingFileCapture

    chans = StreamingFileCapture(aggregate_file).channels()
    assert chans[Channel.MIC].max() == pytest.approx(0.5, abs=1e-3)
    assert chans[Channel.SYSTEM].max() == pytest.approx(0.1, abs=1e-3)


@pytest.mark.parametrize("command", ["transcribe", "summarize"])
def test_the_command_line_names_channels(aggregate_file, monkeypatch, capsys, command):
    import hearing.stt
    from hearing import cli

    monkeypatch.setattr(hearing.stt, "get_engine", lambda *a, **k: FakeSTT())
    args = [command, aggregate_file, "--channels", "2,3:0"]
    if command == "summarize":
        args += ["--agent", "extractive"]
    with pytest.raises(SystemExit) as done:
        cli.main(args)
    assert not done.value.code
    assert "energy=0.50" in capsys.readouterr().out

    for bad in ("0,1", "left:right", "0:", "0:-1"):
        with pytest.raises(SystemExit, match="MIC:SYSTEM"):
            cli.transcribe(aggregate_file, channels=bad)


@pytest.mark.parametrize(
    "switches,sides",
    [
        ([], {"me", "them"}),
        (["--split", "--diarize"], {"me", "them"}),
        (["--no-diarize"], {None}),
        (["--no-split"], {None}),
    ],
)
def test_a_switch_does_what_its_name_says(stereo_file, monkeypatch, capsys, switches, sides):
    import json

    import hearing.stt
    from hearing import cli

    monkeypatch.setattr(hearing.stt, "get_engine", lambda *a, **k: FakeSTT())
    with pytest.raises(SystemExit) as done:
        cli.main(["transcribe", stereo_file, "--fmt", "json", *switches])
    assert not done.value.code
    segments = json.loads(capsys.readouterr().out)
    assert {s["speaker"] for s in segments} == sides
    assert len(segments) == (1 if "--no-split" in switches else 2)


@pytest.mark.parametrize("switches,split", [(["--split"], True), (["--no-split"], False)])
def test_summarize_takes_the_same_pair(monkeypatch, switches, split):
    import hearing.stt
    from hearing import cli

    seen = {}
    monkeypatch.setattr(hearing.stt, "get_engine", lambda *a, **k: FakeSTT())
    monkeypatch.setattr(hearing.pipeline, "summarize", lambda path, **kw: seen.update(kw))
    with pytest.raises(SystemExit):
        cli.main(["summarize", "x.wav", "--agent", "extractive", *switches])
    assert seen["split"] is split


def test_no_option_is_on_by_default_without_its_off_switch():
    """An option that is on by default has a ``--no-`` form, whatever the command."""
    import argparse
    import inspect

    import cw

    from hearing import cli

    parsers = []
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(cw, "run", lambda parser, argv: parsers.append(parser))
        with pytest.raises(SystemExit):
            cli.main([])
    (subparsers,) = (
        a for a in parsers[0]._actions if isinstance(a, argparse._SubParsersAction)
    )
    for command in cli._COMMANDS:
        flags = subparsers.choices[command.__name__]._option_string_actions
        for param in inspect.signature(command).parameters.values():
            if param.default is True:
                assert f"--no-{param.name.replace('_', '-')}" in flags
