# MANO to Houdini

**v1.00** — a Houdini SOP asset that turns ordinary footage of a hand into a tracked,
**rig-driveable 3D hand** for VFX. Free for noncommercial use ([licence](#licence)).

A Python pipeline tracks a [MANO](https://mano.is.tue.mpg.de/) hand from video using
[WiLoR](https://github.com/rolpotamias/WiLoR); the HDA loads the result, builds a KineFX
skeleton, and deforms the mesh with an **additive rig** — curl/spread sliders and interactive
Rig Pose handles layered *on top of* the tracking, so with zero edits the output is the tracked
result to ~1e-8 m. Your finger adjustments ride on top; fidelity is never lost.

| Input | Depth from | Notes |
|---|---|---|
| **image sequence** (jpg/png/…) | Apple Depth Pro | best measured results |
| **video** (.mp4/.mov/…) | Apple Depth Pro | same, minus a compression round-trip |
| **Record3D `.r3d`** | iPhone LiDAR + ARKit | most accurate; needs the Record3D app |

Video and image sequences need a **static camera with a visible background**. An `.r3d` can
also use a **moving camera**, driven by its ARKit pose track.

Monocular depth resolves roughly 10 cm of depth travel and cannot resolve ~4 cm — the hand
stays locked to the plate and doesn't swim, but don't expect cm-accurate 3D interaction from
plain video. See `CLAUDE.md` for the measurements behind that.

---

## Requirements

- **Houdini 21.0.729** (KineFX). Built and tested on **Houdini Indie 21.0.729** — that is the
  only configuration this has run on. Other 21.0 builds and licence tiers are untested.
- **Python 3.10** — [python.org](https://www.python.org/downloads/release/python-31011/), tick "Add to PATH"
- **NVIDIA GPU** with a recent driver (CUDA 12.8 wheels). CPU works but is very slow.
- **~11 GB of disk** — the venv is ~8.6 GB (PyTorch CUDA, plus 2.5 GB of WiLoR weights) and
  Apple Depth Pro adds ~1.8 GB to the HuggingFace cache. Tracking caches are extra.

---

## Third-party models — read before you install

This repository contains **no model data**. It ships code only. Two third-party assets are
needed at runtime, and **you are responsible for holding a licence for each**.

### MANO (required)

The hand model itself. It is downloaded **automatically** by
[WiLoR-mini](https://github.com/warmshao/WiLoR-mini) on first run, so there is no manual
download step — but that convenience does not grant you a licence.

> [!IMPORTANT]
> **MANO is free for non-commercial research only.** Register and read the terms before
> using this pipeline:
>
> - Register: <https://mano.is.tue.mpg.de/register.php>
> - Licence: <https://mano.is.tue.mpg.de/license.html>
>
> The licence prohibits commercial, military, surveillance and pornographic use, prohibits
> redistribution, and requires a separate commercial licence from the Max Planck Institute
> (<ps-license@tue.mpg.de>) for anything commercial. **This includes VFX work you are paid
> for.** That restriction is the reason no MANO data is committed here.

### DART (optional — only for the textured hand)

[DART](https://dart2022.github.io/) ([GitHub](https://github.com/DART2022/DART)) supplies the
closed-wrist mesh, the UV layout and the skin textures. It builds on MANO and carries its own
terms. It is only needed if you want **Mesh Type = DART** or a textured MANO hand.

Download `dart_assets/` (~1.9 GB) yourself, then either drop it next to this app or point the
**DART Assets** field on the HDA's Setup tab at it. `$HAND_DART_ASSETS` also works.

Because DART's UV layout and skins are its own content, the derived files this app used to
ship (`mano_uv.npy`, `mano_face_vt.npy`, `mano_tex_faces.npy`, `mano_skin/diffuse.png`,
`dart_skins/*.png`) are **not** in this repository. Regenerate them from your own DART copy:

```bash
python src/_extract_mano_uv.py path/to/dart_assets
```

Without that step the geometry and rig work fine — you just have no UVs or skin, so **Setup
Material** has nothing to apply.

---

## Install

### The short way

Double-click **`install.bat`**. It installs Python 3.10 if you don't have it (via `winget`),
builds the venv, downloads the ~4.3 GB of model weights, and points Houdini at the asset.
Every step checks before it acts, so re-running it is cheap and safe — if something fails
half-way, fix the cause and run it again.

It asks you to accept the MANO licence before doing anything, because it is the thing that
downloads MANO.

It does **not** install Houdini, and it does **not** install DART — that one is a licensed
~1.9 GB download you fetch yourself (above).

Restart Houdini afterwards, then in a `/obj` **geo** node: **Tab ▸ MANO to Houdini 1.00**.

The rest of this section is what `install.bat` automates, for anyone who would rather do it
by hand or is not on Windows.

### 1. The Python environment

```bash
python src/setup_env.py
```

This builds a venv at `%USERPROFILE%\.venvs\hand_mano310` — **outside** this repository, so it
is never committed — and installs PyTorch (CUDA 12.8), WiLoR, Apple Depth Pro and the rest.
It is idempotent: re-running on a configured machine just verifies and exits.

On first tracking run, ~2.6 GB of weights (`wilor_final.ckpt`, `detector.pt`,
`MANO_RIGHT.pkl`, the Depth Pro model) download automatically into the venv and the
HuggingFace cache. Only `setup_env.py` is version-controlled; the environment it produces is
disposable and can always be rebuilt from it.

To put the venv elsewhere, create it yourself and set the **Python Exe** field on the HDA's
Setup tab.

Weights download on their own the first time you track a clip. To get that wait out of the
way now instead:

```bash
%USERPROFILE%\.venvs\hand_mano310\Scripts\python.exe src/prefetch_models.py
```

### 2. The asset

Either let Houdini find it automatically:

```bash
python src/install_houdini_package.py     # --dry-run to preview, --uninstall to undo
```

which writes a package file into your Houdini prefs pointing at this repo's `houdini/`
folder — the same mechanism SideFX Labs uses. It adds only this asset and leaves your other
asset paths alone. Restart Houdini afterwards.

Or install it by hand: **Assets ▸ Install Asset Library…** → pick
`houdini/mano_to_houdini.hda`. Then in a `/obj` **geo** node:
**Tab ▸ MANO to Houdini 1.00**.

A new node fills in its own Setup-tab paths, provided the `.hda` is left in `houdini/` inside
this repo — it locates the app relative to itself. **Python Exe** defaults to
`$HOME/.venvs/hand_mano310/Scripts/python.exe`, which resolves per user. If you copy the
`.hda` into an `otls/` folder instead, it can no longer find the app, and you must set
**Pipeline Script** on the Setup tab by hand.

### 3. Rebuilding the asset (only if you change it)

`mano_to_houdini.hda` is **generated**. Never hand-edit it — edit
`houdini/build_mano_to_houdini_hda.py` (the source of truth for the network, parameters and SOP
code) and rebuild:

```bash
"C:/Program Files/Side Effects Software/Houdini 21.0.729/bin/hython.exe" houdini/build_mano_to_houdini_hda.py
```

---

## Usage

Full parameter reference: **[houdini/README_HDA.md](houdini/README_HDA.md)**. In short:

1. **1) Process Footage** — pick your **Footage**, click **Detect Frame Range**, set Input/Output
   FPS, click **Process Footage**. Each run writes a fresh versioned `<footage>_v###` folder, so
   tracks never overwrite. The hand loads automatically when tracking finishes.
2. **2) Loaded Cache** — Mesh Type (MANO/DART), Build DART Hand, Setup Material, Create Camera.
3. **3) Fix Issues** — re-blend bad frames, tint blended frames, Wiggle.
4. **4) Rig** — per-finger curl/spread (positive curl = fist) and the DART wrist bone.

Check the previews under `mano_rgb/` first — if the dots sit on the hand, the track is good.

---

## Layout

| Path | Role |
|---|---|
| `houdini/build_mano_to_houdini_hda.py` | **Source of truth** — generates the HDA |
| `houdini/mano_to_houdini.hda` | The generated asset |
| `houdini/README_HDA.md` | User-facing parameter reference |
| `src/mano_from_rgb.py` | The tracker (WiLoR + a depth source) |
| `src/depth_backend.py` | `R3DSource` / `VideoSource` / `ImageSequenceSource` |
| `src/hand_rig_core.py` | numpy deform core, shared by the SOPs and offline tests |
| `src/reblend.py` | Offline re-blend — override bad-frame selection, no GPU re-track |
| `src/mano_smooth.py` | De-flicker (zero-lag Savitzky-Golay) |
| `src/export_skeleton.py` | Skeleton from verts via MANO's `J_regressor` |
| `src/mano_to_dart.py`, `src/export_dart_uv.py`, `src/_extract_mano_uv.py` | DART mesh/UV bake |
| `install.bat` | One-click setup: Python, venv, weights, Houdini registration |
| `src/setup_env.py` | Builds/repairs the venv |
| `src/prefetch_models.py` | Downloads the model weights up front instead of on first track |
| `src/install_houdini_package.py` | Registers the HDA with Houdini (`--uninstall` to undo) |
| `CLAUDE.md` | Deep engineering notes: architecture, measurements, and traps |
| `LICENSE.md` | PolyForm Noncommercial 1.0.0 |

`CLAUDE.md` is the honest record of what was measured and what went wrong — worth reading
before changing anything in the depth or blending code.

---

## Acknowledgments

This project is a Houdini front-end around other people's research. All credit for the actual
hand tracking belongs to the following:

- **[WiLoR](https://github.com/rolpotamias/WiLoR)** — the model that turns an RGB frame into
  MANO pose/shape parameters. By Rolandos Alexandros Potamias, Jinglei Zhang, Jiankang Deng and
  Stefanos Zafeiriou. Licensed CC-BY-NC-ND; see their repo for full terms.

  ```bibtex
  @misc{potamias2024wilor,
      title={WiLoR: End-to-end 3D Hand Localization and Reconstruction in-the-wild},
      author={Rolandos Alexandros Potamias and Jinglei Zhang and Jiankang Deng and Stefanos Zafeiriou},
      year={2024},
      eprint={2409.12259},
      archivePrefix={arXiv},
      primaryClass={cs.CV}
  }
  ```

- **[WiLoR-mini](https://github.com/warmshao/WiLoR-mini)** by warmshao — the packaged inference
  wrapper this pipeline actually calls, which handles model download and simplifies WiLoR to a
  pip-installable inference-only package. Credit to the original WiLoR authors is preserved in
  its own README.

- **[MANO](https://mano.is.tue.mpg.de/)** — the parametric hand model WiLoR predicts parameters
  for, from the Max Planck Institute for Intelligent Systems. See
  [Third-party models](#third-party-models--read-before-you-install) above for its licence.

  ```bibtex
  @article{MANO:SIGGRAPHASIA:2017,
      title = {Embodied Hands: Modeling and Capturing Hands and Bodies Together},
      author = {Romero, Javier and Tzionas, Dimitrios and Black, Michael J.},
      journal = {ACM Transactions on Graphics, (Proc. SIGGRAPH Asia)},
      volume = {36},
      number = {6},
      year = {2017}
  }
  ```

- **[DART](https://dart2022.github.io/)** — the closed-wrist mesh, UV layout and skin textures
  used for the optional DART mesh type. See its own site/repo for terms.

- **[Apple Depth Pro](https://github.com/apple/ml-depth-pro)** — the monocular metric-depth
  model used for video/image-sequence input (and as the LiDAR sampling mask on `.r3d`).

  ```bibtex
  @article{Bochkovskii2024:arxiv,
      author = {Aleksei Bochkovskii and Ama\"{e}l Delaunoy and Hugo Germain and Marcel Santos and Yichao Zhou and Stephan R. Richter and Vladlen Koltun},
      title = {Depth Pro: Sharp Monocular Metric Depth in Less Than a Second},
      journal = {arXiv},
      year = {2024},
  }
  ```

None of the above are affiliated with this project or endorse it — this is an independent
integration of their published work.

## Licence

**Free for noncommercial use** under the
[PolyForm Noncommercial License 1.0.0](LICENSE.md) — personal projects, study, hobby and
amateur work, research, and use by charities, schools, and public institutions. Commercial
use is not granted; ask if you want it.

This mirrors the spirit of MANO's own terms, which is deliberate: a permissive licence here
would be misleading, since MANO's noncommercial restriction reaches every user of this
pipeline regardless of what this file says.

**This licence covers this repository's code only.** It cannot and does not grant any rights
to MANO or DART — those bind you independently, direct from their authors. See
[Third-party models](#third-party-models--read-before-you-install).
