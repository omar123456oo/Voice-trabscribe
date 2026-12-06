"""Offline noise suppression with DeepFilterNet3, run as three ONNX graphs (no PyTorch).

`model_dir` holds the contents of upstream's `DeepFilterNet3_onnx.tar.gz`: `enc.onnx`,
`erb_dec.onnx`, `df_dec.onnx` and `config.ini`.

This is a NumPy port of the reference inference path in `Rikorose/DeepFilterNet`:

* `DeepFilterNet/df/enhance.py` -- `enhance()` and `df_features()` (padding, feature extraction,
  `atten_lim_db` mixing, delay compensation).
* `DeepFilterNet/df/deepfilternet3.py` -- `DfNet.forward()` (feature look-ahead shift
  `pad_feat`, ERB mask stage, deep-filter stage on the lowest `nb_df` bins, upper bins taken
  from the masked spectrum) and `DfOutputReshapeMF` (coefficient layout).
* `DeepFilterNet/df/multiframe.py` -- `DF.forward()` / `df()` (complex multi-frame filter with
  `df_order` taps and `df_lookahead` future frames).
* `DeepFilterNet/df/modules.py` -- `erb_fb()` / `Mask` (ERB gain -> per-bin gain).
* `DeepFilterNet/df/utils.py` -- `get_norm_alpha()`.
* `libDF/src/lib.rs` + `libDF/src/transforms.rs` (the Rust `libdf` the Python code calls into) --
  `erb_fb()` band widths, the Vorbis-window STFT `frame_analysis()` / `frame_synthesis()` and its
  `wnorm` scaling, `compute_band_corr()` + `erb()` (ERB power in dB), `band_mean_norm_erb()` /
  `erb_norm()` and `band_unit_norm()` / `unit_norm()` (exponential feature normalization) with
  their `MEAN_NORM_INIT` / `UNIT_NORM_INIT` initial states.
* `DeepFilterNet/df/scripts/export.py` -- how the three graphs were cut out of `DfNet`: the
  encoder takes `feat_spec` with re/im on the channel axis, and `pad_feat`, the mask
  application, `df_out_transform` and the deep filter itself are *not* inside the graphs, so
  they are implemented here.

Additions this port makes over upstream's `enhance()`:

* Resampling to/from the model rate (48 kHz) -- upstream's `enhance_file()` resamples too.
* Long inputs are processed in overlapping segments (with warm-up context and a short
  crossfade) so memory stays bounded; upstream processes a whole file in one pass.
"""

import configparser
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, get_args

import numpy as np

IntensityLevel = Literal["low", "medium", "high"]

# DeepFilterNet's own `atten_lim_db` (`df.enhance.enhance(..., atten_lim_db=...)`): the maximum
# noise attenuation in dB. The enhanced spectrum is mixed with the noisy one as
# `noisy * lim + enhanced * (1 - lim)`, `lim = 10 ** (-atten_lim_db / 20)`. "low" keeps more of
# the original ambience; "high" suppresses as much as the model allows.
ATTEN_LIM_DB: dict[IntensityLevel, float] = {"low": 12.0, "medium": 30.0, "high": 100.0}

MODEL_FILES = ("enc.onnx", "erb_dec.onnx", "df_dec.onnx", "config.ini")

# libDF `MEAN_NORM_INIT` / `UNIT_NORM_INIT`: linspace endpoints of the initial normalization states.
_MEAN_NORM_INIT = (-60.0, -90.0)
_UNIT_NORM_INIT = (0.001, 0.0001)

# Segmenting of long inputs (at the caller's sample rate). Each segment is processed with
# `CONTEXT_PRE_SECONDS` of preceding audio (to warm up the feature normalization -- its time
# constant is `norm_tau` = 1 s -- and the GRUs) and `CONTEXT_POST_SECONDS` of following audio
# (look-ahead), which are then discarded. Adjacent segments are crossfaded over
# `CROSSFADE_SECONDS` to hide the GRU state reset.
SEGMENT_SECONDS = 60.0
CONTEXT_PRE_SECONDS = 2.0
CONTEXT_POST_SECONDS = 0.5
CROSSFADE_SECONDS = 0.05

# Windowed-sinc resampler: zero crossings per side, Kaiser beta, and pass-band rolloff.
_RESAMPLE_ZERO_CROSSINGS = 32
_RESAMPLE_KAISER_BETA = 8.0
_RESAMPLE_ROLLOFF = 0.97
_RESAMPLE_CHUNK = 16384


