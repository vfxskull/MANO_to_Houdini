"""
build_mano_to_houdini_hda.py -- generate the "MANO to Houdini" SOP HDA.

Run headless with hython (no UI needed):
    & "C:/Program Files/Side Effects Software/Houdini 21.0.729/bin/hython.exe" build_mano_to_houdini_hda.py

It writes  mano_to_houdini.hda  next to this script.

Public release v1.00. This is the same asset the internal snapshot line called
hand_mesh_loader::4.04 -- v1.00 is the first PUBLIC version number, not a rewrite.
The vX.YZ history in ../CLAUDE.md is the record of how it got here.

The HDA is a SOP-level asset (0 inputs) that:
  - processes a Record3D .r3d into a tracked MANO hand (venv pipeline, own console),
  - loads the cache as mesh and/or 16-joint KineFX skeleton with an additive
    curl/spread rig + Rig Pose handles on top of the tracking,
  - auto-creates /obj/hand_cam from the pipeline's houdini_camera_*.txt on load
    (Create Camera button kept for re-runs),
  - exports the posed result to Alembic / OBJ / BGEO via a temporary ROP (button).

v2.02 (on top of v2.0): mesh winding flipped back per user request (normals reversed),
an animatable whole-hand "Wiggle" (smooth-noise pos+rot about the wrist, keyframe the
Amount during tracking-loss blends), and the camera auto-creates on first load.
"""
import os
import hou

HERE = os.path.dirname(os.path.abspath(__file__))
HDA_FILE = os.path.join(HERE, "mano_to_houdini.hda")
TYPE_NAME = "mano_to_houdini::1.00"
TYPE_LABEL = "MANO to Houdini 1.00"

# default tool paths baked as parm defaults (overridable on the asset)
# The venv setup_env.py builds, as a Houdini variable so it resolves per-user at cook
# time rather than baking this build machine's home directory into the asset.
PYEXE_DEFAULT = "$HOME/.venvs/hand_mano310/Scripts/python.exe"
# Blank, not this machine's paths: OnCreated fills them in from wherever the .hda
# actually sits (see ONCREATED_CODE). Only an .hda moved away from the app — e.g. into
# an otls/ folder — starts blank, and then the Setup tab is the place to set it.
SCRIPT_DEFAULT = ""
MANO_SKIN_DEFAULT = ""
# locate a dart_assets folder for the DART bake. DART is not shipped with this repo
# (licensed separately) — point HAND_DART_ASSETS at your own download, or drop it next
# to the app. Empty default just means the DART Assets parm starts blank.
import glob as _glob
_dart = ([os.environ.get("HAND_DART_ASSETS") or ""] +
         [os.path.join(HERE, "..", "dart_assets")] +
         sorted(_glob.glob(os.path.join(HERE, "..", "..", "*", "dart_assets")), reverse=True))
DART_ASSETS_DEFAULT = next((os.path.normpath(p).replace("\\", "/")
                            for p in _dart if p and os.path.isdir(p)), "")

# ---- Stage 1: build the reference (tracked) KineFX skeleton T for this frame ----
SKEL_REF_CODE = r'''
import os, json, sys, importlib
import numpy as np
node = hou.pwd(); geo = node.geometry(); hda = node.parent()
base = (hda.evalParm("cachedir") or "").strip()
if not base:
    raise hou.NodeWarning("Set 'Take Output Folder' on the MANO to Houdini node.")
appdir = os.path.dirname((hda.evalParm("script") or "").strip())
if appdir and appdir not in sys.path:
    sys.path.insert(0, appdir)
try:
    import hand_rig_core as core; importlib.reload(core)
except Exception as e:
    raise hou.NodeWarning("Can't import hand_rig_core from:\n%s\n(%s)" % (appdir, e))
mano = os.path.join(base, "mano_rgb")
if not os.path.isfile(os.path.join(mano, "mano_verts.npy")):
    raise hou.NodeWarning(
        "No cache found here:\n%s\n\nCheck 'Take Output Folder' points at the take "
        "(the folder holding mano_rgb/), or run Process .r3d first." % mano)
if not (os.path.isfile(os.path.join(mano, "mano_joints.npy"))
        and os.path.isfile(os.path.join(mano, "mano_skel.json"))):
    raise hou.NodeWarning(
        "Cache found but no skeleton yet:\n%s\n\nClick 'Build / Rebuild Skeleton'." % mano)
meta = {}
mp = os.path.join(mano, "meta.json")
if os.path.isfile(mp):
    with open(mp) as _f:
        meta = json.load(_f)
R = meta.get("R", [[1,0,0],[0,1,0],[0,0,1]]); OFF = meta.get("offset", [0,0,0])
Rf, Off_f = core.load_cam_track(mano)              # moving camera -> per-frame R/offset; else None
J = np.load(os.path.join(mano, "mano_joints.npy"))
with open(os.path.join(mano, "mano_skel.json")) as _f:
    sk = json.load(_f)
parents = list(sk["parents"]); names = list(sk["names"])
k = max(0, min(J.shape[0]-1, int(hou.frame())-1))
Rk, OFFk = core.placement_at(k, R, OFF, Rf, Off_f)
JW = core.cam_to_world(J[k], Rk, OFFk)
Rmats = core.aim_frames(JW, parents)
# v4.01 DART wrist bone: in DART mode (and only if the DART cache exists), append joint 16
# "wrist_ctrl" at the base of the closed-wrist stump, aimed down the stump. It drives ONLY the
# cap verts (see deform's feathered weights); MANO mode leaves the skeleton at 16 joints.
_dverts = os.path.join(base, "mano_dart", "verts.npy")
if int(hda.evalParm("meshtype")) == 1 and os.path.isfile(_dverts):
    _dv = np.load(_dverts)
    _cap_w = core.cam_to_world(_dv[min(k, _dv.shape[0]-1)][778:], Rk, OFFk)
    _tip, _Rw, _ = core.dart_wrist_frame(_cap_w, JW[0])
    # wrist_ctrl sits AT the wrist joint (the hinge), wrist_tip at the far end -> ONE straight
    # bone wrist->tip. The zero-length joint0->wrist_ctrl link is skipped when drawing bones.
    JW = np.vstack([JW, JW[0][None], _tip[None]])
    Rmats = np.concatenate([Rmats, _Rw[None], _Rw[None]], axis=0)
    names += ["wrist_ctrl", "wrist_tip"]; parents += [0, len(names) - 2]
T = core.make_xforms(JW, Rmats)
geo.addAttrib(hou.attribType.Point, "name", "")
geo.addAttrib(hou.attribType.Point, "transform", (1.0,0,0,0,1.0,0,0,0,1.0))
pts = []
for i in range(T.shape[0]):
    pt = geo.createPoint(); pt.setPosition(hou.Vector3(T[i,:3,3].tolist()))
    pt.setAttribValue("name", names[i] if i < len(names) else "joint%d" % i)
    pt.setAttribValue("transform", core.pack_transform(T[i,:3,:3]))
    pts.append(pt)
for i, p in enumerate(parents):
    if p is None or p < 0:
        continue
    if np.linalg.norm(T[p,:3,3] - T[i,:3,3]) < 1e-5:       # skip a zero-length link (wrist_ctrl
        continue                                           # sits on the wrist -> one bone only)
    ln = geo.createPolygon(); ln.setIsClosed(False)
    ln.addVertex(pts[p]); ln.addVertex(pts[i])
geo.addAttrib(hou.attribType.Global, "src_frame", 0)
geo.setGlobalAttribValue("src_frame", k)
'''

