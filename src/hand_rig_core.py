"""
hand_rig_core.py -- numpy core for the v1.02 KineFX hand rig (no Houdini import).

Shared by the HDA's Python SOP and the offline verifier so the math has one source
of truth. Pure numpy, so it runs under the venv for verification too.

Design: ADDITIVE rig. The base animation stays the *exact* tracked mesh; the user's
joint edits are applied as LBS deltas on top. With no edits the output equals the
tracked mesh to float precision, so fidelity is never lost.

Spaces: MANO/cache data is CAMERA space. cam_to_world() applies the same transform as
the mesh loader: (x, -y, -z) @ R^T + offset. Note diag(1,-1,-1) is a 180-deg rotation
about X (det +1), so orientations carry over cleanly (no handedness flip).
"""
import numpy as np

# MANO 16-joint parents (root = -1). Order: wrist, index, middle, pinky, ring, thumb.
MANO_PARENTS = [-1, 0, 1, 2, 0, 4, 5, 0, 7, 8, 0, 10, 11, 0, 13, 14]

# v4.01 DART wrist bone (only added in DART mode; MANO has no wrist-cap verts):
#   joint 16 = "wrist_ctrl"  -- child of the wrist (0); pivots the stump; the cap binds here.
#   joint 17 = "wrist_tip"   -- child of wrist_ctrl at the far end, so the bone spans the whole
#                               stump ("a bone inside the arm"). Visual end-cap; carries no skin.
MANO_PARENTS_DART = MANO_PARENTS + [0, 16]

# How much of the stump (fraction of its length, from the seam) is the feathered WELD band; the
# rest binds 100% to the wrist bone so the stump swings as a SOLID piece, not rubber.
DART_WRIST_WELD = 0.30


def parents_for(n):
    """KineFX parent list for an n-joint hand skeleton: 16 = MANO, 18 = MANO + DART wrist bone
    (wrist_ctrl + wrist_tip), anything else = a simple chain (defensive fallback)."""
    if n == 16:
        return list(MANO_PARENTS)
    if n == 18:
        return list(MANO_PARENTS_DART)
    return [-1] + list(range(n - 1))


def dart_wrist_frame(cap_pts, wrist):
    """DART wrist bone geometry from the 64 closed-wrist cap verts + the wrist joint (SAME space).

    Returns (tip (3,), R (3,3) columns=local axes, feather (n_cap,)):
    - The bone's PIVOT is the wrist joint itself (joint 0) -- the caller puts `wrist_ctrl` there,
      so there's a SINGLE straight bone wrist->tip that hinges at the wrist (like a forearm).
    - tip = centre of the stump's FAR ring -> where `wrist_tip` goes, so the one bone reaches the
      end of the geo.
    - R = local frame, +Z down the stump (wrist->tip): Bend about X, Side about Y, Twist about Z.
    - feather = weight toward the wrist bone: 0 at the seam (welded to joint 0 so the seam stays
      attached to the palm), ramping to 1 across only the first DART_WRIST_WELD of the stump, then
      1 for the rest -> the bulk of the stump is RIGID (moves as one solid bone). Pure geometry
      (a ratio along an axis) -> space-invariant, so skel_ref (world) and deform (camera) agree."""
    cap = np.asarray(cap_pts, float)
    wrist = np.asarray(wrist, float)
    axis = cap.mean(0) - wrist
    axis = axis / (np.linalg.norm(axis) + 1e-9)              # hand -> stump tip
    d = (cap - wrist) @ axis
    dmin, dmax = np.percentile(d, 5), np.percentile(d, 95)   # robust base / far end
    L = (dmax - dmin) + 1e-9
    tip = cap[d >= np.percentile(d, 85)].mean(0)             # far-ring centre (bone end)
    z = axis
    up = np.array([0.0, 1.0, 0.0])
    x = np.cross(up, z)
    if np.linalg.norm(x) < 1e-6:
        x = np.cross(np.array([1.0, 0.0, 0.0]), z)
    x = x / (np.linalg.norm(x) + 1e-9)
    y = np.cross(z, x)
    R = np.column_stack([x, y, z])
    f = np.clip((d - dmin) / (DART_WRIST_WELD * L), 0.0, 1.0)  # 0 at seam -> 1 by weld end
    f = f * f * (3.0 - 2.0 * f)                              # smoothstep, then flat 1 (rigid)
    return tip, R, f


