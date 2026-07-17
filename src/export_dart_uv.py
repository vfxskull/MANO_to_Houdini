"""
export_dart_uv.py -- pull faces + UVs from a baked DART cache's obj (constant topology).

mano_to_dart.py writes verts.npy (842, camera space) and a dart_*.obj sequence whose
faces carry the mano++ UV (with a possible winding flip). We read ONE obj to get the
face v-indices AND vt-indices together (same corner order), so the HDA can build the
mesh with correct UVs.

Usage:  export_dart_uv.py <take_output_base>
Writes under mano_dart/:  dart_uv.npy (Nvt,2), dart_face_v.npy (F,3), dart_face_vt.npy (F,3)
"""
import os, sys, glob
import numpy as np

base = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else os.getcwd()
nd = os.path.join(base, "mano_dart")
objs = sorted(glob.glob(os.path.join(nd, "dart_*.obj")))
if not objs:
    raise SystemExit("No dart_*.obj under: %s (run mano_to_dart.py first)" % nd)

VT, FV, FVT = [], [], []
for ln in open(objs[0], encoding="utf-8", errors="ignore"):
    if ln.startswith("vt "):
        VT.append([float(x) for x in ln.split()[1:3]])
    elif ln.startswith("f "):
        toks = ln.split()[1:4]
        FV.append([int(t.split("/")[0]) - 1 for t in toks])
        FVT.append([int(t.split("/")[1]) - 1 for t in toks])
np.save(os.path.join(nd, "dart_uv.npy"), np.asarray(VT, np.float32))
np.save(os.path.join(nd, "dart_face_v.npy"), np.asarray(FV, np.int32))
np.save(os.path.join(nd, "dart_face_vt.npy"), np.asarray(FVT, np.int32))
print("DART UVs: %d coords, %d faces -> dart_uv.npy / dart_face_v.npy / dart_face_vt.npy"
      % (len(VT), len(FV)))