# ---- Stage 2: apply the curl/spread sliders -> slider-posed skeleton ----
APPLY_SLIDERS_CODE = r'''
import os, sys, importlib
import numpy as np
node = hou.pwd(); geo = node.geometry(); hda = node.parent()
appdir = os.path.dirname((hda.evalParm("script") or "").strip())
if appdir and appdir not in sys.path:
    sys.path.insert(0, appdir)
import hand_rig_core as core; importlib.reload(core)
ig = node.inputs()[0].geometry() if (node.inputs() and node.inputs()[0]) else None
if ig is not None and len(geo.points()) == 0:
    geo.merge(ig)
pts = geo.points(); n = len(pts)
if n:
    T = np.tile(np.eye(4), (n, 1, 1))
    for i, pt in enumerate(pts):
        T[i,:3,:3] = core.unpack_transform(pt.attribValue("transform"))
        T[i,:3,3]  = np.array(pt.position())
    parents = core.parents_for(n)
    fingers = {"thumb":[13,14,15],"index":[1,2,3],"middle":[4,5,6],"ring":[10,11,12],"pinky":[7,8,9]}
    # curl about local X, spread about local Y. aim_frames builds the THUMB frame with
    # local X = flexion axis (palm normal perp to bone), so the thumb curls (folds toward
    # the palm) like a real thumb instead of swinging sideways about its bone. v2.0 sign
    # convention: a POSITIVE curl (incl. 'All Fingers Curl') folds every finger AND the
    # thumb into the fist -- the finger axes are -X and the thumb +X so all five share
    # that intuitive sign (v1.08 was the mirror image: fist on negative).
    axes = {"index":([-1,0,0],[0,1,0]),"middle":([-1,0,0],[0,1,0]),"ring":([-1,0,0],[0,1,0]),
            "pinky":([-1,0,0],[0,1,0]),"thumb":([1,0,0],[0,1,0])}
    allc = hda.evalParm("curl_all")
    local = np.tile(np.eye(3), (n, 1, 1)); edited = False
    if n >= 16:                                          # joints 0..15 are always the MANO hand
        for f, js in fingers.items():
            cdeg = hda.evalParm("curl_"+f) + allc; sdeg = hda.evalParm("spread_"+f)
            ca, sa = axes[f]
            for idx, jj in enumerate(js):
                Rj = np.eye(3); do_c = abs(cdeg) > 1e-6; do_s = (idx == 0 and abs(sdeg) > 1e-6)
                if do_c: Rj = Rj @ core.axis_angle(ca, cdeg)
                if do_s: Rj = Rj @ core.axis_angle(sa, sdeg)
                if do_c or do_s:
                    local[jj] = Rj; edited = True
    if n >= 17:                                          # v4.01 DART wrist bone -> joint 16 (wrist_ctrl)
        # local frame: +Z down the stump -> Bend about X, Side about Y, Twist about Z. wrist_tip
        # (joint 17) has no local rotation -- it rides along as a child so the stump stays rigid.
        wb = hda.evalParm("wrist_bend"); wsd = hda.evalParm("wrist_side"); wt = hda.evalParm("wrist_twist")
        if abs(wb) > 1e-6 or abs(wsd) > 1e-6 or abs(wt) > 1e-6:
            local[16] = (core.axis_angle([1,0,0], wb)
                         @ core.axis_angle([0,1,0], wsd)
                         @ core.axis_angle([0,0,1], wt))
            edited = True
    E = core.fk_edit(T, parents, local if edited else None)
    # Wiggle: keyframeable whole-hand wobble (smooth noise, pos + rot about the wrist) to break
    # up the too-smooth interpolation the tracker produces where it loses the hand and blends
    # between two good positions. Amount 0 = bypass exactly.
    #   Smoothed Range (v3.03): the tracker writes mano_repaired.npy (1 = a blended/held frame,
    #   0 = a raw tracked frame). This slider mixes the per-frame wiggle weight from 1 EVERYWHERE
    #   (0 = wiggle the whole range, old behaviour) to the mask ONLY (1 = wiggle just the blended
    #   frames -- exactly the parts that lost their natural wobble). weight = 1 - sr*(1 - mask).
    w_amt = hda.evalParm("wiggle_amt")
    if abs(w_amt) > 1e-9:
        fps = hou.fps() or 30.0
        tsec = (hou.frame() - 1.0) / fps
        sr = float(hda.evalParm("wiggle_smoothrange"))          # 0..1
        wgt = 1.0
        if sr > 1e-9:
            base = (hda.evalParm("cachedir") or "").strip()
            mp = os.path.join(base, "mano_rgb", "mano_repaired.npy") if base else ""
            m = None
            if mp and os.path.isfile(mp):
                try:
                    m = np.load(mp).astype(np.float32)
                except Exception:
                    m = None
            if m is not None and len(m):
                win = int(round(fps * 0.3)); win = max(1, win | 1)   # ~0.3 s, odd
                if win >= 3 and len(m) >= win:                       # feather so it ramps in/out
                    ker = np.ones(win, np.float32) / win
                    m = np.convolve(np.pad(m, win // 2, mode="edge"), ker, mode="valid")
                    m = np.clip(m, 0.0, 1.0)
                ki = max(0, min(len(m) - 1, int(hou.frame()) - 1))
                wgt = 1.0 - sr * (1.0 - float(m[ki]))
            # no mask on disk (older cache) -> wgt stays 1.0 (wiggle whole range)
        w_eff = w_amt * wgt
        if abs(w_eff) > 1e-9:
            E = core.wiggle_xforms(E, tsec, w_eff,
                                   hda.evalParm("wiggle_pos"),
                                   hda.evalParm("wiggle_rot"),
                                   hda.evalParm("wiggle_freq"),
                                   int(hda.evalParm("wiggle_seed")))
    for i, pt in enumerate(pts):
        pt.setPosition(hou.Vector3(E[i,:3,3].tolist()))
        pt.setAttribValue("transform", core.pack_transform(E[i,:3,:3]))
'''

# ---- Stage 3: additive LBS. in0 = posed skeleton (E), in1 = reference (T) ----
DEFORM_CODE = r'''
import os, json, sys, importlib
import numpy as np
node = hou.pwd(); geo = node.geometry(); hda = node.parent()
base = (hda.evalParm("cachedir") or "").strip()
mode = int(hda.evalParm("buildmode"))
if not base:
    raise hou.NodeWarning("Set 'Take Output Folder' on the MANO to Houdini node.")
appdir = os.path.dirname((hda.evalParm("script") or "").strip())
if appdir and appdir not in sys.path:
    sys.path.insert(0, appdir)
import hand_rig_core as core; importlib.reload(core)
geo.clear()
ins = node.inputs()
def read_skel(g):
    pp = g.points(); m = len(pp); M = np.tile(np.eye(4), (m, 1, 1)); nm = []
    for i, pt in enumerate(pp):
        M[i,:3,:3] = core.unpack_transform(pt.attribValue("transform"))
        M[i,:3,3]  = np.array(pt.position()); nm.append(pt.attribValue("name"))
    return M, nm
Eg = ins[0].geometry() if len(ins) > 0 and ins[0] else None   # posed skeleton (Rig Pose)
Tg = ins[1].geometry() if len(ins) > 1 and ins[1] else None   # reference T
if Eg is None or Tg is None:
    raise hou.NodeWarning("Deform inputs not connected (internal wiring).")
E, nmE = read_skel(Eg); T, nmT = read_skel(Tg)
order = {nm: i for i, nm in enumerate(nmE)}
E = E[[order[nm] for nm in nmT]]                       # align E to T by joint name
mano = os.path.join(base, "mano_rgb")
if not os.path.isfile(os.path.join(mano, "mano_verts.npy")):
    raise hou.NodeWarning(                             # friendly empty, not a raw np.load crash
        "No cache yet:\n%s\n\nPick a .r3d and click 'Process .r3d -> Cache' - the hand "
        "loads automatically when it finishes." % mano)
if len(nmT) == 0:                                       # verts exist but skeleton not built
    raise hou.NodeWarning(                             # -> clean empty, not 778 collapsed pts
        "Skeleton not built yet:\n%s\n\nIt builds automatically during Process, or click "
        "'Build / Rebuild Skeleton'." % mano)
meta = {}
mp = os.path.join(mano, "meta.json")
if os.path.isfile(mp):
    with open(mp) as _f:
        meta = json.load(_f)
R = meta.get("R", [[1,0,0],[0,1,0],[0,0,1]]); OFF = meta.get("offset", [0,0,0])
Rf, Off_f = core.load_cam_track(mano)                  # moving camera -> per-frame R/offset; else None
meshtype = int(hda.evalParm("meshtype"))               # 0 = MANO, 1 = DART
want_mesh = mode in (0, 2); want_skel = mode in (1, 2); src_k = 0
if want_mesh:
    uv = fvt = None                                    # per-corner UVs (vertex attribute)
    if meshtype == 1:                                  # DART hand (842 verts, closed wrist)
        nd = os.path.join(base, "mano_dart")
        vp = os.path.join(nd, "verts.npy")
        if not os.path.isfile(vp):
            raise hou.NodeWarning("No DART cache yet. Click 'Build DART Hand' (then Reload Geometry).\n%s" % nd)
        verts = np.load(vp)
        mw = np.load(os.path.join(mano, "mano_weights.npy"))   # MANO 778 weights (778, 16)
        NM = mw.shape[0]                                        # 778 MANO verts
        if "wrist_ctrl" in nmT:                                # v4.01: DART wrist bone present
            # Wrist-bone weight fades smoothly along the wrist axis (core.dart_wrist_skin): the
            # stump top is rigid, the fade crosses the seam and bleeds into the palm by the 'Wrist
            # Blend' amount so the wrist/hand junction is soft, not a hard step. Palm verts keep
            # their MANO weights scaled by (1-w); cap verts put (1-w) on joint 0. Base pose (E==T)
            # exact regardless -> tracked DART mesh unchanged. wrist_tip carries no skin.
            W = np.zeros((verts.shape[1], len(nmT)), np.float32)
            _ci = nmT.index("wrist_ctrl")
            _jf = np.load(os.path.join(mano, "mano_joints.npy"))
            _fk = max(0, min(verts.shape[0]-1, int(hou.frame())-1))
            _blend = float(hda.evalParm("wrist_blend")) if hda.parm("wrist_blend") is not None else 1.0
            _w = core.dart_wrist_skin(verts[_fk], _jf[min(_fk, _jf.shape[0]-1), 0], n_mano=NM, blend=_blend)
            W[:NM, :mw.shape[1]] = mw * (1.0 - _w[:NM])[:, None]   # palm keeps MANO, scaled down
            W[:NM, _ci] = _w[:NM]                                  # palm near the wrist follows the bone
            W[NM:, _ci] = _w[NM:]                                  # cap body -> wrist bone
            W[NM:, 0] = 1.0 - _w[NM:]                              # cap seam -> wrist joint (welded)
        else:
            W = np.zeros((verts.shape[1], mw.shape[1]), np.float32)
            W[:NM] = mw                                         # 0..777 = MANO
            W[NM:, 0] = 1.0                                     # 778.. wrist verts -> wrist joint
        fvp = os.path.join(nd, "dart_face_v.npy")
        up = os.path.join(nd, "dart_uv.npy"); fp2 = os.path.join(nd, "dart_face_vt.npy")
        if os.path.isfile(fvp) and os.path.isfile(up) and os.path.isfile(fp2):
            faces = np.load(fvp); uv = np.load(up); fvt = np.load(fp2)
        else:
            faces = np.load(os.path.join(nd, "faces.npy"))
    else:                                              # MANO mesh (778 verts)
        verts = np.load(os.path.join(mano, "mano_verts.npy"))
        W = np.load(os.path.join(mano, "mano_weights.npy"))
        tf = os.path.join(appdir, "mano_tex_faces.npy")        # DART-derived UV, shipped
        up = os.path.join(appdir, "mano_uv.npy"); fp2 = os.path.join(appdir, "mano_face_vt.npy")
        if os.path.isfile(tf) and os.path.isfile(up) and os.path.isfile(fp2):
            faces = np.load(tf); uv = np.load(up); fvt = np.load(fp2)
        else:
            faces = np.load(os.path.join(mano, "mano_faces.npy"))
    src_k = max(0, min(verts.shape[0]-1, int(hou.frame())-1))
    Rk, OFFk = core.placement_at(src_k, R, OFF, Rf, Off_f)
    VW = core.cam_to_world(verts[src_k], Rk, OFFk)
    VW = core.lbs(VW, T, E, W)                          # base exact; pose rides on top
    mpts = geo.createPoints(VW.tolist())
    if uv is not None:
        geo.addAttrib(hou.attribType.Vertex, "uv", (0.0, 0.0, 0.0))
    for fi, tri in enumerate(faces):
        poly = geo.createPolygon()
        for ci in range(len(tri) - 1, -1, -1):     # v3.02: winding REVERSED again (normals
            vi = tri[ci]                           # flipped outward, user request 2026-07-15)
            vtx = poly.addVertex(mpts[int(vi)])
            if uv is not None and fi < len(fvt):
                u_ = uv[int(fvt[fi][ci])]
                vtx.setAttribValue("uv", (float(u_[0]), float(u_[1]), 0.0))
if want_skel:
    geo.addAttrib(hou.attribType.Point, "name", "")
    geo.addAttrib(hou.attribType.Point, "transform", (1.0,0,0,0,1.0,0,0,0,1.0))
    jpts = []
    for i in range(E.shape[0]):
        pt = geo.createPoint(); pt.setPosition(hou.Vector3(E[i,:3,3].tolist()))
        pt.setAttribValue("name", nmT[i])
        pt.setAttribValue("transform", core.pack_transform(E[i,:3,:3]))
        jpts.append(pt)
    parents = core.parents_for(E.shape[0])
    for i, p in enumerate(parents):
        if p < 0:
            continue
        if np.linalg.norm(E[p,:3,3] - E[i,:3,3]) < 1e-5:   # skip zero-length link (wrist_ctrl on wrist)
            continue
        ln = geo.createPolygon(); ln.setIsClosed(False)
        ln.addVertex(jpts[p]); ln.addVertex(jpts[i])
geo.addAttrib(hou.attribType.Global, "src_frame", 0)
geo.setGlobalAttribValue("src_frame", src_k)
# v3.04: expose the blend state. mano_repaired.npy marks frames the tracker (or reblend.py)
# bridged between two valid poses. Detail attrib @blending (0/1) for visualization; when
# 'Tint Blended Frames' is on, those frames render red so you can spot exactly when it blends.
blending = 0
try:
    mrp = os.path.join(mano, "mano_repaired.npy")
    if os.path.isfile(mrp):
        _m = np.load(mrp)
        if len(_m):
            _ki = max(0, min(len(_m) - 1, int(hou.frame()) - 1))
            blending = int(_m[_ki] > 0)
except Exception:
    blending = 0
geo.addAttrib(hou.attribType.Global, "blending", 0)
geo.setGlobalAttribValue("blending", blending)
if blending and want_mesh and int(hda.evalParm("tint_blend") or 0):
    geo.addAttrib(hou.attribType.Point, "Cd", (1.0, 1.0, 1.0))
    for _pt in geo.points():
        _pt.setAttribValue("Cd", (1.0, 0.15, 0.15))
'''


