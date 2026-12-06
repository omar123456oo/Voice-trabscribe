"""Tests for the DeepFilterNet3 ONNX noise-suppression module.

The real DeepFilterNet3 ONNX package is ~8 MB and is not available in CI, so these tests build
tiny synthetic stand-ins for its three graphs with `onnx.helper`. The stand-ins use the real
export's exact tensor names and shapes (inspected from `DeepFilterNet3_onnx.tar.gz`):

    enc.onnx      in  feat_erb [1,1,S,32], feat_spec [1,2,S,96]
                  out e0 [1,64,S,32], e1 [1,64,S,16], e2 [1,64,S,8], e3 [1,64,S,8],
                      emb [1,S,512], c0 [1,64,S,96], lsnr [1,S,1]
    erb_dec.onnx  in  emb, e3, e2, e1, e0          out m [1,1,S,32]
    df_dec.onnx   in  emb, c0                      out coefs [1,S,96,10]

Each stand-in ignores the feature values and emits a constant ERB gain `g` and a deep-filter
whose only non-zero tap is the "current frame" tap (also `g`). The whole pipeline therefore
reduces to `y = g * x` (before the attenuation-limit mix), which lets the tests check the STFT /
ISTFT round trip, resampling, frame alignment and deep-filter tap indexing exactly, without the
real model. Further stand-ins put a complex coefficient on a single (current, past or future) DF
tap, so the re/im layout, sign convention and tap-to-frame offset of the deep filter are checked
too. The feature extraction (`_erb_features`, `_unit_norm_features`, `_shift_lookahead`) never
reaches the stand-ins' outputs, so it has its own unit tests against hand-computed values.

`test_real_model_reduces_noise` runs against the real export when OVI_DEEPFILTERNET_DIR points
at an extracted `DeepFilterNet3_onnx.tar.gz` (enc.onnx, erb_dec.onnx, df_dec.onnx, config.ini).
"""

import os
from pathlib import Path

import numpy as np
import pytest

from app.enhancement import denoiser

onnx = pytest.importorskip("onnx")
from onnx import TensorProto, helper, numpy_helper  # noqa: E402

RATE = 16000

# Verbatim [df] / [deepfilternet] values from the real DeepFilterNet3 export's config.ini.
CONFIG_INI = """\
[df]
sr = 48000
fft_size = 960
hop_size = 480
nb_erb = 32
nb_df = 96
norm_tau = 1
lsnr_max = 35
lsnr_min = -15
min_nb_erb_freqs = 2
pad_mode = output
df_order = 5
df_lookahead = 2

[deepfilternet]
conv_lookahead = 2
"""


def _const(name: str, arr: np.ndarray):
    return helper.make_node("Constant", [], [name], value=numpy_helper.from_array(arr, name + "_v"))


def _save(path: Path, nodes, inputs, outputs, inits=()) -> None:
    graph = helper.make_graph(nodes, path.stem, inputs, outputs, initializer=list(inits))
    model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 14)])
    model.ir_version = 8
    onnx.checker.check_model(model)
    onnx.save(model, str(path))


def _vi(name: str, shape):
    return helper.make_tensor_value_info(name, TensorProto.FLOAT, shape)


