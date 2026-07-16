"""Quick backplate preview for .r3d files (no model load).

Single:  preview_r3d.py <file.r3d> <out.png>     # middle RGB frame -> out.png (for the GUI)
Folder:  preview_r3d.py --folder <dir>           # writes <dir>/_r3d_thumbnails/<name>.jpg for every .r3d
"""
import sys, os, io, zipfile, json, glob
import numpy as np
import cv2

def apply_tone(img, stops=0.0, gamma=1.0):
    """Exposure (stops, negative darkens) + optional gamma on a BGR uint8 image."""
    if stops == 0.0 and gamma == 1.0:
        return img
    x = img.astype(np.float32) / 255.0 * (2.0 ** stops)
    if gamma != 1.0:
        x = np.clip(x, 0, 1) ** (1.0 / gamma)
    return np.clip(x * 255.0, 0, 255).astype(np.uint8)

def make_thumb(r3d, out_path, size=640, label=True, stops=0.0, gamma=1.0):
    try:
        z = zipfile.ZipFile(r3d)
        meta = json.loads(z.read("metadata"))
        n = len(meta["frameTimestamps"])
        i = max(0, n // 2)                                   # middle frame
        img = cv2.imdecode(np.frombuffer(z.read(f"rgbd/{i}.jpg"), np.uint8), cv2.IMREAD_COLOR)
        img = apply_tone(img, stops, gamma)
        h, w = img.shape[:2]; sc = size / max(h, w)
        img = cv2.resize(img, (max(1, int(w*sc)), max(1, int(h*sc))))
        if label:
            txt = "{}  ({} f)".format(os.path.basename(r3d), n)
            cv2.rectangle(img, (0, 0), (img.shape[1], 26), (0, 0, 0), -1)
            cv2.putText(img, txt, (6, 18), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 255, 0), 1, cv2.LINE_AA)
        os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
        cv2.imwrite(out_path, img)
        return True
    except Exception as e:
        print("ERROR previewing", r3d, ":", e)
        return False

def make_video(r3d, out_path, size=720, stops=0.0, gamma=1.0):
    """Assemble the full RGB sequence into a video at the take's fps. Prints PREVIEW:<path>."""
    z = zipfile.ZipFile(r3d)
    meta = json.loads(z.read("metadata"))
    n = len(meta["frameTimestamps"]); fps = float(meta.get("fps", 30)) or 30.0
    first = cv2.imdecode(np.frombuffer(z.read("rgbd/0.jpg"), np.uint8), cv2.IMREAD_COLOR)
    h, w = first.shape[:2]; sc = size / max(h, w); W, H = max(2, int(w*sc)), max(2, int(h*sc))
    base = os.path.splitext(out_path)[0]
    vw = None; final = None
    for codec, ext in (("mp4v", ".mp4"), ("MJPG", ".avi")):
        cand = base + ext
        v = cv2.VideoWriter(cand, cv2.VideoWriter_fourcc(*codec), fps, (W, H))
        if v.isOpened():
            vw, final = v, cand; break
    if vw is None:
        print("ERROR: no working video codec (mp4v/MJPG)"); return
    for i in range(n):
        img = cv2.imdecode(np.frombuffer(z.read(f"rgbd/{i}.jpg"), np.uint8), cv2.IMREAD_COLOR)
        vw.write(cv2.resize(apply_tone(img, stops, gamma), (W, H)))
        if i % 50 == 0:
            print(f"  {i}/{n}", flush=True)
    vw.release()
    print("PREVIEW:" + os.path.abspath(final), flush=True)

if __name__ == "__main__":
    # pull optional --exposure <stops> / --gamma <g> out of argv, leave the rest positional
    a = sys.argv[1:]
    EXP, GAM = 0.0, 1.0
    for key in ("--exposure", "--gamma"):
        if key in a:
            j = a.index(key); val = float(a[j + 1]); del a[j:j + 2]
            if key == "--exposure": EXP = val
            else: GAM = val
    if len(a) >= 3 and a[0] == "--video":
        make_video(a[1], a[2], stops=EXP, gamma=GAM)
    elif len(a) >= 2 and a[0] == "--folder":
        d = os.path.abspath(a[1])
        outdir = os.path.join(d, "_r3d_thumbnails"); os.makedirs(outdir, exist_ok=True)
        files = sorted(glob.glob(os.path.join(d, "**", "*.r3d"), recursive=True))
        ok = sum(make_thumb(f, os.path.join(outdir, os.path.splitext(os.path.basename(f))[0] + ".jpg"),
                            stops=EXP, gamma=GAM) for f in files)
        print(f"Wrote {ok}/{len(files)} thumbnails to {outdir}")
    elif len(a) >= 2:
        make_thumb(a[0], a[1], size=480, stops=EXP, gamma=GAM)
        print(a[1])
    else:
        print("usage: preview_r3d.py <file.r3d> <out.png> | --folder <dir> | --video <r3d> <out.mp4>  [--exposure S] [--gamma G]")
