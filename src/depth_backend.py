"""
depth_backend.py -- pluggable depth + RGB sources for the hand tracker (v3.00).

Two sources, one interface, so `mano_from_rgb.py` doesn't care where depth comes from:

  R3DSource    Record3D .r3d  -> iPhone LiDAR depth + ARKit gravity + real intrinsics.
               The original (and still most accurate) path. Kept for the Advanced tab.

  VideoSource  any .mp4/.mov  -> Apple Depth Pro monocular metric depth. No LiDAR, no
               ARKit pose, no intrinsics: the focal is Depth Pro's own estimate (median
               over the clip) and the world rotation defaults to identity.

Plus one companion source for a .r3d (v4.03, extended in v4.04):

  R3DDepthPro   Apple Depth Pro over a .r3d's RGB frames. Feeds (a) the exported depth pass
                for comp, and (b) v4.04's TRACKING MASK -- which LiDAR cells are on the hand.
                It never supplies a depth VALUE to the track; LiDAR does. See its docstring.

Both expose depth on a SMALL grid (`depth_w` x `depth_h`, long side 256) so every
downstream constant in the tracker -- the 5x5 robust-median window, the SX/SY scaling,
the z-buffer in depth_match_score -- keeps working unchanged. Record3D's own LiDAR is
192x256, so this is the native resolution of the code that already exists.

MEASURED (frames 80-260 of R3D/01_VFX_Pouring_Fluid_01, vs LiDAR ground truth, after
fitting one global scale per take -- the pipeline recentres the hand anyway):

    palm-depth estimator            RMSE     max err   pose-corr
    WiLoR pred_cam_t_full          17.4 mm   49.3 mm     -0.91
    Depth Pro + savgol             15.5 mm   29.8 mm     -0.24

`pose-corr` = corr(residual, bbox_area * Z^2), a distance-invariant proxy for hand
foreshortening. WiLoR reads depth from the hand's apparent SIZE, so its error drifts with
the pose -- on screen the hand swims toward/away from camera. Depth Pro reads a depth map,
so its error is mostly unstructured noise, which mano_smooth.py already removes.

Two things that look like good ideas and are NOT (both measured, both worse):
  * Static-background affine alignment of Depth Pro (scale+shift, or scale-only, in
    inverse-depth space against a reference frame). RMSE got worse; pose-corr unmoved.
    Depth Pro's per-frame wobble is not a global affine on the map.
  * Rescaling each frame's depth by (median focal / that frame's predicted focal).
    Lowers RMSE to 13.0 mm but drags pose-corr to -0.47, because Depth Pro's focal
    estimate itself moves with the hand. Available as `focal_normalize=True`; off by default.
"""
import io
import json
import math
import os
import re
import zipfile

import numpy as np

DEPTH_LONG_SIDE = 256          # matches Record3D's LiDAR grid (192x256 for a 3:4 phone frame)
CALIB_FRAMES = 12              # frames sampled to estimate the focal for a video


def quat_to_mat(qx, qy, qz, qw):
    n = (qx * qx + qy * qy + qz * qz + qw * qw) ** 0.5
    qx, qy, qz, qw = qx / n, qy / n, qz / n, qw / n
    return np.array([
        [1 - 2 * (qy * qy + qz * qz), 2 * (qx * qy - qz * qw), 2 * (qx * qz + qy * qw)],
        [2 * (qx * qy + qz * qw), 1 - 2 * (qx * qx + qz * qz), 2 * (qy * qz - qx * qw)],
        [2 * (qx * qz - qy * qw), 2 * (qy * qz + qx * qw), 1 - 2 * (qx * qx + qy * qy)]])


def euler_xyz_to_mat(rx, ry, rz):
    """degrees -> rotation matrix, matching mat_to_euler_xyz_deg's convention."""
    x, y, z = math.radians(rx), math.radians(ry), math.radians(rz)
    cx, sx = math.cos(x), math.sin(x)
    cy, sy = math.cos(y), math.sin(y)
    cz, sz = math.cos(z), math.sin(z)
    Rx = np.array([[1, 0, 0], [0, cx, -sx], [0, sx, cx]])
    Ry = np.array([[cy, 0, sy], [0, 1, 0], [-sy, 0, cy]])
    Rz = np.array([[cz, -sz, 0], [sz, cz, 0], [0, 0, 1]])
    return Rz @ Ry @ Rx


