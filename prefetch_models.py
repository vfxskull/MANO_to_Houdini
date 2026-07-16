"""
prefetch_models.py -- download the model weights the pipeline needs, up front.

Nothing here is required: every one of these files downloads on its own the first
time you track a clip. Doing it now just means the first Process inside Houdini
isn't a silent 4+ GB wait with no progress bar.

Run with the PROJECT VENV's python (setup_env.py builds it):
    %USERPROFILE%\\.venvs\\hand_mano310\\Scripts\\python.exe prefetch_models.py

Idempotent: anything already on disk is skipped, so it is safe to re-run.

Downloads (~4.3 GB total):
  WiLoR (repo warmshao/WiLoR-mini) -> into the wilor_mini package itself
    wilor_final.ckpt      ~2.4 GB   the hand-mesh regressor
    detector.pt           ~53 MB    YOLO hand detector
    MANO_RIGHT.pkl        ~3.8 MB   the MANO hand model  <-- see the licence note below
    mano_mean_params.npz  ~1 KB
  Apple Depth Pro (apple/DepthPro-hf) -> the HuggingFace cache
                          ~1.8 GB   monocular depth for video / image sequences

LICENCE: MANO_RIGHT.pkl is the MANO hand model, redistributed by the WiLoR-mini repo.
MANO is free for NON-COMMERCIAL RESEARCH ONLY and its terms bind you regardless of how
the file reached your disk. Register at https://mano.is.tue.mpg.de/register.php and read
https://mano.is.tue.mpg.de/license.html before using it. install.bat asks you to
acknowledge this; running this script directly does not, but the terms apply either way.
"""
import os
import sys

# Exactly what wilor_mini's pipeline downloads, and where it looks for it. Keep these in
# sync with wilor_mini/pipelines/wilor_hand_pose3d_estimation_pipeline.py -- matching its
# repo id, subfolder and local_dir is what stops it downloading all this a second time.
WILOR_REPO = "warmshao/WiLoR-mini"
WILOR_FILES = [
    ("mano_mean_params.npz", "~1 KB"),
    ("MANO_RIGHT.pkl", "~3.8 MB  (MANO -- non-commercial research only)"),
    ("wilor_final.ckpt", "~2.4 GB"),
    ("detector.pt", "~53 MB"),
]
DEPTH_PRO_ID = "apple/DepthPro-hf"


def wilor_dir():
    """The folder wilor_mini treats as its own root (weights land in pretrained_models/)."""
    import wilor_mini
    return os.path.dirname(wilor_mini.__file__)


def fetch_wilor():
    from huggingface_hub import hf_hub_download

    root = wilor_dir()
    got = 0
    for name, size in WILOR_FILES:
        dest = os.path.join(root, "pretrained_models", name)
        if os.path.isfile(dest):
            print("  [have] %-22s %s" % (name, size))
            continue
        print("  [get ] %-22s %s ..." % (name, size), flush=True)
        hf_hub_download(repo_id=WILOR_REPO, subfolder="pretrained_models",
                        filename=name, local_dir=root)
        got += 1
    return got


def fetch_depth_pro():
    # from_pretrained populates the HF cache; constructing the model is the only way to be
    # sure every shard it needs is present. Force CPU -- this is a download, not inference.
    from transformers import DepthProForDepthEstimation, DepthProImageProcessor
    print("  [get ] %-22s ~1.8 GB (skipped if cached) ..." % DEPTH_PRO_ID, flush=True)
    DepthProImageProcessor.from_pretrained(DEPTH_PRO_ID)
    DepthProForDepthEstimation.from_pretrained(DEPTH_PRO_ID)


def main():
    print("Prefetching model weights (~4.3 GB if none are cached).")
    print("Everything here is skipped if it is already on disk.\n")

    try:
        import huggingface_hub  # noqa: F401
        import wilor_mini       # noqa: F401
    except ImportError as e:
        sys.exit("ERROR: run this with the project venv's python, not the system one.\n"
                 "       Missing: %s\n"
                 "       Build the venv first:  python setup_env.py" % e.name)

    print("WiLoR weights -> %s" % os.path.join(wilor_dir(), "pretrained_models"))
    try:
        fetch_wilor()
    except Exception as e:
        print("\nWiLoR download FAILED: %s" % e)
        print("Not fatal -- it will retry on your first track. Check your connection.")

    print("\nApple Depth Pro -> HuggingFace cache")
    try:
        fetch_depth_pro()
        print("  [ok  ] Depth Pro ready")
    except Exception as e:
        print("\nDepth Pro download FAILED: %s" % e)
        print("Not fatal -- it will retry on your first video/sequence track.")
        print("(.r3d clips need it too, from v4.04 on: it masks the LiDAR.)")

    print("\n=== prefetch done ===")


if __name__ == "__main__":
    main()