def _write_fixture(model_dir: Path, gain: float, taps: np.ndarray | None = None) -> Path:
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / "config.ini").write_text(CONFIG_INI)
    ones64 = np.ones((1, 64, 1, 1), dtype=np.float32)

    def slice_last(src: str, dst: str, n: int):
        return [
            _const(dst + "_s", np.array([0], dtype=np.int64)),
            _const(dst + "_e", np.array([n], dtype=np.int64)),
            _const(dst + "_a", np.array([3], dtype=np.int64)),
            helper.make_node("Slice", [src, dst + "_s", dst + "_e", dst + "_a"], [dst]),
        ]

    enc_nodes = [
        _const("ones64", ones64),
        helper.make_node("Mul", ["feat_erb", "ones64"], ["e0"]),
        *slice_last("e0", "e1", 16),
        *slice_last("e0", "e2", 8),
        *slice_last("e0", "e3", 8),
        _const("sq_axes", np.array([1], dtype=np.int64)),
        helper.make_node("Squeeze", ["feat_erb", "sq_axes"], ["erb3"]),
        _const("reps", np.array([1, 1, 16], dtype=np.int64)),
        helper.make_node("Tile", ["erb3", "reps"], ["emb"]),
        _const("c_s", np.array([0], dtype=np.int64)),
        _const("c_e", np.array([1], dtype=np.int64)),
        _const("c_a", np.array([1], dtype=np.int64)),
        helper.make_node("Slice", ["feat_spec", "c_s", "c_e", "c_a"], ["spec_re"]),
        helper.make_node("Mul", ["spec_re", "ones64"], ["c0"]),
        helper.make_node("ReduceMean", ["emb"], ["lsnr"], axes=[2], keepdims=1),
    ]
    _save(
        model_dir / "enc.onnx",
        enc_nodes,
        [_vi("feat_erb", [1, 1, "S", 32]), _vi("feat_spec", [1, 2, "S", 96])],
        [
            _vi("e0", [1, 64, "S", 32]),
            _vi("e1", [1, 64, "S", 16]),
            _vi("e2", [1, 64, "S", 8]),
            _vi("e3", [1, 64, "S", 8]),
            _vi("emb", [1, "S", 512]),
            _vi("c0", [1, 64, "S", 96]),
            _vi("lsnr", [1, "S", 1]),
        ],
    )

    # m = 0 * mean_c(e0) + gain  -> [1, 1, S, 32]
    erb_nodes = [
        helper.make_node("ReduceMean", ["e0"], ["e0m"], axes=[1], keepdims=1),
        _const("zero", np.array(0.0, dtype=np.float32)),
        _const("g", np.array(gain, dtype=np.float32)),
        helper.make_node("Mul", ["e0m", "zero"], ["z"]),
        helper.make_node("Add", ["z", "g"], ["m"]),
    ]
    _save(
        model_dir / "erb_dec.onnx",
        erb_nodes,
        [
            _vi("emb", [1, "S", 512]),
            _vi("e3", [1, 64, "S", 8]),
            _vi("e2", [1, 64, "S", 8]),
            _vi("e1", [1, 64, "S", 16]),
            _vi("e0", [1, 64, "S", 32]),
        ],
        [_vi("m", [1, 1, "S", 32])],
    )

    # coefs [1, S, 96, 10], last axis = (df_order=5, re/im). By default only tap n=2 (the current
    # frame, since df_order - 1 - df_lookahead = 2 past frames precede it) is non-zero: real part
    # `gain`. Callers may pass their own 10 values (tap-major, re then im) instead.
    if taps is None:
        taps = np.zeros(10, dtype=np.float32)
        taps[2 * 2] = gain
    taps = np.asarray(taps, dtype=np.float32)
    df_nodes = [
        helper.make_node("ReduceMean", ["c0"], ["c0m"], axes=[1], keepdims=1),  # [1,1,S,96]
        helper.make_node("Transpose", ["c0m"], ["c0t"], perm=[0, 2, 3, 1]),  # [1,S,96,1]
        _const("zero", np.array(0.0, dtype=np.float32)),
        _const("taps", taps),
        helper.make_node("Mul", ["c0t", "zero"], ["z"]),
        helper.make_node("Add", ["z", "taps"], ["coefs"]),
    ]
    _save(
        model_dir / "df_dec.onnx",
        df_nodes,
        [_vi("emb", [1, "S", 512]), _vi("c0", [1, 64, "S", 96])],
        [_vi("coefs", [1, "S", 96, 10])],
    )
    return model_dir


@pytest.fixture(scope="module")
def deepfilternet_fixture_dir(tmp_path_factory) -> Path:
    """Stand-in model that halves the signal: ERB gain 0.5 and a 0.5 current-frame DF tap."""
    return _write_fixture(tmp_path_factory.mktemp("dfn_half"), gain=0.5)


@pytest.fixture(scope="module")
def identity_fixture_dir(tmp_path_factory) -> Path:
    """Stand-in model that passes the signal through unchanged (gain 1)."""
    return _write_fixture(tmp_path_factory.mktemp("dfn_identity"), gain=1.0)


def make_noisy_tone_fixture(seconds: float = 2.0, rate: int = RATE) -> np.ndarray:
    rng = np.random.default_rng(1234)
    t = np.arange(int(seconds * rate)) / rate
    tone = 0.3 * np.sin(2 * np.pi * 440.0 * t)
    noise = 0.1 * rng.standard_normal(t.shape)
    return (tone + noise).astype(np.float32)