@dataclass(frozen=True)
class _DfParams:
    sr: int
    fft_size: int
    hop_size: int
    nb_erb: int
    nb_df: int
    norm_tau: float
    min_nb_erb_freqs: int
    df_order: int
    df_lookahead: int
    conv_lookahead: int


def _read_params(config_path: Path) -> _DfParams:
    cfg = configparser.ConfigParser()
    cfg.read(config_path)

    def get(key: str) -> str:
        # Same lookup as libDF tract.rs: `[df]` first, then the model section.
        for section in ("df", "deepfilternet"):
            if cfg.has_option(section, key):
                return cfg.get(section, key)
        raise ValueError(f"DeepFilterNet config.ini is missing '{key}'")

    return _DfParams(
        sr=int(get("sr")),
        fft_size=int(get("fft_size")),
        hop_size=int(get("hop_size")),
        nb_erb=int(get("nb_erb")),
        nb_df=int(get("nb_df")),
        norm_tau=float(get("norm_tau")),
        min_nb_erb_freqs=int(get("min_nb_erb_freqs")),
        df_order=int(get("df_order")),
        df_lookahead=int(get("df_lookahead")),
        conv_lookahead=int(get("conv_lookahead")),
    )


def _norm_alpha(sr: int, hop_size: int, tau: float) -> float:
    """df.utils.get_norm_alpha: exp(-hop/sr/tau), rounded to the fewest decimals that keep it < 1."""
    a_ = math.exp(-(hop_size / sr) / tau)
    precision = 3
    a = 1.0
    while a >= 1.0:
        a = round(a_, precision)
        precision += 1
    return a


