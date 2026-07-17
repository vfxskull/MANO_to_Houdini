"""
_extract_mano_uv.py -- one-time: pull the MANO UV layout + a skin from DART's assets.

DART's "original mano template" IS the MANO 778-vert mesh (same vertex order, same faces)
but with a UV map and a realistic skin. We bake that UV into small static files shipped
with the app, so the MANO mesh can be textured in the HDA without the 1.9 GB dart_assets.

Usage:  _extract_mano_uv.py [path/to/dart_assets]
Writes next to this script:  mano_uv.npy (Nvt,2), mano_face_vt.npy (F,3),
                             mano_tex_faces.npy (F,3)
Writes at the repo root:     mano_skin/diffuse.png
"""
import os, sys, glob, shutil
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))   # src/ -- where mano_from_rgb.py looks for the UV files
ROOT = os.path.dirname(HERE)                         # repo root -- where mano_skin/ ships
dart = sys.argv[1] if len(sys.argv) > 1 else None
if not dart:
    # find any dart_assets (e.g. an older app version still has it)
    for c in glob.glob(os.path.join(ROOT, os.pardir, "*", "dart_assets")) + \
             glob.glob(os.path.join(ROOT, "dart_assets")):
        if os.path.isdir(c):
            dart = c; break
if not dart or not os.path.isdir(dart):
    raise SystemExit("dart_assets not found - pass its path as an argument.")

tdir = os.path.join(dart, "template mesh", "original mano template")
obj = os.path.join(tdir, "hand.obj")
tex = os.path.join(tdir, "hand_texture.png")
if not os.path.isfile(obj):
    raise SystemExit("No hand.obj in %s" % tdir)

V, VT, FV, FVT = [], [], [], []
for ln in open(obj, encoding="utf-8", errors="ignore"):
    if ln.startswith("v "):
        V.append([float(x) for x in ln.split()[1:4]])
    elif ln.startswith("vt "):
        VT.append([float(x) for x in ln.split()[1:3]])
    elif ln.startswith("f "):
        toks = ln.split()[1:4]
        FV.append([int(t.split("/")[0]) - 1 for t in toks])
        FVT.append([int(t.split("/")[1]) - 1 for t in toks])
V = np.asarray(V, np.float64); VT = np.asarray(VT, np.float32)
FV = np.asarray(FV, np.int32); FVT = np.asarray(FVT, np.int32)

# orient faces outward (signed volume) so the deformed textured mesh isn't inside-out
c = V.mean(0); a = V[FV[:, 0]] - c; b = V[FV[:, 1]] - c; d = V[FV[:, 2]] - c
if np.einsum("ij,ij->i", a, np.cross(b, d)).sum() < 0:
    FV = FV[:, [0, 2, 1]]; FVT = FVT[:, [0, 2, 1]]
    print("flipped MANO template winding -> outward")

np.save(os.path.join(HERE, "mano_uv.npy"), VT)
np.save(os.path.join(HERE, "mano_face_vt.npy"), FVT)
np.save(os.path.join(HERE, "mano_tex_faces.npy"), FV)
skin_dir = os.path.join(ROOT, "mano_skin"); os.makedirs(skin_dir, exist_ok=True)
if os.path.isfile(tex):
    shutil.copy(tex, os.path.join(skin_dir, "diffuse.png"))

print("MANO UV extracted:")
print("  verts %d  uvs %d  faces %s  (uv range u[%.3f,%.3f] v[%.3f,%.3f])"
      % (len(V), len(VT), FV.shape, VT[:, 0].min(), VT[:, 0].max(), VT[:, 1].min(), VT[:, 1].max()))
print("  wrote mano_uv.npy / mano_face_vt.npy / mano_tex_faces.npy + mano_skin/diffuse.png")
