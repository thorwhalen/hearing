"""Tests for transcript persistence (MeetingStore + JSON round-trip)."""

import sys

import pytest

from hearing.storage import (
    MeetingStore,
    get_store,
    transcript_from_json,
    transcript_to_json,
)
from hearing.types import ME, THEM, Channel, TimeSpan, Transcript, TranscriptSegment


def _meeting() -> Transcript:
    return Transcript(
        [
            TranscriptSegment("hello", TimeSpan(0, 1000), Channel.MIC, ME, confidence=0.9),
            TranscriptSegment("hi there", TimeSpan(1000, 2000), Channel.SYSTEM, THEM),
        ],
        sample_rate=16_000,
        meta={"source": "x.wav"},
    )


def test_transcript_json_round_trip():
    t = _meeting()
    back = transcript_from_json(transcript_to_json(t))
    assert back.text == t.text
    assert back.sample_rate == 16_000
    assert [s.channel for s in back] == [Channel.MIC, Channel.SYSTEM]
    assert [s.speaker for s in back] == [ME, THEM]
    assert back.segments[0].span == TimeSpan(0, 1000)


def test_meeting_store_in_memory_dict():
    store = MeetingStore({})
    key = store.save("m1", _meeting())
    assert key == "m1.transcript.json"
    assert "m1" in store and len(store) == 1
    assert store.load("m1").text == "hello hi there"
    assert list(store) == ["m1"]


def test_meeting_store_filesystem_fallback(tmp_path):
    store = MeetingStore(str(tmp_path))  # no dol needed: _FileTextStore fallback
    store.save("alpha", _meeting())
    store.save("beta", _meeting())
    assert sorted(store) == ["alpha", "beta"]
    # a fresh store over the same dir sees the persisted files
    reopened = MeetingStore(str(tmp_path))
    assert reopened.load("alpha").text == "hello hi there"


def test_get_store_none_is_dict():
    assert get_store(None) == {}


@pytest.mark.parametrize("with_dol", [True, False])
def test_a_store_makes_its_folder(tmp_path, monkeypatch, with_dol):
    if with_dol:
        pytest.importorskip("dol")
    else:
        monkeypatch.setitem(sys.modules, "dol", None)
    folder = tmp_path / "new" / "meetings"
    MeetingStore(folder).save("m1", _meeting())
    assert [p.name for p in folder.iterdir()] == ["m1.transcript.json"]
    assert MeetingStore(folder).load("m1").text == "hello hi there"


def test_a_store_in_the_home_folder(tmp_path, monkeypatch):
    for variable in ("HOME", "USERPROFILE"):
        monkeypatch.setenv(variable, str(tmp_path / "home"))
    monkeypatch.chdir(tmp_path)
    MeetingStore("~/meetings", recordings="~/audio").save("m1", _meeting())
    assert (tmp_path / "home" / "meetings" / "m1.transcript.json").is_file()
    assert (tmp_path / "home" / "audio").is_dir()
    assert not (tmp_path / "~").exists()


def test_listing_meetings_does_not_make_the_folder(tmp_path):
    from hearing import cli

    with pytest.raises(SystemExit, match="No folder"):
        cli.meetings(str(tmp_path / "typo"))
    assert not (tmp_path / "typo").exists()
    assert cli.meetings(str(tmp_path)) == "(no meetings stored)"


def test_transcribe_save_checks_the_folder_before_transcribing(tmp_path, monkeypatch):
    import hearing
    import hearing.stt
    from hearing import cli

    calls = []

    def fake_transcribe(path, **options):
        calls.append(path)
        return _meeting()

    monkeypatch.setattr(hearing.stt, "get_engine", lambda *a, **k: None)
    monkeypatch.setattr(hearing, "transcribe", fake_transcribe)

    folder = tmp_path / "meetings"
    assert "hi there" in cli.transcribe("m1.wav", save=str(folder))
    assert (folder / "m1.transcript.json").is_file()

    taken = tmp_path / "taken"
    taken.write_text("a file, not a folder")
    with pytest.raises(OSError):
        cli.transcribe("m1.wav", save=str(taken))
    assert calls == ["m1.wav"]  # the second one never started
