# Hand Tracking → MANO / DART pipeline

> ⚠️ **Out of date** — this describes the v2.0-era GUI workflow, and buttons named below
> ("Export Baked Geometry", "Show Camera Code") were removed in v3.01. For current usage see
> [README.md](README.md) and [houdini/README_HDA.md](houdini/README_HDA.md).

Turns a Record3D `.r3d` clip into a 3D hand mesh that moves like the footage, for
Houdini (fluid sims / CGI). Driver: **WiLoR** (mesh from RGB) + **Record3D LiDAR**
(metric depth/placement) + **ARKit pose** (gravity leveling). No MediaPipe.

## First-time setup on a machine
1. Install **Python 3.10** (python.org → 3.10.x). Tick "Add to PATH".
2. Have an **NVIDIA GPU** + recent driver (CPU works but is very slow).
3. Run `python src/setup_env.py`. This builds the venv at
   `%USERPROFILE%\.venvs\hand_mano310` and installs everything (PyTorch CUDA 12.8, WiLoR,
   etc.). Idempotent — safe to re-run; on an already configured machine it just verifies
   and exits quickly. (The old GUI's own "Setup / repair environment" button called this.)
4. **MANO is downloaded automatically by WiLoR, but it is licensed to you, not bundled.**
   Register at <https://mano.is.tue.mpg.de/register.php> and read
   <https://mano.is.tue.mpg.de/license.html> — it is non-commercial research only. DART
   (textured hand) is a separate optional download; see [README.md](README.md).

## Using the GUI
- **Browse** to a `.r3d` → it shows frame count / fps / resolution.
- **Frame range** → use **Quick test (20)** to validate a clip fast before the full run.
- **Output folder** → where results are written.
- **Hand type**: **MANO (fast)** = 778-vert mesh (great for collision / tests);
  **DART (textured)** = MANO with a closed wrist (842 verts) + DART skin.
- **Hands**: **Auto** = the dominant hand in the clip; **Right/Left only** forces a side.
- **Smoothing** sliders (zero-lag): raise *position* if the hand drifts/flickers,
  raise *fingers* if finger motion shimmers. No temporal lag at any setting.
- **Run** → watch the log; previews (mesh on footage) appear when done.

## Outputs (under the chosen output folder)
- `mano_rgb/` — MANO: `mano_verts.npy`, `mano_faces.npy`, `meta.json`, `preview_*.png`
- `mano_dart/` — DART: `dart_####.obj` (UVs + closed wrist), `dart.mtl`
- project root — `houdini_mano_sop_<take>.txt`, `houdini_camera_<take>.txt`

## In Houdini
- Use the **MANO to Houdini HDA** (`houdini/mano_to_houdini.hda` — this paragraph still
  describes its v2.0-era interface): point **Take
  Output Folder** at the take (default `$HIP/hand_tracking_files`). It loads MANO or DART
  (Mesh Type), builds a KineFX skeleton, and adds an additive curl/spread rig (positive
  curl = fist). Process **auto-loads the hand** when tracking finishes. **Export Baked
  Geometry** bakes the posed result to Alembic / OBJ / BGEO for hand-off.
- **Camera**: click **Create Camera (/obj/hand_cam)** on the HDA — it runs
  `houdini_camera_<take>.txt` for you (backplate included). **Show Camera Code** is the
  manual fallback.
- Scene is gravity-aligned: **down = -Y**. Sim gravity `(0,-9.8,0)`, ground plane at palm height.

## Command line (optional, no GUI)
```
VPY = %USERPROFILE%\.venvs\hand_mano310\Scripts\python.exe
%VPY% src\mano_from_rgb.py clip.r3d --out OUT --start 0 --end -1 [--hands auto|right|left]
%VPY% src\mano_smooth.py    --dir OUT\<clip> --pos 15 --art 7        # zero-lag (default)
%VPY% src\mano_smooth.py    --dir OUT\<clip> --method oneeuro         # causal One Euro option
%VPY% src\mano_to_dart.py   --dir OUT\<clip> --dart DART_ASSETS   # textured, closed-wrist hand
```