def make_bandlimited_fixture(seconds: float, rate: int) -> np.ndarray:
    # Random-phase multi-tone up to 80% of Nyquist: the resampler's anti-alias filter (like any
    # real one) rolls off just below Nyquist, so pass-through checks use band-limited input.
    rng = np.random.default_rng(99)
    t = np.arange(int(seconds * rate)) / rate
    freqs = rng.uniform(60.0, 0.8 * rate / 2, size=40)
    x = sum(np.sin(2 * np.pi * f * t + rng.uniform(0, 2 * np.pi)) for f in freqs)
    return (0.3 * x / np.max(np.abs(x))).astype(np.float32)


def rms(x: np.ndarray) -> float:
    return float(np.sqrt(np.mean(np.square(x.astype(np.float64)))))


def test_enhance_reduces_noise_rms(deepfilternet_fixture_dir):
    # fixture: 2s of synthetic white noise + a 440Hz tone, sampled at 16kHz
    noisy = make_noisy_tone_fixture()
    clean = denoiser.enhance(noisy, 16000, "medium", deepfilternet_fixture_dir)
    assert clean.shape == noisy.shape
    assert clean.dtype == np.float32
    assert rms(clean) < rms(noisy)


def test_enhance_rejects_unknown_intensity(deepfilternet_fixture_dir):
    with pytest.raises(ValueError):
        denoiser.enhance(np.zeros(16000, dtype=np.float32), 16000, "ultra", deepfilternet_fixture_dir)


def test_atten_lim_table_is_verbatim():
    assert denoiser.ATTEN_LIM_DB == {"low": 12.0, "medium": 30.0, "high": 100.0}


