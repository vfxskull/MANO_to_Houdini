"""
mano_smooth.py -- temporal de-flicker for the baked MANO mesh.

Default: centered Savitzky-Golay (offline, no temporal lag). Placement (whole-hand
drift) and articulation (finger shimmer) smoothed separately. Always re-smooths from
the raw snapshot, so you can sweep windows freely.

Optional: --method oneeuro applies a One Euro filter instead (speed-adaptive
low-pass: strong smoothing when still, light when moving). It is CAUSAL, so it
adds a little lag on fast motion -- prefer the default for offline work; One Euro
is here for previews / real-time-flavored output.

CLI:  mano_smooth.py [--dir BASE] [--pos 15] [--art 7] [--poly 3]
                     [--method sg|oneeuro] [--mincutoff 1.0] [--beta 0.007]
operates on <base>/mano_rgb/mano_verts.npy
"""
import argparse, json, os
import numpy as np
from scipy.signal import savgol_filter

ap = argparse.ArgumentParser()
ap.add_argument("--dir", default=os.getcwd())
ap.add_argument("--pos", type=int, default=15)
ap.add_argument("--art", type=int, default=7)
ap.add_argument("--poly", type=int, default=3)
ap.add_argument("--method", choices=("sg", "oneeuro"), default="sg",
                help="sg = zero-lag Savitzky-Golay (default); oneeuro = causal "
                     "speed-adaptive filter (slight lag).")
ap.add_argument("--mincutoff", type=float, default=1.0,
                help="One Euro: minimum cutoff Hz (lower = smoother when still).")
ap.add_argument("--beta", type=float, default=0.007,
                help="One Euro: speed coefficient (higher = less lag when moving).")
args = ap.parse_args()

MANO_DIR = os.path.join(os.path.abspath(args.dir), "mano_rgb")
raw = os.path.join(MANO_DIR, "mano_verts_raw.npy")
cur = os.path.join(MANO_DIR, "mano_verts.npy")
if not os.path.exists(cur):
    # tolerated: in a two-hand take one hand may not have been found
    print(f"No mano_verts.npy under {MANO_DIR}; nothing to smooth (skipping).")
    raise SystemExit(0)
if not os.path.exists(raw):
    np.save(raw, np.load(cur))
V = np.load(raw).astype(np.float64)
N, NV, _ = V.shape


def jit(a):
    return float(np.linalg.norm(a[1:] - a[:-1], axis=2).mean()) * 1000


def one_euro(x, freq, mincutoff, beta, dcutoff=1.0):
    """Vectorized One Euro filter along axis 0 (time). Causal (adds slight lag)."""
    def alpha(cutoff):
        tau = 1.0 / (2 * np.pi * cutoff)
        return 1.0 / (1.0 + tau * freq)
    out = np.empty_like(x)
    out[0] = x[0]
    x_prev = x[0]
    dx_prev = np.zeros_like(x[0])
    a_d = alpha(dcutoff)
    for i in range(1, len(x)):
        dx = (x[i] - x_prev) * freq
        dx_hat = a_d * dx + (1.0 - a_d) * dx_prev
        a = alpha(mincutoff + beta * np.abs(dx_hat))     # per-element adaptive cutoff
        out[i] = a * x[i] + (1.0 - a) * x_prev
        x_prev = out[i]
        dx_prev = dx_hat
    return out


if N <= args.poly + 2:
    Vs = V.astype(np.float32)
    print(f"Only {N} frames; too few to smooth, leaving as-is.")
elif args.method == "oneeuro":
    fps = 30.0
    mp = os.path.join(MANO_DIR, "meta.json")
    if os.path.isfile(mp):
        try:
            with open(mp) as f:
                fps = float(json.load(f).get("fps", fps)) or fps
        except Exception:
            pass
    Vs = one_euro(V, fps, args.mincutoff, args.beta).astype(np.float32)
    print(f"One Euro fps={fps:g} mincutoff={args.mincutoff:g} beta={args.beta:g}: "
          f"jitter {jit(V):.2f} -> {jit(Vs):.2f} mm (causal, slight lag)")
else:
    def odd(w):
        w = max(args.poly + 1, min(w, N if N % 2 else N - 1))
        return w if w % 2 == 1 else w + 1
    pw, aw = odd(args.pos), odd(args.art)
    c = V.mean(1); r = V - c[:, None, :]
    Vs = (savgol_filter(r, aw, args.poly, axis=0, mode="interp")
          + savgol_filter(c, pw, args.poly, axis=0, mode="interp")[:, None, :]).astype(np.float32)
    print(f"Savitzky-Golay pos_win={pw} art_win={aw} poly={args.poly}: "
          f"jitter {jit(V):.2f} -> {jit(Vs):.2f} mm (zero lag)")
np.save(cur, Vs)
print("Smoothed mano_verts.npy written.")
