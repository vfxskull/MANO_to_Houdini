"""
setup_env.py -- build / repair the hand-pipeline Python environment. Idempotent:
re-running skips anything already installed, so it's safe on machines that are
already configured.

Run with any Python (it locates Python 3.10 and builds the venv itself):
    python setup_env.py

Creates the venv at:  %USERPROFILE%\\.venvs\\hand_mano310
Manual prerequisites it can't do for you:
  - Install Python 3.10 (https://www.python.org/downloads/release/python-31011/)
  - An NVIDIA GPU + recent driver (CUDA 12.8 wheels) for fast WiLoR tracking
"""
import os, sys, subprocess, shutil

HERE = os.path.dirname(os.path.abspath(__file__))
VENV = os.path.join(os.path.expanduser("~"), ".venvs", "hand_mano310")
VPY = os.path.join(VENV, "Scripts", "python.exe")

def run(cmd, **kw):
    print(">", " ".join(cmd), flush=True)
    return subprocess.run(cmd, **kw)

def find_py310():
    for cand in (["py", "-3.10"], ["python3.10"], ["python"]):
        try:
            out = subprocess.run(cand + ["-c", "import sys;print('%d.%d'%sys.version_info[:2])"],
                                 capture_output=True, text=True)
            if out.returncode == 0 and out.stdout.strip() == "3.10":
                return cand
        except Exception:
            pass
    return None

def venv_has(mod, need_cuda=False):
    if not os.path.exists(VPY):
        return False
    code = "import %s" % mod
    if need_cuda:
        code = "import torch,sys; sys.exit(0 if torch.cuda.is_available() else 1)"
    return subprocess.run([VPY, "-c", code], capture_output=True).returncode == 0

def pip(*pkgs, extra=None):
    cmd = [VPY, "-m", "pip", "install"] + list(pkgs)
    if extra: cmd += extra
    run(cmd)

def main():
    # 1. venv
    if not os.path.exists(VPY):
        py310 = find_py310()
        if not py310:
            sys.exit("ERROR: Python 3.10 not found. Install it (python.org 3.10.x) and re-run.")
        os.makedirs(os.path.dirname(VENV), exist_ok=True)
        run(py310 + ["-m", "venv", VENV])
        run([VPY, "-m", "pip", "install", "--upgrade", "pip", "setuptools", "wheel", "-q"])
    else:
        print("venv exists:", VENV)

    # 2. torch (CUDA 12.8 for Blackwell/RTX 50xx)
    if venv_has("torch", need_cuda=True):
        print("torch + CUDA OK")
    else:
        pip("torch", "torchvision", extra=["--index-url", "https://download.pytorch.org/whl/cu128"])

    # 3. WiLoR runtime deps (keep our torch -> install separately, ultralytics unpinned)
    if not venv_has("wilor_mini"):
        pip("smplx==0.1.28", "timm", "ultralytics", "opencv-python", "huggingface_hub",
            "scikit-image", "roma", "yacs", "scipy", "pillow", "trimesh", "pyliblzfse")
        # chumpy: build without isolation (its setup.py imports pip), then patch for NumPy 2.x
        run([VPY, "-m", "pip", "install", "chumpy", "--no-build-isolation"])
        patch_chumpy()
        pip("git+https://github.com/warmshao/WiLoR-mini", extra=["--no-deps", "--no-build-isolation"])
    else:
        print("wilor_mini installed")
        if not venv_has("pyliblzfse"): pip("pyliblzfse")
        if not venv_has("trimesh"): pip("trimesh")
        if not venv_has("scipy"): pip("scipy")
        patch_chumpy()

    ok = venv_has("torch", need_cuda=True)
    print("\n=== setup complete ===")
    print("venv python:", VPY)
    print("CUDA available:", ok, "(CPU fallback works but is slow)")
    if not ok:
        print("NOTE: torch can't see a GPU; check NVIDIA driver / that this machine has an NVIDIA card.")

def patch_chumpy():
    try:
        import importlib.util
        r = subprocess.run([VPY, "-c", "import chumpy,os;print(os.path.dirname(chumpy.__file__))"],
                           capture_output=True, text=True)
        if r.returncode != 0: return
        init = os.path.join(r.stdout.strip(), "__init__.py")
        txt = open(init).read()
        if "Patched for NumPy 2.x" in txt:
            return
        bad = "from numpy import bool, int, float, complex, object, unicode, str, nan, inf"
        if bad in txt:
            fix = ("# Patched for NumPy 2.x\nfrom numpy import nan, inf\n"
                   "bool=bool\nint=int\nfloat=float\ncomplex=complex\nobject=object\nstr=str\nunicode=str")
            open(init, "w").write(txt.replace(bad, fix))
            print("patched chumpy for NumPy 2.x")
    except Exception as e:
        print("chumpy patch skipped:", e)

if __name__ == "__main__":
    main()
