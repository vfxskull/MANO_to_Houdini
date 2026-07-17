"""
export_skeleton.py -- derive the MANO 16-joint skeleton from a tracked cache.

No GPU / no re-tracking: MANO's J_regressor (16x778) maps mesh vertices to joint
locations, and because its rows sum to 1 it works in the SAME space as the saved
verts (camera space here). So we read mano_rgb/mano_verts.npy and produce the
skeleton + skin weights that KineFX needs.

Usage:
    export_skeleton.py <take_output_base>        # folder containing mano_rgb/
    export_skeleton.py <path>/mano_rgb           # or the mano_rgb folder itself

Outputs (under mano_rgb/):
    mano_joints.npy   (L, 16, 3)  joint positions per frame, CAMERA space
                                  (the HDA applies the same world transform as the mesh)
    mano_weights.npy  (778, 16)   LBS skin weights (static)
    mano_skel.json    parents (root = -1), joint names, finger groups, counts
"""
import os, sys, json, pickle
import numpy as np

# 16-joint MANO order (matches kintree_table parents)
JOINT_NAMES = [
    "wrist",
    "index1", "index2", "index3",
    "middle1", "middle2", "middle3",
    "pinky1", "pinky2", "pinky3",
    "ring1", "ring2", "ring3",
    "thumb1", "thumb2", "thumb3",
]


def find_mano_pkl():
    """Locate MANO_RIGHT.pkl inside the wilor_mini package (the tracker's MANO)."""
    try:
        import wilor_mini
        p = os.path.join(os.path.dirname(wilor_mini.__file__),
                         "pretrained_models", "MANO_RIGHT.pkl")
        if os.path.isfile(p):
            return p
    except Exception:
        pass
    raise SystemExit("Could not find MANO_RIGHT.pkl (is the venv active?).")


def load_mano_def(pkl):
    d = pickle.load(open(pkl, "rb"), encoding="latin1")
    J = d["J_regressor"]
    J = np.asarray(J.todense()) if hasattr(J, "todense") else np.asarray(J)  # (16,778)
    W = np.asarray(d["weights"], dtype=np.float32)                            # (778,16)
    parents = np.asarray(d["kintree_table"])[0].astype(np.int64).copy()       # (16,)
    parents[parents > 1_000_000] = -1                                         # root sentinel -> -1
    return J.astype(np.float64), W, parents


def main():
    if len(sys.argv) < 2:
        raise SystemExit(__doc__)
    arg = os.path.abspath(sys.argv[1])
    mano_dir = arg if os.path.basename(arg) == "mano_rgb" else os.path.join(arg, "mano_rgb")
    vpath = os.path.join(mano_dir, "mano_verts.npy")
    if not os.path.isfile(vpath):
        raise SystemExit("No mano_verts.npy under: %s" % mano_dir)

    verts = np.load(vpath).astype(np.float64)            # (L, 778, 3) camera space
    if verts.ndim != 3 or verts.shape[1] != 778:
        raise SystemExit("Unexpected verts shape %s (want (L,778,3))" % (verts.shape,))
    L = verts.shape[0]

    J, W, parents = load_mano_def(find_mano_pkl())

    # joints[f] = J_regressor @ verts[f]   ->  (L, 16, 3)
    joints = np.einsum("ij,fjk->fik", J, verts).astype(np.float32)

    np.save(os.path.join(mano_dir, "mano_joints.npy"), joints)
    np.save(os.path.join(mano_dir, "mano_weights.npy"), W)
    json.dump({
        "joint_count": len(JOINT_NAMES),
        "names": JOINT_NAMES,
        "parents": parents.tolist(),
        "frames": int(L),
        "fingers": {
            "index": [1, 2, 3], "middle": [4, 5, 6], "pinky": [7, 8, 9],
            "ring": [10, 11, 12], "thumb": [13, 14, 15],
        },
    }, open(os.path.join(mano_dir, "mano_skel.json"), "w"), indent=2)

    # ---- sanity report ----
    wsum = W.sum(1)
    jb_min, jb_max = joints.reshape(-1, 3).min(0), joints.reshape(-1, 3).max(0)
    vb_min, vb_max = verts.reshape(-1, 3).min(0), verts.reshape(-1, 3).max(0)
    print("Skeleton export OK")
    print("  frames           :", L)
    print("  joints           : %d  -> mano_joints.npy %s" % (len(JOINT_NAMES), joints.shape))
    print("  weights row-sum  : min %.4f max %.4f (want ~1.0)" % (wsum.min(), wsum.max()))
    print("  joints in mesh?  : joints bbox %s..%s" %
          (np.round(jb_min, 3).tolist(), np.round(jb_max, 3).tolist()))
    print("                     verts  bbox %s..%s" %
          (np.round(vb_min, 3).tolist(), np.round(vb_max, 3).tolist()))
    inside = np.all(jb_min >= vb_min - 1e-3) and np.all(jb_max <= vb_max + 1e-3)
    print("  joints within mesh bbox:", bool(inside))


if __name__ == "__main__":
    main()