RELOAD_CB = r'''
node = kwargs["node"]
node.hdaModule().refresh(node)
'''

# ---- "Process .r3d" button: run the tracking pipeline in its own console ----
# NOTE: Houdini sets PYTHONHOME to its own python311; if that leaks into the venv
# (3.10) interpreter, it loads Houdini's stdlib and crashes on import. We strip the
# PYTHON* vars from the child env. We also run through a .bat that pauses, so any
# error stays visible instead of the console flashing shut.
PROCESS_CB = r'''
import os, subprocess, tempfile
node = kwargs["node"]
r3d    = (node.evalParm("r3d") or "").strip()
pyexe  = (node.evalParm("pyexe") or "").strip()
script = (node.evalParm("script") or "").strip()
outdir = (node.evalParm("outdir") or "").strip()
start  = int(node.evalParm("rstart"))
end    = int(node.evalParm("rend"))

def norm(p):
    return os.path.normpath(p) if p else p

errs = []
if not r3d or not (os.path.isfile(r3d) or os.path.isdir(r3d)):
    errs.append("Pick valid footage (.r3d, a video, or any frame of an image sequence):\n  %s" % r3d)
if not pyexe or not os.path.isfile(pyexe):
    errs.append("Python Exe not found:\n  %s" % pyexe)
if not script or not os.path.isfile(script):
    errs.append("Pipeline Script not found:\n  %s" % script)

if errs:
    hou.ui.displayMessage("\n\n".join(errs), severity=hou.severityType.Error)
else:
    r3d_n, pyexe_n, script_n = norm(r3d), norm(pyexe), norm(script)
    stem = node.hdaModule().footage_stem(r3d_n)
    # an image sequence lives INSIDE its folder, so the take's parent is one level up
    _ext = os.path.splitext(r3d_n)[1].lower()
    _is_seq = os.path.isdir(r3d_n) or _ext in (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp")
    _src_dir = (r3d_n if os.path.isdir(r3d_n) else os.path.dirname(r3d_n))
    base = norm(outdir) if outdir else (os.path.dirname(_src_dir) if _is_seq else _src_dir)
    # each Process makes a NEW versioned subfolder: <base>/<footage-name>_v### (v001, v002, ...)
    out_base = node.hdaModule().next_version_dir(base, stem)

    hands = node.parm("hands").evalAsString() if node.parm("hands") is not None else "auto"
    parts = ['"%s"' % pyexe_n, '"%s"' % script_n, '"%s"' % r3d_n,
             "--start", str(start), "--end", str(end),
             "--out", '"%s"' % out_base]        # tracker writes straight into the versioned folder
    if hands != "auto":
        parts += ["--hands", hands]
    _anchor = node.parm("depth_anchor").evalAsString() if node.parm("depth_anchor") is not None else "auto"
    if _anchor != "auto":
        parts += ["--depth_anchor", _anchor]
    _camera = node.parm("camera").evalAsString() if node.parm("camera") is not None else "auto"
    if _camera != "auto":
        parts += ["--camera", _camera]
    # v4.04: no Depth Pro flag to pass. On a .r3d the tracker now ALWAYS runs Depth Pro -- it
    # needs it for the --dp_mask hand mask, so the exported pass comes along for free.
    # Input FPS = the rate the hand is TRACKED at (auto-detected for video/.r3d, manual for
    # image sequences). Output FPS = the rate the hand/plate/depth are WRITTEN at.
    parts += ["--fps_in", str(node.evalParm("fps_in"))]
    parts += ["--fps", str(node.evalParm("fps_out"))]
    cmdline = " ".join(parts)

    # stage 2: zero-lag de-flicker (Savitzky-Golay); stage 3: KineFX skeleton.
    smooth_script = os.path.join(os.path.dirname(script_n), "mano_smooth.py")
    skel_script = os.path.join(os.path.dirname(script_n), "export_skeleton.py")
    spos = int(node.evalParm("smooth_pos")); sart = int(node.evalParm("smooth_art"))

    # sentinel the .bat writes when the whole pipeline succeeds; the loader watches for
    # it and auto-cooks, so the hand appears with no "Reload Geometry" click needed.
    done_marker = os.path.join(out_base, "_process_done.txt")
    try:
        if os.path.exists(done_marker):
            os.remove(done_marker)
    except Exception:
        pass

    bat = os.path.join(tempfile.gettempdir(), "hand_process_%s.bat" % stem)
    with open(bat, "w") as f:
        f.write("@echo off\n")
        f.write('title Hand Tracking - %s\n' % stem)
        f.write('echo Processing "%s"\n' % os.path.basename(r3d_n))
        f.write("echo.\n")
        f.write(cmdline + "\n")
        f.write("if errorlevel 1 goto failed\n")
        f.write("echo.\n")
        f.write("echo --- De-flicker (zero-lag smoothing) ---\n")
        f.write('"%s" "%s" --dir "%s" --pos %d --art %d\n'
                % (pyexe_n, smooth_script, out_base, spos, sart))
        f.write("echo.\n")
        f.write("echo --- Building skeleton ---\n")
        f.write('"%s" "%s" "%s"\n' % (pyexe_n, skel_script, out_base))
        f.write('echo done> "%s"\n' % norm(done_marker))   # signal Houdini to auto-load
        f.write("goto done\n")
        f.write(":failed\n")
        f.write("echo *** Tracking failed - skeleton skipped. ***\n")
        f.write(":done\n")
        f.write("echo.\n")
        f.write("echo ============================================================\n")
        f.write("echo  Finished. The hand loads in Houdini automatically.\n")
        f.write("echo  (close this window)\n")
        f.write("echo ============================================================\n")
        f.write("pause\n")

    # strip Houdini's python env so the venv (3.10) interpreter starts cleanly
    env = node.hdaModule().clean_env()

    CREATE_NEW_CONSOLE = 0x00000010
    subprocess.Popen(["cmd", "/c", bat], creationflags=CREATE_NEW_CONSOLE, env=env)

    out_fwd = out_base.replace("\\", "/")
    node.parm("cachedir").set(out_fwd)   # point the loader at the (pending) cache
    # auto-load: a stable PythonModule watcher polls (via the UI event loop, non-blocking)
    # for the sentinel the .bat writes on success, then recooks so the hand appears.
    try:
        node.hdaModule().watch_for_cache(node, os.path.normpath(done_marker))
    except Exception:
        pass

    hou.ui.displayMessage(
        "Processing started in a new console window.\n\n"
        "The hand loads here automatically when it finishes, and the tracked "
        "camera (/obj/hand_cam) is created automatically with it - no button "
        "clicks needed.\n\n"
        "Output -> %s" % out_fwd)
'''

