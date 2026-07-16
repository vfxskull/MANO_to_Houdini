"""
mano_from_rgb.py -- MANO hand mesh from a Record3D .r3d OR a plain video (v3.00).

No MediaPipe / skeleton / conform. WiLoR gives the mesh + orientation from each RGB
frame; a DEPTH SOURCE gives the metric depth to place it.

Two depth sources (see depth_backend.py), picked by file extension:
  .r3d           iPhone LiDAR + ARKit gravity leveling + real intrinsics. Most accurate.
  .mp4/.mov/...  Apple Depth Pro monocular metric depth. No LiDAR, no ARKit, no
                 intrinsics -- the focal is Depth Pro's own estimate and the world
                 rotation defaults to identity (dial it with --rot). STATIC camera only.

CLI (also driven by the GUI):
  mano_from_rgb.py <src> [--out DIR] [--start S] [--end E] [--preview N] [--hands H]
  mano_from_rgb.py <src> --info        # print frame count / fps / res as JSON and exit

Hands (--hands):
  auto  (default) track the dominant single hand (largest detection per frame)
  right / left    track only that hand
  both            TWO-HAND capture: track the right and left hand from the same
                  frames in one pass. Each hand gets its own standard cache folder:
                    <out>/<stem>/right/mano_rgb/   <out>/<stem>/left/mano_rgb/
                  sharing ONE plate (<out>/<stem>/plate/), ONE camera script and ONE
                  world offset, so the hands keep their true relative placement.
                  Point one Hand Mesh Loader at .../right and a second at .../left.

Outputs (single hand, written DIRECTLY under <out>/ -- no per-take subfolder):
  mano_rgb/mano_verts.npy (L,778,3) camera space    mano_rgb/mano_faces.npy (F,3)
  mano_rgb/meta.json (intrinsics, fps, R, range, hand)   mano_rgb/preview_####.png
  mano_rgb/mano_repaired.npy (blended-frame mask) + mano_raw.npz (raw ingredients for reblend.py)
  plate/frame.####.jpg (backplate, at Output FPS)
  Depth_Pro_Sequence/depth.####.exr (Apple Depth Pro, float metric-metre, native full res, at
                     Output FPS). video/sequence: always. .r3d: only with --depth_pro_r3d, and
                     it is EXPORT ONLY (for comp) -- the .r3d still TRACKS from its LiDAR.
  LiDAR_Depth_Sequence/depth.####.exr (.r3d only, always: the LiDAR map tracking used, 192x256
                     upscaled to the plate)
  houdini_mano_sop_<take>.txt / houdini_camera_<take>.txt at <out>/
"""
import warnings
warnings.filterwarnings("ignore")
import argparse, json, math, os, sys
# OpenCV disables EXR by default (>=4.x); the depth pass is written as float EXR, so opt in
# BEFORE cv2 is imported anywhere (here or lazily inside depth_backend).
os.environ.setdefault("OPENCV_IO_ENABLE_OPENEXR", "1")
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import depth_backend

def apply_tone(img, stops, gamma):
    """Exposure (stops, negative darkens) + gamma on a uint8 image (no-op at 0/1)."""
    if stops == 0.0 and gamma == 1.0:
        return img
    x = img.astype(np.float32) / 255.0 * (2.0 ** stops)
    if gamma != 1.0:
        x = np.clip(x, 0, 1) ** (1.0 / gamma)
    return np.clip(x * 255.0, 0, 255).astype(np.uint8)

ap = argparse.ArgumentParser()
ap.add_argument("r3d", metavar="src", help="a Record3D .r3d, or any video (.mp4/.mov/...)")
ap.add_argument("--rot", type=float, nargs=3, default=None, metavar=("RX", "RY", "RZ"),
                help="VIDEO ONLY: world levelling rotation in degrees (default 0 0 0). "
                     "The .r3d path takes this from the ARKit pose instead.")
ap.add_argument("--focal-normalize", dest="focal_normalize", action="store_true",
                help="VIDEO ONLY: rescale each frame's depth to the clip's median focal. "
                     "Lowers RMSE but couples the error to hand pose - off by default.")
ap.add_argument("--depth_anchor", choices=["auto", "depth", "wilor", "hybrid"], default="auto",
                help="How the palm's metric depth is decided. auto = 'depth' for .r3d "
                     "(trust the LiDAR) and 'hybrid' for video. depth = the depth map alone. "
                     "wilor = WiLoR's own apparent-size depth (locks to the plate, but the "
                     "hand SWIMS in 3D as it curls). hybrid = the depth map's slow trend x "
                     "WiLoR's fast variation: no swim, no breathing. See depth_backend.py.")
ap.add_argument("--camera", choices=["auto", "static", "moving"], default="auto",
                help="Camera model. static = one fixed Houdini camera (the world rotation is "
                     "taken from frame 0; the ONLY option for video/sequence). moving = animate "
                     "the camera from the .r3d's full per-frame ARKit track so a moving shot "
                     "stays locked (REQUIRES .r3d). auto = moving when a .r3d actually moved, "
                     "else static.")
ap.add_argument("--out", default=None, help="output base folder (default: the source folder)")
ap.add_argument("--start", type=int, default=0)
ap.add_argument("--end", type=int, default=-1, help="-1 = last frame")
ap.add_argument("--preview", type=int, default=4, help="number of overlay previews to render")
ap.add_argument("--target", type=float, nargs=3, default=[0.0, 0.257, 0.0],
                help="world point to center the hand's mean position at (camera follows)")
ap.add_argument("--flip_k", type=float, default=4.0,
                help="depth-match sensitivity: flag frames with LiDAR mismatch > median + flip_k*MAD (lower = flags more)")
ap.add_argument("--exposure", type=float, default=0.0, help="plate/preview exposure in stops (negative darkens)")
ap.add_argument("--gamma", type=float, default=1.0, help="plate/preview gamma")
ap.add_argument("--fps", type=float, default=30.0, help="output fps for mesh + plate (tracking stays at source fps)")
ap.add_argument("--hands", choices=["auto", "right", "left", "both"], default="auto",
                help="auto = dominant single hand; right/left = only that hand; "
                     "both = two-hand capture -> <out>/<stem>/right/ + <out>/<stem>/left/")
ap.add_argument("--plate-only", dest="plate_only", action="store_true",
                help="just (re)extract the plate (with exposure/fps) - no tracking/mesh")
ap.add_argument("--fps_in", type=float, default=30.0,
                help="IMAGE SEQUENCE ONLY: the rate the stills were shot at (a still sequence "
                     "carries no frame rate). Sets the time base only.")
ap.add_argument("--dp_mask", choices=["auto", "on", "off"], default="auto",
                help="v4.04, .r3d ONLY: use Apple Depth Pro as a full-res HAND MASK for the "
                     "LiDAR sampling. The LiDAR grid is 192x256, so a sample window near the "
                     "hand's silhouette straddles the background and drags the median; Depth "
                     "Pro resolves the silhouette to ~3 px and says which cells are hand. It "
                     "supplies NO depth value -- LiDAR still does (3.6 mm vs Depth Pro's ~20 "
                     "mm). auto = on for a .r3d (v4.04's whole point), off for video/sequence "
                     "(no LiDAR to mask). off = the v4.03 track, bit-for-bit.")
ap.add_argument("--depth_pro_only", action="store_true",
                help="(re)export ONLY the Apple Depth Pro pass into an existing take -- no "
                     "tracking, no WiLoR, nothing else on disk touched. For 'I already tracked "
                     "this and only later wanted the depth pass'. Implies --depth_pro_r3d on a "
                     ".r3d. Pass the SAME --start/--end/--fps/--fps_in the original run used so "
                     "the EXR numbering lines up with the plate (the HDA replays them from "
                     "meta.json).")
ap.add_argument("--info", action="store_true", help="print clip info as JSON and exit (no model load)")
args = ap.parse_args()

R3D_FILE = os.path.abspath(args.r3d)
SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
IS_SEQ = depth_backend.is_sequence(R3D_FILE)
if IS_SEQ and os.path.isdir(R3D_FILE):
    # a sequence folder names the take; its parent is the project dir
    SEQ_DIR = os.path.normpath(R3D_FILE)
    TAKE_DIR = os.path.dirname(SEQ_DIR)
    STEM = os.path.basename(SEQ_DIR)