def _erb_widths(sr: int, fft_size: int, nb_bands: int, min_nb_freqs: int) -> np.ndarray:
    """libDF `erb_fb`: number of rfft bins in each ERB band (sums to fft_size // 2 + 1)."""
    f32 = np.float32

    def freq2erb(freq_hz):
        return f32(9.265) * np.log1p(f32(freq_hz) / (f32(24.7) * f32(9.265)))

    def erb2freq(n_erb):
        return f32(24.7) * f32(9.265) * (np.exp(f32(n_erb) / f32(9.265)) - f32(1.0))

    nyq_freq = sr // 2
    freq_width = f32(sr) / f32(fft_size)
    erb_low = freq2erb(0.0)
    erb_high = freq2erb(nyq_freq)
    step = (erb_high - erb_low) / f32(nb_bands)
    widths = [0] * nb_bands
    prev_freq = 0
    freq_over = 0
    for i in range(1, nb_bands + 1):
        f = erb2freq(erb_low + f32(i) * step)
        fb = int(math.floor(float(f / freq_width) + 0.5))  # Rust f32::round (half away from zero; f > 0)
        nb_freqs = fb - prev_freq - freq_over
        if nb_freqs < min_nb_freqs:
            freq_over = min_nb_freqs - nb_freqs
            nb_freqs = min_nb_freqs
        else:
            freq_over = 0
        widths[i - 1] = nb_freqs
        prev_freq = fb
    widths[-1] += 1
    too_large = sum(widths) - (fft_size // 2 + 1)
    if too_large > 0:
        widths[-1] -= too_large
    return np.asarray(widths, dtype=np.int64)


def _vorbis_window(fft_size: int) -> np.ndarray:
    """libDF DFState::new window: sin(pi/2 * sin^2(pi/2 * (i + 0.5) / (N/2)))."""
    i = np.arange(fft_size, dtype=np.float64)
    s = np.sin(0.5 * np.pi * (i + 0.5) / (fft_size // 2))
    return np.sin(0.5 * np.pi * s * s).astype(np.float32)


def _analysis(audio: np.ndarray, p: _DfParams, window: np.ndarray) -> np.ndarray:
    """libDF frame_analysis over every hop: [T, F] complex64 with T = len(audio) // hop.

    Each frame is the previous `fft_size - hop` samples (zeros before the start) plus the
    current hop, windowed, FFT'd, and scaled by `wnorm = 2 * hop / fft_size**2`.
    """
    n_fft, hop = p.fft_size, p.hop_size
    n_frames = len(audio) // hop
    padded = np.concatenate([np.zeros(n_fft - hop, dtype=np.float32), audio])
    idx = np.arange(n_frames)[:, None] * hop + np.arange(n_fft)[None, :]
    frames = padded[idx] * window
    wnorm = 1.0 / (n_fft**2 / (2 * hop))
    return (np.fft.rfft(frames, axis=1) * wnorm).astype(np.complex64)


def _synthesis(spec: np.ndarray, p: _DfParams, window: np.ndarray) -> np.ndarray:
    """libDF frame_synthesis over every frame: unnormalized inverse FFT, window, overlap-add."""
    n_fft, hop = p.fft_size, p.hop_size
    n_frames = spec.shape[0]
    # realfft's inverse is unnormalized; numpy's irfft divides by n_fft.
    y = (np.fft.irfft(spec, n=n_fft, axis=1) * n_fft * window).astype(np.float32)
    k = n_fft // hop
    blocks = np.zeros((n_frames + k - 1, hop), dtype=np.float32)
    yb = y.reshape(n_frames, k, hop)
    for j in range(k):
        blocks[j : j + n_frames] += yb[:, j]
    return blocks[:n_frames].reshape(-1)


def _erb_features(spec: np.ndarray, widths: np.ndarray, alpha: float) -> np.ndarray:
    """libdf `erb(spec, erb_fb)` (band-mean power in dB) followed by `erb_norm(..., alpha)`."""
    power = (spec.real.astype(np.float32) ** 2 + spec.imag.astype(np.float32) ** 2).astype(np.float32)
    starts = np.concatenate([[0], np.cumsum(widths)[:-1]])
    band = np.add.reduceat(power, starts, axis=1) / widths.astype(np.float32)
    feat = (np.log10(band + np.float32(1e-10)) * np.float32(10.0)).astype(np.float32)
    state = np.linspace(_MEAN_NORM_INIT[0], _MEAN_NORM_INIT[1], len(widths)).astype(np.float32)
    a, one_minus_a = np.float32(alpha), np.float32(1.0 - alpha)
    out = np.empty_like(feat)
    for t in range(feat.shape[0]):
        state = feat[t] * one_minus_a + state * a
        out[t] = (feat[t] - state) / np.float32(40.0)
    return out


def _unit_norm_features(spec_df: np.ndarray, alpha: float) -> np.ndarray:
    """libdf `unit_norm(spec[..., :nb_df], alpha)`: divide by sqrt of an EMA of |X|."""
    mag = np.abs(spec_df).astype(np.float32)
    state = np.linspace(_UNIT_NORM_INIT[0], _UNIT_NORM_INIT[1], spec_df.shape[1]).astype(np.float32)
    a, one_minus_a = np.float32(alpha), np.float32(1.0 - alpha)
    out = np.empty_like(spec_df)
    for t in range(spec_df.shape[0]):
        state = mag[t] * one_minus_a + state * a
        out[t] = spec_df[t] / np.sqrt(state)
    return out


def _shift_lookahead(feat: np.ndarray, lookahead: int) -> np.ndarray:
    """DfNet.pad_feat = ConstantPad2d((0, 0, -lookahead, lookahead)) on the time axis (axis 2)."""
    if lookahead <= 0:
        return feat
    out = np.zeros_like(feat)
    n = feat.shape[2]
    if n > lookahead:
        out[:, :, : n - lookahead] = feat[:, :, lookahead:]
    return out


class _Graphs:
    def __init__(self, model_dir: Path):
        import onnxruntime as ort  # deferred: heavy import, only needed when denoising runs

        opts = ort.SessionOptions()
        providers = ["CPUExecutionProvider"]
        self.enc = ort.InferenceSession(str(model_dir / "enc.onnx"), opts, providers=providers)
        self.erb_dec = ort.InferenceSession(str(model_dir / "erb_dec.onnx"), opts, providers=providers)
        self.df_dec = ort.InferenceSession(str(model_dir / "df_dec.onnx"), opts, providers=providers)
        enc_inputs = {i.name for i in self.enc.get_inputs()}
        if not {"feat_erb", "feat_spec"} <= enc_inputs:
            raise ValueError(f"enc.onnx inputs {sorted(enc_inputs)} are not DeepFilterNet's feat_erb/feat_spec")

    @staticmethod
    def _run(sess, available: dict[str, np.ndarray], wanted: str | None = None) -> dict[str, np.ndarray]:
        # Inputs are matched by the names the session itself reports, so the graph decides what
        # it consumes (upstream export.py names: enc -> e0..e3, emb, c0, lsnr).
        feeds = {}
        for inp in sess.get_inputs():
            if inp.name not in available:
                raise ValueError(f"DeepFilterNet graph input '{inp.name}' has no matching upstream tensor")
            feeds[inp.name] = np.ascontiguousarray(available[inp.name], dtype=np.float32)
        names = [o.name for o in sess.get_outputs()]
        if wanted is not None:
            if wanted not in names:
                raise ValueError(f"DeepFilterNet graph has no output '{wanted}' (outputs: {names})")
            names = [wanted]
        return dict(zip(names, sess.run(names, feeds), strict=True))


def _enhance_model_rate(audio: np.ndarray, p: _DfParams, graphs: _Graphs, atten_lim_db: float) -> np.ndarray:
    """df.enhance.enhance() + DfNet.forward() for mono `audio` at the model's sample rate."""
    orig_len = len(audio)
    window = _vorbis_window(p.fft_size)
    widths = _erb_widths(p.sr, p.fft_size, p.nb_erb, p.min_nb_erb_freqs)
    alpha = _norm_alpha(p.sr, p.hop_size, p.norm_tau)

    # Pad to compensate for the STFT/ISTFT delay (enhance(pad=True)).
    padded = np.concatenate([audio, np.zeros(p.fft_size, dtype=np.float32)])
    spec = _analysis(padded, p, window)  # [T, F]
    n_frames = spec.shape[0]

    # df_features(): feat_erb [1, 1, T, E]; feat_spec [1, 2, T, nb_df] (re/im on the channel axis,
    # as export.py feeds enc.onnx).
    feat_erb = _erb_features(spec, widths, alpha)[None, None]
    cplx = _unit_norm_features(spec[:, : p.nb_df], alpha)
    feat_spec = np.stack([cplx.real, cplx.imag]).astype(np.float32)[None]

    # DfNet.forward(): pad_feat shifts features by conv_lookahead before the encoder.
    feat_erb = _shift_lookahead(feat_erb, p.conv_lookahead)
    feat_spec = _shift_lookahead(feat_spec, p.conv_lookahead)
    enc_out = graphs._run(graphs.enc, {"feat_erb": feat_erb, "feat_spec": feat_spec})

    # Stage 1: ERB gains, expanded to every bin of their band (Mask with the 0/1 inverse ERB fb).
    m = graphs._run(graphs.erb_dec, enc_out, "m")
    gains = next(iter(m.values())).reshape(n_frames, p.nb_erb)
    spec_m = spec * np.repeat(gains, widths, axis=1)

    # Stage 2: deep filter on the lowest nb_df bins of the *unmasked* spectrum.
    coefs_raw = next(iter(graphs._run(graphs.df_dec, enc_out, "coefs").values()))
    coefs_ri = coefs_raw.reshape(n_frames, p.nb_df, p.df_order, 2)  # DfOutputReshapeMF layout
    coefs = (coefs_ri[..., 0] + 1j * coefs_ri[..., 1]).astype(np.complex64)  # [T, nb_df, order]
    past = p.df_order - 1 - p.df_lookahead
    x_low = np.pad(spec[:, : p.nb_df], ((past, p.df_lookahead), (0, 0)))
    filtered = np.zeros((n_frames, p.nb_df), dtype=np.complex64)
    for n in range(p.df_order):
        filtered += x_low[n : n + n_frames] * coefs[:, :, n]
    spec_e = spec_m
    spec_e[:, : p.nb_df] = filtered

    # Attenuation limit: mix back some of the noisy spectrum.
    if atten_lim_db is not None and abs(atten_lim_db) > 0:
        lim = np.float32(10 ** (-abs(atten_lim_db) / 20))
        spec_e = spec * lim + spec_e * (np.float32(1.0) - lim)

    out = _synthesis(spec_e.astype(np.complex64), p, window)
    d = p.fft_size - p.hop_size
    return out[d : d + orig_len]


def _resample(x: np.ndarray, sr_in: int, sr_out: int) -> np.ndarray:
    """Polyphase Kaiser-windowed-sinc resampler (no SciPy dependency)."""
    if sr_in == sr_out or len(x) == 0:
        return x.astype(np.float32, copy=True)
    g = math.gcd(sr_in, sr_out)
    up, down = sr_out // g, sr_in // g  # output n sits at input position n * down / up
    n_out = int(round(len(x) * up / down))
    scale = min(1.0, up / down)
    fc = _RESAMPLE_ROLLOFF * scale
    hw = int(math.ceil(_RESAMPLE_ZERO_CROSSINGS / scale))
    k = np.arange(-hw + 1, hw + 1)
    d = (np.arange(up)[:, None] / up) - k[None, :]  # [phase, taps]: distance to each input tap
    win = np.i0(_RESAMPLE_KAISER_BETA * np.sqrt(np.clip(1.0 - (d / hw) ** 2, 0.0, 1.0))) / np.i0(_RESAMPLE_KAISER_BETA)
    bank = fc * np.sinc(fc * d) * win
    bank /= bank.sum(axis=1, keepdims=True)  # exact unity DC gain per phase
    bank = bank.astype(np.float32)
    xp = np.pad(x.astype(np.float32), (hw, hw + 1))
    out = np.empty(n_out, dtype=np.float32)
    for c in range(0, n_out, _RESAMPLE_CHUNK):
        n = np.arange(c, min(c + _RESAMPLE_CHUNK, n_out), dtype=np.int64)
        pos = n * down
        base, phase = pos // up, pos % up
        taps = xp[base[:, None] + k[None, :] + hw]
        out[c : c + len(n)] = np.einsum("ij,ij->i", bank[phase], taps)
    return out


def _fit_length(x: np.ndarray, n: int) -> np.ndarray:
    if len(x) >= n:
        return x[:n]
    return np.concatenate([x, np.zeros(n - len(x), dtype=np.float32)])


def enhance(pcm: np.ndarray, sample_rate: int, intensity: IntensityLevel, model_dir: Path) -> np.ndarray:
    """Suppress noise in mono float32 `pcm` at `sample_rate` Hz; returns the same shape and dtype."""
    if intensity not in ATTEN_LIM_DB:
        raise ValueError(f"unknown intensity '{intensity}', expected one of {list(get_args(IntensityLevel))}")
    pcm = np.asarray(pcm)
    if pcm.ndim != 1:
        raise ValueError(f"expected mono 1-D PCM, got shape {pcm.shape}")
    if sample_rate <= 0:
        raise ValueError(f"invalid sample rate {sample_rate}")
    model_dir = Path(model_dir)
    for name in MODEL_FILES:
        if not (model_dir / name).is_file():
            raise FileNotFoundError(f"DeepFilterNet model file missing: {model_dir / name}")
    pcm = pcm.astype(np.float32, copy=False)
    n = len(pcm)
    if n == 0:
        return np.zeros(0, dtype=np.float32)

    params = _read_params(model_dir / "config.ini")
    if params.fft_size % params.hop_size != 0:
        raise ValueError("DeepFilterNet config: fft_size must be a multiple of hop_size")
    graphs = _Graphs(model_dir)
    atten_lim_db = ATTEN_LIM_DB[intensity]

    def run(chunk: np.ndarray) -> np.ndarray:
        x = _resample(chunk, sample_rate, params.sr)
        y = _enhance_model_rate(x, params, graphs, atten_lim_db)
        return _fit_length(_resample(y, params.sr, sample_rate), len(chunk))

    seg = max(1, int(SEGMENT_SECONDS * sample_rate))
    if n <= seg:
        return run(pcm)

    pre = int(CONTEXT_PRE_SECONDS * sample_rate)
    post = int(CONTEXT_POST_SECONDS * sample_rate)
    xf = min(int(CROSSFADE_SECONDS * sample_rate), pre, seg)
    out = np.zeros(n, dtype=np.float32)
    for start in range(0, n, seg):
        end = min(start + seg, n)
        lo = start - xf if start > 0 else start
        a, b = max(0, lo - pre), min(n, end + post)
        piece = run(pcm[a:b])[lo - a : end - a]
        if lo < start:
            ramp = (np.arange(1, xf + 1, dtype=np.float32)) / np.float32(xf + 1)
            out[lo:start] = out[lo:start] * (1 - ramp) + piece[:xf] * ramp
            out[start:end] = piece[xf:]
        else:
            out[start:end] = piece
    return out