# ---- HDA Python Module: shared helpers (callable via node.hdaModule()) ----
MODULE_CODE = r'''
import os, json, subprocess

# --- auto-load: cook the loader when the Process console finishes -------------------
# A single UI event-loop callback (stable module function, not a transient closure)
# polls a registry of pending nodes for their sentinel file. This is the robust place
# for it: the module namespace persists, so os/hou stay resolvable when it fires.
_AUTOLOAD = {}          # node path -> (sentinel path, node)

def refresh(node):
    """Force the WHOLE internal chain to re-read from disk. A downstream-only force
    (just 'deform') leaves 'skel_ref' caching whatever it read last -- e.g. an empty
    skeleton from before Process/Build Skeleton wrote the files -- so the mesh would
    never update. Cooking each stage in order re-reads the fresh .npy every time."""
    for nm in ("skel_ref", "apply_sliders", "pose_handles", "deform"):
        c = node.node(nm)
        if c is not None:
            try:
                c.cook(force=True)
            except Exception:
                pass
    # v2.02: auto-create the tracked camera the first time a take loads (every load
    # path -- auto-load after Process, Reload, Build Skeleton, Smooth -- funnels
    # through refresh). No-op if /obj/hand_cam already exists (the Create Camera
    # button still force-updates it) or if the take has no houdini_camera_*.txt yet.
    try:
        import hou
        if hou.node("/obj/hand_cam") is None:
            create_camera(node)
    except Exception:
        pass

def _autoload_tick():
    import hou
    finished = []
    for key, (marker, node) in list(_AUTOLOAD.items()):
        try:
            node.path()                      # raises if the node was deleted
        except Exception:
            finished.append(key); continue
        if os.path.exists(marker):
            try:
                refresh(node)                # re-read the .npy from disk (whole chain)
            except Exception:
                pass
            try:
                os.remove(marker)
            except Exception:
                pass
            finished.append(key)
    for key in finished:
        _AUTOLOAD.pop(key, None)
    if not _AUTOLOAD:                         # nothing left to watch -> unregister
        try:
            import hou; hou.ui.removeEventLoopCallback(_autoload_tick)
        except Exception:
            pass

def watch_for_cache(node, marker):
    """Register (idempotently) the non-blocking watcher so the loader cooks itself when
    the Process console writes <out_base>/_process_done.txt -- no manual Reload needed."""
    import hou
    _AUTOLOAD[node.path()] = (marker, node)
    try:
        already = _autoload_tick in hou.ui.eventLoopCallbacks()
    except Exception:
        already = False
    if not already:
        try:
            hou.ui.addEventLoopCallback(_autoload_tick)
        except Exception:
            pass

def clean_env():
    """A copy of the environment with Houdini's python vars stripped, so the
    venv (3.10) interpreter starts cleanly instead of loading Houdini's stdlib."""
    env = os.environ.copy()
    for k in ("PYTHONHOME", "PYTHONPATH", "PYTHONSTARTUP", "HOUDINI_PYTHONHOME"):
        env.pop(k, None)
    return env

IMAGE_EXT = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp")

def footage_stem(path):
    """Output folder name for a source. An image SEQUENCE is named by its containing
    folder (not by 'frame.0001'); a .r3d / video is named by its own filename."""
    p = os.path.normpath(path)
    if os.path.isdir(p):
        return os.path.basename(p)
    if os.path.splitext(p)[1].lower() in IMAGE_EXT:
        return os.path.basename(os.path.dirname(p))
    return os.path.splitext(os.path.basename(p))[0]

def footage_ok(path):
    return bool(path) and (os.path.isfile(path) or os.path.isdir(path))

def next_version_dir(base, stem):
    """Next free <base>/<stem>_v### folder (v001, v002, ...). Each Process run gets a new
    one so successive hand tracks of the same footage never overwrite each other. Scans the
    existing <stem>_v### siblings and returns max+1 (v001 if none / base doesn't exist yet)."""
    import re, glob
    pat = re.compile(re.escape(stem) + r"_v(\d+)$")
    mx = 0
    for p in glob.glob(os.path.join(base, stem + "_v*")):
        m = pat.match(os.path.basename(os.path.normpath(p)))
        if m and os.path.isdir(p):
            mx = max(mx, int(m.group(1)))
    return os.path.join(base, "%s_v%03d" % (stem, mx + 1))

def detect_range(node):
    """Run mano_from_rgb.py --info on the chosen footage and set Start/End frames.
    Returns the info dict, None if no valid footage/tools, or ('err', msg) on failure."""
    r3d    = (node.evalParm("r3d") or "").strip()
    pyexe  = (node.evalParm("pyexe") or "").strip()
    script = (node.evalParm("script") or "").strip()
    if not (footage_ok(r3d) and os.path.isfile(pyexe) and os.path.isfile(script)):
        return None
    try:
        r = subprocess.run([pyexe, script, r3d, "--info",
                            "--fps_in", str(node.evalParm("fps_in") or 30.0)],
                           env=clean_env(), capture_output=True, text=True, timeout=60)
        if r.returncode != 0:
            return ("err", (r.stderr.strip()[-600:] or "non-zero exit"))
        info = json.loads(r.stdout.strip().splitlines()[-1])
    except Exception as e:
        return ("err", repr(e))
    n = int(info.get("frames", 0))
    if n > 0:
        node.parm("rstart").set(0)
        node.parm("rend").set(n - 1)
    # auto-detect the Input FPS from the footage when it carries one (video / .r3d).
    # An image sequence has no intrinsic rate: --info just echoes the current Input FPS
    # back, so this is a no-op there and the user's manual value is kept.
    try:
        f = float(info.get("fps", 0) or 0)
        if f > 0 and node.parm("fps_in") is not None:
            node.parm("fps_in").set(round(f, 3))
    except Exception:
        pass
    return info

def build_skeleton(node):
    """Run export_skeleton.py on the CURRENT cache (no GPU, no re-tracking).
    Returns (True, stdout) on success or (False, message) on failure."""
    base   = (node.evalParm("cachedir") or "").strip()
    pyexe  = (node.evalParm("pyexe") or "").strip()
    script = (node.evalParm("script") or "").strip()
    if not base:
        return (False, "Set 'Take Output Folder' first.")
    skel = os.path.join(os.path.dirname(script), "export_skeleton.py")
    if not (os.path.isfile(pyexe) and os.path.isfile(skel)):
        return (False, "Missing python.exe or export_skeleton.py:\n  %s\n  %s" % (pyexe, skel))
    try:
        r = subprocess.run([pyexe, skel, base], env=clean_env(),
                           capture_output=True, text=True, timeout=300)
    except Exception as e:
        return (False, repr(e))
    if r.returncode != 0:
        return (False, (r.stderr.strip()[-800:] or "non-zero exit"))
    return (True, r.stdout.strip()[-800:])

def smooth_cache(node):
    """Zero-lag Savitzky-Golay de-flicker of the current cache, then rebuild the
    skeleton from the smoothed verts. Fast, no GPU. Returns (True, msg)/(False, msg)."""
    base   = (node.evalParm("cachedir") or "").strip()
    pyexe  = (node.evalParm("pyexe") or "").strip()
    script = (node.evalParm("script") or "").strip()
    if not base:
        return (False, "Set 'Take Output Folder' first.")
    sdir = os.path.dirname(script)
    smooth = os.path.join(sdir, "mano_smooth.py")
    skel = os.path.join(sdir, "export_skeleton.py")
    if not (os.path.isfile(pyexe) and os.path.isfile(smooth)):
        return (False, "Missing python.exe or mano_smooth.py.")
    pos = int(node.evalParm("smooth_pos")); art = int(node.evalParm("smooth_art"))
    try:
        r = subprocess.run([pyexe, smooth, "--dir", base, "--pos", str(pos), "--art", str(art)],
                           env=clean_env(), capture_output=True, text=True, timeout=300)
        if r.returncode != 0:
            return (False, (r.stderr.strip()[-800:] or "smooth failed"))
        out = r.stdout.strip()
        if os.path.isfile(skel):            # joints come from the smoothed verts
            subprocess.run([pyexe, skel, base], env=clean_env(),
                           capture_output=True, text=True, timeout=300)
    except Exception as e:
        return (False, repr(e))
    return (True, out[-600:])

def reblend_cache(node):
    """Offline re-blend: override the tracker's valid/bad selection and re-bridge the flagged
    frames (reblend.py, no re-track). Then re-smooth + rebuild the skeleton so the result matches
    the normal pipeline. Reads Force Bad/Good Frames + Flip Sensitivity. (True, msg)/(False, msg)."""
    base   = (node.evalParm("cachedir") or "").strip()
    pyexe  = (node.evalParm("pyexe") or "").strip()
    script = (node.evalParm("script") or "").strip()
    if not base:
        return (False, "Set 'Take Output Folder' first.")
    sdir = os.path.dirname(script)
    tool = os.path.join(sdir, "reblend.py")
    if not (os.path.isfile(pyexe) and os.path.isfile(tool)):
        return (False, "Missing python.exe or reblend.py.")
    if not os.path.isfile(os.path.join(base, "mano_rgb", "mano_raw.npz")):
        return (False, "This cache has no mano_raw.npz (tracked before v3.04).\n\n"
                       "Re-Process the footage once with this version, then Re-blend works "
                       "instantly with no re-track.")
    bad = (node.evalParm("reblend_bad") or "").strip()
    good = (node.evalParm("reblend_good") or "").strip()
    flipk = float(node.evalParm("reblend_flipk"))
    cmd = [pyexe, tool, "--dir", base, "--flip-k", str(flipk)]
    if bad:
        cmd += ["--force-bad", bad]
    if good:
        cmd += ["--force-good", good]
    try:
        r = subprocess.run(cmd, env=clean_env(), capture_output=True, text=True, timeout=600)
        if r.returncode != 0:
            return (False, (r.stderr.strip()[-800:] or "re-blend failed"))
        out = r.stdout.strip()
        # re-smooth from the new verts + rebuild the skeleton (mirror the Process post-steps)
        smooth = os.path.join(sdir, "mano_smooth.py"); skel = os.path.join(sdir, "export_skeleton.py")
        pos = int(node.evalParm("smooth_pos")); art = int(node.evalParm("smooth_art"))
        if os.path.isfile(smooth):
            subprocess.run([pyexe, smooth, "--dir", base, "--pos", str(pos), "--art", str(art)],
                           env=clean_env(), capture_output=True, text=True, timeout=300)
        if os.path.isfile(skel):
            subprocess.run([pyexe, skel, base], env=clean_env(),
                           capture_output=True, text=True, timeout=300)
    except Exception as e:
        return (False, repr(e))
    return (True, out[-600:])

def setup_material(node):
    """Create + assign the skin material for the CURRENT Mesh Type (v4.03).

    MANO and DART do NOT share a UV space (original-mano vs mano++), so one texture cannot serve
    both -- the button follows Mesh Type instead of always doing MANO:
      MANO -> the 'MANO Skin (diffuse)' parm (a shipped app asset, original-mano UV).
      DART -> <cachedir>/mano_dart/tex/diffuse.png, the mano++-UV skin that Build DART Hand
              copied into the cache. Needs the DART cache to exist.
    Shader names are kept in separate namespaces ('mano_<texture>' vs 'dart_<take>') because BOTH
    textures are called diffuse.png -- a shared name would make one mesh type stomp the other's
    shader. Returns (True, "<mode>|<shader path>") or (False, message).
    """
    import re
    dart = (node.parm("meshtype") is not None and node.evalParm("meshtype") == 1)
    if dart:
        base = (node.evalParm("cachedir") or "").strip()
        if not base:
            return (False, "Set 'Take Output Folder' first.")
        diff = os.path.join(base, "mano_dart", "tex", "diffuse.png")
        if not os.path.isfile(diff):
            return (False, "No DART skin in this take:\n%s\n\nClick 'Build DART Hand' first (it "
                           "bakes mano_dart/ and copies the DART skin in), or switch Mesh Type "
                           "to MANO." % diff)
        name = "dart_" + re.sub(r"[^A-Za-z0-9_]", "_", os.path.basename(os.path.normpath(base)))
    else:
        diff = (node.evalParm("mano_skin") or "").strip()
        if not diff or not os.path.isfile(diff):
            return (False, "Skin texture not found:\n%s\n\nPoint 'MANO Skin (diffuse)' at a "
                           ".png (the shipped mano_skin/diffuse.png, or any DART skin)." % diff)
        name = "mano_" + re.sub(r"[^A-Za-z0-9_]", "_", os.path.splitext(os.path.basename(diff))[0])
    mat = hou.node("/mat") or hou.node("/").createNode("matnet", "mat")
    shader = mat.node(name)
    if shader is None:
        try:
            shader = mat.createNode("principledshader::2.0", name)
        except Exception:
            shader = mat.createNode("principledshader", name)
    def tryset(parm, val):
        p = shader.parm(parm)
        if p is not None:
            try: p.set(val)
            except Exception: pass
    tryset("basecolor_useTexture", 1); tryset("basecolor_texture", diff.replace("\\", "/"))
    geoobj = node.parent()
    if geoobj is not None and geoobj.parm("shop_materialpath") is not None:
        geoobj.parm("shop_materialpath").set(shader.path())
    return (True, "%s|%s" % ("DART" if dart else "MANO", shader.path()))

def create_camera(node):
    """Run the pipeline's houdini_camera_*.txt to create/update /obj/hand_cam.
    A SOP *cook* can't make objects, but a button callback can -- so the manual
    'paste into the Python Shell' step is gone. Returns (True, cam path) or
    (False, message)."""
    import hou, glob
    base = (node.evalParm("cachedir") or "").strip()
    if not base:
        return (False, "Set 'Take Output Folder' first.")
    matches = sorted(glob.glob(os.path.join(base, "houdini_camera_*.txt")))
    if not matches:
        return (False, "No houdini_camera_*.txt found in:\n%s\n\nRun Process first." % base)
    path = matches[0]
    try:
        with open(path) as f:
            code = f.read()
        exec(compile(code, path, "exec"), {"hou": hou, "__name__": "__hand_cam__"})
    except Exception as e:
        return (False, "Camera script failed:\n%s\n\n%r" % (path, e))
    cam = hou.node("/obj/hand_cam")
    return (True, cam.path() if cam else "(script ran, but /obj/hand_cam not found)")
'''