elif IS_SEQ:
    # one frame or a glob: the containing FOLDER names the take (not "frame.0001")
    SEQ_DIR = os.path.normpath(os.path.dirname(R3D_FILE))
    TAKE_DIR = os.path.dirname(SEQ_DIR)
    STEM = os.path.basename(SEQ_DIR)
else:
    TAKE_DIR = os.path.dirname(R3D_FILE)
    STEM = os.path.splitext(os.path.basename(R3D_FILE))[0]
TAKE_NAME = os.path.basename(TAKE_DIR) or "Take"
# results are written DIRECTLY into the output folder (no per-take subfolder).
OUT_BASE = os.path.abspath(args.out) if args.out else TAKE_DIR
OUT_DIR = os.path.join(OUT_BASE, "mano_rgb")          # single-hand cache location
TWO_HANDS = (args.hands == "both")

# ---------- source metadata ----------
# --info must stay CHEAP: the GUI/HDA calls it just to fill Start/End. Constructing a mono
# source would load Depth Pro (seconds + VRAM) to estimate the focal, so short-circuit here.
IS_VIDEO = os.path.splitext(R3D_FILE)[1].lower() in depth_backend.VIDEO_EXT
IS_MONO = IS_VIDEO or IS_SEQ
# Fail fast (before Depth Pro even loads): a moving camera needs the .r3d's per-frame ARKit
# track; a plain video/image sequence carries none.
if args.camera == "moving" and IS_MONO and not args.info:
    raise SystemExit("ERROR: Camera = Moving needs a Record3D .r3d (its per-frame ARKit camera "
                     "track). This source is a %s, which has no camera track -- use Camera = "
                     "Static (or Auto)." % ("video" if IS_VIDEO else "image sequence"))
if args.info and IS_SEQ:
    from PIL import Image
    _f = depth_backend.list_sequence(R3D_FILE)
    if not _f:
        raise SystemExit("ERROR: no images found for sequence '%s'" % R3D_FILE)
    with Image.open(_f[0]) as _im:
        _w, _h = _im.size
    print(json.dumps({"frames": len(_f), "fps": args.fps_in, "width": _w, "height": _h,
                      "depth_w": 0, "depth_h": 0, "take": TAKE_NAME, "source": "seq"}))
    raise SystemExit(0)
if args.info and IS_VIDEO:
    import cv2                                    # frame count/fps only: skip Depth Pro
    _c = cv2.VideoCapture(R3D_FILE)
    print(json.dumps({"frames": int(_c.get(cv2.CAP_PROP_FRAME_COUNT)),
                      "fps": float(_c.get(cv2.CAP_PROP_FPS)) or 30.0,
                      "width": int(_c.get(cv2.CAP_PROP_FRAME_WIDTH)),
                      "height": int(_c.get(cv2.CAP_PROP_FRAME_HEIGHT)),
                      "take": TAKE_NAME, "source": "video"}))
    _c.release(); raise SystemExit(0)

SRC = depth_backend.open_source(R3D_FILE, take_name=TAKE_NAME, rot=args.rot,
                                focal_normalize=args.focal_normalize, fps_in=args.fps_in) \
      if IS_MONO else depth_backend.open_source(R3D_FILE, take_name=TAKE_NAME)
RGB_W, RGB_H = SRC.rgb_w, SRC.rgb_h
DEPTH_W, DEPTH_H = SRC.depth_w, SRC.depth_h
fx, fy, cx, cy = SRC.fx, SRC.fy, SRC.cx, SRC.cy
FPS = SRC.fps
N = SRC.n_frames
SX, SY = SRC.sx, SRC.sy
PALM = [0, 5, 9, 13, 17]

if args.info:
    print(json.dumps(SRC.info()))
    raise SystemExit(0)

if not TWO_HANDS:
    os.makedirs(OUT_DIR, exist_ok=True)
START = max(0, args.start)
END = (N - 1) if args.end < 0 else min(args.end, N - 1)
if END < START:
    raise SystemExit(f"bad range: start {START} > end {END}")
L = END - START + 1
print(f"Take '{TAKE_NAME}': {N} frames @ {FPS} fps. Processing {START}..{END} ({L} frames)"
      + (", hands=both" if TWO_HANDS else "") + ".", flush=True)

def write_plate_frame(i, out_path, tone):
    """Backplate frame i. Lossless byte copy when the source can (.r3d, no tone), else encode."""
    import cv2
    if not tone:
        raw = SRC.plate_bytes(i)
        if raw is not None:
            with open(out_path, "wb") as pf:
                pf.write(raw)
            return
    bgr = cv2.cvtColor(SRC.rgb(i), cv2.COLOR_RGB2BGR)
    cv2.imwrite(out_path, apply_tone(bgr, args.exposure, args.gamma) if tone else bgr)

# ---- plate-only: (re)extract just the backplate (exposure + fps), skip all tracking ----
if args.plate_only:
    import cv2
    step = max(1, int(round(FPS / args.fps)))
    plate_src = list(range(START, END + 1, step))
    plate_dir = os.path.join(OUT_BASE, "plate"); os.makedirs(plate_dir, exist_ok=True)
    tone = (args.exposure != 0.0 or args.gamma != 1.0)
    for pos, i in enumerate(plate_src):
        write_plate_frame(i, os.path.join(plate_dir, "frame.{:04d}.jpg".format(pos + 1)), tone)
    print(f"Plate-only: wrote {len(plate_src)} frames @ {FPS/step:.0f} fps to {plate_dir}"
          + (" (tone-adjusted)" if tone else ""), flush=True)
    raise SystemExit(0)

# ---------- the depth passes ----------
# Set up BEFORE the WiLoR import on purpose: --depth_pro_only (re)exports depth from an existing
# take and must not pay WiLoR's load or VRAM for a job that never detects a hand.
import cv2

# output frame rate: the hand is TRACKED at the source fps, but mesh/plate/depth are WRITTEN
# only every `step`-th frame (Output FPS). `step` is needed up here so the depth pass -- saved
# inside the tracking loop -- covers exactly the OUTPUT frames.
step = max(1, int(round(FPS / args.fps)))

# Depth passes: float EXR (metric metres) at the plate's resolution, written during the
# tracking loop for the OUTPUT frames only.
#
#   Depth_Pro_Sequence/     Apple Depth Pro's NATIVE full-res map (never the 256 tracking grid).
#                           mono: the forward already ran for tracking. .r3d: v4.04 runs Depth Pro
#                           anyway (for the --dp_mask tracking mask), so the export is now free
#                           and ALWAYS written -- v4.03's opt-in toggle is gone.
#   LiDAR_Depth_Sequence/   .r3d only, always: the iPhone LiDAR map the track is actually built
#                           on, upscaled 192x256 -> plate.
#
# v4.02 and earlier wrote the LiDAR map into Depth_Pro_Sequence/ on an .r3d -- a misnomer, as
# the r3d path never ran Depth Pro at all. v4.03 made the name honest: Depth_Pro_Sequence/ is
# Depth Pro on every input type, and the LiDAR gets its own folder.
IS_R3D = (SRC.kind == "r3d")
# v4.04: Depth Pro as a full-res hand mask for the LiDAR sampling. auto = on for .r3d (the whole
# point of this version), off for mono (no LiDAR to mask). off => the v4.03 track, bit-for-bit.
DP_MASK = IS_R3D if args.dp_mask == "auto" else (args.dp_mask == "on" and IS_R3D)
depth_dir = os.path.join(OUT_BASE, "Depth_Pro_Sequence")
lidar_dir = os.path.join(OUT_BASE, "LiDAR_Depth_Sequence")
DP = None                   # .r3d only: the Depth Pro companion (mask + exported pass)
if IS_R3D:
    if not args.depth_pro_only:                      # a depth-only re-export leaves the LiDAR alone
        os.makedirs(lidar_dir, exist_ok=True)
    # v4.04 needs Depth Pro for the mask, so it runs on an .r3d unless the mask is off AND we
    # are not exporting. One object serves both consumers -- the forward is cached per frame.
    if DP_MASK or args.depth_pro_only or args.dp_mask != "off":
        os.makedirs(depth_dir, exist_ok=True)
        DP = depth_backend.R3DDepthPro(SRC)