class DepthSource(object):
    """Common interface. Subclasses set the attributes below in __init__."""
    kind = "?"
    rgb_w = rgb_h = depth_w = depth_h = 0
    fx = fy = cx = cy = 0.0
    fps = 30.0
    n_frames = 0
    R = np.eye(3)              # camera -> world levelling rotation
    take_name = "Take"
    has_poses = False          # True only when a real per-frame camera track exists (.r3d)

    def pose(self, i):
        """Per-frame camera pose: (R_i cam->world 3x3, t_i camera position 3,) in metres.
        Default (mono / no ARKit) = the static levelling R and a zero translation, so a
        'moving' request on a source without poses degrades to the static placement."""
        return np.asarray(self.R, float), np.zeros(3)

    @property
    def sx(self):
        return float(self.depth_w) / float(self.rgb_w)

    @property
    def sy(self):
        return float(self.depth_h) / float(self.rgb_h)

    def rgb(self, i):
        raise NotImplementedError

    def depth(self, i):
        """-> (depth (depth_h, depth_w) float32 metres, conf uint8 or None). 0 = invalid."""
        raise NotImplementedError

    def depth_full(self, i):
        """Highest-resolution metric depth available (metres), for the saved depth pass.
        Default = the small tracking grid depth() returns; the mono sources override this
        with Apple Depth Pro's native full-resolution estimate."""
        return self.depth(i)[0]

    def plate_bytes(self, i):
        """Original encoded JPEG bytes if a lossless copy is possible, else None."""
        return None

    def info(self):
        return {"frames": self.n_frames, "fps": self.fps, "width": self.rgb_w,
                "height": self.rgb_h, "depth_w": self.depth_w, "depth_h": self.depth_h,
                "take": self.take_name, "source": self.kind}

    def close(self):
        pass


class R3DSource(DepthSource):
    """Record3D .r3d: LiDAR depth + confidence, real intrinsics, ARKit gravity."""
    kind = "r3d"

    def __init__(self, path, take_name="Take"):
        import liblzfse                                    # noqa: F401  (r3d only)
        self._lzfse = liblzfse
        self._z = zipfile.ZipFile(path)
        meta = json.loads(self._z.read("metadata"))
        self.rgb_w, self.rgb_h = meta["w"], meta["h"]
        self.depth_w, self.depth_h = meta["dw"], meta["dh"]
        K = np.array(meta["K"]).reshape(3, 3).T
        self.fx, self.fy = K[0, 0], K[1, 1]
        self.cx, self.cy = K[0, 2], K[1, 2]
        self.fps = meta["fps"]
        self.n_frames = len(meta["frameTimestamps"])
        # Full per-frame ARKit camera track: each row = [qx,qy,qz,qw, tx,ty,tz] (cam->world
        # rotation quat + camera position, metres). Static placement uses frame 0 only; the
        # moving-camera mode consumes the whole array via pose().
        self._poses = np.array(meta["poses"], dtype=np.float64)
        self.R = quat_to_mat(*self._poses[0][:4])               # frame 0: static-camera levelling
        self.has_poses = True
        self.take_name = take_name

    def pose(self, i):
        i = max(0, min(self.n_frames - 1, int(i)))
        p = self._poses[i]
        return quat_to_mat(*p[:4]), p[4:7].astype(float)

    def rgb(self, i):
        from PIL import Image
        return np.array(Image.open(io.BytesIO(self._z.read("rgbd/%d.jpg" % i))))

    def depth(self, i):
        d = np.frombuffer(self._lzfse.decompress(self._z.read("rgbd/%d.depth" % i)),
                          dtype=np.float32).reshape(self.depth_h, self.depth_w)
        c = np.frombuffer(self._lzfse.decompress(self._z.read("rgbd/%d.conf" % i)),
                          dtype=np.uint8).reshape(self.depth_h, self.depth_w)
        return d, c

    def plate_bytes(self, i):
        return self._z.read("rgbd/%d.jpg" % i)

    def close(self):
        self._z.close()