def dart_wrist_skin(verts, wrist, n_mano=778, blend=0.5):
    """Per-vertex weight toward the wrist bone for the WHOLE DART mesh (842,), as a smooth fade
    along the wrist axis -- this is what softens the wrist/hand junction.

    The top of the stump stays fully rigid (weight 1, the last 1-DART_WRIST_WELD of the stump);
    the weight then fades through the seam and INTO the palm, reaching 0 a distance `blend` x the
    stump length into the hand. So `blend` = how far the wrist's influence bleeds into the hand:
      blend 0   -> the fade sits entirely on the stump (a harder, localized wrist),
      blend 0.5 -> palm verts near the wrist follow it a bit (soft, natural crease),
      blend 1+  -> a long, very soft falloff well into the hand.
    Deform splits each vert's weight: palm verts keep their MANO weights scaled by (1-w) plus w on
    the wrist bone; cap verts put (1-w) on joint 0. At the rest pose (E==T) the mesh is unchanged
    regardless of the weights, so the additive-rig invariant holds."""
    verts = np.asarray(verts, float)
    wrist = np.asarray(wrist, float)
    cap = verts[n_mano:]
    axis = cap.mean(0) - wrist
    axis = axis / (np.linalg.norm(axis) + 1e-9)
    d = (verts - wrist) @ axis
    dcap = d[n_mano:]
    seam = np.percentile(dcap, 5)
    L = (np.percentile(dcap, 95) - seam) + 1e-9
    rigid_start = seam + DART_WRIST_WELD * L                 # top of the stump stays rigid (w=1)
    palm_end = seam - max(0.0, float(blend)) * L             # how far into the palm the fade reaches
    w = np.clip((d - palm_end) / ((rigid_start - palm_end) + 1e-9), 0.0, 1.0)
    return w * w * (3.0 - 2.0 * w)                           # smoothstep


def cam_to_world(P, R, offset):
    """(N,3) camera-space points -> leveled world (matches the mesh loader)."""
    P = np.asarray(P, float)
    return np.column_stack([P[:, 0], -P[:, 1], -P[:, 2]]) @ np.asarray(R, float).T \
        + np.asarray(offset, float)


def load_cam_track(mano_dir):
    """Per-frame camera placement for a MOVING-camera cache, or (None, None) for static.

    Moving caches carry mano_cam.npz next to the verts: R_frames (L,3,3) cam->world rotation
    and off_frames (L,3) world offset (= ARKit camera position + the global recenter). Static
    caches have no such file, so cam_to_world falls back to the single meta R/offset -> the
    placement stays byte-identical to the fixed-camera path."""
    import os
    p = os.path.join(mano_dir, "mano_cam.npz")
    if os.path.isfile(p):
        z = np.load(p)
        return np.asarray(z["R_frames"], float), np.asarray(z["off_frames"], float)
    return None, None


def placement_at(k, R, offset, R_frames=None, off_frames=None):
    """(R, offset) to use on output frame k. Moving -> the k-th per-frame pair (clamped);
    static (R_frames is None) -> the constant meta R/offset unchanged."""
    if R_frames is None:
        return R, offset
    kk = max(0, min(len(R_frames) - 1, int(k)))
    return R_frames[kk], off_frames[kk]


def build_children(parents):
    kids = {j: [] for j in range(len(parents))}
    for j, p in enumerate(parents):
        if p is not None and p >= 0:
            kids[p].append(j)
    return kids


THUMB_JOINTS = (13, 14, 15)                      # MANO 16-joint order


