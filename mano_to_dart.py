"""
mano_to_dart.py -- build DART's 842-vertex wrist-enhanced hand from our MANO motion.

DART's mano++ template = MANO's 778 verts (same vertex order) + 64 wrist verts, with its
own UV. So we drive the 778 directly with the WiLoR MANO mesh (mano_rgb) and rigidly carry
the wrist verts via the wrist attachment ring. Applies a DART skin (diffuse). No manotorch
/ PyTorch3D needed.

CLI:  mano_to_dart.py [--dir BASE] [--skin PNG] [--dart DART_ASSETS] [--pos 15] [--art 7] [--no-tex]
Outputs under <base>/mano_dart/: dart_####.obj (842 verts, UV), tex/diffuse.png, dart.mtl, verts.npy
"""
import warnings; warnings.filterwarnings("ignore")
import argparse, os, sys, json, shutil
import numpy as np
from scipy.signal import savgol_filter

ap = argparse.ArgumentParser()
ap.add_argument("--dir", default=os.getcwd())
ap.add_argument("--skin", default=None, help="DART skin diffuse png (default: mano++ hand_texture.png)")
ap.add_argument("--dart", default=None, help="path to dart_assets (default: beside scripts or one level up)")
ap.add_argument("--pos", type=int, default=15)
ap.add_argument("--art", type=int, default=7)
ap.add_argument("--poly", type=int, default=3)
ap.add_argument("--no-tex", dest="no_tex", action="store_true")
args = ap.parse_args()

BASE = os.path.abspath(args.dir)
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DART = args.dart or next((p for p in [os.path.join(SCRIPT_DIR, "dart_assets"),
                                      os.path.join(SCRIPT_DIR, os.pardir, "dart_assets")] if os.path.isdir(p)), None)
if not DART or not os.path.isdir(DART):
    sys.exit("ERROR: dart_assets/ not found (put it beside the scripts or pass --dart).")
RGB_DIR = os.path.join(BASE, "mano_rgb")
OUT_DIR = os.path.join(BASE, "mano_dart"); os.makedirs(OUT_DIR, exist_ok=True)

meta = json.load(open(os.path.join(RGB_DIR, "meta.json")))
R_LEVEL = np.array(meta["R"], np.float64)
OFFSET = np.array(meta.get("offset", [0.0, 0.0, 0.0]), np.float64)
LEFT = (meta.get("hand", "left") == "left")
MV = np.load(os.path.join(RGB_DIR, "mano_verts.npy")).astype(np.float64)   # (N,778) camera space
N = MV.shape[0]

# ---- parse DART mano++ template (842 verts, vt, faces v/vt) ----
tpl = os.path.join(DART, "template mesh", "mano++ template", "hand_01.obj")
V0, VT, FACES = [], [], []
for ln in open(tpl, errors="ignore"):
    if ln.startswith("v "):
        V0.append([float(x) for x in ln.split()[1:4]])
    elif ln.startswith("vt "):
        VT.append([float(x) for x in ln.split()[1:3]])
    elif ln.startswith("f "):
        FACES.append([(int(t.split("/")[0]) - 1, int(t.split("/")[1]) - 1) for t in ln.split()[1:4]])
V0 = np.array(V0); VT = np.array(VT); NV = V0.shape[0]
if LEFT:
    V0 = V0.copy(); V0[:, 0] *= -1.0          # mirror template into WiLoR's left convention
print(f"DART template: {NV} verts, {len(VT)} uvs, {len(FACES)} faces", flush=True)

# ---- wrist attachment ring: MANO verts (<778) sharing a face with wrist verts (>=778) ----
ring = sorted({v for tri in FACES for (v, _) in tri
               if any(vv >= 778 for (vv, _) in tri) and v < 778})
if len(ring) < 3:                              # fallback: closest 778-verts to the wrist centroid
    wc = V0[778:].mean(0)
    ring = list(np.argsort(np.linalg.norm(V0[:778] - wc, axis=1))[:60])
ring_rest = V0[ring]; wrist_rest = V0[778:NV]

