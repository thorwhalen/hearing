"""Tests for channel handling (capture) and the channel-trick diarizer."""

import pytest
import numpy as np

from hearing.capture import resample, rms_energy, split_channels, to_mono
from hearing.diarize import ChannelTrickDiarizer
from hearing.types import ME, THEM, Channel, TimeSpan, TranscriptSegment


def test_split_channels_stereo_to_mic_and_system():
    n = 100
    stereo = np.zeros((n, 2), dtype="float32")
    stereo[:, 0] = 0.5  # mic
    stereo[:, 1] = 0.1  # system
    chans = split_channels(stereo, mic_channels=(0,), system_channels=(1,))
    assert set(chans) == {Channel.MIC, Channel.SYSTEM}
    assert np.allclose(chans[Channel.MIC], 0.5)
    assert np.allclose(chans[Channel.SYSTEM], 0.1)


def test_split_channels_mono_is_mixed():
    mono = np.ones((50,), dtype="float32")
    chans = split_channels(mono)
    assert set(chans) == {Channel.MIXED}


def test_to_mono_averages_columns():
    data = np.array([[0.0, 1.0], [1.0, 1.0]], dtype="float32")
    assert np.allclose(to_mono(data), [0.5, 1.0])


def test_resample_changes_length_proportionally():
    sr_in, sr_out = 8000, 16000
    x = np.sin(np.linspace(0, 6.28, sr_in)).astype("float32")
    y = resample(x, sr_in, sr_out)
    assert abs(len(y) - 2 * len(x)) <= 2  # ~doubled


def test_rms_energy_zero_for_silence():
    assert rms_energy(np.zeros(10, dtype="float32")) == 0.0
    assert rms_energy(np.ones(10, dtype="float32")) > 0


def test_channel_trick_labels_me_and_them():
    segs = [
        TranscriptSegment("hi", TimeSpan(0, 1000), Channel.MIC),
        TranscriptSegment("hello", TimeSpan(1000, 2000), Channel.SYSTEM),
        TranscriptSegment("?", TimeSpan(2000, 3000), Channel.MIXED),
    ]
    out = list(ChannelTrickDiarizer().assign_speakers(segs))
    assert out[0].speaker == ME
    assert out[1].speaker == THEM
    assert out[2].speaker is None  # MIXED: nothing to infer


def test_channel_trick_preserves_existing_speaker():
    seg = TranscriptSegment("x", TimeSpan(0, 1), Channel.SYSTEM, speaker="Alice")
    out = list(ChannelTrickDiarizer().assign_speakers([seg]))
    assert out[0].speaker == "Alice"


# --- PyannoteDiarizer against a fake pipeline (#4): no model, no token -------------------


class _FakeAnnotation:
    def __init__(self, tracks):
        self._tracks = tracks

    def itertracks(self, yield_label=False):
        for start, end, label in self._tracks:
            yield _Turn(start, end), None, label


class _Turn:
    def __init__(self, start, end):
        self.start, self.end = start, end


def _seg(text, start, end, channel):
    from hearing.types import TimeSpan, TranscriptSegment

    return TranscriptSegment(text, TimeSpan(start, end), channel=channel)


def test_pyannote_diarizes_system_only_and_keeps_mic_as_me():
    import numpy as np

    from hearing.diarize import PyannoteDiarizer
    from hearing.types import Channel

    calls = []

    def pipeline(inp):
        calls.append(inp["sample_rate"])
        return _FakeAnnotation([(0.0, 1.0, "A"), (1.0, 2.0, "B")])

    segs = [
        _seg("hi", 0, 900, Channel.SYSTEM),
        _seg("me", 900, 1000, Channel.MIC),
        _seg("yo", 1100, 1900, Channel.SYSTEM),
    ]
    out = list(
        PyannoteDiarizer(pipeline=pipeline).assign_speakers(
            segs, audio=np.zeros(16000, dtype=np.float32), sample_rate=16000
        )
    )
    assert [s.speaker for s in out] == ["spk_A", "me", "spk_B"]
    assert calls == [16000]


def test_pyannote_skips_the_model_when_only_the_mic_spoke():
    import numpy as np

    from hearing.diarize import PyannoteDiarizer
    from hearing.types import Channel

    def boom(inp):  # pragma: no cover - must not run
        raise AssertionError("pipeline ran with nothing to diarize")

    out = list(
        PyannoteDiarizer(pipeline=boom).assign_speakers(
            [_seg("me", 0, 500, Channel.MIC)], audio=np.zeros(8), sample_rate=16000
        )
    )
    assert out[0].speaker == "me"