def aim_frames(JW, parents):
    """Per-joint world rotation (n,3,3): local Z aims down the bone (to child, or away
    from parent for fingertips); palm normal is the up reference. Gives intuitive,
    bone-aligned axes for finger curl. Columns are the local x,y,z axes.

    Thumb (MANO joints 13-15): the thumb sits rotated ~90 deg about its own bone, so
    the finger construction would put its curl axis sideways. Its local X is instead
    the palm normal projected perpendicular to the bone -- the thumb's flexion axis --
    so +curl about X folds it ACROSS the palm (opposition) and the Rig Pose handle
    rings match the thumb's real motion. Verified on a real cache: +30 deg moves the
    thumb tip ~38 mm toward the pinky MCP, mirrored (left) hands symmetric."""
    JW = np.asarray(JW, float)
    n = len(parents)
    kids = build_children(parents)
    # palm normal from wrist(0), index1(1), pinky1(7)
    palm_n = np.cross(JW[1] - JW[0], JW[7] - JW[0])
    palm_n = palm_n / (np.linalg.norm(palm_n) + 1e-9)
    out = np.zeros((n, 3, 3))
    for j in range(n):
        if j == 0:
            aim = JW[4] - JW[0]                  # wrist -> middle1 (stable forward)
        elif kids[j]:
            aim = JW[kids[j][0]] - JW[j]         # toward child
        else:
            aim = JW[j] - JW[parents[j]]         # fingertip: continue parent bone
        z = aim / (np.linalg.norm(aim) + 1e-9)
        if n == 16 and j in THUMB_JOINTS:
            x = palm_n - z * (z @ palm_n)        # flexion axis: palm_n perp to bone
            if np.linalg.norm(x) > 1e-6:         # (degenerate = bone along palm_n ->
                x = x / np.linalg.norm(x)        #  fall through to the generic frame)
                out[j] = np.column_stack([x, np.cross(z, x), z])
                continue
        up = palm_n
        x = np.cross(up, z)
        if np.linalg.norm(x) < 1e-6:             # bone parallel to up -> fallback
            up = np.array([0.0, 1.0, 0.0])
            x = np.cross(up, z)
        x = x / (np.linalg.norm(x) + 1e-9)
        y = np.cross(z, x)
        out[j] = np.column_stack([x, y, z])
    return out


def make_xforms(JW, Rmats):
    """(n,4,4) world transforms from positions (n,3) + rotations (n,3,3)."""
    JW = np.asarray(JW, float)
    n = JW.shape[0]
    M = np.tile(np.eye(4), (n, 1, 1))
    M[:, :3, :3] = Rmats
    M[:, :3, 3] = JW
    return M


def fk_edit(T, parents, local_rot=None):
    """Edited world transforms from reference world frames T (n,4,4) plus per-joint
    LOCAL extra rotations local_rot (n,3,3). Propagates down the tree (rotating a
    parent carries its whole finger). local_rot=None -> returns T unchanged."""
    if local_rot is None:
        return np.asarray(T, float).copy()
    T = np.asarray(T, float)
    n = T.shape[0]
    Tinv = np.linalg.inv(T)
    E = np.zeros_like(T)
    for j in range(n):                            # MANO parents always precede children
        dR = np.eye(4)
        dR[:3, :3] = local_rot[j]
        p = parents[j]
        if p < 0:
            E[j] = T[j] @ dR
        else:
            local = Tinv[p] @ T[j]                # rest local offset parent->joint
            E[j] = E[p] @ local @ dR
    return E


def lbs(VW, T, E, W):
    """Additive linear blend skinning.
    VW (N,3) world verts, T/E (n,4,4) reference/edited world frames, W (N,n) weights.
    delta_j = E_j @ inv(T_j); out_i = sum_j W[i,j] * delta_j * VW_i.
    With E == T every delta is identity, so out == VW exactly."""
    VW = np.asarray(VW, float)
    delta = np.asarray(E, float) @ np.linalg.inv(np.asarray(T, float))   # (n,4,4)
    N = VW.shape[0]
    Vh = np.concatenate([VW, np.ones((N, 1))], axis=1)                   # (N,4)
    out = np.zeros((N, 3))
    W = np.asarray(W, float)
    for j in range(delta.shape[0]):
        out += W[:, j:j + 1] * (Vh @ delta[j].T)[:, :3]
    return out


