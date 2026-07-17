# MANO to Houdini HDA (v4.04)

> Asset type is now **`mano_to_houdini::1.00`**. Tabs: **1) Process Footage / 2) Loaded
> Cache / 3) Fix Issues / 4) Rig (Fingers Curl + Spread, Wrist Orientation) / Setup**.
> v4.00 added the **Camera** menu (Static / Moving from a `.r3d`); v4.01 adds the **DART
> wrist bone** (Wrist Bend/Side/Twist + Wrist Blend on the Rig tab); v4.02 renamed **Build
> DART Hand** (auto-switches Mesh Type to DART) and defaults Wrist Blend to 1.0; **v4.03 adds
> the `Depth Pro Export (.r3d)` toggle** + splits the depth folders (below), adds an **Export
> Depth Pro** button to 2) Loaded Cache, renames **Setup MANO Material → Setup Material** (it now
> follows Mesh Type), and **opens 1) Process Footage by default**. **v4.04 removes both Depth
> Pro export controls and rearranges 1) Process Footage** (see the v4.04 box). Some sections
> below still describe the v2.0 baseline; the newer behaviour (Footage input, Input/Output FPS,
> **versioned `<footage>_v###` output folders**, native-res `Depth_Pro_Sequence/` depth
> pass, **outward-facing hand normals**, the **3) Fix Issues** tab = re-blend controls +
> **Tint Blended Frames** + Wiggle incl. **Bad Frames Wiggle**, Setup-tab paths, no Export
> tab) is called out inline. Full detail is in `..\CLAUDE.md`.

> ### ⚠️ v4.03 — depth folders changed for `.r3d`
> | folder | what's in it |
> |---|---|
> | `Depth_Pro_Sequence/` | **Apple Depth Pro** — full plate resolution. Video/sequence: always. **`.r3d`: only if you tick `Depth Pro Export (.r3d)`.** |
> | `LiDAR_Depth_Sequence/` | **`.r3d` only, always** — the iPhone LiDAR map the track is built on (192×256, upscaled). |
>
> Up to v4.02, an `.r3d` wrote its **LiDAR** into `Depth_Pro_Sequence/` — the name was wrong,
> that path never ran Depth Pro. **If an existing comp reads `Depth_Pro_Sequence/` from an r3d
> take, repoint it at `LiDAR_Depth_Sequence/`.** Video/sequence output is unchanged.