class _MonoDepthMixin(object):
    """Depth Pro plumbing shared by VideoSource and ImageSequenceSource.

    Subclasses must provide `_read_at(i) -> RGB uint8` and set rgb_w/rgb_h/n_frames.
    """
    def _init_mono(self, device, rot, focal_normalize, model_id, verbose):
        self.cx, self.cy = self.rgb_w / 2.0, self.rgb_h / 2.0
        s = float(DEPTH_LONG_SIDE) / max(self.rgb_w, self.rgb_h)
        self.depth_w = max(1, int(round(self.rgb_w * s)))
        self.depth_h = max(1, int(round(self.rgb_h * s)))
        self.R = euler_xyz_to_mat(*rot) if rot else np.eye(3)
        self.focal_normalize = focal_normalize
        self._verbose = verbose
        self._model_id = model_id
        self._model = self._proc = None
        self._device = device
        self._focal_med = None
        # rgb and depth caches are SEPARATE on purpose: the plate and preview passes re-read
        # frames whose depth is never needed, and a shared cache would re-run the network.
        self._rgb_i, self._rgb = -1, None
        self._dep_i, self._dep = -1, None
        self._dep_full = None          # full-res depth for the current _dep_i (saved depth pass)

    def _load_model(self):
        if self._model is not None:
            return
        import torch
        from transformers import DepthProForDepthEstimation, DepthProImageProcessor
        if self._device is None:
            self._device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self._torch = torch
        self._dtype = torch.float16 if self._device.type == "cuda" else torch.float32
        if self._verbose:
            print("Loading Depth Pro (%s) on %s ..." % (self._model_id, self._device), flush=True)
        self._proc = DepthProImageProcessor.from_pretrained(self._model_id)
        self._model = DepthProForDepthEstimation.from_pretrained(
            self._model_id, dtype=self._dtype).to(self._device).eval()

    def _predict(self, rgb):
        """-> (depth (rgb_h, rgb_w) float32 metres, focal_px float)"""
        from PIL import Image
        self._load_model()
        torch = self._torch
        with torch.no_grad():
            inp = self._proc(images=Image.fromarray(rgb), return_tensors="pt").to(
                self._device, self._dtype)
            out = self._model(**inp)
            pp = self._proc.post_process_depth_estimation(
                out, target_sizes=[(self.rgb_h, self.rgb_w)])[0]
        dm = pp["predicted_depth"].float().cpu().numpy()
        f = pp.get("focal_length")
        f = float(f) if f is not None else float("nan")
        del out, inp
        if self._device.type == "cuda":
            torch.cuda.empty_cache()
        return dm, f

    def _calibrate(self):
        """Median predicted focal over a spread of frames -> a single constant lens.

        Depth Pro's per-frame focal wobbles ~1.4%; a lens does not. Measured 11% long on
        iPhone footage (1530 vs 1357 px true). Depth scales linearly with assumed focal, so
        this shows up as a constant depth bias -- absorbed by the tracker's recentring.
        """
        idx = np.linspace(0, self.n_frames - 1, min(CALIB_FRAMES, self.n_frames))
        focals = [f for f in (self._predict(self._read_at(int(i)))[1]
                              for i in idx.round().astype(int)) if np.isfinite(f)]
        if not focals:
            raise SystemExit("ERROR: Depth Pro returned no focal estimate")
        self._focal_med = float(np.median(focals))
        self.fx = self.fy = self._focal_med
        self._rgb_i, self._dep_i = -1, -1
        if self._verbose:
            print("Depth Pro focal: %.0f px (median of %d, spread %.0f-%.0f) -> %.2f mm @36mm"
                  % (self._focal_med, len(focals), min(focals), max(focals),
                     self._focal_med * 36.0 / self.rgb_w), flush=True)

    def rgb(self, i):
        if self._rgb_i != i:
            self._rgb, self._rgb_i = self._read_at(i), i
        return self._rgb

    def depth(self, i):
        """-> (depth on the small grid, None). Runs Depth Pro; call only when needed.
        The small tracking grid is computed EXACTLY as before; the native full-resolution
        map is kept alongside for the saved depth pass (depth_full)."""
        import cv2
        if self._dep_i != i:
            dm, f = self._predict(self.rgb(i))     # dm is already at full RGB resolution
            # --- tracking grid (unchanged from v3.00: resize first, then normalize/clean) ---
            small = cv2.resize(dm, (self.depth_w, self.depth_h), interpolation=cv2.INTER_AREA)
            if self.focal_normalize and np.isfinite(f) and f > 0:
                small = small * (self._focal_med / f)
            small[~np.isfinite(small)] = 0.0
            # --- full-res map for the saved depth pass (same normalize/clean, native res) ---
            full = dm.astype(np.float32)
            if self.focal_normalize and np.isfinite(f) and f > 0:
                full = full * (self._focal_med / f)
            full[~np.isfinite(full)] = 0.0
            self._dep_full = full
            self._dep, self._dep_i = small.astype(np.float32), i
        return self._dep, None                    # no confidence map from a depth model

    def depth_full(self, i):
        """Apple Depth Pro's NATIVE full-resolution metric depth (rgb_h, rgb_w), for the
        saved depth pass. Reuses the map depth(i) just computed (no extra forward) when i is
        current; otherwise runs one forward for this frame."""
        if self._dep_i == i and self._dep_full is not None:
            return self._dep_full
        self.depth(i)                              # populates _dep_full for frame i
        return self._dep_full