def umeyama(a, b):
    n = a.shape[0]; ma = a.mean(0); mb = b.mean(0); A = a - ma; B = b - mb
    U, D, Vt = np.linalg.svd((B.T @ A) / n); S = np.eye(3)
    if np.linalg.det(U) * np.linalg.det(Vt) < 0: S[2, 2] = -1
    Rr = U @ S @ Vt; s = (D * np.diag(S)).sum() / ((A ** 2).sum() / n)
    return s, Rr, mb - s * Rr @ ma

# ---- pose 842 verts per frame: MANO 778 from mano_rgb, wrist rigidly via the ring ----
out = np.empty((N, NV, 3), np.float64)
for f in range(N):
    posed = MV[f]
    s, Rr, t = umeyama(ring_rest, posed[ring])
    out[f, :778] = posed
    out[f, 778:] = s * (wrist_rest @ Rr.T) + t

# zero-lag smoothing of the full 842 (the 778 are already smoothed; this steadies the wrist)
def odd(w):
    w = max(args.poly + 1, min(w, N if N % 2 else N - 1)); return w if w % 2 == 1 else w + 1
if N > args.poly + 2:
    c = out.mean(1); r = out - c[:, None, :]
    out = (savgol_filter(r, odd(args.art), args.poly, axis=0, mode="interp")
           + savgol_filter(c, odd(args.pos), args.poly, axis=0, mode="interp")[:, None, :])
V = out.astype(np.float32)

# ---- orient faces outward (signed volume on a world mid frame) ----
F_v = np.array([[a for (a, _) in tri] for tri in FACES])
def to_world(P):
    return np.column_stack([P[:, 0], -P[:, 1], -P[:, 2]]) @ R_LEVEL.T + OFFSET
wm = to_world(V[N // 2]); cc = wm.mean(0)
fa, fb, fd = wm[F_v[:, 0]] - cc, wm[F_v[:, 1]] - cc, wm[F_v[:, 2]] - cc
FLIP = float(np.einsum("ij,ij->i", fa, np.cross(fb, fd)).sum()) < 0

np.save(os.path.join(OUT_DIR, "verts.npy"), V)
np.save(os.path.join(OUT_DIR, "faces.npy"), (F_v[:, [0, 2, 1]] if FLIP else F_v).astype(np.int32))

# ---- texture (DART skin diffuse) ----
tex_dir = os.path.join(OUT_DIR, "tex")
if not args.no_tex:
    os.makedirs(tex_dir, exist_ok=True)
    skin = args.skin or os.path.join(DART, "template mesh", "mano++ template", "hand_texture.png")
    shutil.copy(skin, os.path.join(tex_dir, "diffuse.png"))
    print(f"DART skin: {skin}", flush=True)
else:
    print("Skipping texture export (--no-tex).", flush=True)
open(os.path.join(OUT_DIR, "dart.mtl"), "w").write(
    "newmtl dart\nKa 0.2 0.2 0.2\nKd 0.8 0.8 0.8\nKs 0.2 0.2 0.2\nillum 2\nmap_Kd tex/diffuse.png\n")

# ---- OBJ sequence (verts world-space, shared UV + faces v/vt, winding fixed) ----
vt_lines = ["vt {:.6f} {:.6f}\n".format(u, v) for (u, v) in VT]
face_lines = []
for tri in FACES:
    corners = tri[::-1] if FLIP else tri
    face_lines.append("f " + " ".join("{}/{}".format(a + 1, b + 1) for (a, b) in corners) + "\n")
for f in range(N):
    W = to_world(V[f])
    with open(os.path.join(OUT_DIR, "dart_{:04d}.obj".format(f + 1)), "w") as fh:
        fh.write("mtllib dart.mtl\nusemtl dart\n")
        for v in W:
            fh.write("v {:.5f} {:.5f} {:.5f}\n".format(v[0], v[1], v[2]))
        fh.writelines(vt_lines); fh.writelines(face_lines)
print(f"Done (mano_to_dart): {N} OBJs (842 verts, wrist) in {OUT_DIR}", flush=True)