> ### ✅ v4.04 — Depth Pro now helps the `.r3d` track (this is the hero)
> On an `.r3d`, Apple Depth Pro is used as a **full-res hand mask**: it decides which LiDAR cells
> are actually on the hand (its silhouette is 3 px vs the LiDAR's 13.5 px). The depth **value**
> still comes from the LiDAR — Depth Pro only ever votes on *which cells to trust*.
>
> **What it fixes:** the LiDAR occasionally locks onto the **background** and throws the hand
> metres away for a frame. On `10_Animated_Camera.r3d`, frame 38 placed the palm at **2.011 m**
> when the hand was at **0.27 m** — v4.04 puts it back at **0.285 m**. Depth jitter drops **21%**.
> It is a **partial** fix (frame 37 of that clip is still wrong), and only a handful of frames
> change — but the ones that do were badly broken.
>
> **You will see no difference on a locked-off tripod shot** where the hand stays at one depth —
> there is no background for the LiDAR to grab. The win shows up when the hand **moves in depth**.
>
> **Cost:** Depth Pro runs on every tracked frame of an `.r3d` (~1.3 s/frame), which is also why
> the `Depth Pro Export (.r3d)` toggle and the `Export Depth Pro` button are gone — the comp pass
> is now always written.

A **SOP-level** asset that processes a `.r3d` and loads the tracked MANO hand as
**mesh and/or a 16-joint KineFX skeleton**, with **per-finger curl controls** that
ride on top of the tracking. Single hand; the hand **loads automatically** when
Process finishes. v2.0 adds **one-click camera creation**, **bake-to-disk export
(Alembic / OBJ / BGEO)**, an intuitive **positive-curl-makes-a-fist** convention,
and a **versioned asset type** (`mano_to_houdini::2.0`).

## Files
- `mano_to_houdini.hda` — the asset (built for **Houdini 21.0.729**). Asset type is
  **`mano_to_houdini::2.0`** — it installs cleanly next to older builds; Houdini
  resolves the bare name `mano_to_houdini` to the highest version.
- `build_mano_to_houdini_hda.py` — regenerates the .hda. Run with hython:
  `& "C:/Program Files/Side Effects Software/Houdini 21.0.729/bin/hython.exe" build_mano_to_houdini_hda.py`

## Install in Houdini
1. **Assets ▸ Install Asset Library…** → pick `mano_to_houdini.hda`
   (or drop it into a `houdini21.0/otls` folder for auto-load).
2. In a `/obj` **geo** node, **Tab ▸ MANO to Houdini 2.0**.

## Use

### 1) Process Footage
- **Footage** → pick a **video** (mp4/mov/…), any **one frame of an image sequence**
  (jpg/png/…), or a Record3D **`.r3d`**. Video/sequence need a static camera + visible bg.
- **Output Folder** (optional) → default `$HIP/hand_tracking_files` (next to the saved
  .hip); empty = next to the footage. **v3.02: each Process makes a NEW versioned subfolder
  `<footage-name>_v###`** here (e.g. `01_Stress_Test_v001`, then `_v002`…) holding `mano_rgb/`,
  `plate/`, `Depth_Pro_Sequence/` (+ `LiDAR_Depth_Sequence/` for an `.r3d`). Successive tracks
  never overwrite; Take Output Folder is auto-set to the new one.
- **Camera** *(v4.00)* → **Auto / Static / Moving (.r3d required)**. *Static* = one fixed
  camera (right for a tripod, and the only option for a plain video/sequence). *Moving* =
  animate `/obj/hand_cam` from the `.r3d`'s per-frame ARKit track, so a **travelling shot stays
  locked** to the plate. *Auto* = Moving when the `.r3d` actually moved, else Static. Moving
  needs a Record3D `.r3d` (video/sequence carry no camera track).
> *(v4.04: the **Depth Pro Export (.r3d)** toggle is gone — Depth Pro always runs on an
> `.r3d` there. **Depth Anchor** and **Camera** moved to the BOTTOM of this tab, below
> PROCESS FOOTAGE, each behind a separator.)*

- **Input FPS** → the rate the hand is **tracked** at. Auto-detected from a video/.r3d
  when you pick it; set it by hand for a still sequence (default 30).
- **Output FPS** (default 30) → the rate the hand + plate + **depth** are written at
  (e.g. track a 60 fps clip, deliver 30). The tracker resamples down to this rate.
- **Start / End Frame** → `-1` end = last frame (use a small range for a quick test).
- **Detect Frame Range** → reads the clip's frame count (fast, no GPU) and sets
  Start/End to `0 - last`. Also runs automatically when you pick a `.r3d`.
- **Process .r3d → Cache** → runs the tracking pipeline (`mano_from_rgb.py`) **then**
  `mano_smooth.py` + `export_skeleton.py`, via the venv Python, **in its own console
  window** so Houdini stays responsive. It sets the cache folder for you and **the hand
  loads automatically when the console finishes** — no need to click Reload Geometry
  (that button is still there as a manual fallback).

### 2) Loaded Cache
- **Take Output Folder** → auto-filled by Process (default `$HIP/hand_tracking_files`);
  or point it at an existing take dir (one containing `mano_rgb/`). The animation appears.
- **Build Mode** → **Mesh** (surface) / **Skeleton** (16-joint KineFX skeleton,
  named joints + parent bones) / **Both** (overlay). Skeleton needs `mano_joints.npy`.
- **Build / Rebuild Skeleton** → makes `mano_joints.npy` / `mano_weights.npy` /
  `mano_skel.json` for the current cache in seconds (no GPU). New Process runs make the
  skeleton automatically.
- **Mesh Type** → **MANO (778)** or **DART (842)** (MANO with a closed wrist + DART
  skin). Both driven by the *same* rig.
- **Build DART Hand** *(v4.02, renamed; above Setup Material)*: set **DART Assets** to a
  `dart_assets/` folder (ships in older app versions, e.g. v0.17), then click **Build DART Hand**
  (no GPU). It bakes the 842-vert closed-wrist mesh **and switches Mesh Type to DART for you**;
  click **Reload Geometry** when the console finishes. The bake also copies the DART skin into the
  take, so **Setup Material** can just use it.
- **Setup Material** *(v4.03 — was "Setup MANO Material")* → builds a principled shader for the
  **current Mesh Type** and assigns it to the parent geo:
  - **MANO** → the **MANO Skin (diffuse)** parm (Setup tab).
  - **DART** → the take's own `mano_dart/tex/diffuse.png`, baked by **Build DART Hand**.

  MANO and DART use **different UV spaces**, so they can't share one texture — each Mesh Type gets
  its own material. **Click this again after switching Mesh Type.** Curated DART skins ship in
  `dart_skins/` (mano++ UV space).
- **Reload Geometry** → force a recook after (re)processing (it re-reads the `.npy`
  from disk at cook time).
- **Create Camera (/obj/hand_cam)** → runs the take's `houdini_camera_*.txt` and
  creates/updates **`/obj/hand_cam`** (tracked camera + backplate) in one click. It also
  fires automatically the first time a take loads. For a **Moving**-camera take (v4.00) the
  camera comes in **animated** (one keyframe per frame from the ARKit track); a Static take
  gets a single fixed camera as before. *(The "Show Camera Code" button was removed in v3.01.)*
- **Export Depth Pro** *(v4.03 only — **removed in v4.04**, where Depth Pro always runs on
  an `.r3d` and the pass is always written)* → export an **Apple Depth Pro** depth sequence
  for the loaded take **without re-Processing the footage**. Writes `Depth_Pro_Sequence/`
  beside the plate at the same frame numbering, replaying the take's own footage + range
  from `meta.json`. Nothing else is touched.

**MANO Skin (diffuse)** and **DART Assets** moved to the **Setup (tool paths)** tab in
v3.01; their buttons (**Setup Material**, **Build DART Hand**) stay here.

### 3) Fix Issues
Everything that deals with **bad or blended frames** — the offline re-blend controls plus the
Wiggle group.

**Re-blend Cache** *(new in v3.04)* — fix the tracker's valid/bridge decision on a hard take
**without re-tracking**. Where tracking is lost the pipeline bridges between two valid poses; if
it used a bad frame as an endpoint, type the offending ranges and re-bridge in seconds:
- **Force Bad Frames** → frames to treat as bad and bridge, e.g. `48-63, 120` (Houdini frame
  numbers). Dropped from the valid set and re-blended from the nearest **good** frames outside
  them — the main fix for a bad blend endpoint.
- **Force Good Frames** → protect frames from the auto flagging (get their real tracked pose back).
- **Flip Sensitivity** → global auto-detector threshold (lower flags more). The auto-detector
  still runs; Force Bad/Good ride on top of it.
- **Re-blend Cache (no re-track)** → applies the above, then re-smooths + rebuilds the skeleton.
  Needs a cache tracked with **v3.04+** (holds `mano_raw.npz`); re-Process once if it's older.
- **Tint Blended Frames** → colours the hand **red** on bridged frames so you can see exactly
  when it's interpolating. (An `@blending` 0/1 detail attribute is written every cook regardless.)

**Wiggle** — a subtle whole-hand wobble (position + rotation about the wrist) to put natural
motion back where the tracker had to interpolate (those bridged frames come out *unnaturally
smooth*).
- **Bad Frames Wiggle** *(the old "Smoothed Range", top of the group)* — **0** = wiggle the
  whole clip; **1** = wiggle **only** the blended frames the tracker fixed (so the
  naturally-tracked parts keep their real motion); values between mix. At **1** you can leave
  **Wiggle Amount** on a constant value instead of keyframing it over each tracking-loss gap.
  (Needs a cache tracked with v3.03+; older caches fall back to whole-range.)
- **Wiggle Amount / Position / Rotation / Frequency / Seed** — master strength, the position
  (m) and rotation (deg) amplitudes at Amount 1, the speed (Hz), and the random seed.

### 4) Rig (Fingers Curl + Spread, Wrist Orientation)
Additive finger pose on top of the tracked animation (`hand_rig_core.py` does the LBS):
- **\<Finger\> Curl** — degrees of extra flex per joint (every joint of the finger).
  `0` = untouched (the mesh is the *exact* tracked result). **Positive curls into the
  palm (make a fist); negative extends.** *(v2.0 flipped the sign — v1.08 made a fist
  on negative.)* All five fingers, thumb included, share the same sign.
- **\<Finger\> Spread** — sideways rotation at the finger's base, to splay fingers
  apart when they'd otherwise overlap. Negative spreads the other way.
- **All Fingers Curl** — adds to every finger's curl at once. Verified: `+50` folds
  all five fingertips toward the palm (thumb tip 93 → 36 mm).
- **Wrist Orientation (DART)** *(v4.01)*: **Wrist Bend / Wrist Side / Wrist Twist**
  rotate the DART **closed-wrist stump** about a single bone that runs from the wrist joint
  to the tip, pivoting at the wrist so the **palm and fingers stay put** and the stump swings
  as a **solid piece**. **Wrist Blend** (default 1.0) controls how softly the wrist fades into
  the hand — 0 = a hard, localized wrist; higher bleeds the influence into the palm so the
  surface curves smoothly into the stump. No effect on the **MANO** mesh (no wrist cap) or
  before a DART cache is built.

*(The Wiggle group moved to the **3) Fix Issues** tab in v3.05.)*