class ImageSequenceSource(_MonoDepthMixin, DepthSource):
    """A numbered still sequence (jpg/png/...) + Depth Pro.

    Point it at a FOLDER (all images in it, natural-sorted) or at any one frame of the
    sequence (its siblings with the same extension are used). Random access is trivial here,
    unlike video, so there is no seek/grab bookkeeping.

    A still sequence carries no frame rate -- pass `--fps_in` (default 30) to say what it
    was shot at. That only sets the time base; tracking is per-frame either way.
    """
    kind = "seq"

    def __init__(self, path, take_name="Take", device=None, rot=None, focal_normalize=False,
                 model_id="apple/DepthPro-hf", verbose=True, fps_in=30.0):
        self.files = list_sequence(path)
        if not self.files:
            raise SystemExit("ERROR: no images found for sequence '%s'" % path)
        from PIL import Image
        with Image.open(self.files[0]) as im:
            self.rgb_w, self.rgb_h = im.size
        self.n_frames = len(self.files)
        self.fps = float(fps_in)
        self.take_name = take_name
        self._init_mono(device, rot, focal_normalize, model_id, verbose)
        self._calibrate()

    def _read_at(self, i):
        from PIL import Image
        return np.array(Image.open(self.files[i]).convert("RGB"))

    def plate_bytes(self, i):
        """The frames ARE the plate -- copy the original bytes, no re-encode."""
        if os.path.splitext(self.files[i])[1].lower() in (".jpg", ".jpeg"):
            with open(self.files[i], "rb") as f:
                return f.read()
        return None                              # png/tif: let the caller re-encode to jpg