else:
    os.makedirs(depth_dir, exist_ok=True)
DP_EXPORT = DP              # the exported pass reads the same object (no second forward)
_depth_n, _lidar_n = [0], [0]

def _write_depth_exr(dirpath, out_pos, dmap):
    """One float-EXR depth frame (metric metres), resized to the plate if it isn't already."""
    if dmap.shape[:2] != (RGB_H, RGB_W):             # r3d LiDAR is low-res -> match the plate
        dmap = cv2.resize(dmap, (RGB_W, RGB_H), interpolation=cv2.INTER_LINEAR)
    return bool(cv2.imwrite(os.path.join(dirpath, "depth.{:04d}.exr".format(out_pos + 1)),
                            np.ascontiguousarray(dmap, dtype=np.float32)))

def write_depth_output(i, out_pos):
    if not IS_R3D:                                   # mono: Depth Pro, reusing the forward above
        if _write_depth_exr(depth_dir, out_pos, SRC.depth_full(i)):
            _depth_n[0] += 1
        return
    if _write_depth_exr(lidar_dir, out_pos, SRC.depth_full(i)):   # the map tracking used
        _lidar_n[0] += 1
    if DP_EXPORT is not None and _write_depth_exr(depth_dir, out_pos, DP_EXPORT.depth_full(i)):
        _depth_n[0] += 1                             # comp only, focal-corrected to r3d scale