def test_pyannote_without_audio_falls_back_to_channel_trick():
    from hearing.diarize import PyannoteDiarizer
    from hearing.types import Channel

    out = list(PyannoteDiarizer().assign_speakers([_seg("x", 0, 10, Channel.SYSTEM)]))
    assert out[0].speaker == "them"


def test_pyannote_defaults_to_scribeds_isolated_runner_with_the_sample_rate(monkeypatch):
    import numpy as np
    import scribed.diarize as sd

    from hearing.diarize import PyannoteDiarizer
    from hearing.types import Channel

    seen = {}

    def diarizer(wav_path, **options):
        seen["wav"] = wav_path
        return [sd.Turn(0.0, 1.0, "S0"), sd.Turn(1.0, 2.0, "S1")]

    real = sd.mono_16k_wav

    def spy(audio, *, sample_rate=None):
        seen["rate"] = sample_rate
        return real(audio, sample_rate=sample_rate)

    monkeypatch.setattr(sd, "mono_16k_wav", spy)
    segs = [_seg("hi", 0, 900, Channel.SYSTEM), _seg("yo", 1100, 1900, Channel.SYSTEM)]
    out = list(
        PyannoteDiarizer(diarizer=diarizer).assign_speakers(
            segs, audio=np.zeros(8000, dtype=np.float32), sample_rate=8000
        )
    )
    assert [s.speaker for s in out] == ["spk_S0", "spk_S1"]
    assert seen["rate"] == 8000  # a channel at another rate is not misread


def test_pyannote_builds_scribeds_runner_for_its_model_when_none_is_given(monkeypatch):
    import numpy as np
    import scribed.diarize as sd

    from hearing.diarize import PyannoteDiarizer
    from hearing.types import Channel

    asked = []
    monkeypatch.setattr(sd, "pyannote_diarizer", lambda **kw: asked.append(kw) or (lambda p, **o: []))
    list(
        PyannoteDiarizer(model="pyannote/speaker-diarization-community-1").assign_speakers(
            [_seg("x", 0, 500, Channel.SYSTEM)], audio=np.zeros(1600, dtype=np.float32), sample_rate=16000
        )
    )
    assert asked == [{"model": "pyannote/speaker-diarization-community-1"}]


def test_the_hf_token_is_scoped_to_the_call_and_the_old_env_name_still_works(monkeypatch):
    import os

    from hearing.diarize import _hf_token_env

    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HUGGINGFACE_TOKEN", raising=False)
    with _hf_token_env("abc"):
        assert os.environ["HF_TOKEN"] == "abc"
    assert "HF_TOKEN" not in os.environ
    monkeypatch.setenv("HF_TOKEN", "mine")
    with _hf_token_env("other"):
        assert os.environ["HF_TOKEN"] == "other"
    assert os.environ["HF_TOKEN"] == "mine"
    monkeypatch.setenv("HUGGINGFACE_TOKEN", "old-name")
    with _hf_token_env(None):
        assert os.environ["HF_TOKEN"] == "old-name"
    assert os.environ["HF_TOKEN"] == "mine"


def test_the_hf_token_is_not_in_the_repr():
    from hearing.diarize import PyannoteDiarizer

    assert "hf_secret" not in repr(PyannoteDiarizer(hf_token="hf_secret"))


def test_overlapping_token_swaps_leave_the_environment_as_it_was(monkeypatch):
    import os
    import threading

    from hearing.diarize import _hf_token_env

    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("HUGGINGFACE_TOKEN", raising=False)
    first_in, second_in, first_out = (threading.Event() for _ in range(3))

    def first():
        with _hf_token_env("one"):
            first_in.set()
            second_in.wait(0.2)  # times out: the second is held back
        first_out.set()

    def second():
        first_in.wait(5)
        with _hf_token_env("two"):
            second_in.set()
            first_out.wait(5)

    threads = [threading.Thread(target=f, daemon=True) for f in (first, second)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=5)
    assert not any(t.is_alive() for t in threads)
    assert "HF_TOKEN" not in os.environ


def test_token_swaps_nest_in_one_thread(monkeypatch):
    import os
    import threading

    from hearing.diarize import _hf_token_env

    monkeypatch.delenv("HF_TOKEN", raising=False)
    seen = []

    def nested():
        with _hf_token_env("outer"):
            with _hf_token_env("inner"):
                seen.append(os.environ["HF_TOKEN"])
            seen.append(os.environ["HF_TOKEN"])

    thread = threading.Thread(target=nested, daemon=True)  # a deadlock fails, not hangs
    thread.start()
    thread.join(timeout=5)
    assert seen == ["inner", "outer"] and "HF_TOKEN" not in os.environ


