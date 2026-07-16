"""
reblend.py -- offline re-blend of a tracked hand cache (v3.04). No re-track, no GPU inference.

The tracker (mano_from_rgb.py) decides which frames it trusts and bridges the rest by blending
between the two nearest valid poses. On a hard take that auto-selection can pick a BAD frame as
a blend endpoint (dragging the bridge) or leave a glitch in. This tool lets you override that
selection by hand and re-bridge in seconds -- it reads mano_rgb/mano_raw.npz (dumped at track
time) and recomputes ONLY the flag + blend step, rewriting mano_verts.npy + mano_repaired.npy.

  reblend.py --dir <take> [--force-bad "48-63,120"] [--force-good "10-14"] [--flip-k 4.0]

Frames are 1-indexed OUTPUT frames (what you see on the Houdini timeline).
  --force-bad   frames to treat as invalid -> bridged from the nearest GOOD frames outside them
  --force-good  frames to protect from the auto flagging (get their real tracked pose back)
  --flip-k      depth-match sensitivity (lower flags MORE); default = whatever the track used

Valid frames keep their exact tracked verts; flagged frames are re-bridged in pose space (slerp
wrist + lerp fingers, re-forward MANO). Only the MANO layer is loaded (via WiLoR), no detection.
"""
import warnings; warnings.filterwarnings("ignore")
import argparse, os, json, sys
import numpy as np