# ---- depth-pro-only: (re)export JUST the Apple Depth Pro pass onto an existing take ----
# For "I already tracked this .r3d and only later decided I want the depth pass" -- no re-track,
# no WiLoR, nothing else on disk is touched. Frame numbering must line up with the plate the
# original run wrote, so the caller (the HDA's Export Depth Pro button) replays that run's
# --start/--end/--fps from meta.json; here we just walk the same OUTPUT frames.
if args.depth_pro_only:
    src_dp = DP_EXPORT if IS_R3D else SRC            # r3d: the side-source; mono: SRC IS Depth Pro
    n_out = len(range(0, L, step))
    _every = ("every source frame" if step == 1 else
              "every %d%s source frame" % (step, {2: "nd", 3: "rd"}.get(step, "th")))
    print("Depth Pro export only: %d output frames (%s, %g -> %g fps). No tracking, no WiLoR."
          % (n_out, _every, FPS, args.fps), flush=True)
    for k in range(0, L, step):
        if _write_depth_exr(depth_dir, k // step, src_dp.depth_full(START + k)):
            _depth_n[0] += 1
        if (k // step) % 20 == 0:
            print("  depth frame %d/%d" % (k // step + 1, n_out), flush=True)
    print("Wrote %d Depth Pro frames (native-res float EXR, metres) to %s%s"
          % (_depth_n[0], depth_dir,
             " [export only -- the track still uses the LiDAR]" if IS_R3D else ""), flush=True)
    SRC.close()
    raise SystemExit(0)

# heavy imports only now
import torch
from wilor_mini.pipelines.wilor_hand_pose3d_estimation_pipeline import WiLorHandPose3dEstimationPipeline

# m: how far Depth Pro may disagree before a LiDAR cell counts as "another surface". The hand
# sits ~0.7 m in front of the wall, so 5 cm separates them with huge margin while never rejecting
# real hand cells. Overridable via env for experiments (see the v4.04 notes in CLAUDE.md: tighten
# it and the mask starts rejecting genuine hand cells rather than finding new background).
DP_MASK_TOL = float(os.environ.get("HAND_DP_MASK_TOL", "0.05"))
# [cells seen, cells rejected, samples that fell back to unmasked, rejected cells that were
#  conf>=2 (i.e. that the tracker would ACTUALLY have used -- the only ones that can change
#  anything; a rejected conf<2 cell was already being ignored, so the mask is redundant there)]
_dp_mask_stats = [0, 0, 0, 0]

def sample_depth_robust(depth, conf, u, v, dpf=None):
    """Robust depth at RGB pixel (u,v). `conf` is None for depth-model sources (no
    confidence map) -- then every valid sample counts as high confidence.

    v4.04 -- `dpf` = Depth Pro's full-res map (metres, focal-corrected), or None for the v4.03
    behaviour. The LiDAR grid is 192x256, so this 5x5 window spans ~37x37 RGB px (~1.3 cm on the
    hand at 0.46 m). Near the hand's silhouette some of those cells straddle the background (the
    wall ~0.7 m behind) and drag the median. Depth Pro resolves the silhouette to ~3 px, so it
    can say which cells sit on the SAME SURFACE as the sample point.

    Depth Pro contributes NO depth value here: it is only ever compared to ITSELF (the cell's
    Depth Pro reading vs the sample point's Depth Pro reading), so its ~20 mm absolute error and
    its focal-scale error cancel and cannot reach the result. The value still comes from LiDAR,
    which is the accurate one (3.6 mm vs ~20 mm RMSE).

    If the mask rejects everything (bad Depth Pro frame, or the sample point itself is off the
    hand) it falls back to the unmasked v4.03 sample, so this can never LOSE a sample that
    v4.03 would have got.
    """
    du, dv = int(round(u * SX)), int(round(v * SY)); high, mid = [], []
    z_ref = None
    if dpf is not None:
        ru, rv = int(round(u)), int(round(v))
        if 0 <= ru < RGB_W and 0 <= rv < RGB_H:
            _z = float(dpf[rv, ru])
            if np.isfinite(_z) and _z > 0:
                z_ref = _z                      # Depth Pro's reading AT the sample point
    for ddv in range(-2, 3):
        for ddu in range(-2, 3):
            x, y = du + ddu, dv + ddv
            if 0 <= x < DEPTH_W and 0 <= y < DEPTH_H:
                d = depth[y, x]
                if d > 0:
                    if z_ref is not None:
                        # this LiDAR cell's centre, in RGB pixels -> Depth Pro's reading there
                        rx = min(RGB_W - 1, max(0, int((x + 0.5) / SX)))
                        ry = min(RGB_H - 1, max(0, int((y + 0.5) / SY)))
                        zk = float(dpf[ry, rx])
                        _dp_mask_stats[0] += 1
                        if not np.isfinite(zk) or zk <= 0 or abs(zk - z_ref) > DP_MASK_TOL:
                            _dp_mask_stats[1] += 1
                            if (2 if conf is None else conf[y, x]) >= 2:
                                _dp_mask_stats[3] += 1   # a cell the tracker WOULD have used
                            continue            # Depth Pro: different surface -> not the hand
                    c = 2 if conf is None else conf[y, x]
                    (high if c >= 2 else mid if c == 1 else []).append(d)
    if high: return float(np.median(high))
    if mid:  return float(np.median(mid))
    if z_ref is not None:                       # mask rejected everything -> never do worse
        _dp_mask_stats[2] += 1
        return sample_depth_robust(depth, conf, u, v, dpf=None)
    return None

R = SRC.R                                  # .r3d: ARKit gravity. video: identity (or --rot)
def mat_to_euler_xyz_deg(R):
    r20 = R[2][0]
    if abs(r20) < 0.999999:
        ry = -math.asin(r20); c = math.cos(ry)
        rx = math.atan2(R[2][1]/c, R[2][2]/c); rz = math.atan2(R[1][0]/c, R[0][0]/c)
    else:
        rz = 0.0
        if r20 <= -0.999999: ry = math.pi/2;  rx = rz + math.atan2(R[0][1], R[0][2])
        else:                ry = -math.pi/2; rx = -rz + math.atan2(-R[0][1], -R[0][2])
    return (math.degrees(rx), math.degrees(ry), math.degrees(rz))
cam_rx, cam_ry, cam_rz = mat_to_euler_xyz_deg(R)
focal_mm = fx * 36.0 / RGB_W

def depth_match_score(P, depth, conf):
    """75th-pctile abs error (m) between the mesh FRONT surface and the LiDAR depth
    over the hand region. Low = mesh agrees with the real surface; high = the hand is
    oriented/posed wrong (palm<->back flip, OOD pose). Independent per-frame oracle."""
    z = P[:, 2]
    m = z > 1e-6
    if not m.any():
        return np.nan
    du = np.round((P[m, 0] / z[m] * fx + cx) * SX).astype(np.int64)
    dv = np.round((P[m, 1] / z[m] * fy + cy) * SY).astype(np.int64)
    zz = z[m]
    inb = (du >= 0) & (du < DEPTH_W) & (dv >= 0) & (dv < DEPTH_H)
    du, dv, zz = du[inb], dv[inb], zz[inb]
    if du.size == 0:
        return np.nan
    pix = dv * DEPTH_W + du
    seen = {}
    for pp, zv in zip(pix[np.argsort(zz)].tolist(), np.sort(zz).tolist()):
        if pp not in seen:
            seen[pp] = zv                      # nearest mesh vert (front surface) at this pixel
    errs = []
    for pp, zv in seen.items():
        dy, dx = divmod(pp, DEPTH_W)
        if depth[dy, dx] > 0 and (conf is None or conf[dy, dx] >= 2):
            errs.append(abs(zv - depth[dy, dx]))
    return float(np.percentile(errs, 75)) if len(errs) >= 5 else np.nan

device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
print(f"Loading WiLoR on {device} ...", flush=True)
pipe = WiLorHandPose3dEstimationPipeline(device=device, dtype=torch.float16, verbose=False)
FACES = np.asarray(pipe.wilor_model.mano.faces, dtype=np.int32)
NV = 778

# ---- per-hand accumulation: one bucket per tracked hand ----
def new_bucket():
    return {"verts": [None] * L,                      # placed camera-space verts
            "go": np.full((L, 3), np.nan),            # WiLoR per-frame MANO params
            "hp": np.full((L, 45), np.nan),
            "betas": np.full((L, 10), np.nan),
            "palm": np.full((L, 3), np.nan),          # palm target (camera space)
            "score": np.full(L, np.nan),              # mesh-vs-depth agreement (m); high = bad
            "votes": [],
            # --- raw ingredients kept so the depth anchor can be chosen AFTER the loop ---
            "vt": [None] * L,                         # unplaced WiLoR verts (camera-oriented)
            "kp3p": [None] * L,                       # palm centroid in those verts' frame
            "uv": np.full((L, 2), np.nan),            # palm centroid in image pixels
            "z_dp": np.full(L, np.nan),               # palm depth from the DEPTH MAP
            "z_tz": np.full(L, np.nan)}               # palm depth from WiLoR's apparent size

buckets = ({"right": new_bucket(), "left": new_bucket()} if TWO_HANDS
           else {args.hands: new_bucket()})           # "auto" / "right" / "left"

def bbox_area(dd):
    b = dd["hand_bbox"]; return (b[2] - b[0]) * (b[3] - b[1])

def place_palm(vt, kp3p, u, v, Z):
    """Slide the mesh along the palm's view RAY until the palm centroid sits at depth Z.
    Lateral placement comes from (u,v) and is therefore INDEPENDENT of Z -- only the mesh's
    apparent SIZE changes with Z. That is why a wrong Z shows up as the hand breathing."""
    palm_target = np.array([(u - cx) / fx * Z, (v - cy) / fy * Z, Z])
    return palm_target, (vt + (palm_target - kp3p)).astype(np.float32)

def ingest(b, k, d, depth, conf, dpf=None):
    """Record one WiLoR detection into bucket b at frame k; returns palm depth or None.

    Places the mesh with the DEPTH MAP's Z for now, purely so depth_match_score has a mesh
    to score. The final anchor is chosen after the loop (see resolve_depth).

    v4.04: `dpf` = Depth Pro's full-res map, used ONLY to mask which LiDAR cells the palm
    samples may read (see sample_depth_robust). It never supplies a depth value."""
    wp = d["wilor_preds"]; b["votes"].append(d["is_right"])
    b["go"][k] = np.asarray(wp["global_orient"][0]).reshape(-1)
    b["hp"][k] = np.asarray(wp["hand_pose"][0]).reshape(-1)
    b["betas"][k] = np.asarray(wp["betas"][0]).reshape(-1)
    vt = wp["pred_vertices"][0].astype(np.float64)
    kp3 = wp["pred_keypoints_3d"][0].astype(np.float64)
    kp2 = wp["pred_keypoints_2d"][0].astype(np.float64)
    zs = [dd for j in PALM for dd in [sample_depth_robust(depth, conf, kp2[j, 0], kp2[j, 1], dpf)] if dd is not None]
    if not zs:
        return None
    Z = float(np.median(zs)); u, v = kp2[PALM].mean(0)
    kp3p = kp3[PALM].mean(0)
    # WiLoR's own depth: tz = 2*f/bs is exactly proportional to the focal it assumed, so it
    # rescales to the real one. + kp3p[2] converts wrist-root depth to PALM depth (that offset
    # swings 19-57 mm with pose -- forgetting it silently flatters this estimator).
    b["z_tz"][k] = float(wp["pred_cam_t_full"][0][2]) * (fx / float(wp["scaled_focal_length"])) + kp3p[2]
    b["z_dp"][k] = Z
    b["vt"][k], b["kp3p"][k], b["uv"][k] = vt, kp3p, (u, v)
    palm_target, b["verts"][k] = place_palm(vt, kp3p, u, v, Z)
    b["palm"][k] = palm_target
    b["score"][k] = depth_match_score(b["verts"][k].astype(np.float64), depth, conf)
    return Z

print("WiLoR + %s placement%s..." % ("LiDAR" if SRC.kind == "r3d" else "Depth Pro",
      " (+ Depth Pro hand mask)" if DP_MASK else ""), flush=True)
for k in range(L):
    i = START + k
    rgb = SRC.rgb(i)
    dets = [d for d in pipe.predict(rgb) if "wilor_preds" in d]
    is_out = (k % step == 0)                         # this source frame is kept for the output
    depth = conf = None
    if dets or is_out:
        depth, conf = SRC.depth(i)                   # needed for tracking and/or the depth pass
    # v4.04: Depth Pro's full-res map for the sampling mask. Only for frames that actually have
    # a detection -- an undetected frame samples nothing, so paying 1.3 s there would be waste.
    dpf = DP.depth_full(i) if (DP_MASK and dets) else None
    if is_out:
        write_depth_output(i, k // step)             # full-res EXR, reusing the forward above
    if not dets:
        continue
    zlog = []
    for name, b in buckets.items():
        if name == "auto":
            cand = dets                               # dominant hand: largest detection
        else:
            cand = [d for d in dets if (float(d["is_right"]) >= 0.5) == (name == "right")]
        if not cand:
            continue
        Z = ingest(b, k, max(cand, key=bbox_area), depth, conf, dpf)
        if Z is not None:
            zlog.append("%s %.3f m" % (name, Z))
    if k % 25 == 0 and zlog:
        print(f"  frame {i} (#{k+1}/{L})  palm depth: " + ", ".join(zlog), flush=True)

# ---- choose the depth anchor, then re-place every mesh along its palm ray ----
# MEASURED on 01_VFX_Pouring_Fluid_01 frames 80-260 vs LiDAR ground truth. "plate-lock" is
# the std of (projected mesh width / YOLO hand bbox width) -- an independent read of whether
# the CG hand sticks to the footage. "swim" is corr(depth residual, bbox_area*Z^2), i.e. how
# much the depth error tracks the hand's foreshortening. f2f = mean frame-to-frame lock change.
#
#   anchor      plate-lock std   f2f     swim    RMSE
#   LiDAR(truth)     9.03%      2.77%      -      0.0mm     <- only available from a .r3d
#   wilor            6.50%      2.63%   -0.91   17.4mm      2D-exact, but the hand SWIMS in 3D
#   depth            9.16%      3.40%   -0.25   17.2mm      good 3D, but it BREATHES
#   hybrid           8.93%      2.65%   -0.28   15.5mm      <- both. the video default.
#
# Why hybrid works: WiLoR's tz is derived from the hand's apparent SIZE, so its error is
# low-frequency pose drift (the swim) while its high-frequency detail is exactly what keeps
# the render locked to the plate. The depth map is the opposite: pose-independent but noisy.
# So take the SLOW trend from the depth map and the FAST variation from tz.
from scipy.signal import savgol_filter

def _interp_nan(x):
    m = np.isfinite(x)
    if not m.any():
        return x
    idx = np.arange(len(x))
    return np.interp(idx, idx[m], x[m])

def _lowpass(x, win):
    if len(x) < 5:
        return x.copy()
    w = min(win, len(x))
    if w % 2 == 0:
        w -= 1
    return savgol_filter(x, w, 2) if w >= 5 else x.copy()

def resolve_depth(b, name):
    mode = args.depth_anchor
    if mode == "auto":
        mode = "depth" if SRC.kind == "r3d" else "hybrid"
    det = np.isfinite(b["z_tz"]) & np.isfinite(b["z_dp"])
    if det.sum() < 5:
        return mode                                   # too little to fuse; keep ingest placement
    z_dp, z_tz = _interp_nan(b["z_dp"].copy()), _interp_nan(b["z_tz"].copy())
    if mode == "depth":
        z = z_dp
    elif mode == "wilor":
        z = z_tz
    else:
        win = max(5, min(51, int(round(FPS * 0.5)) | 1))   # ~0.5 s of slow trend
        lo_dp, lo_tz = _lowpass(z_dp, win), _lowpass(z_tz, win)
        z = lo_dp * (z_tz / np.maximum(lo_tz, 1e-6))
        tag = ("[%s] " % name) if TWO_HANDS else ""
        print(tag + f"depth anchor 'hybrid' (win {win}): depth-map trend {z_dp.mean():.3f} m "
                    f"x WiLoR detail; median |hybrid - depth| "
                    f"{1000*np.median(np.abs(z[det]-z_dp[det])):.1f} mm", flush=True)
    if mode != "depth":
        for k in range(L):
            if b["vt"][k] is not None:
                b["palm"][k], b["verts"][k] = place_palm(
                    b["vt"][k], b["kp3p"][k], b["uv"][k][0], b["uv"][k][1], float(z[k]))
    return mode

for _name, _b in buckets.items():
    _mode = resolve_depth(_b, _name)
print(f"Depth anchor: {_mode} (source={SRC.kind})", flush=True)

# ---- temporal reliability + pose-space repair, per hand ----
import roma
def _ang(a, b):   # degrees between two rotations (axis-angle vectors)
    Ra = roma.rotvec_to_rotmat(torch.tensor(a, dtype=torch.float32))
    Rb = roma.rotvec_to_rotmat(torch.tensor(b, dtype=torch.float32))
    return float(torch.linalg.norm(roma.rotmat_to_rotvec(Ra.T @ Rb))) * 180.0 / math.pi

mano = pipe.wilor_model.mano.to(dtype=torch.float32)   # WiLoR runs fp16; re-forward in fp32
def reforward(go, hp, bt):
    go_rm = roma.rotvec_to_rotmat(torch.tensor(go, dtype=torch.float32).view(1, 3)).view(1, 1, 3, 3).to(device)
    hp_rm = roma.rotvec_to_rotmat(torch.tensor(hp, dtype=torch.float32).view(15, 3)).view(1, 15, 3, 3).to(device)
    btt = torch.tensor(bt, dtype=torch.float32).view(1, 10).to(device)
    with torch.no_grad():
        o = mano(global_orient=go_rm, hand_pose=hp_rm, betas=btt, pose2rot=False)
    return o.vertices[0].cpu().numpy(), o.joints[0].cpu().numpy()

def finish_hand(b, name):
    """Flag orientation/pose SPIKES (palm<->back flips, OOD glitches) + LiDAR-mismatch
    frames, then repair them in pose space (slerp wrist + blend fingers, re-forward).
    Returns (V (L,778,3) camera space, hand_right, repaired (L,) bool, raw dict) or
    (None, hand_right, None, None) if unusable. `repaired` marks the blended/held frames;
    `raw` carries the ingredients the offline re-blend (reblend.py) needs."""
    tag = ("[%s] " % name) if TWO_HANDS else ""
    go_all, hp_all = b["go"], b["hp"]
    betas_all, palm_t, depth_score, verts_cam = b["betas"], b["palm"], b["score"], b["verts"]
    if name == "auto":
        hand_right = (np.median(b["votes"]) >= 0.5) if b["votes"] else True
    else:
        hand_right = (name == "right")
    det = ~np.isnan(go_all[:, 0])
    placed_ok = np.array([verts_cam[k] is not None for k in range(L)])
    if not det.any():
        return None, hand_right, None, None
    if TWO_HANDS and det.sum() < 3:                   # a couple of stray detections != a hand
        return None, hand_right, None, None
    # undo WiLoR's left-hand component flip -> right-convention params (for re-forwarding)
    if not hand_right:
        go_all[:, 1:3] *= -1.0
        _h = hp_all.reshape(L, 15, 3); _h[:, :, 1:3] *= -1.0; hp_all = _h.reshape(L, 45)
    det_idx = [k for k in range(L) if det[k]]
    flag = ~det.copy()                                # undetected frames need repair
    if len(det_idx) >= 3:
        rsteps = [_ang(go_all[det_idx[j]], go_all[det_idx[j+1]]) for j in range(len(det_idx)-1)]
        psteps = [float(np.linalg.norm(hp_all[det_idx[j]]-hp_all[det_idx[j+1]])) for j in range(len(det_idx)-1)]
        rthr = max(35.0, 4.0*float(np.median(rsteps))); pthr = max(0.6, 4.0*float(np.median(psteps)))
        for j in range(1, len(det_idx)-1):
            p, k, n = det_idx[j-1], det_idx[j], det_idx[j+1]
            dp, dn, ds = _ang(go_all[p],go_all[k]), _ang(go_all[k],go_all[n]), _ang(go_all[p],go_all[n])
            if dp > rthr and dn > rthr and ds < 0.6*min(dp, dn):
                flag[k] = True                        # wrist-rotation spike (palm<->back flip)
            hd_p = np.linalg.norm(hp_all[k]-hp_all[p]); hd_n = np.linalg.norm(hp_all[k]-hp_all[n]); hd_s = np.linalg.norm(hp_all[p]-hp_all[n])
            if hd_p > pthr and hd_n > pthr and hd_s < 0.6*min(hd_p, hd_n):
                flag[k] = True                        # finger-pose spike (OOD glitch)
    flag_nondepth = flag.copy()          # undetected | pose-spikes, before the depth-match oracle
                                         # (dumped for the offline re-blend so Flip Sensitivity can
                                         #  re-derive the depth-match flags without re-tracking)
    # LiDAR depth-match: flag frames whose mesh disagrees with the real surface (catches SUSTAINED flips/OOD)
    finite = det & np.isfinite(depth_score)
    if finite.sum() > 5:
        gs = depth_score[finite]
        med = float(np.median(gs)); mad = float(np.median(np.abs(gs - med))) + 1e-6
        dthr = med + args.flip_k * 1.4826 * mad
        for k in range(L):
            if det[k] and np.isfinite(depth_score[k]) and depth_score[k] > dthr:
                flag[k] = True
        pc = np.percentile(gs, [50, 75, 90, 99])
        print(tag + f"depth-match: median {med*1000:.1f} mm, MAD {mad*1000:.1f} mm, "
                    f"flag > {dthr*1000:.1f} mm  (p50/75/90/99 "
                    f"{pc[0]*1000:.0f}/{pc[1]*1000:.0f}/{pc[2]*1000:.0f}/{pc[3]*1000:.0f} mm, "
                    f"max {gs.max()*1000:.0f} mm -> {int((gs > dthr).sum())} flagged)", flush=True)
    # Safety: if a large slice of the take looks "bad", the ORACLE is what's wrong, not the
    # take. depth_match_score goes BIMODAL (p50 ~40 mm, p75 ~650 mm): whenever the mesh's
    # projected footprint spills past the hand's silhouette in the low-res depth grid, those
    # boundary pixels read the BACKGROUND (the wall ~0.7 m behind), not the hand. The more
    # foreshortened the hand, the bigger that fraction. Repairing such frames slerps away
    # real motion. MAD collapses under that bimodality, so the threshold cannot separate them.
    #   Was 0.4 in v2.02. Raised to 0.25 in v3.00 because the video path landed at 0.39 --
    #   just under the old cutoff -- and "repaired" 70/181 good frames, while the SAME take
    #   through the .r3d path flagged 87/181 (0.48), tripped the guard, and repaired none.
    #   The threshold, not the depth source, decided that. 0.25 makes both paths agree.
    #   Verified unchanged on 08_Hand_Stress_Test (r3d, 39/301 = 0.13 -> oracle still active,
    #   still repairs its 39 genuinely-flipped frames).
    if flag.sum() > 0.25 * L:
        print(tag + f"WARNING: {int(flag.sum())}/{L} frames flagged - too many; the depth-match "
                    f"oracle is unreliable on this take (occlusion?); keeping all detected.", flush=True)
        flag = ~det.copy()

    # pose-space repair: slerp wrist + blend finger pose from reliable neighbours, re-forward
    valid = [k for k in range(L) if placed_ok[k] and not flag[k]]
    if not valid:
        return None, hand_right, None, None
    verts_det = list(verts_cam)                       # RAW detected verts, before the repair loop
    nrep = 0                                          # overwrites them (snapshot for reblend.py)
    repaired = np.zeros(L, dtype=bool)                # frames the tracker blended/held (not raw)
    for k in range(L):
        if placed_ok[k] and not flag[k]:
            continue                                  # keep WiLoR's reliable result
        p = max([j for j in valid if j < k], default=None)
        n = min([j for j in valid if j > k], default=None)
        if p is not None and n is not None:
            t = (k - p) / (n - p)
            qp = roma.rotvec_to_unitquat(torch.tensor(go_all[p], dtype=torch.float32))
            qn = roma.rotvec_to_unitquat(torch.tensor(go_all[n], dtype=torch.float32))
            go_k = roma.unitquat_to_rotvec(roma.unitquat_slerp(qp, qn, torch.tensor([t]))[0]).numpy()
            hp_k = (1-t)*hp_all[p] + t*hp_all[n]; bt_k = (1-t)*betas_all[p] + t*betas_all[n]
            palm_k = (1-t)*palm_t[p] + t*palm_t[n]
        else:
            s = p if p is not None else n
            go_k, hp_k, bt_k, palm_k = go_all[s], hp_all[s], betas_all[s], palm_t[s]
        vr, jr = reforward(go_k, hp_k, bt_k)
        palm_use = palm_k.copy()
        if not hand_right: palm_use[0] *= -1.0        # palm target into right-conv frame
        placed = vr + (palm_use - jr[PALM].mean(0))
        if not hand_right: placed[:, 0] *= -1.0       # back to left-hand convention
        verts_cam[k] = placed.astype(np.float32); nrep += 1
        repaired[k] = True                            # -> Smoothed Range mask: these are the
                                                      #    over-smooth blended frames to re-wiggle
    V = np.stack(verts_cam, 0)
    print(tag + f"Placed {len(valid)} reliable / {L}; repaired {nrep} (flips/glitches/undetected). "
          f"Handedness: {'RIGHT' if hand_right else 'LEFT'}", flush=True)
    _bad = [k for k in range(L) if flag[k] and det[k]]
    if _bad:
        rngs = []
        for k in _bad:
            if rngs and k == rngs[-1][1] + 1: rngs[-1][1] = k
            else: rngs.append([k, k])
        print(tag + "Auto-detected bad ranges (bridged): "
              + ", ".join("{}-{}".format(START+a, START+b) for a, b in rngs), flush=True)
    vd = np.full((L, NV, 3), np.nan, np.float32)      # raw detected verts as an array (NaN = none)
    for k in range(L):
        if verts_det[k] is not None:
            vd[k] = verts_det[k]
    raw = {"verts_det": vd, "go": go_all, "hp": hp_all, "betas": betas_all, "palm": palm_t,
           "placed_ok": placed_ok, "det": det, "flag_nondepth": flag_nondepth,
           "score": depth_score, "hand_right": bool(hand_right)}
    return V, hand_right, repaired, raw

results = []                                          # [(label, V (L,778,3))] right first
repaired_masks = {}                                   # label -> (L,) bool: tracker-blended frames
raw_dumps = {}                                         # label -> raw dict for the offline re-blend
for name in (["right", "left"] if TWO_HANDS else [args.hands]):
    V, hand_right, repaired, raw = finish_hand(buckets[name], name)
    if V is None:
        if TWO_HANDS:
            print("[%s] no usable detections in this range - skipping this hand." % name, flush=True)
            continue
        raise SystemExit("ERROR: no reliable hand detected in this range.")
    lab = "right" if hand_right else "left"
    results.append((lab, V)); repaired_masks[lab] = repaired; raw_dumps[lab] = raw
if not results:
    raise SystemExit("ERROR: no hand detected in this range.")
if TWO_HANDS and len(results) == 1:
    print("NOTE: only the %s hand was found; writing just that folder." % results[0][0], flush=True)

# ---- output frame rate: decimate OUTPUT to args.fps (tracking stayed at source fps) ----
# `step` was fixed before the tracking loop (the depth pass used it); reuse it here.
kept = list(range(0, L, step))
src_frames = [START + k for k in kept]            # original rgbd indices (for plate/preview)
results = [(lab, V[kept]) for lab, V in results]
repaired_masks = {lab: m[kept] for lab, m in repaired_masks.items()}   # decimate to output frames
raw_dumps = {lab: {k: (v[kept] if hasattr(v, "shape") and v.shape[:1] == (L,) else v)
                   for k, v in r.items()} for lab, r in raw_dumps.items()}   # decimate arrays
Lout = len(kept)
FPS_OUT = FPS / step
if step > 1:
    print(f"Output @ {FPS_OUT:.0f} fps: {Lout} frames (every {step} of {FPS:.0f} fps source)", flush=True)

# ---------- camera model: static (one fixed camera) vs moving (per-frame ARKit track) ----------
# 'moving' animates the Houdini camera from the .r3d's full per-frame pose so a shot where the
# camera actually travels stays locked to the plate. It needs a real per-frame track (r3d only).
# For a moving camera the hand's world placement is per-frame: world_k = flip(V_k) @ R_k^T + t_k
# (R_k, t_k = ARKit cam->world pose at the source frame), instead of one shared R.
def _cam_motion():
    """(max camera translation cm, max camera rotation deg) over the OUTPUT frames vs frame 0."""
    R0, t0 = SRC.pose(src_frames[0])
    dcm = drot = 0.0
    for i in src_frames:
        Ri, ti = SRC.pose(i)
        dcm = max(dcm, float(np.linalg.norm(ti - t0)) * 100.0)
        c = np.clip((np.trace(Ri.T @ R0) - 1.0) / 2.0, -1.0, 1.0)
        drot = max(drot, float(np.degrees(np.arccos(c))))
    return dcm, drot

MOVING = False
if args.camera == "moving":
    if not getattr(SRC, "has_poses", False):
        raise SystemExit("ERROR: --camera moving needs a Record3D .r3d (its per-frame ARKit "
                         "camera track). Source '%s' has no camera track; use --camera static."
                         % SRC.kind)
    MOVING = True
    print("Camera: MOVING (forced) - animating from the ARKit per-frame track.", flush=True)
elif args.camera == "auto" and getattr(SRC, "has_poses", False):
    _mcm, _mrot = _cam_motion()
    # <=5 cm / <=5 deg = tripod / handheld micro-jitter -> keep the fixed camera (and the
    # existing .r3d output bit-identical). Beyond that the camera genuinely travels.
    MOVING = (_mcm > 5.0) or (_mrot > 5.0)
    print("Camera auto: motion %.2f cm / %.2f deg -> %s"
          % (_mcm, _mrot, "MOVING" if MOVING else "static"), flush=True)
elif args.camera == "static":
    print("Camera: static (fixed).", flush=True)

R_frames = T_frames = None
if MOVING:
    R_frames = np.zeros((Lout, 3, 3), dtype=np.float64)   # per output frame: cam->world rotation
    T_frames = np.zeros((Lout, 3), dtype=np.float64)      # per output frame: camera position (m)
    for k, i in enumerate(src_frames):
        R_frames[k], T_frames[k] = SRC.pose(i)

# recenter: place the COMBINED hands' mean world position at TARGET; the camera moves
# by the same offset so framing is unchanged (camera->hand geometry preserved). All
# hands share ONE offset so their relative placement stays true.
TARGET = np.array(args.target, dtype=np.float64)
worlds = {}                                       # label -> (Lout, 778, 3) world (pre-offset)
for lab, V in results:
    if MOVING:
        # per-frame placement: world_k = R_k @ flip(V_k) + t_k  (t_k = ARKit camera position)
        Vf = V.astype(np.float64)
        flip = np.stack([Vf[..., 0], -Vf[..., 1], -Vf[..., 2]], axis=-1)   # (Lout, NV, 3)
        worlds[lab] = np.einsum("lnj,lij->lni", flip, R_frames) + T_frames[:, None, :]
    else:
        Vf = V.reshape(-1, 3).astype(np.float64)
        worlds[lab] = (np.column_stack([Vf[:, 0], -Vf[:, 1], -Vf[:, 2]]) @ R.T).reshape(Lout, NV, 3)
allw = np.concatenate([worlds[lab].reshape(-1, 3) for lab, _ in results], 0)
OFFSET = TARGET - allw.mean(0)
print(f"Hand mean world {np.round(allw.mean(0),3)} -> offset {np.round(OFFSET,3)} -> target {np.round(TARGET,3)}", flush=True)

# per-frame camera placement (moving): the camera sits at its ARKit position + the same global
# recenter OFFSET, so it and the hand ride the offset together (framing preserved), exactly like
# the static camera sits at OFFSET. off_frames doubles as the mesh's per-frame world offset.
OFF_FRAMES = (T_frames + OFFSET) if MOVING else None

# focus distance ~ mean camera-to-hands distance (camera sits at OFFSET, hands mean at TARGET)
_cat = np.concatenate([worlds[lab] for lab, _ in results], axis=1)
if MOVING:
    FOCUS = float(np.linalg.norm(_cat.mean(1) - T_frames, axis=1).mean())
else:
    FOCUS = float(np.linalg.norm(_cat.mean(1), axis=1).mean())

def orient_faces(worldL, lab):
    """Orient faces outward (signed volume of the closed mesh; flip if inward).
    Per hand: a LEFT hand is mirrored, so its winding is opposite the right's."""
    F = FACES.copy()
    mw = worldL[Lout // 2]; cc = mw.mean(0)
    fa, fb, fd = mw[F[:, 0]] - cc, mw[F[:, 1]] - cc, mw[F[:, 2]] - cc
    if np.einsum("ij,ij->i", fa, np.cross(fb, fd)).sum() < 0:
        F = F[:, [0, 2, 1]]
        print((("[%s] " % lab) if TWO_HANDS else "") + "flipped MANO winding -> outward normals", flush=True)
    return F

hand_dirs = {}                                    # label -> (hand base folder, mano_rgb dir)
for lab, V in results:
    base_h = os.path.join(OUT_BASE, lab) if TWO_HANDS else OUT_BASE
    mdir = os.path.join(base_h, "mano_rgb")
    os.makedirs(mdir, exist_ok=True)
    F = orient_faces(worlds[lab], lab)
    np.save(os.path.join(mdir, "mano_verts.npy"), V.astype(np.float32))
    np.save(os.path.join(mdir, "mano_faces.npy"), F.astype(np.int32))
    # Smoothed Range mask: 1 where the tracker blended/held (over-smooth), 0 on raw frames.
    # The HDA's Wiggle uses it to re-introduce natural wobble only over the fixed ranges.
    np.save(os.path.join(mdir, "mano_repaired.npy"), repaired_masks[lab].astype(np.uint8))
    # Raw ingredients for the OFFLINE re-blend (reblend.py): lets the user force frames
    # good/bad and re-bridge with no GPU / no re-track. verts_raw = this UNSMOOTHED output.
    _rw = raw_dumps[lab]
    np.savez(os.path.join(mdir, "mano_raw.npz"),
             verts_det=_rw["verts_det"], go=_rw["go"], hp=_rw["hp"], betas=_rw["betas"],
             palm=_rw["palm"], placed_ok=_rw["placed_ok"], det=_rw["det"],
             flag_nondepth=_rw["flag_nondepth"], score=_rw["score"],
             hand_right=bool(_rw["hand_right"]), flip_k=float(args.flip_k))
    _raw = os.path.join(mdir, "mano_verts_raw.npy")   # a stale smoothing snapshot from a
    if os.path.exists(_raw):                          # previous run would poison mano_smooth
        os.remove(_raw)
    # Moving camera: per-frame world placement for the loader (cam_to_world uses these instead
    # of the single meta R/offset). off_frames[k] is also the camera's position on frame k.
    if MOVING:
        np.savez(os.path.join(mdir, "mano_cam.npz"),
                 R_frames=R_frames.astype(np.float32),
                 off_frames=OFF_FRAMES.astype(np.float32))
    json.dump({"fps": FPS_OUT, "src_fps": FPS, "step": step, "frames_total": N,
               "start": 0, "end": Lout - 1, "count": Lout, "src_start": START,
               # v4.03: the footage this cache came from, so "Export Depth Pro" can re-run the
               # depth pass later on the exact same source + frame mapping, with no re-track.
               "source": R3D_FILE,
               # v4.04: was Depth Pro used as the LiDAR sampling mask on this take?
               "dp_mask": bool(DP_MASK),
               "hand": lab, "hands_mode": args.hands,
               "repaired_frames": int(repaired_masks[lab].sum()),
               "intrinsics": {"fx": fx, "fy": fy, "cx": cx, "cy": cy},
               "R": R.tolist(), "offset": OFFSET.tolist(), "target": TARGET.tolist(),
               "camera": ("moving" if MOVING else "static"),
               "take": TAKE_NAME, "depth_source": SRC.kind},
              open(os.path.join(mdir, "meta.json"), "w"))
    hand_dirs[lab] = (base_h, mdir)

# ---------- extract plate frames (for the camera backplate; SHARED in both mode) ----------
plate_dir = os.path.join(OUT_BASE, "plate")
os.makedirs(plate_dir, exist_ok=True)
_tone = (args.exposure != 0.0 or args.gamma != 1.0)
for k in range(Lout):
    i = src_frames[k]                  # source frame; output numbered contiguously
    write_plate_frame(i, os.path.join(plate_dir, "frame.{:04d}.jpg".format(k + 1)), _tone)
print(f"Extracted {Lout} plate frames to {plate_dir}" + (" (tone-adjusted)" if _tone else ""), flush=True)

# v4.04: how much did the Depth Pro mask actually DO? If it rejects ~nothing, the fusion is a
# no-op and the honest answer is that Depth Pro adds nothing to this track -- so print it either
# way rather than let the feature look like it worked.
if DP_MASK:
    _seen, _rej, _fb, _rej_hi = _dp_mask_stats
    print("Depth Pro hand mask: rejected %d / %d LiDAR cells (%.1f%%) as off-surface; "
          "%d palm samples fell back to unmasked."
          % (_rej, _seen, (100.0 * _rej / _seen) if _seen else 0.0, _fb), flush=True)
    print("  of those rejects, %d were conf>=2 (cells the tracker would actually have used); "
          "%d were conf<2 and were ALREADY being ignored -- the mask is redundant with the "
          "confidence gate there." % (_rej_hi, _rej - _rej_hi), flush=True)

# depth passes were written inside the tracking loop (float EXR, metres, at the Output fps).
if _lidar_n[0]:
    print(f"Wrote {_lidar_n[0]} LiDAR depth frames (float EXR, metres) to {lidar_dir}", flush=True)
if _depth_n[0]:
    print(f"Wrote {_depth_n[0]} Depth Pro frames (native-res float EXR, metres) to {depth_dir}"
          + (" [export only -- tracking used the LiDAR]" if IS_R3D else ""), flush=True)
elif IS_R3D:
    print("No Depth Pro pass (pass --depth_pro_r3d for a full-res depth export for comp; the "
          "LiDAR map is 192x256).", flush=True)

# ---------- previews (project verts onto RGB; right = green, left = orange) ----------
def project(P):
    zc = np.clip(P[:, 2], 1e-6, None)
    return np.column_stack([P[:, 0]/zc*fx + cx, P[:, 1]/zc*fy + cy])
HAND_COL = {"right": (0, 255, 0), "left": (0, 128, 255)}   # BGR
nprev = max(0, min(args.preview, Lout))
for n in range(nprev):
    k = int(round(n * (Lout - 1) / max(1, nprev - 1))) if nprev > 1 else Lout // 2
    i = src_frames[k]
    img = cv2.cvtColor(SRC.rgb(i), cv2.COLOR_RGB2BGR)
    img = apply_tone(img, args.exposure, args.gamma)
    for lab, V in results:
        uv = project(V[k].astype(np.float64)).astype(np.int32)
        for (x, y) in uv:
            if 0 <= x < img.shape[1] and 0 <= y < img.shape[0]:
                cv2.circle(img, (x, y), 1, HAND_COL[lab], -1)
    h0, w0 = img.shape[:2]; sc = 480.0 / max(h0, w0)        # small PNG for the GUI
    img = cv2.resize(img, (int(w0 * sc), int(h0 * sc)))
    for lab, (base_h, mdir) in hand_dirs.items():           # same overlay in every hand dir
        cv2.imwrite(os.path.join(mdir, "preview_{:04d}.png".format(n + 1)), img)
print(f"Wrote {nprev} previews to " + ", ".join(m for _, m in hand_dirs.values()), flush=True)

# ---------- Houdini scripts (per hand base + take root) ----------
R_str = "(\n    ({:.8f}, {:.8f}, {:.8f}),\n    ({:.8f}, {:.8f}, {:.8f}),\n    ({:.8f}, {:.8f}, {:.8f}),\n)".format(*R.ravel())
OFF = tuple(round(float(o), 6) for o in OFFSET)
for lab, (base_h, mdir) in hand_dirs.items():
    # The loader uses the per-frame ARKit placement (mano_cam.npz) when it exists (moving
    # camera), otherwise the single meta R/OFFSET (static) -> byte-identical to the old path.
    sop = '''node = hou.pwd(); geo = node.geometry()
import numpy as np, os
VERTS=r"{v}"; FACES=r"{f}"; CAM=r"{cam}"; SHIFT=0; START={start}; R={R}; OFFSET={off}
verts=np.load(VERTS); faces=np.load(FACES); n=verts.shape[0]
k=int(hou.frame())-1+SHIFT-START
k=max(0,min(n-1,k))
P=verts[k].astype(float)
if os.path.isfile(CAM):
    _c=np.load(CAM); _kk=max(0,min(len(_c["R_frames"])-1,k))
    Rm=_c["R_frames"][_kk].astype(float); OFF=_c["off_frames"][_kk].astype(float)
else:
    Rm=np.array(R); OFF=np.array(OFFSET)
Q=np.column_stack([P[:,0],-P[:,1],-P[:,2]])@Rm.T + OFF
pts=geo.createPoints(Q.tolist())
for tri in faces:
    poly=geo.createPolygon(); poly.addVertex(pts[int(tri[0])]); poly.addVertex(pts[int(tri[1])]); poly.addVertex(pts[int(tri[2])])
'''.format(v=os.path.join(mdir, "mano_verts.npy"), f=os.path.join(mdir, "mano_faces.npy"),
           cam=os.path.join(mdir, "mano_cam.npz"), start=0, R=R_str, off=OFF)
    open(os.path.join(base_h, "houdini_mano_sop_{}.txt".format(TAKE_NAME)), "w").write(sop)
plate_path = os.path.join(plate_dir, "frame.$F4.jpg")
if MOVING:
    # Animated camera: one keyframe per output frame from the ARKit track (mano_cam.npz).
    cam_npz = os.path.join(next(iter(hand_dirs.values()))[1], "mano_cam.npz")
    cam = '''import hou, numpy as np
cam=hou.node("/obj/hand_cam") or hou.node("/obj").createNode("cam","hand_cam")
_c=np.load(r"{cam}"); Rf=_c["R_frames"].astype(float); Tf=_c["off_frames"].astype(float); nfr=len(Rf)
def _euler(M):                                       # XYZ euler (deg), matches the static path
    r20=M[2,0]
    if abs(r20)<0.999999:
        ry=-np.arcsin(r20); c=np.cos(ry)
        rx=np.arctan2(M[2,1]/c,M[2,2]/c); rz=np.arctan2(M[1,0]/c,M[0,0]/c)
    else:
        rz=0.0
        if r20<=-0.999999: ry=np.pi/2; rx=rz+np.arctan2(M[0,1],M[0,2])
        else: ry=-np.pi/2; rx=-rz+np.arctan2(-M[0,1],-M[0,2])
    return np.degrees([rx,ry,rz])
for c in range(3):
    cam.parmTuple("t")[c].deleteAllKeyframes(); cam.parmTuple("r")[c].deleteAllKeyframes()
for k in range(nfr):
    e=_euler(Rf[k]); tv=Tf[k]
    for c in range(3):
        kt=hou.Keyframe(); kt.setFrame(k+1); kt.setValue(float(tv[c])); cam.parmTuple("t")[c].setKeyframe(kt)
        kr=hou.Keyframe(); kr.setFrame(k+1); kr.setValue(float(e[c])); cam.parmTuple("r")[c].setKeyframe(kr)
cam.parm("resx").set({w}); cam.parm("resy").set({h}); cam.parm("aperture").set(36); cam.parm("focal").set({fl:.4f})
cam.parm("focus").set({focus:.4f})                   # focus distance ~ camera-to-hand
cam.parm("vm_background").set(r"{plate}")            # backplate (set to "" for full CGI)
print("camera set (animated, %d frames)" % nfr, cam.path())
'''.format(cam=cam_npz, w=RGB_W, h=RGB_H, fl=focal_mm, plate=plate_path, focus=FOCUS)
else:
    cam = '''import hou
cam=hou.node("/obj/hand_cam") or hou.node("/obj").createNode("cam","hand_cam")
cam.parmTuple("t").set(({tx:.6f},{ty:.6f},{tz:.6f}))   # camera moved by the same offset as the hand
cam.parmTuple("r").set(({rx:.5f},{ry:.5f},{rz:.5f}))
cam.parm("resx").set({w}); cam.parm("resy").set({h}); cam.parm("aperture").set(36); cam.parm("focal").set({fl:.4f})
cam.parm("focus").set({focus:.4f})                   # focus distance ~ camera-to-hand
cam.parm("vm_background").set(r"{plate}")            # backplate (set to "" for full CGI)
print("camera set", cam.path())
'''.format(tx=OFF[0], ty=OFF[1], tz=OFF[2], rx=cam_rx, ry=cam_ry, rz=cam_rz,
           w=RGB_W, h=RGB_H, fl=focal_mm, plate=plate_path, focus=FOCUS)
for tdir in dict.fromkeys([OUT_BASE] + [b for b, _ in hand_dirs.values()]):
    open(os.path.join(tdir, "houdini_camera_{}.txt".format(TAKE_NAME)), "w").write(cam)
if TWO_HANDS:
    print("Two-hand cache written (ONE shared camera/plate/world-offset):", flush=True)
    for lab, (base_h, _) in hand_dirs.items():
        print("  %s -> %s" % (lab.upper(), base_h), flush=True)
    print("Point one Hand Mesh Loader at .../right and a second at .../left.", flush=True)
SRC.close()
print("Done (mano_from_rgb, depth=%s)." % SRC.kind, flush=True)