@pytest.mark.parametrize("rate", [16000, 48000, 44100])
def test_identity_model_reconstructs_input(identity_fixture_dir, rate):
    # With a pass-through model, STFT -> ERB mask -> deep filter -> ISTFT (+ resampling to and
    # from the model's 48 kHz) must reproduce the input, sample-aligned.
    noisy = make_bandlimited_fixture(seconds=1.5, rate=rate)
    out = denoiser.enhance(noisy, rate, "high", identity_fixture_dir)
    assert out.shape == noisy.shape
    inner = slice(rate // 10, -rate // 10)  # resampler edges are zero-padded
    err = rms(out[inner] - noisy[inner]) / rms(noisy[inner])
    assert err < 0.02, err


def test_half_model_scales_by_half_at_high_intensity(deepfilternet_fixture_dir):
    # "high" = 100 dB limit -> the noisy mix-back is 1e-5, so the output is ~0.5 * input.
    noisy = make_noisy_tone_fixture(seconds=1.5, rate=48000)
    out = denoiser.enhance(noisy, 48000, "high", deepfilternet_fixture_dir)
    inner = slice(4800, -4800)
    np.testing.assert_allclose(out[inner], 0.5 * noisy[inner], atol=2e-3)


def test_lower_intensity_mixes_back_more_original(deepfilternet_fixture_dir):
    # Spectral mix y = lim * x + (1 - lim) * enh with lim = 10^(-atten_lim_db / 20) and enh = 0.5x.
    noisy = make_noisy_tone_fixture(seconds=1.5, rate=48000)
    inner = slice(4800, -4800)
    for level, db in denoiser.ATTEN_LIM_DB.items():
        lim = 10 ** (-db / 20)
        out = denoiser.enhance(noisy, 48000, level, deepfilternet_fixture_dir)
        expected = (lim + (1 - lim) * 0.5) * noisy
        np.testing.assert_allclose(out[inner], expected[inner], atol=2e-3, err_msg=level)


def test_long_input_is_processed_in_segments(identity_fixture_dir, monkeypatch):
    # Segment boundaries must not leave seams: force tiny segments and check reconstruction.
    monkeypatch.setattr(denoiser, "SEGMENT_SECONDS", 1.0)
    noisy = make_bandlimited_fixture(seconds=3.7, rate=RATE)
    out = denoiser.enhance(noisy, RATE, "high", identity_fixture_dir)
    assert out.shape == noisy.shape
    inner = slice(RATE // 10, -RATE // 10)
    assert rms(out[inner] - noisy[inner]) / rms(noisy[inner]) < 0.02


def test_empty_input_returns_empty(deepfilternet_fixture_dir):
    out = denoiser.enhance(np.zeros(0, dtype=np.float32), RATE, "low", deepfilternet_fixture_dir)
    assert out.shape == (0,)
    assert out.dtype == np.float32


def test_rejects_non_mono_input(deepfilternet_fixture_dir):
    with pytest.raises(ValueError):
        denoiser.enhance(np.zeros((2, 100), dtype=np.float32), RATE, "low", deepfilternet_fixture_dir)


def test_missing_model_file_raises(tmp_path):
    (tmp_path / "config.ini").write_text(CONFIG_INI)
    with pytest.raises(FileNotFoundError):
        denoiser.enhance(np.zeros(RATE, dtype=np.float32), RATE, "low", tmp_path)


def test_erb_widths_match_libdf_for_deepfilternet3():
    # libDF `erb_fb(48000, 960, 32, 2)`; widths must cover all 481 rfft bins.
    widths = denoiser._erb_widths(48000, 960, 32, 2)
    expected = [2] * 13 + [5, 5, 7, 7, 8, 10, 12, 13, 15, 18, 20, 24, 28, 31, 37, 42, 50, 56, 67]
    assert widths.tolist() == expected
    assert int(widths.sum()) == 481


def test_shift_lookahead_moves_frames_earlier_and_zero_fills():
    # DfNet.pad_feat: frame t takes the features of frame t + lookahead; the last frames are zero.
    feat = np.arange(10, dtype=np.float32).reshape(1, 1, 5, 2)
    out = denoiser._shift_lookahead(feat, 2)
    expected = np.array([[4, 5], [6, 7], [8, 9], [0, 0], [0, 0]], dtype=np.float32)
    np.testing.assert_array_equal(out[0, 0], expected)
    np.testing.assert_array_equal(denoiser._shift_lookahead(feat, 0), feat)
    np.testing.assert_array_equal(denoiser._shift_lookahead(feat, 5), np.zeros_like(feat))


def test_erb_features_hand_computed():
    # Two bands of widths [1, 2], alpha 0.5, initial mean state linspace(-60, -90, 2) = [-60, -90].
    #   t0: powers [100, 100, 100] -> band means [100, 100] -> 20 dB each.
    #       state = 0.5 * 20 + 0.5 * [-60, -90] = [-20, -35] -> (20 - state) / 40 = [1.0, 1.375]
    #   t1: powers [1, 0, 2] -> band means [1, 1] (mean, not sum) -> 0 dB each.
    #       state = 0.5 * 0 + 0.5 * [-20, -35] = [-10, -17.5] -> (0 - state) / 40 = [0.25, 0.4375]
    spec = np.array([[10 + 0j, 10j, 10 + 0j], [1 + 0j, 0j, np.sqrt(2) * 1j]], dtype=np.complex64)
    out = denoiser._erb_features(spec, np.array([1, 2]), 0.5)
    np.testing.assert_allclose(out, [[1.0, 1.375], [0.25, 0.4375]], atol=1e-5)


def test_unit_norm_features_hand_computed():
    # alpha 0.5, initial state linspace(0.001, 0.0001, 2) = [0.001, 0.0001]; state tracks |X|.
    #   t0: |X| = [5, 1] -> state = [2.5005, 0.50005];  out = X / sqrt(state)
    #   t1: |X| = [0, 2] -> state = [1.25025, 1.250025]; out = X / sqrt(state)
    spec = np.array([[3 + 4j, 1j], [0j, -2 + 0j]], dtype=np.complex64)
    out = denoiser._unit_norm_features(spec, 0.5)
    expected = np.array(
        [
            [(3 + 4j) / np.sqrt(2.5005), 1j / np.sqrt(0.50005)],
            [0j, -2 / np.sqrt(1.250025)],
        ]
    )
    assert out.dtype == np.complex64
    np.testing.assert_allclose(out, expected, rtol=1e-5, atol=1e-7)


def test_graph_run_rejects_missing_output_name(identity_fixture_dir):
    import onnxruntime as ort

    sess = ort.InferenceSession(str(identity_fixture_dir / "erb_dec.onnx"), providers=["CPUExecutionProvider"])
    feeds = {
        "emb": np.zeros((1, 3, 512), np.float32),
        "e3": np.zeros((1, 64, 3, 8), np.float32),
        "e2": np.zeros((1, 64, 3, 8), np.float32),
        "e1": np.zeros((1, 64, 3, 16), np.float32),
        "e0": np.zeros((1, 64, 3, 32), np.float32),
    }
    assert set(denoiser._Graphs._run(sess, feeds, "m")) == {"m"}
    with pytest.raises(ValueError, match="no output 'coefs'"):
        denoiser._Graphs._run(sess, feeds, "coefs")


# (DF tap index n, complex coefficient). Tap n multiplies spectrum frame t + n - 2, i.e. it shifts
# the low band by (n - 2) hops: n=1 delays by one hop, n=3 advances by one hop.
@pytest.mark.parametrize(
    ("tap", "coef"),
    [(2, 1j), (2, 0.6 - 0.8j), (1, -0.5 + 0.5j), (3, 0.8 + 0.6j)],
)
def test_complex_df_tap_rotates_and_shifts_low_band(tmp_path, tap, coef):
    # Low band (bins < nb_df = 96, i.e. < 4.8 kHz at 48 kHz) goes through the deep filter only,
    # so a single complex tap c on frame offset d = tap - 2 must give, per tone cos(w t + phi),
    #     |c| * cos(w (t + d * hop / sr) + phi + arg(c)).
    # A conjugated coefficient (wrong imaginary sign), a re/im layout swap or an off-by-one tap
    # index all produce a clearly different waveform.
    taps = np.zeros(10, dtype=np.float32)
    taps[2 * tap] = coef.real
    taps[2 * tap + 1] = coef.imag
    model_dir = _write_fixture(tmp_path / "dfn_complex", gain=1.0, taps=taps)

    sr, hop = 48000, 480
    rng = np.random.default_rng(5)
    t = np.arange(int(1.5 * sr)) / sr
    freqs = rng.uniform(150.0, 3500.0, size=12)
    phases = rng.uniform(0, 2 * np.pi, size=12)
    shift = (tap - 2) * hop / sr
    tones = list(zip(freqs, phases, strict=True))
    x = sum(np.cos(2 * np.pi * f * t + ph) for f, ph in tones)
    y = sum(abs(coef) * np.cos(2 * np.pi * f * (t + shift) + ph + np.angle(coef)) for f, ph in tones)
    scale = 0.3 / np.max(np.abs(x))
    noisy = (scale * x).astype(np.float32)
    expected = scale * y

    out = denoiser.enhance(noisy, sr, "high", model_dir)
    inner = slice(4800, -4800)
    err = rms(out[inner] - expected[inner]) / rms(expected[inner])
    assert err < 0.01, err


@pytest.mark.skipif(not os.environ.get("OVI_DEEPFILTERNET_DIR"), reason="real DeepFilterNet3 export not available")
def test_real_model_reduces_noise():
    model_dir = Path(os.environ["OVI_DEEPFILTERNET_DIR"])
    rng = np.random.default_rng(7)
    t = np.arange(4 * RATE) / RATE
    # Harmonic, amplitude-modulated "voiced" signal in 1 s..3 s, stationary white noise throughout.
    voiced = sum(np.sin(2 * np.pi * 150 * k * t) / k for k in range(1, 12)) * (0.5 + 0.5 * np.sin(2 * np.pi * 3 * t))
    voiced = 0.2 * voiced / np.max(np.abs(voiced))
    voiced[:RATE] = 0
    voiced[3 * RATE :] = 0
    noisy = (voiced + 0.05 * rng.standard_normal(t.shape)).astype(np.float32)
    noise_only = slice(int(0.3 * RATE), int(0.9 * RATE))
    voiced_region = slice(RATE + 2000, 3 * RATE - 2000)
    for level, limit_db in denoiser.ATTEN_LIM_DB.items():
        out = denoiser.enhance(noisy, RATE, level, model_dir)
        assert out.shape == noisy.shape and out.dtype == np.float32
        assert np.all(np.isfinite(out))
        # In a noise-only stretch the model suppresses (almost) everything, so the output level
        # is set by the atten_lim_db mix-back: about -12 / -30 dB, and far lower for "high".
        atten_db = 20 * np.log10(rms(out[noise_only]) / rms(noisy[noise_only]))
        assert atten_db < -min(limit_db, 50.0) + 3.0, (level, atten_db)
        if limit_db < 50:
            assert atten_db > -limit_db - 3.0, (level, atten_db)
        # The voiced component survives, sample-aligned, with less residual noise than the input.
        assert np.corrcoef(out[voiced_region], voiced[voiced_region])[0, 1] > 0.9, level
        assert rms(out[voiced_region] - voiced[voiced_region]) < rms(noisy[voiced_region] - voiced[voiced_region])
