"""Speaker labels as a whole: uncovered remote speech, early errors, reserved names."""

import numpy as np
import pytest

from hearing.diarize import PyannoteDiarizer
from hearing.pipeline import transcribe
from hearing.types import Channel


class _LeavesUnlabelled:
    def assign_speakers(self, segments, *, audio=None, sample_rate=None):
        yield from segments


class _Engine:
    def transcribe(self, samples, *, sample_rate, language=None):
        from hearing.types import TimeSpan, TranscriptSegment

        yield TranscriptSegment(text="hi", span=TimeSpan(0, 500))


def test_speech_a_diarizer_leaves_unlabelled_keeps_its_side(tmp_path):
    import soundfile as sf

    path = tmp_path / "stereo.wav"
    sf.write(path, np.zeros((16_000, 2), dtype="float32"), 16_000)
    transcript = transcribe(path, engine=_Engine(), diarizer=_LeavesUnlabelled())
    sides = {s.channel: s.speaker for s in transcript.segments}
    assert sides == {Channel.MIC: "me", Channel.SYSTEM: "them"}


class _NoEngine:
    def transcribe(self, samples, *, sample_rate, language=None):
        raise AssertionError("speech-to-text ran before the configuration was checked")


@pytest.mark.parametrize(
    "options,error",
    [
        (dict(pipeline=lambda x: None, identify=lambda *a: {}), ValueError),
        (dict(identify="nosuchmodule_x:f"), ModuleNotFoundError),
        (dict(model="nosuch/model"), ValueError),
    ],
)
def test_a_bad_configuration_fails_before_transcription(tmp_path, options, error):
    import soundfile as sf

    path = tmp_path / "stereo.wav"
    sf.write(path, np.zeros((16_000, 2), dtype="float32"), 16_000)
    with pytest.raises(error):
        transcribe(path, engine=_NoEngine(), diarizer=PyannoteDiarizer(**options))


@pytest.mark.parametrize(
    "name", ["Me", "ME", "me ", "Them", "system", "Mixed", "SPK_S1"]
)
def test_a_name_that_reads_as_another_speaker_is_not_used(name):
    d = PyannoteDiarizer()
    assert d._speaker("S0", {"S0": {"label": name}}, clusters={"S0"}) == "spk_S0"


def test_a_short_prefix_keeps_real_names():
    d = PyannoteDiarizer(speaker_prefix="S")
    assert d._speaker("0", {"0": {"label": "Sam"}}, clusters={"0"}) == "Sam"
    assert d._speaker("0", {"0": {"label": "s0"}}, clusters={"0"}) == "S0"


def test_an_injected_diarizer_needs_no_known_model():
    PyannoteDiarizer(model="mine", diarizer=lambda *_, **__: []).check_config()
    PyannoteDiarizer(model="mine", pipeline=lambda _: None).check_config()


@pytest.mark.parametrize(
    "turns,speaker",
    [
        ([(0, 3, "A"), (3.4, 6.4, "A"), (6.4, 9.6, "B")], "spk_A"),  # 6 s against 3.2
        ([(0, 3, "A"), (3.4, 9.6, "B")], "spk_B"),
        ([(0, 4, "A"), (4, 8, "B")], "spk_A"),  # a tie: the first to talk
        ([(0, 4, "A"), (1, 4.3, "A"), (4.5, 9.6, "B")], "spk_B"),  # counted once
        ([(0, 9, "A"), (1, 2, "A"), (3, 8, "A"), (0, 9.5, "B")], "spk_B"),
        ([(9.7, 12, "B"), (20, 90, "A")], "spk_B"),  # none inside: the nearest
        ([(20, 90, "A")], None),
    ],
)
def test_a_segment_takes_the_speaker_who_talks_most_in_it(turns, speaker):
    from scribed.diarize import as_turns

    from hearing.types import TimeSpan, TranscriptSegment

    segment = TranscriptSegment("x", TimeSpan(0, 9_600), channel=Channel.SYSTEM)
    diarizer = PyannoteDiarizer(diarizer=lambda *_, **__: as_turns(turns))
    (labelled,) = diarizer.assign_speakers(
        [segment], audio=np.zeros(16_000, dtype="float32"), sample_rate=16_000
    )
    assert labelled.speaker == speaker