How it works: an **additive** rig. The base is the exact tracked mesh; your curls apply
as LBS deltas via the exported MANO weights. So fidelity is never lost — at curl 0 the
output matches the tracking to ~1e-8 m. Joints use bone-aligned axes (Z down the bone)
for intuitive curl; the thumb's local X is its real flexion axis, so it folds across
the palm (opposition) instead of swinging sideways.

### Posing with viewport handles (Rig Pose)
A KineFX **Rig Pose** (`pose_handles`) lives inside the asset:
1. Right-click the node ▸ **Allow Editing of Contents**.
2. Dive inside (double-click) ▸ select **`pose_handles`**.
3. Grab a joint in the viewport and rotate — the mesh follows live. Keyframe as usual.

Joint axes are **bone-aligned** (local Z runs down the bone), so the rotate handle's
rings are intuitive. (Joint `transform` is stored in Houdini's row-vector convention
so Rig Pose reads the frame correctly.)

Network inside: `skel_ref` (tracked skeleton T) → `apply_sliders` (curl/spread) →
`pose_handles` (Rig Pose) → `deform` (additive LBS, also fed reference T) → `output0`.
Un-posed rig = the exact tracked mesh; sliders and handles ride on top.

### Baking to disk
The built-in Export tab was **removed in v3.01**. To bake what the node outputs (Mesh
Type, Build Mode, sliders + Rig Pose edits, all applied), wire a **File Cache SOP** or a
**ROP** downstream of the MANO to Houdini — Alembic/BGEO keep the KineFX attributes, OBJ
drops them.