# ---- "Detect Frame Range" button ----
DETECT_CB = r'''
node = kwargs["node"]
info = node.hdaModule().detect_range(node)
if info is None:
    hou.ui.displayMessage("Pick valid footage first (.r3d, a video, or any frame of an image sequence).",
                          severity=hou.severityType.Warning)
elif isinstance(info, tuple):
    hou.ui.displayMessage("Could not read clip:\n\n" + info[1], severity=hou.severityType.Error)
else:
    hou.ui.displayMessage(
        "Frames: %d   @ %s fps\nResolution: %sx%s\n\nStart / End set to 0 - %d."
        % (info["frames"], info.get("fps", "?"), info.get("width", "?"),
           info.get("height", "?"), info["frames"] - 1))
'''

# ---- "Build / Rebuild Skeleton" button (runs export_skeleton on the current cache) ----
BUILDSKEL_CB = r'''
node = kwargs["node"]
ok, msg = node.hdaModule().build_skeleton(node)
if ok:
    try:
        node.hdaModule().refresh(node)             # re-read whole chain so it shows
    except Exception:
        pass
    hou.ui.displayMessage(
        "Skeleton built for the current cache.\n\n%s\n\n"
        "Set Build Mode to 'Skeleton' or 'Both' to see it." % msg)
else:
    hou.ui.displayMessage("Could not build skeleton:\n\n" + msg,
                          severity=hou.severityType.Error)
'''

# ---- "Smooth Cache (de-flicker)" button ----
SMOOTH_CB = r'''
node = kwargs["node"]
ok, msg = node.hdaModule().smooth_cache(node)
if ok:
    try:
        node.hdaModule().refresh(node)
    except Exception:
        pass
    hou.ui.displayMessage(
        "Zero-lag de-flicker applied (Savitzky-Golay).\n\n%s\n\n"
        "Raise Pos/Art windows for more smoothing, then click again." % msg)
else:
    hou.ui.displayMessage("Could not smooth:\n\n" + msg, severity=hou.severityType.Error)
'''

# ---- "Re-blend Cache" button: offline re-selection + re-bridge (reblend.py, no re-track) ----
REBLEND_CB = r'''
node = kwargs["node"]
ok, msg = node.hdaModule().reblend_cache(node)
if ok:
    try:
        node.hdaModule().refresh(node)
    except Exception:
        pass
    hou.ui.displayMessage(
        "Re-blend done.\n\n%s\n\nForce Bad Frames = ranges to bridge; Force Good Frames = keep; "
        "Flip Sensitivity tunes the auto-detector. Turn on 'Tint Blended Frames' to see exactly "
        "which frames are bridged (they show red)." % msg)
else:
    hou.ui.displayMessage("Could not re-blend:\n\n" + msg, severity=hou.severityType.Error)
'''