def test_identify_with_an_injected_pipeline_is_refused():
    import numpy as np

    from hearing.diarize import PyannoteDiarizer
    from hearing.types import Channel

    diarizer = PyannoteDiarizer(pipeline=lambda _: None, identify=lambda *_: {})
    with pytest.raises(ValueError, match="identify"):
        list(
            diarizer.assign_speakers(
                [_seg("x", 0, 500, Channel.SYSTEM)],
                audio=np.zeros(8000, dtype=np.float32),
                sample_rate=8000,
            )
        )


def test_the_shutdown_hook_names_a_function_scribed_has():
    from scribed.diarize import close_diarizers

    assert callable(close_diarizers)


def test_the_scribed_path_hands_over_a_16k_mono_wav_and_a_missed_turn_stays_unlabelled():
    import numpy as np
    import soundfile as sf

    from hearing.diarize import PyannoteDiarizer
    from hearing.types import Channel

    seen = {}

    def diarizer(wav_path, **options):
        data, rate = sf.read(wav_path)
        seen["shape"], seen["rate"] = data.shape, rate
        return []

    out = list(
        PyannoteDiarizer(diarizer=diarizer).assign_speakers(
            [_seg("x", 0, 500, Channel.SYSTEM)], audio=np.zeros(8000, dtype=np.float32), sample_rate=8000
        )
    )
    assert seen["rate"] == 16000 and len(seen["shape"]) == 1  # resampled, mono
    assert out[0].speaker is None  # no turn covers it: left for the caller


@pytest.mark.parametrize(
    "name, shown, labels",
    [
        ("Ada", "Ada", {}),
        ("me", "spk_S0", {}),
        ("me", "spk_S0", {"me_label": "host"}),
        ("host", "spk_S0", {"me_label": "host"}),
        ("Ada", "Ada", {"speaker_prefix": ""}),
        ("S1", "S0", {"speaker_prefix": ""}),
        ("them", "spk_S0", {}),
        ("spk_S1", "spk_S0", {}),
    ],
)
def test_identify_names_matched_voices_and_leaves_the_rest(
    name, shown, labels, monkeypatch
):
    import os

    import numpy as np
    from scribed.diarize import as_turns

    from hearing.diarize import PyannoteDiarizer
    from hearing.types import Channel

    monkeypatch.delenv("HF_TOKEN", raising=False)
    seen = {}

    def diarizer(wav, **_):
        seen["diarized"], seen["token"] = wav, os.environ.get("HF_TOKEN")
        return as_turns([(0.0, 0.5, "S0"), (0.5, 1.0, "S1")])

    def identify(wav_path, turns):
        assert wav_path == seen["diarized"] and os.path.exists(wav_path)
        assert "HF_TOKEN" not in os.environ  # not handed to third-party code
        return {turns[0].cluster: {"label": name}}

    out = list(
        PyannoteDiarizer(
            diarizer=diarizer, identify=identify, hf_token="tok", **labels
        ).assign_speakers(
            [_seg("a", 0, 500, Channel.SYSTEM), _seg("b", 500, 1000, Channel.SYSTEM)],
            audio=np.zeros(16000, dtype=np.float32),
            sample_rate=16000,
        )
    )
    unnamed = f"{labels.get('speaker_prefix', 'spk_')}S1"
    assert [s.speaker for s in out] == [shown, unnamed]
    assert seen["token"] == "tok"


@pytest.mark.parametrize("nearest_s, gap_label", [(None, "spk_A"), (0.1, None)])
def test_a_segment_just_outside_every_turn_takes_the_nearest_one(nearest_s, gap_label):
    import numpy as np
    from scribed.diarize import as_turns

    from hearing.diarize import PyannoteDiarizer
    from hearing.types import Channel

    diarizer = PyannoteDiarizer(
        diarizer=lambda *_, **__: as_turns([(0.0, 1.0, "A")]), nearest_s=nearest_s
    )
    out = list(
        diarizer.assign_speakers(
            [
                _seg("near", 1500, 1800, Channel.SYSTEM),
                _seg("far", 5000, 6000, Channel.SYSTEM),
            ],
            audio=np.zeros(16000, dtype=np.float32),
            sample_rate=16000,
        )
    )
    assert [s.speaker for s in out] == [gap_label, None]


def test_a_turn_exactly_at_the_limit_is_taken():
    import numpy as np
    from scribed.diarize import as_turns

    from hearing.diarize import PyannoteDiarizer
    from hearing.types import Channel

    # end = 1994 ms: in float seconds the 1000 ms gap came out above 1.0
    diarizer = PyannoteDiarizer(diarizer=lambda *_, **__: as_turns([(2.994, 4.0, "A")]))
    (out,) = diarizer.assign_speakers(
        [_seg("x", 1500, 1994, Channel.SYSTEM)],
        audio=np.zeros(16000, dtype=np.float32),
        sample_rate=16000,
    )
    assert out.speaker == "spk_A"