def pack_transform(R):
    """Math 3x3 (columns = local axes) -> Houdini/KineFX 'transform' 9-floats.
    Houdini uses row-vector convention, so its joint matrix has ROWS = local axes;
    that's R transposed. Storing this makes Rig Pose's handles bone-aligned."""
    return [float(x) for x in np.asarray(R, float).T.flatten()]


def unpack_transform(vals):
    """Houdini/KineFX 'transform' 9-floats -> math 3x3 (columns = local axes)."""
    return np.asarray(vals, float).reshape(3, 3).T


def axis_angle(axis, deg):
    """3x3 rotation, Rodrigues."""
    a = np.asarray(axis, float)
    a = a / (np.linalg.norm(a) + 1e-9)
    t = np.radians(deg)
    K = np.array([[0, -a[2], a[1]], [a[2], 0, -a[0]], [-a[1], a[0], 0]])
    return np.eye(3) + np.sin(t) * K + (1 - np.cos(t)) * (K @ K)


def smooth_noise(t, seed, channel, freq):
    """Smooth deterministic pseudo-random scalar in ~[-1, 1] at time t (seconds).

    Three sinusoids at incommensurate frequency ratios (1.0 / 1.83 / 3.11 x freq)
    with seed+channel-derived phases: C-infinity smooth (no pops between frames),
    non-repeating over any practical clip length, and reproducible -- the same
    (t, seed, channel) always gives the same value, so scrubbing, re-rendering and
    exporting all see identical motion. No noise library needed."""
    rs = np.random.RandomState((int(seed) * 7919 + int(channel) * 104729 + 12582917)
                               % (2 ** 31 - 1))
    ph = rs.uniform(0.0, 2.0 * np.pi, 3)
    f = np.array([1.0, 1.83, 3.11]) * float(freq)
    a = np.array([0.55, 0.30, 0.15])
    return float(np.sum(a * np.sin(2.0 * np.pi * f * float(t) + ph)))


def wiggle_xforms(E, t, amount, pos_amp, rot_deg, freq, seed):
    """Rigid 'handheld wobble' of the whole skeleton: smooth-noise translation plus
    smooth-noise rotation about the wrist (joint 0), scaled by `amount`.

    Applied to the posed skeleton E (n,4,4) BEFORE the deform, so the mesh, the
    skeleton output and any Rig Pose edits all ride along together. `amount` is
    meant to be KEYFRAMED: 0 = tracking untouched (returns E exactly), 1 = full
    pos_amp meters / rot_deg degrees of wobble. Rotating about the wrist makes the
    fingertips move more than the palm, which reads as natural hand motion rather
    than a uniform float."""
    E = np.asarray(E, float)
    amount = float(amount)
    if abs(amount) < 1e-9 or E.shape[0] == 0:
        return E.copy()
    # channels 0-2 = translation xyz; 3-5 = rotation xyz (slightly slower)
    tr = np.array([smooth_noise(t, seed, c, freq) for c in range(3)]) \
        * float(pos_amp) * amount
    rn = [smooth_noise(t, seed, 3 + c, float(freq) * 0.8) for c in range(3)]
    R = (axis_angle([1, 0, 0], rn[0] * float(rot_deg) * amount)
         @ axis_angle([0, 1, 0], rn[1] * float(rot_deg) * amount)
         @ axis_angle([0, 0, 1], rn[2] * float(rot_deg) * amount))
    pivot = E[0, :3, 3].copy()                    # wrist
    D = np.eye(4)
    D[:3, :3] = R
    D[:3, 3] = pivot - R @ pivot + tr
    return D @ E