# ---- "Build DART Cache" button: runs mano_to_dart.py + export_dart_uv.py ----
BUILDDARTCACHE_CB = r'''
import os, subprocess, tempfile
node = kwargs["node"]
base   = (node.evalParm("cachedir") or "").strip()
pyexe  = (node.evalParm("pyexe") or "").strip()
script = (node.evalParm("script") or "").strip()
dart   = (node.evalParm("dart_assets") or "").strip()
sdir = os.path.dirname(script)
tool = os.path.join(sdir, "mano_to_dart.py")
uvtool = os.path.join(sdir, "export_dart_uv.py")
errs = []
if not base or not os.path.isdir(os.path.join(base, "mano_rgb")):
    errs.append("Set 'Take Output Folder' to a take with mano_rgb/ (Process a .r3d first).")
if not os.path.isfile(pyexe):
    errs.append("Python Exe not found:\n  %s" % pyexe)
if not os.path.isfile(tool):
    errs.append("mano_to_dart.py not found:\n  %s" % tool)
if not dart or not os.path.isdir(dart):
    errs.append("Set 'DART Assets' to a dart_assets/ folder (ships in older app versions).")
if errs:
    hou.ui.displayMessage("\n\n".join(errs), severity=hou.severityType.Error)
else:
    base_n = os.path.normpath(base); pyexe_n = os.path.normpath(pyexe)
    tool_n = os.path.normpath(tool); dart_n = os.path.normpath(dart); uv_n = os.path.normpath(uvtool)
    line = '"%s" "%s" --dir "%s" --dart "%s"' % (pyexe_n, tool_n, base_n, dart_n)
    uvline = '"%s" "%s" "%s"' % (pyexe_n, uv_n, base_n)
    bat = os.path.join(tempfile.gettempdir(), "hand_dart_bake.bat")
    with open(bat, "w") as f:
        f.write("@echo off\n")
        f.write("title DART bake\n")
        f.write("echo Building the DART hand (842 verts, closed wrist + skin)...\n")
        f.write("echo.\n")
        f.write(line + "\n")
        f.write("if errorlevel 1 goto done\n")
        f.write(uvline + "\n")
        f.write(":done\n")
        f.write("echo.\n")
        f.write("echo ============================================================\n")
        f.write("echo  Done. Back in Houdini: click Reload Geometry.\n")
        f.write("echo ============================================================\n")
        f.write("pause\n")
    env = node.hdaModule().clean_env()
    subprocess.Popen(["cmd", "/c", bat], creationflags=0x00000010, env=env)
    if node.parm("meshtype") is not None:
        node.parm("meshtype").set(1)                  # switch to DART now (loads once the bake finishes)
    hou.ui.displayMessage(
        "DART bake started in a new console (fast, no GPU).\n\n"
        "Mesh Type is set to DART. When the console finishes, click Reload Geometry.\n\n"
        "Output -> %s" % os.path.join(base_n, "mano_dart"))
'''

# ---- "Setup Material" button (v4.03: follows Mesh Type -- MANO skin or the take's DART skin) ----
SETUPMANOMAT_CB = r'''
node = kwargs["node"]
ok, msg = node.hdaModule().setup_material(node)
if ok:
    mode, path = msg.split("|", 1)
    hou.ui.displayMessage(
        "%s skin material created and assigned to the parent geo:\n%s\n\n"
        "Turn on textured viewport display to see it. (MANO and DART use different UV spaces, so "
        "each Mesh Type gets its own material -- click this again after switching Mesh Type.)"
        % (mode, path))
else:
    hou.ui.displayMessage("Could not set up the material:\n\n" + msg,
                          severity=hou.severityType.Error)
'''

# ---- "Create Camera" button: exec houdini_camera_*.txt -> /obj/hand_cam ----
CREATECAM_CB = r'''
node = kwargs["node"]
ok, msg = node.hdaModule().create_camera(node)
if ok:
    hou.ui.displayMessage(
        "Camera created/updated:\n%s\n\nLook through it in the viewport; the take's "
        "backplate is set as its background image." % msg)
else:
    hou.ui.displayMessage("Could not create the camera:\n\n" + msg,
                          severity=hou.severityType.Warning)
'''

# ---- OnCreated: open "1) Process Footage" on a brand-new node (v4.03) ----
# Guarded because this runs on EVERY node creation: an exception here would surface as a Houdini
# error popup on something as innocent as dropping the asset down.
ONCREATED_CODE = r'''
try:
    _p = kwargs["node"].parm("process_fld")     # collapsible folder state: 1 = open
    if _p is not None:
        _p.set(1)
except Exception:
    pass

# Point the Setup-tab paths at the app folder holding this .hda, so a fresh clone works
# without editing them by hand. Skipped for any file that isn't actually there, which
# leaves an .hda copied into otls/ (away from the app) showing the blank default.
try:
    import os as _os
    _defn = kwargs["node"].type().definition()
    _app = _os.path.dirname(_os.path.dirname(_defn.libraryFilePath())) if _defn else ""
    for _name, _rel in (("script", ("src", "mano_from_rgb.py")),
                        ("mano_skin", ("mano_skin", "diffuse.png"))):
        _f = _os.path.join(_app, *_rel)
        _parm = kwargs["node"].parm(_name)
        if _app and _parm is not None and _os.path.isfile(_f):
            _parm.set(_f.replace("\\", "/"))
except Exception:
    pass
'''