## Skeleton export (`export_skeleton.py`)
Runs offline (no GPU). MANO's `J_regressor` (16×778) maps the cached mesh verts to
joint positions, so it derives the skeleton straight from `mano_verts.npy`. Writes to
`mano_rgb/`: `mano_joints.npy` (L,16,3 camera space), `mano_weights.npy` (778,16 LBS),
`mano_skel.json` (parents, names, finger groups). Process runs it automatically; to
(re)build for an existing cache:
`& <venv python> ../src/export_skeleton.py <take_output_folder>`

## Smoothing (`mano_smooth.py`)
Zero-lag Savitzky-Golay by default (`--pos/--art` windows; wired into Process and the
**Smooth Cache** button). v2.0 adds an optional **One Euro** mode on the CLI
(`--method oneeuro [--mincutoff 1.0] [--beta 0.007]`) — causal/speed-adaptive, adds a
little lag; keep the default for offline work. Both always re-smooth from the raw
snapshot, so settings can be swept freely.

## Scope
v2.0 = v1.08 (single hand, auto-load after Process, thumb flexion axis, outward
normals, MANO + DART) **plus**: versioned asset type, one-click camera, bake-to-disk
export, positive-curl-fist convention, optional One Euro smoothing. Additive-rig
passthrough (2.5e-8 m) unchanged; all of it verified headless with hython.