class VideoSource(_MonoDepthMixin, DepthSource):
    """Any video + Apple Depth Pro monocular metric depth.

    No intrinsics in a plain video, so the focal is Depth Pro's own estimate, taken as the
    MEDIAN over `CALIB_FRAMES` sampled frames (it wobbles ~1.4% frame to frame; the lens
    does not). Principal point assumed centred -- which is also what WiLoR assumes when it
    builds `pred_keypoints_2d`, so the two agree.

    A constant focal error only scales depth (tz = 2f/bs), and the tracker recentres the
    hand onto `--target` while moving the camera by the same offset, so a constant scale
    error is largely absorbed. Measured on iPhone footage, Depth Pro's focal ran 11% long.
    """
    kind = "video"

    def __init__(self, path, take_name="Take", device=None, rot=None,
                 focal_normalize=False, model_id="apple/DepthPro-hf", verbose=True):
        import cv2
        self._cv2 = cv2
        self._path = path
        self._cap = cv2.VideoCapture(path)
        if not self._cap.isOpened():
            raise SystemExit("ERROR: cannot open video %s" % path)
        self.rgb_w = int(self._cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        self.rgb_h = int(self._cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        self.fps = float(self._cap.get(cv2.CAP_PROP_FPS)) or 30.0
        self.n_frames = int(self._cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if self.rgb_w <= 0 or self.rgb_h <= 0 or self.n_frames <= 0:
            raise SystemExit("ERROR: video reports no frames/size (%s)" % path)
        self.take_name = take_name
        self._pos = 0                       # index of the next frame the capture will read
        self._init_mono(device, rot, focal_normalize, model_id, verbose)
        self._calibrate()
        self._cap.release()                 # calibration seeked around; restart clean
        self._cap = cv2.VideoCapture(self._path)
        self._pos = 0

    # ---- decoding (sequential; the tracker walks frames in order) ----
    def _read_at(self, i):
        cv2 = self._cv2
        if i < self._pos:                                   # backwards: reopen
            self._cap.release()
            self._cap = cv2.VideoCapture(self._path)
            self._pos = 0
        if i - self._pos > 32:                              # long jump: try a real seek
            self._cap.set(cv2.CAP_PROP_POS_FRAMES, i)
            self._pos = i
        while self._pos < i:
            if not self._cap.grab():
                raise SystemExit("ERROR: video ended early at frame %d" % self._pos)
            self._pos += 1
        ok, bgr = self._cap.read()
        self._pos = i + 1
        if not ok:
            raise SystemExit("ERROR: could not read video frame %d" % i)
        return cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB)

    def close(self):
        self._cap.release()


class R3DDepthPro(_MonoDepthMixin, DepthSource):
    """Apple Depth Pro run over a .r3d's RGB frames, as a COMPANION to R3DSource (v4.03/v4.04).

    Two consumers, and the difference matters:

      * the exported `Depth_Pro_Sequence/` pass (v4.03) -- for COMP, because the LiDAR map is
        192x256, **56x fewer pixels than the 1440x1920 plate**, so upscaling it gives a blurry
        matte edge.
      * **v4.04: the tracking mask.** Depth Pro now also tells the tracker WHICH LiDAR cells lie
        on the hand (`--dp_mask`). It supplies **no depth value** to the track -- LiDAR still
        does, because LiDAR is the accurate one (3.6 mm vs Depth Pro's ~20 mm RMSE). Depth Pro
        is used ONLY as a same-surface classifier, and only ever compared against ITSELF, so its
        absolute error cannot enter the result. See `sample_depth_robust` in mano_from_rgb.py.

    ** v4.04 SUPERSEDES v4.03's export-only rule.** v4.03 kept this class strictly out of the
    track ("use the LiDAR for everything related to tracking when using the r3d", 2026-07-16).
    v4.04 exists because the user then asked to try Depth Pro *in* the track ("I want to see if
    it works better somehow", 2026-07-16). v4.03 remains the export-only version -- fall back to
    it if the fusion measures worse.

    SCALE. Depth Pro guesses its own focal, and metric depth is proportional to that guess. On
    a .r3d the TRUE focal is known (ARKit intrinsics), so the map is corrected by the constant
    `fx_true / focal_dp_median`. MEASURED on 01_VFX_Pouring_Fluid_01 vs LiDAR ground truth
    (median LiDAR/DepthPro over conf==2 pixels, 5 frames spread across the take):

        raw Depth Pro     -12.4% off LiDAR   (its focal ran +12.7% long: 1530 vs 1357.5 px)
        focal-corrected    -1.3% off LiDAR

    One constant per take, derived from ARKit intrinsics ONLY -- it reads no LiDAR. This is NOT
    `focal_normalize` (that rescales each frame to the clip's median focal and couples the error
    to hand pose -- off by default, see the module docstring); this is a single global scale.
    """
    kind = "r3d-dp"

    def __init__(self, r3d, device=None, model_id="apple/DepthPro-hf", verbose=True):
        self._src = r3d
        self.rgb_w, self.rgb_h = r3d.rgb_w, r3d.rgb_h
        self.n_frames = r3d.n_frames
        self.fps = r3d.fps
        self.take_name = r3d.take_name
        self._init_mono(device, None, False, model_id, verbose)
        self._calibrate()                      # -> self._focal_med (Depth Pro's own guess)
        self.depth_scale = float(r3d.fx) / float(self._focal_med)
        if verbose:
            print("Depth Pro export (r3d): focal %.0f px vs ARKit's true %.0f (%+.1f%%) -> "
                  "depth x %.4f" % (self._focal_med, r3d.fx,
                                    100.0 * (self._focal_med / r3d.fx - 1.0), self.depth_scale),
                  flush=True)
        # _calibrate() set fx/fy to Depth Pro's GUESS. Restore the real ARKit intrinsics so
        # nothing downstream can pick the guess up off this object by accident.
        self.fx, self.fy = r3d.fx, r3d.fy
        self.cx, self.cy = r3d.cx, r3d.cy
        self.R = np.array(r3d.R, float)

    def _read_at(self, i):
        return self._src.rgb(i)                # the .r3d's own JPEG frames

    def depth_full(self, i):
        """Depth Pro's native full-res map (rgb_h, rgb_w), focal-corrected to the r3d's real
        metric scale. Used by BOTH the exported pass and (v4.04) the tracking mask. One forward
        per frame is cached by the mixin, so the two consumers share it."""
        return (_MonoDepthMixin.depth_full(self, i) * self.depth_scale).astype(np.float32)


# v4.03 name. v4.04 renamed it (the class is no longer export-only) but keeps this alias so
# anything pinned to the old name still imports.
R3DDepthProExport = R3DDepthPro


VIDEO_EXT = (".mp4", ".mov", ".m4v", ".avi", ".mkv", ".webm", ".mpg", ".mpeg")
IMAGE_EXT = (".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp")


def _natkey(s):
    """Natural sort: frame.9.jpg before frame.10.jpg."""
    return [int(t) if t.isdigit() else t.lower() for t in re.split(r"(\d+)", s)]


def list_sequence(path):
    """Resolve a still-sequence spec to a sorted list of files.

    Accepts a FOLDER (every image in it), or any ONE frame of the sequence (its siblings
    with the same extension), or a glob such as `plate/frame.*.jpg`.
    """
    if os.path.isdir(path):
        names = [n for n in os.listdir(path)
                 if os.path.splitext(n)[1].lower() in IMAGE_EXT]
        files = [os.path.join(path, n) for n in names]
    elif any(c in path for c in "*?["):
        import glob
        files = glob.glob(path)
    elif os.path.isfile(path):
        d, ext = os.path.dirname(path) or ".", os.path.splitext(path)[1].lower()
        files = [os.path.join(d, n) for n in os.listdir(d)
                 if os.path.splitext(n)[1].lower() == ext]
    else:
        return []
    return sorted(files, key=_natkey)


def is_sequence(path):
    if os.path.isdir(path) or any(c in path for c in "*?["):
        return True
    return os.path.splitext(path)[1].lower() in IMAGE_EXT


def open_source(path, take_name="Take", fps_in=30.0, **kw):
    """Pick the backend: .r3d -> LiDAR, video -> Depth Pro, still sequence -> Depth Pro."""
    if is_sequence(path):
        return ImageSequenceSource(path, take_name=take_name, fps_in=fps_in, **kw)
    ext = os.path.splitext(path)[1].lower()
    if ext == ".r3d":
        return R3DSource(path, take_name=take_name)
    if ext in VIDEO_EXT:
        return VideoSource(path, take_name=take_name, **kw)
    raise SystemExit("ERROR: unsupported input '%s'. Expected a .r3d, a video (%s), or an "
                     "image sequence (a folder, one frame, or a glob) of %s"
                     % (ext, ", ".join(VIDEO_EXT), ", ".join(IMAGE_EXT)))