def parse_frames(spec, n):
    """'48-63, 120' (1-indexed) -> set of 0-indexed frame ints within [0, n)."""
    out = set()
    for tok in (spec or "").replace(";", ",").split(","):
        tok = tok.strip()
        if not tok:
            continue
        try:
            if "-" in tok.lstrip("-") and not tok.startswith("-"):
                a, b = tok.split("-", 1); a, b = int(a), int(b)
                rng = range(min(a, b), max(a, b) + 1)
            else:
                rng = [int(tok)]
        except ValueError:
            raise SystemExit("ERROR: could not parse frame spec %r" % tok)
        for f in rng:
            if 1 <= f <= n:
                out.add(f - 1)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", required=True, help="take folder (the one holding mano_rgb/)")
    ap.add_argument("--force-bad", dest="force_bad", default="", help="1-indexed frames to bridge")
    ap.add_argument("--force-good", dest="force_good", default="", help="1-indexed frames to keep")
    ap.add_argument("--flip-k", dest="flip_k", type=float, default=None,
                    help="depth-match sensitivity (lower flags more); default = the track's value")
    args = ap.parse_args()

    mdir = os.path.join(args.dir, "mano_rgb")
    npz = os.path.join(mdir, "mano_raw.npz")
    if not os.path.isfile(npz):
        raise SystemExit("ERROR: no mano_raw.npz in\n  %s\nThis cache was tracked before v3.04 -- "
                         "re-Process the footage once to enable re-blend." % mdir)
    Z = np.load(npz)
    verts_det = Z["verts_det"].astype(np.float64)          # (L,778,3) raw detected verts, NaN=none
    go, hp, betas, palm = Z["go"], Z["hp"], Z["betas"], Z["palm"]
    placed_ok = Z["placed_ok"].astype(bool); det = Z["det"].astype(bool)
    flag_nd = Z["flag_nondepth"].astype(bool); score = Z["score"].astype(np.float64)
    hand_right = bool(Z["hand_right"])
    flip_k = args.flip_k if args.flip_k is not None else float(Z["flip_k"])
    L = verts_det.shape[0]
    PALM = [0, 5, 9, 13, 17]

    # --- recompute the auto flag from the stored ingredients (mirrors finish_hand) ---
    flag = flag_nd.copy()
    finite = det & np.isfinite(score)
    if finite.sum() > 5:
        gs = score[finite]
        med = float(np.median(gs)); mad = float(np.median(np.abs(gs - med))) + 1e-6
        dthr = med + flip_k * 1.4826 * mad
        flag |= det & np.isfinite(score) & (score > dthr)
    if flag.sum() > 0.25 * L:                              # guard: oracle unreliable -> keep detected
        print("re-blend: %d/%d auto-flagged (>25%%) - oracle unreliable, keeping all detected."
              % (int(flag.sum()), L), flush=True)
        flag = ~det.copy()

    # --- user overrides on top of the auto flag ---
    bad = parse_frames(args.force_bad, L); good = parse_frames(args.force_good, L)
    for k in bad:
        flag[k] = True
    for k in good:
        flag[k] = False

    valid = [k for k in range(L) if placed_ok[k] and not flag[k]]
    if not valid:
        raise SystemExit("ERROR: every frame is flagged - nothing valid to bridge from. "
                         "Loosen Force Bad Frames or raise Flip Sensitivity.")
    to_blend = [k for k in range(L) if not (placed_ok[k] and not flag[k])]

    V = verts_det.copy()                                   # valid frames already hold real verts
    repaired = np.zeros(L, dtype=np.uint8)
    if to_blend:
        import torch, roma
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from wilor_mini.pipelines.wilor_hand_pose3d_estimation_pipeline import WiLorHandPose3dEstimationPipeline
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        print("Loading MANO (via WiLoR, no detection) on %s ..." % device, flush=True)
        pipe = WiLorHandPose3dEstimationPipeline(device=device, dtype=torch.float16, verbose=False)
        mano = pipe.wilor_model.mano.to(dtype=torch.float32)

        def reforward(g, h, b):
            g_rm = roma.rotvec_to_rotmat(torch.tensor(g, dtype=torch.float32).view(1, 3)).view(1, 1, 3, 3).to(device)
            h_rm = roma.rotvec_to_rotmat(torch.tensor(h, dtype=torch.float32).view(15, 3)).view(1, 15, 3, 3).to(device)
            bt = torch.tensor(b, dtype=torch.float32).view(1, 10).to(device)
            with torch.no_grad():
                o = mano(global_orient=g_rm, hand_pose=h_rm, betas=bt, pose2rot=False)
            return o.vertices[0].cpu().numpy(), o.joints[0].cpu().numpy()

        for k in to_blend:
            p = max([j for j in valid if j < k], default=None)
            n = min([j for j in valid if j > k], default=None)
            if p is not None and n is not None:
                t = (k - p) / (n - p)
                qp = roma.rotvec_to_unitquat(torch.tensor(go[p], dtype=torch.float32))
                qn = roma.rotvec_to_unitquat(torch.tensor(go[n], dtype=torch.float32))
                g_k = roma.unitquat_to_rotvec(roma.unitquat_slerp(qp, qn, torch.tensor([t]))[0]).numpy()
                h_k = (1 - t) * hp[p] + t * hp[n]
                b_k = (1 - t) * betas[p] + t * betas[n]
                pl_k = (1 - t) * palm[p] + t * palm[n]
            else:
                s = p if p is not None else n
                g_k, h_k, b_k, pl_k = go[s], hp[s], betas[s], palm[s]
            vr, jr = reforward(g_k, h_k, b_k)
            pl_use = pl_k.copy()
            if not hand_right:
                pl_use[0] *= -1.0
            placed = vr + (pl_use - jr[PALM].mean(0))
            if not hand_right:
                placed[:, 0] *= -1.0
            V[k] = placed; repaired[k] = 1

    np.save(os.path.join(mdir, "mano_verts.npy"), V.astype(np.float32))
    snap = os.path.join(mdir, "mano_verts_raw.npy")        # let a subsequent Smooth re-snapshot
    if os.path.exists(snap):
        os.remove(snap)
    np.save(os.path.join(mdir, "mano_repaired.npy"), repaired)
    mp = os.path.join(mdir, "meta.json")
    if os.path.isfile(mp):
        try:
            meta = json.load(open(mp)); meta["repaired_frames"] = int(repaired.sum())
            json.dump(meta, open(mp, "w"))
        except Exception:
            pass
    print("re-blend done: %d/%d frames bridged (forced-bad %d, forced-good %d, flip_k %.2f)."
          % (int(repaired.sum()), L, len(bad), len(good), flip_k), flush=True)


if __name__ == "__main__":
    main()