def build():
    if os.path.exists(HDA_FILE):
        os.remove(HDA_FILE)

    obj = hou.node("/obj")
    container = obj.createNode("geo", "hda_build_tmp")
    # build the SOP network that will BECOME the asset (single hand):
    #   skel_ref(T) -> apply_sliders -> pose_handles(rigpose) -> deform <- skel_ref(T)
    # node NAMES can't hold the '::' of the versioned type; the type name is set
    # by createDigitalAsset(name=TYPE_NAME) below.
    subnet = container.createNode("subnet", "mano_to_houdini_build")
    skel_ref = subnet.createNode("python", "skel_ref")
    skel_ref.parm("python").set(SKEL_REF_CODE)
    sliders = subnet.createNode("python", "apply_sliders")
    sliders.parm("python").set(APPLY_SLIDERS_CODE)
    sliders.setInput(0, skel_ref)
    rigpose = subnet.createNode("kinefx::rigpose", "pose_handles")
    rigpose.setInput(0, sliders)
    deform = subnet.createNode("python", "deform")
    deform.parm("python").set(DEFORM_CODE)
    deform.setInput(0, rigpose)        # in0 = posed skeleton (E) from the embedded Rig Pose
    deform.setInput(1, skel_ref)       # in1 = reference skeleton (T)
    outsop = subnet.createNode("output", "output0")
    outsop.setInput(0, deform)
    subnet.layoutChildren()

    asset = subnet.createDigitalAsset(
        name=TYPE_NAME,
        hda_file_name=HDA_FILE,
        description=TYPE_LABEL,
        min_num_inputs=0,
        max_num_inputs=0,
        ignore_external_references=True,
    )
    hda_def = asset.type().definition()

    # ---- parameter interface ----
    ptg = asset.parmTemplateGroup()

    # 1) Process .r3d -> cache
    r3d = hou.StringParmTemplate(
        "r3d", "Footage", 1,
        string_type=hou.stringParmType.FileReference,
        file_type=hou.fileType.Any,
        tags={"filechooser_pattern": "*.r3d *.mp4 *.mov *.m4v *.avi *.mkv "
                                     "*.jpg *.jpeg *.png *.tif *.tiff *.bmp",
              "filechooser_mode": "read"},
        script_callback="kwargs['node'].hdaModule().detect_range(kwargs['node'])",
        script_callback_language=hou.scriptLanguage.Python,
        help="What to track. Either a plain VIDEO (.mp4/.mov), an IMAGE SEQUENCE (pick any "
             "one frame - its siblings in that folder are used, and the FOLDER names the "
             "take), or a Record3D .r3d. Video/sequence need a STATIC camera with a visible "
             "background. Picking one auto-detects the frame range.")
    depth_anchor = hou.MenuParmTemplate(
        "depth_anchor", "Depth Anchor",
        menu_items=("auto", "hybrid", "wilor", "depth"),
        menu_labels=("Auto (recommended)", "Hybrid - no swim, no breathing",
                     "WiLoR - locks to plate, swims in 3D",
                     "Depth map - best 3D, breathes"),
        default_value=0,
        help="How the palm's metric depth is decided. Auto = the LiDAR for a .r3d, Hybrid "
             "for video/sequence. Hybrid takes the depth map's slow trend and WiLoR's fast "
             "detail: measured LiDAR-level lock to the plate with the 3D 'swim' removed. "
             "Ignored for .r3d unless you override it.")
    camera = hou.MenuParmTemplate(
        "camera", "Camera",
        menu_items=("auto", "static", "moving"),
        menu_labels=("Auto", "Static", "Moving (.r3d required)"),
        default_value=0,
        help="Camera model. Static = one fixed camera (the world orientation comes from a "
             "single frame) -- correct for a tripod, and the ONLY option for a plain "
             "video/image sequence. Moving = animate the Houdini camera from the .r3d's "
             "per-frame ARKit track so a travelling shot stays locked to the plate -- REQUIRES "
             "a Record3D .r3d. Auto = Moving when a .r3d actually travelled (> ~5 cm / 5 deg), "
             "otherwise Static.")
    fps_in = hou.FloatParmTemplate(
        "fps_in", "Input FPS", 1, default_value=(30.0,), min=1.0, max=240.0,
        help="The rate the footage was shot at -- the hand is TRACKED at this rate (more "
             "input frames = more data). Auto-detected from a video or .r3d when you pick "
             "it (Detect Frame Range refreshes it). An image sequence carries no frame "
             "rate, so set it here (default 30).")
    fps_out = hou.FloatParmTemplate(
        "fps_out", "Output FPS", 1, default_value=(30.0,), min=1.0, max=240.0,
        help="The rate the RESULTS are written at. The tracked hand, the background plate "
             "and the depth sequence are resampled from the Input FPS down to this rate "
             "(e.g. track a 60 fps clip, deliver it at 30). Default 30.")
    outdir = hou.StringParmTemplate(
        "outdir", "Output Folder (optional)", 1, default_value=("$HIP/hand_tracking_files",),
        string_type=hou.stringParmType.FileReference,
        file_type=hou.fileType.Directory,
        help="Where to write results. Default $HIP/hand_tracking_files (next to the saved "
             ".hip). Empty = next to the footage. Each Process makes a NEW versioned "
             "subfolder <footage-name>_v### here (e.g. 01_Stress_Test_v001), holding "
             "mano_rgb/, plate/, Depth_Pro_Sequence/ (plus LiDAR_Depth_Sequence/ for a .r3d). "
             "Take Output Folder is auto-set to it.")
    rstart = hou.IntParmTemplate(
        "rstart", "Start Frame", 1, default_value=(0,),
        help="First source frame to track.")
    rend = hou.IntParmTemplate(
        "rend", "End Frame", 1, default_value=(-1,), min=-1, min_is_strict=True,
        help="Last source frame (-1 = last).")
    detect_btn = hou.ButtonParmTemplate(
        "detect", "Detect Frame Range",
        script_callback=DETECT_CB,
        script_callback_language=hou.scriptLanguage.Python,
        help="Read the clip's frame count (fast, no GPU) and set Start/End to 0 - last.")
    process_btn = hou.ButtonParmTemplate(
        "process", "▶   P R O C E S S   F O O T A G E   →   C A C H E",
        script_callback=PROCESS_CB,
        script_callback_language=hou.scriptLanguage.Python,
        help="Run the tracking pipeline (venv Python) in a new console. The hand loads "
             "here automatically when it finishes. Video/sequence add a Depth Pro pass "
             "(~1.3 s/frame) on top of WiLoR.")
    # v4.04 layout (user-requested): the everyday controls first, then Process, then the two
    # "set once and forget" menus (Depth Anchor / Camera) at the bottom behind a separator.
    rend_fps_sep = hou.SeparatorParmTemplate("rend_fps_sep")       # End Frame | Input FPS
    process_anchor_sep = hou.SeparatorParmTemplate("process_anchor_sep")  # Process | Depth Anchor
    process_fld = hou.FolderParmTemplate(
        "process_fld", "1) Process Footage",
        parm_templates=(r3d, outdir, rstart, rend, rend_fps_sep,
                        fps_in, fps_out, detect_btn, process_btn, process_anchor_sep,
                        depth_anchor, camera),
        # v4.03: this folder starts OPEN on a new node -- done by the OnCreated section (see
        # ONCREATED_CODE). NOT via default_value here: that is accepted by the constructor but
        # silently dropped when the DialogScript is written (verified).
        folder_type=hou.folderType.Collapsible)

    # 2) Loaded cache
    cachedir = hou.StringParmTemplate(
        "cachedir", "Take Output Folder", 1, default_value=("$HIP/hand_tracking_files",),
        string_type=hou.stringParmType.FileReference,
        file_type=hou.fileType.Directory,
        help="Folder holding the take's output (mano_rgb/ + houdini_camera_*.txt). Defaults "
             "to $HIP/hand_tracking_files (next to the saved .hip). Process auto-fills this "
             "and the hand loads automatically when tracking finishes.")
    buildmode = hou.MenuParmTemplate(
        "buildmode", "Build Mode",
        menu_items=("0", "1", "2"),
        menu_labels=("Mesh", "Skeleton", "Both"),
        default_value=0,
        help="Mesh = the MANO surface; Skeleton = the 16-joint KineFX skeleton; "
             "Both = overlay. Skeleton needs mano_joints.npy (Build Skeleton makes it).")
    buildskel_btn = hou.ButtonParmTemplate(
        "buildskel", "Build / Rebuild Skeleton",
        script_callback=BUILDSKEL_CB,
        script_callback_language=hou.scriptLanguage.Python,
        help="Generate mano_joints.npy / mano_weights.npy / mano_skel.json for the "
             "current cache (fast, no GPU). Use this for takes tracked before v1.01.")
    smooth_pos = hou.IntParmTemplate(
        "smooth_pos", "Smooth: Position Window", 1, default_value=(15,), min=1, max=61,
        help="Savitzky-Golay window for whole-hand drift (bigger = smoother). Odd values.")
    smooth_art = hou.IntParmTemplate(
        "smooth_art", "Smooth: Articulation Window", 1, default_value=(7,), min=1, max=61,
        help="Savitzky-Golay window for finger shimmer (bigger = smoother). Odd values.")
    smooth_btn = hou.ButtonParmTemplate(
        "smooth", "Smooth Cache (de-flicker)",
        script_callback=SMOOTH_CB,
        script_callback_language=hou.scriptLanguage.Python,
        help="Zero-lag Savitzky-Golay de-flicker of the current cache (fast, no GPU), "
             "then rebuild the skeleton. Re-runnable from the raw with any window.")
    meshtype = hou.MenuParmTemplate(
        "meshtype", "Mesh Type",
        menu_items=("0", "1"),
        menu_labels=("MANO (778)", "DART (842)"),
        default_value=0,
        help="MANO = fast 778-vert mesh; DART = MANO with a closed wrist (842) + DART "
             "skin. Both driven by the SAME rig.")
    mano_skin = hou.StringParmTemplate(
        "mano_skin", "MANO Skin (diffuse)", 1, default_value=(MANO_SKIN_DEFAULT,),
        string_type=hou.stringParmType.FileReference, file_type=hou.fileType.Image,
        help="Diffuse texture for the MANO mesh (the shipped DART skin, or any DART "
             "skin from dart_assets/texture&accessories/).")
    setupmanomat_btn = hou.ButtonParmTemplate(
        "setupmanomat", "Setup Material",
        script_callback=SETUPMANOMAT_CB,
        script_callback_language=hou.scriptLanguage.Python,
        help="Create a principled shader for the CURRENT Mesh Type and assign it to the parent "
             "geo. MANO uses the 'MANO Skin (diffuse)' parm; DART uses the take's own "
             "mano_dart/tex/diffuse.png (baked by Build DART Hand). MANO and DART have different "
             "UV spaces, so they get separate materials -- click this again after switching Mesh "
             "Type. (Parm is still named 'setupmanomat' so old .hip files keep working.)")
    dart_assets = hou.StringParmTemplate(
        "dart_assets", "DART Assets", 1, default_value=(DART_ASSETS_DEFAULT,),
        string_type=hou.stringParmType.FileReference, file_type=hou.fileType.Directory,
        help="Path to a dart_assets/ folder (ships in older app versions, e.g. v0.17). "
             "Needed only to bake the DART mesh.")
    builddartcache_btn = hou.ButtonParmTemplate(
        "builddartcache", "Build DART Hand",
        script_callback=BUILDDARTCACHE_CB,
        script_callback_language=hou.scriptLanguage.Python,
        help="Bake the DART hand (mano_dart/: 842-vert closed-wrist mesh + UV + skin) and switch "
             "Mesh Type to DART. Fast, no GPU; needs mano_rgb/ and DART Assets. Click Reload "
             "Geometry when the console finishes.")
    reload_btn = hou.ButtonParmTemplate(
        "reloadgeo", "Reload Geometry",
        script_callback=RELOAD_CB,
        script_callback_language=hou.scriptLanguage.Python,
        help="Force a recook after re-running the pipeline (it re-reads the .npy from disk).")
    createcam_btn = hou.ButtonParmTemplate(
        "createcam", "Create Camera (/obj/hand_cam)",
        script_callback=CREATECAM_CB,
        script_callback_language=hou.scriptLanguage.Python,
        help="Re-run the take's houdini_camera_*.txt to create/update /obj/hand_cam "
             "(tracked camera + backplate). The camera is already created "
             "AUTOMATICALLY when a take loads; this button force-updates it.")
    skel_smooth_sep = hou.SeparatorParmTemplate("skel_smooth_sep")   # between Build Skeleton + Smooth
    smooth_mesh_sep = hou.SeparatorParmTemplate("smooth_mesh_sep")   # below Smooth Cache
    mat_reload_sep = hou.SeparatorParmTemplate("mat_reload_sep")     # v4.03: Setup Material | Reload
    # ---- Re-blend: fix the tracker's valid/bad selection (lives in the "3) Fix Issues" tab) ----
    reblend_bad = hou.StringParmTemplate(
        "reblend_bad", "Force Bad Frames", 1, default_value=("",),
        help="Frames to treat as BAD and bridge, e.g. '48-63, 120' (Houdini frame numbers). "
             "They are dropped from the valid set and re-blended from the nearest GOOD frames "
             "OUTSIDE them -- the main fix when a bad frame was used as a blend endpoint. "
             "Then click Re-blend Cache.")
    reblend_good = hou.StringParmTemplate(
        "reblend_good", "Force Good Frames", 1, default_value=("",),
        help="Frames to PROTECT from the auto flagging, e.g. '55, 200-210'. Use when a good "
             "frame was wrongly smoothed away -- it gets its real tracked pose back.")
    reblend_flipk = hou.FloatParmTemplate(
        "reblend_flipk", "Flip Sensitivity", 1, default_value=(4.0,), min=0.5, max=20.0,
        help="Auto depth-match sensitivity: LOWER flags more frames as bad (Force Bad/Good "
             "override it per frame). 4.0 = the tracker's default.")
    reblend_btn = hou.ButtonParmTemplate(
        "reblend", "Re-blend Cache (no re-track)",
        script_callback=REBLEND_CB,
        script_callback_language=hou.scriptLanguage.Python,
        help="Re-run ONLY the valid/bad selection + bridge with the overrides above, then "
             "re-smooth and rebuild the skeleton. Seconds, no GPU tracking. Needs a cache "
             "tracked with v3.04+ (mano_raw.npz) -- re-Process once if this cache is older.")
    tint_blend = hou.ToggleParmTemplate(
        "tint_blend", "Tint Blended Frames", default_value=False,
        help="Colour the hand RED on frames the tracker / re-blend bridged, so you can see "
             "exactly when it is interpolating rather than tracked. (The @blending detail "
             "attribute is written every cook regardless of this toggle.)")
    loader_fld = hou.FolderParmTemplate(
        "loader_fld", "2) Loaded Cache",
        parm_templates=(cachedir, buildmode, buildskel_btn, skel_smooth_sep,
                        smooth_pos, smooth_art, smooth_btn, smooth_mesh_sep,
                        meshtype, builddartcache_btn, setupmanomat_btn, mat_reload_sep,
                        reload_btn, createcam_btn),
        folder_type=hou.folderType.Collapsible)

    # 3) Setup (tool paths)
    pyexe = hou.StringParmTemplate(
        "pyexe", "Python Exe", 1, default_value=(PYEXE_DEFAULT,),
        string_type=hou.stringParmType.FileReference,
        file_type=hou.fileType.Any,
        help="The pipeline venv's python.exe (built by setup_env.py).")
    script = hou.StringParmTemplate(
        "script", "Pipeline Script", 1, default_value=(SCRIPT_DEFAULT,),
        string_type=hou.stringParmType.FileReference,
        file_type=hou.fileType.Any,
        help="Path to mano_from_rgb.py.")
    setup_fld = hou.FolderParmTemplate(
        "setup_fld", "Setup (tool paths)",
        parm_templates=(pyexe, script, mano_skin, dart_assets),
        folder_type=hou.folderType.Collapsible)

    # 3) Rig -- additive finger curl + spread on top of the tracked animation
    def curl(name, label):
        return hou.FloatParmTemplate(
            "curl_" + name, label + " Curl", 1, default_value=(0.0,),
            min=-120.0, max=120.0, min_is_strict=False, max_is_strict=False,
            join_with_next=True,
            help="Degrees of extra flex per joint for the %s, added to the tracking "
                 "(0 = untouched). Positive curls into the palm (fist); negative "
                 "extends." % label.lower())
    def spread(name, label):
        return hou.FloatParmTemplate(
            "spread_" + name, "Spread", 1, default_value=(0.0,),
            min=-60.0, max=60.0, min_is_strict=False, max_is_strict=False,
            help="Sideways rotation of the %s at its base joint, to splay fingers "
                 "apart (avoids fingers overlapping). Negative = other way." % label.lower())
    curl_all = hou.FloatParmTemplate(
        "curl_all", "All Fingers Curl", 1, default_value=(0.0,),
        min=-120.0, max=120.0, min_is_strict=False, max_is_strict=False,
        help="Curl added to every finger (on top of per-finger values). Positive "
             "makes a fist; negative opens the hand.")
    # v4.01 Wrist Orientation -- DART only. Rotates the closed-wrist stump about a bone at the
    # base of the cap (joint "wrist_ctrl"), feathered so the seam stays welded to the palm.
    # No effect on MANO (no wrist cap) or if the DART cache / skeleton lacks the bone.
    wrist_sep = hou.SeparatorParmTemplate("wrist_sep")
    wrist_lbl = hou.LabelParmTemplate("wrist_lbl", "Wrist Orientation (DART)")
    wrist_bend = hou.FloatParmTemplate(
        "wrist_bend", "Wrist Bend", 1, default_value=(0.0,),
        min=-90.0, max=90.0, min_is_strict=False, max_is_strict=False,
        help="Tilt the DART wrist stump up/down (flexion/extension), pivoting at the wrist so "
             "the palm and fingers stay put. DART only.")
    wrist_side = hou.FloatParmTemplate(
        "wrist_side", "Wrist Side", 1, default_value=(0.0,),
        min=-90.0, max=90.0, min_is_strict=False, max_is_strict=False,
        help="Tilt the DART wrist stump side to side (radial/ulnar deviation). DART only.")
    wrist_twist = hou.FloatParmTemplate(
        "wrist_twist", "Wrist Twist", 1, default_value=(0.0,),
        min=-90.0, max=90.0, min_is_strict=False, max_is_strict=False,
        help="Twist the DART wrist stump about its own axis (pronation/supination). DART only.")
    wrist_blend = hou.FloatParmTemplate(
        "wrist_blend", "Wrist Blend", 1, default_value=(1.0,),
        min=0.0, max=1.5, min_is_strict=True, max_is_strict=False,
        help="How softly the wrist bone fades into the hand. 0 = a hard, localized wrist (the "
             "bend sits entirely on the stump); higher values bleed the wrist's influence further "
             "into the palm so the hand surface curves smoothly into the stump. The top of the "
             "stump always stays rigid. Default 1.0. DART only.")
    # Wiggle: keyframeable whole-hand wobble to disguise the too-smooth blend the
    # tracker produces across tracking-loss gaps. Smooth noise (no pops), pos + rot
    # about the wrist, deterministic per seed so renders/exports match the viewport.
    wiggle_sep = hou.SeparatorParmTemplate("wiggle_sep")
    wiggle_smoothrange = hou.FloatParmTemplate(
        "wiggle_smoothrange", "Bad Frames Wiggle", 1, default_value=(0.0,),
        min=0.0, max=1.0, min_is_strict=True, max_is_strict=True,
        help="Where the wobble is applied. The tracker marks the frames it had to blend "
             "between two good positions (which come out unnaturally SMOOTH). 0 = wiggle "
             "the WHOLE range (every frame equally). 1 = wiggle ONLY those blended frames, "
             "so the naturally-tracked parts keep their real motion untouched. Anything "
             "between mixes the two. Needs a cache tracked with v3.03+ (mano_repaired.npy); "
             "on older caches it falls back to whole-range.")
    wiggle_amt = hou.FloatParmTemplate(
        "wiggle_amt", "Wiggle Amount", 1, default_value=(0.0,),
        min=0.0, max=1.0, min_is_strict=False, max_is_strict=False,
        help="Master strength of the hand wobble. 0 = tracking untouched, 1 = full "
             "Position/Rotation amplitude; >1 allowed. With Bad Frames Blending at 1 you can "
             "leave this on a constant value and it only affects the blended frames "
             "(no need to keyframe it over the tracking-loss gaps by hand).")
    wiggle_pos = hou.FloatParmTemplate(
        "wiggle_pos", "Wiggle Position (m)", 1, default_value=(0.01,),
        min=0.0, max=0.05, min_is_strict=False, max_is_strict=False,
        help="Position wobble amplitude in meters at Amount 1 (0.01 = about 1 cm of "
             "drift, a natural handheld scale).")
    wiggle_rot = hou.FloatParmTemplate(
        "wiggle_rot", "Wiggle Rotation (deg)", 1, default_value=(4.0,),
        min=0.0, max=20.0, min_is_strict=False, max_is_strict=False,
        help="Rotation wobble amplitude in degrees at Amount 1, pivoting about the "
             "wrist so the fingertips move more than the palm (reads as natural "
             "hand motion, not a uniform float).")
    wiggle_freq = hou.FloatParmTemplate(
        "wiggle_freq", "Wiggle Frequency (Hz)", 1, default_value=(1.5,),
        min=0.1, max=8.0, min_is_strict=False, max_is_strict=False,
        help="How fast the wobble moves, in cycles per second. ~1-2 Hz feels like "
             "muscle drift; 4+ Hz reads as tremor.")
    wiggle_seed = hou.IntParmTemplate(
        "wiggle_seed", "Wiggle Seed", 1, default_value=(1,),
        help="Changes the random pattern (same seed = identical motion every "
             "cook/render). Bump it if a wobble happens to drift the wrong way.")
    # 3) Fix Issues -- the offline re-blend controls + the Wiggle group (put natural wobble back
    # into the frames the tracker had to blend). Both address the same problem: bad/blended frames.
    fix_fld = hou.FolderParmTemplate(
        "fix_fld", "3) Fix Issues",
        parm_templates=(
            reblend_bad, reblend_good, reblend_flipk, reblend_btn, tint_blend,
            wiggle_sep, wiggle_smoothrange, wiggle_amt, wiggle_pos, wiggle_rot,
            wiggle_freq, wiggle_seed),
        folder_type=hou.folderType.Collapsible)

    rig_fld = hou.FolderParmTemplate(
        "rig_fld", "4) Rig (Fingers Curl + Spread, Wrist Orientation)",
        parm_templates=(
            curl_all,
            curl("thumb", "Thumb"), spread("thumb", "Thumb"),
            curl("index", "Index"), spread("index", "Index"),
            curl("middle", "Middle"), spread("middle", "Middle"),
            curl("ring", "Ring"), spread("ring", "Ring"),
            curl("pinky", "Pinky"), spread("pinky", "Pinky"),
            wrist_sep, wrist_lbl, wrist_bend, wrist_side, wrist_twist, wrist_blend),
        folder_type=hou.folderType.Collapsible)

    for fld in (process_fld, loader_fld, fix_fld, rig_fld, setup_fld):
        ptg.append(fld)
    hda_def.setParmTemplateGroup(ptg)

    # shared Python module (node.hdaModule().detect_range(...), etc.)
    hda_def.addSection("PythonModule", MODULE_CODE)
    hda_def.setExtraFileOption("PythonModule/IsPython", True)

    # v4.03: open "1) Process Footage" on a fresh node. A collapsible folder's open state is an
    # int parm (0 = closed), but its DEFAULT cannot be expressed through the ParmTemplate API --
    # FolderParmTemplate.setDefaultValue() is silently dropped when the DialogScript is written,
    # and groupcollapsible takes no `default` line (both verified). An OnCreated handler is the
    # mechanism that actually works. It fires per NEW node only, so a saved .hip keeps whatever
    # state the user left the folder in.
    hda_def.addSection("OnCreated", ONCREATED_CODE)
    hda_def.setExtraFileOption("OnCreated/IsPython", True)

    # persist contents + interface to the .hda file
    hda_def.save(HDA_FILE, template_node=asset, create_backup=False)

    # tidy the temp build network
    container.destroy()
    print("WROTE", HDA_FILE)


if __name__ == "__main__":
    build()

