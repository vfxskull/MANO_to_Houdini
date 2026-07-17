# CLAUDE.md — MANO to Houdini (v1.00 · internal snapshot v4.04)

Guidance for an AI session picking this up cold. Read this first, then
`houdini/README_HDA.md` (user-facing) and `README.md` (install + licensing).

> ## ⚠️ READ THIS BEFORE TRUSTING ANY NAME BELOW
>
> This repository is the **public release, `MANO_to_Houdini v1.00`**. The asset type is
> **`mano_to_houdini::1.00`**, the file is `houdini/mano_to_houdini.hda`, the builder is
> `houdini/build_mano_to_houdini_hda.py`, and the Tab entry is **"MANO to Houdini 1.00"**.
>
> **`v1.00` is the first PUBLIC version number, not a rewrite.** It ships the internal
> **v4.04** snapshot with no behaviour change — the published HDA cooks **bit-identically**
> to it (778 pts, max abs vertex diff `0.0`). Everything below documents that internal
> `vX.YZ` line and is **kept verbatim on purpose**: it is the measured record of what works,
> what was tried, and what is a trap. Rewriting its history to match the new name would
> destroy the thing that makes it useful.
>
> So: where the text below says `hand_mesh_loader::4.04`, `…\Hand_Tracking_App\v4.04`, or
> "fork to v4.05", it is describing **that internal development line**, which lives outside
> this repository. It is history, not instructions for this repo.
>
> **What actually changed for v1.00** (nothing else):
> - Renamed: type, .hda, builder, Tab label (above).
> - **No MANO/DART data ships here** — it is licensed and not redistributable. `dart_skins/`,
>   `mano_skin/` and the derived `mano_*.npy` UV files are gone; `_extract_mano_uv.py`
>   regenerates them from a user's own DART copy. See `README.md`.
> - Machine-neutral paths: **Python Exe** defaults to `$HOME/.venvs/hand_mano310/…` (Houdini
>   expands `$HOME` per user) and an **`OnCreated`** block locates the app relative to the
>   `.hda`, so no build machine's absolute paths are baked in. **A rebuild must not
>   reintroduce them.**
> - Added: `install.bat`, `prefetch_models.py`, `install_houdini_package.py`, `LICENSE.md`
>   (PolyForm Noncommercial 1.0.0).
>
> ⚠️ **Verification trap:** two `.hda` files that share a type name silently override each
> other — installing both in one hython session compares an asset to **itself**. Cook each in
> a **separate process**. This produced a false "bit-identical" result once already.

> ⭐ **HERO VERSION — `…\Hand_Tracking_App\v4.04`** (`hand_mesh_loader::4.04`, **user-approved
> 2026-07-16** — "it works better, keep this as the hero version"). Forked from v4.03. Adds
> **Apple Depth Pro as a hand mask for the `.r3d` track** (below) + a reordered Process tab.
> **Do NOT edit this folder for new work.** Fork → `…\v4.05` and rebuild there.
> `…\v4.03`/`…\v4.02` (the previous hero)/`…\v4.01`/`…\v4.00`/`…\v3.06`…`…\v3.00` are frozen
> fallbacks.
>
> ## v4.04 — Depth Pro as a tracking input. RESULT: it works. Here's the catch.
>
> User request (2026-07-16): *"make a new version where depth pro is actually used to help the
> hand tracking process."* Mechanism (chosen from four offered): **Depth Pro as a full-res hand
> mask for the LiDAR sampling.** Depth Pro decides which LiDAR cells sit on the same surface as
> the sample point (its silhouette is **3 px** vs LiDAR's **13.5 px**); the depth **VALUE** still
> comes from LiDAR (3.6 mm vs Depth Pro's ~20 mm). Depth Pro is **only ever compared to itself**
> (cell reading vs sample-point reading), so its ~20 mm absolute error and focal-scale error
> cancel and **cannot enter the result**. `sample_depth_robust(…, dpf)` + `--dp_mask
> {auto,on,off}` (auto = on for `.r3d`). If the mask rejects everything it falls back to the
> unmasked v4.03 sample, so it can never *lose* a sample.
>
> **What it fixes: the LiDAR latching onto the BACKGROUND.** Measured on
> **`10_Animated_Camera.r3d`** (337 frames → 169 out), mask ON vs OFF:
>
> | | mask OFF | mask ON |
> |---|---|---|
> | **frame 38 palm depth** (neighbours say ~0.27 m) | **2.011 m** ❌ | **0.285 m** ✅ |
> | max distance from the local trend | **1740 mm** | **29 mm** |
> | catastrophic frames (>0.5 m off trend) | 2 | **1** |
> | jitter `std(z − savgol(z))` | 159.3 mm | **125.6 mm (−21%)** |
> | frames changed | — | 5 / 169 (the rest sub-mm) |
>
> It is a **partial** fix: frame 37 is still misplaced at 2.031 m. Few frames change, but the
> ones that do were catastrophic — the hand flying 1.7 m into the background for a frame.
>
> ## ⚠️ THE TRAP — read this before measuring ANY r3d depth change
>
> On **`01_VFX_Pouring_Fluid_01`** this exact mask is a **bit-identical NO-OP** (0/91 frames,
> **0.000 mm**; jitter 1.845 → 1.845 mm). Tightening `DP_MASK_TOL` 0.05 → 0.005 doubled the
> rejections (5.3% → 10.9%) and *still* changed nothing. On that clip all **1189** rejected cells
> were **conf<2** — already ignored — which makes it look like *"the LiDAR confidence map already
> encodes what the mask computes, so Depth Pro can never help"*.
>
> **That conclusion is FALSE, and it was reached (and shipped in a draft of this file) from that
> one clip.** The confidence map flags **unreliable** readings, **not background** ones: a
> confidently-measured distant surface is **conf==2**, sails through the gate, and poisons the
> 5×5 median. It only bites when the hand is near a depth discontinuity with a *confident*
> background — i.e. **when the hand travels in depth**:
>
> | clip | camera travel | palm depth spread | conf≥2 cells rejected | effect |
> |---|---|---|---|---|
> | `01_VFX_Pouring_Fluid_01` | 0.002 m (tripod) | **0.04 m** | **0** | nothing |
> | `10_Animated_Camera` | **1.206 m** | **1.83 m** | **9** | fixes a 1.74 m error |
>
> **Never characterise an r3d depth change on `01_VFX_Pouring_Fluid_01` alone** — its hand sits in
> a 4 cm depth band and structurally hides this whole class of bug, even though it is the clip
> every older measurement in this file uses. Use **`10_Animated_Camera.r3d`**.
>
> **Bonus:** `10_Animated_Camera.r3d` has **1.206 m of real camera travel** (every other clip is
> ≤2.75 cm), and `--camera auto` correctly selected **moving** on it. That is the clip the v4.00
> moving-camera validation gap has been waiting for — see "Known bugs".
>
> **Cost:** Depth Pro now runs on every DETECTED frame of an `.r3d` (~1.3 s/frame; 337 frames took
> 3m38s). That also makes the `Depth_Pro_Sequence/` comp export free and always-on, which is why
> v4.03's opt-in toggle + button are gone.
>
> **Also in v4.04 (UI, user-requested 2026-07-16):**
> - **Both Depth Pro export controls REMOVED** — the `Depth Pro Export (.r3d)` toggle (tab 1) and
>   the `Export Depth Pro` button (tab 2), along with `--depth_pro_r3d`, `EXPORTDEPTH_CB` and the
>   `depth_pro_export_cmd()` helper. Depth Pro now always runs on an `.r3d` (the mask needs it),
>   so the pass is always written and the opt-in is meaningless. `--depth_pro_only` survives as a
>   CLI mode (no button). ⚠️ If v4.04 is abandoned, v4.03 is where those controls live.
> - **1) Process Footage rearranged**: Footage / Output Folder / Start / End / **(separator)** /
>   Input FPS / Output FPS / Detect / **PROCESS** / **(separator)** / **Depth Anchor** /
>   **Camera** — the two set-once menus moved to the bottom.
>
> **What changed in v4.03 (Depth Pro EXPORT for .r3d — this part WORKS, user-requested 2026-07-16):**
> - **Why.** The `.r3d`'s LiDAR map is **192×256 = 56× fewer pixels than the 1440×1920 plate**, so
>   the depth EXR an `.r3d` produced was an upscaled blur — too soft to pull a comp matte from
>   (user: "The r3d file depth map is too low-resolution and wouldn't be as useful as the apple
>   one"). **Measured:** round-tripping the exported LiDAR EXR through a 192×256 grid changes it by
>   only **2.9%** of its own variation — it genuinely carries **no detail beyond 192×256** — vs
>   **7.3%** for Depth Pro. Silhouette edge (what a matte is pulled from): **13.5 px** 10–90%
>   transition for LiDAR vs **3.0 px** for Depth Pro = **4.5× crisper**.
> - **New `Depth Pro Export (.r3d)` toggle** on 1) Process Footage (`depth_pro_r3d`, **DEFAULT
>   OFF**), passed as `--depth_pro_r3d`. On ⇒ also run Apple Depth Pro over the `.r3d`'s RGB and
>   export it at native full resolution. Default OFF because it costs **~1.3 s per OUTPUT frame** —
>   Depth Pro does not otherwise run on an `.r3d` at all.
> - **Folder split — a behaviour change for `.r3d`:**
>   | folder | contents |
>   |---|---|
>   | `Depth_Pro_Sequence/` | **Apple Depth Pro**, on every input type now (r3d: only when toggled) |
>   | `LiDAR_Depth_Sequence/` | the **LiDAR** map — `.r3d` only, **always** written |
>   v4.02 and earlier wrote the LiDAR into `Depth_Pro_Sequence/` on an `.r3d` — a **misnomer**, as
>   the r3d path never ran Depth Pro. **Video/sequence output is UNCHANGED.** An old comp/.hip
>   pointing at `Depth_Pro_Sequence/` for an r3d take now gets Depth Pro; the LiDAR moved.
> - **EXPORT ONLY — the hard rule.** The `.r3d` still **TRACKS from its LiDAR**. Depth Pro never
>   feeds placement, the depth anchor, or the v4.00 moving-camera track (user, 2026-07-16: "use the
>   LiDAR for everything related to tracking when using the r3d. Export the depth pro just to be
>   used later, in composition, to remove the hand from the background. Do not use the depth pro to
>   estimate anything on the r3d tracking with the moving camera"). **Enforced structurally:**
>   `depth_backend.R3DDepthProExport` is a **separate object** from the `R3DSource` the tracker
>   holds — there is no path by which it can reach the track. **Verified:** `mano_verts` /
>   `mano_faces` / `mano_repaired` / `mano_raw.npz` / `meta.json` all **BIT-IDENTICAL** with the
>   toggle on vs off (`0.0`), and the HDA cook is `0.0` (it is a track-time export switch).
> - **Scale.** Depth Pro guesses its own focal and metric depth is **proportional** to that guess;
>   an `.r3d` knows the **TRUE** focal (ARKit), so the exported map is multiplied by the constant
>   `fx_true / focal_dp_median`. This reads **ARKit intrinsics only** — no LiDAR, no tracking — so
>   the isolation above still holds. **Measured vs LiDAR ground truth:** raw Depth Pro **−12.4%**
>   off (its focal ran **+12.7%** long, 1530 vs 1357.5 px); focal-corrected **−1.3%**. NOT the same
>   thing as `--focal-normalize` (per-frame, pose-coupled, off by default).
>
> **Also in v4.03 (UI, user-requested 2026-07-16):**
> - **`Export Depth Pro` button** on 2) Loaded Cache (below Create Camera) — export the depth pass
>   onto an **already-tracked** take, no re-Process ("in case this was done already and I decided
>   to export the Depth Pro later"). Uses **`--depth_pro_only`**, which **skips WiLoR entirely**
>   (the depth block was hoisted above the WiLoR import for exactly this) and writes **only**
>   `Depth_Pro_Sequence/`. Frame numbering has to match the plate, so `depth_pro_export_cmd()`
>   **replays the original run out of `mano_rgb/meta.json`** (`source`/`src_start`/`step`/`count`/
>   `fps`/`src_fps`) rather than trusting the Process-tab parms, which may have been repointed
>   since. **`meta.json` gains `"source"`** (v4.03, additive) for this. Pre-v4.03 caches have no
>   `source` → falls back to the Footage parm **with a warning**, and refuses outright if that
>   isn't valid. **Verified:** the late export is **BIT-IDENTICAL** to the up-front toggle (`0.0`
>   over 31 EXRs, same filenames), WiLoR is not loaded, and **0 of 69** cache/plate/LiDAR/camera
>   files change — a re-export is idempotent.
> - **"Setup MANO Material" → "Setup Material"**, and it now **follows Mesh Type**: MANO uses the
>   `MANO Skin (diffuse)` parm; **DART uses the take's own `mano_dart/tex/diffuse.png`** (baked by
>   Build DART Hand; errors telling you to Build DART Hand if absent). MANO and DART do **not**
>   share a UV space, so one texture cannot serve both. ⚠️ **Both textures are named
>   `diffuse.png`**, so shader names are namespaced — `mano_<texture>` vs **`dart_<take>`** —
>   otherwise one mesh type silently stomps the other's shader. Parm is still `setupmanomat` (old
>   `.hip` compat). Verified: `/mat/mano_diffuse` vs `/mat/dart_08_Hand_Stress_Test`, distinct,
>   assigned to the parent geo.
> - **Separator** (`mat_reload_sep`) between **Setup Material** and **Reload Geometry**.
> - **1) Process Footage now opens on a fresh node.** ⚠️ **Trap:** a collapsible folder's open
>   state is an int parm (0 = closed), but its DEFAULT **cannot** be set through the ParmTemplate
>   API — `FolderParmTemplate(default_value=1)` / `setDefaultValue(1)` are accepted in memory then
>   **silently dropped** when the DialogScript is written, and `groupcollapsible` takes no
>   `default` line (both verified; hand-injecting `default { "1" }` also does nothing). The
>   mechanism that works is an **`OnCreated`** section (`ONCREATED_CODE` + `OnCreated/IsPython`).
>   It fires per NEW node, so a saved `.hip` keeps whatever state the user left it in. Verified:
>   fresh node `process_fld == 1`, no errors/warnings; `loader_fld` still 0.
>
> **What changed in v4.02 (UI tweaks, user-requested 2026-07-15 — forked from v4.01):**
> - **Wrist Blend default 0.5 → 1.0** (`wrist_blend`) — the soft wrist/hand fade is on by default.
> - **"Build DART Cache (fast)" → "Build DART Hand"**, and moved **above** "Setup MANO Material"
>   in 2) Loaded Cache (order now: Mesh Type / **Build DART Hand** / Setup MANO Material / Reload /
>   Create Camera).
> - **Clicking "Build DART Hand" now auto-sets Mesh Type → DART** (`BUILDDARTCACHE_CB` does
>   `node.parm("meshtype").set(1)`). The DART mesh loads once the bake console finishes + Reload
>   Geometry (the bake is async, so it's not on disk the instant you click). Messages/warnings
>   updated to say "click Reload Geometry" instead of "set Mesh Type to DART".
>
> **What changed in v4.01 (NEW FEATURE — DART wrist bone, forked from v4.00):**
> - **DART-only wrist control.** DART's closed-wrist cap (842 verts = MANO 778 + 64 cap verts) was
>   rigidly bound to MANO joint 0. v4.01 adds **two KineFX joints — `wrist_ctrl` (16)** placed **on
>   the wrist joint** (the hinge/pivot, child of joint 0) and **`wrist_tip` (17)** at the far end
>   (child of `wrist_ctrl`). Because `wrist_ctrl` sits on the wrist, there is **one straight bone
>   `wrist_ctrl→wrist_tip`** from the wrist to the tip (~63 mm) that hinges at the wrist ("a bone
>   inside the arm"); the zero-length joint0→wrist_ctrl link is skipped when drawing bones. Added
>   **only in DART mode and only if the DART cache exists**; MANO stays a 16-joint skeleton,
>   byte-identical to v4.00.
> - **Rigid stump, soft junction.** The top of the stump binds **100% to `wrist_ctrl`** (rigid);
>   the wrist-bone weight then fades along the wrist axis (`core.dart_wrist_skin`), crossing the
>   seam and **bleeding into the palm by the `Wrist Blend` amount** so the hand surface curves
>   smoothly into the stump instead of stepping. Palm verts keep their MANO weights scaled by
>   `(1−w)` plus `w` on the wrist bone; cap verts put `(1−w)` on joint 0. Verified (bend 40°):
>   stump top rigid **~35 mm** at every blend; palm near the wrist **0.0 / 5.0 / 11.2 mm** at
>   blend **0 / 0.5 / 1.0** (far palm ≈ 0); single bone **~63 mm** wrist→tip; deep palm + fingers
>   unaffected.
> - **Controls** on the renamed Rig tab **"4) Rig (Fingers Curl + Spread, Wrist Orientation)"**
>   (group label **"Wrist Orientation (DART)"**): **Wrist Bend / Wrist Side / Wrist Twist**
>   (`wrist_bend`/`wrist_side`/`wrist_twist`) → a local rotation on joint 16 (local +Z down the
>   stump: bend=X, side=Y, twist=Z; `wrist_tip` rides along), plus **Wrist Blend** (`wrist_blend`,
>   **default 1.0 in v4.02**) = how far the wrist fades into the hand. The interactive **Rig Pose**
>   handle works on the bone automatically. No effect on MANO.
> - **Implementation.** `core.dart_wrist_frame(cap, wrist)` → `(tip, R, feather)` places the bone
>   in `skel_ref`; `core.dart_wrist_skin(verts, wrist, blend)` → per-vertex wrist weight for
>   `deform`. `core.parents_for(n)` gives the 16- or **18**-joint (`MANO_PARENTS_DART`) parent
>   list. `apply_sliders` runs fingers for `n>=16` and the wrist block for `n>=17`. Additive-rig
>   invariant preserved (base pose exact regardless of weights).
>
> **What changed in v4.00 (moving camera, the current hero — forked from v3.06):**
>
> **What changed in v4.00 (NEW FEATURE — moving camera, forked from v3.06):**
> - **`Camera` parm** on **1) Process Footage** (Auto / Static / **Moving (.r3d required)**),
>   passed to the tracker as `--camera`. **Static** = the v3.06 behaviour (one fixed camera; the
>   world orientation from frame 0). **Moving** = animate `/obj/hand_cam` from the `.r3d`'s FULL
>   per-frame **ARKit pose track** (`metadata["poses"]`), which v3.06 read only frame 0 of. So a
>   travelling shot stays locked to the plate while the camera moves around the hand. **Auto** =
>   Moving when a `.r3d` actually travelled (> ~5 cm / 5° over the clip), else Static.
> - **Placement math.** Static world = `flip(V) @ R0ᵀ + OFFSET` (one shared `R0`). Moving world
>   is **per-frame**: `world_k = R_k @ flip(V_k) + t_k`, then one global recenter `OFFSET`. `R_k`,
>   `t_k` = the ARKit cam→world rotation + camera position at that source frame (metres, same
>   metric scale as the LiDAR depth). `off_frames[k] = t_k + OFFSET` doubles as the camera's
>   per-frame position (exactly as the static camera sits at `OFFSET`).
> - **Storage.** Moving caches carry **`mano_rgb/mano_cam.npz`** (`R_frames (L,3,3)`,
>   `off_frames (L,3)`); `meta.json` gains **`"camera": "static"|"moving"`**. The SOPs call
>   `core.load_cam_track()` + `core.placement_at(k, …)` — per-frame when the npz exists, else the
>   single meta `R`/`offset`. **No npz ⇒ byte-identical to v3.06** (verified `0.0`). The animated
>   `houdini_camera_<take>.txt` sets one keyframe/frame on `t`/`r` from `mano_cam.npz`.
> - **Requires `.r3d`.** Video/sequence carry no camera track; `--camera moving` on them errors
>   with a clear message (they stay static-only). Consistent with the plain-cellphone constraint:
>   moving camera is a Record3D-only path.
> - ⚠️ **Validation gap.** All 5 `.r3d` test clips are tripod-static (≤2.75 cm / ≤2.12° over the
>   whole clip), so the *plumbing/reduction* is verified but the "hand stays locked while the
>   camera orbits" behaviour on REAL motion is **not** yet proven — needs a genuinely moving
>   `.r3d`. See "Known bugs".
>
> **What changed in v3.06 (interface only, user-requested 2026-07-15):**
> - Separator added **below "Smooth Cache (de-flicker)"** in 2) Loaded Cache.
> - **"Bad Frames Wiggle" → "Bad Frames Wiggle"** (label only; parm is still `wiggle_smoothrange`).
>
> **What changed in v3.05 (interface only, user-requested 2026-07-15):**
> - New **"3) Fix Issues"** tab = the offline re-blend controls (**Force Bad Frames / Force Good
>   Frames / Flip Sensitivity / Re-blend Cache** + **Tint Blended Frames**) **plus all the Wiggle
>   parameters** (moved out of the Rig tab — both address bad/blended frames).
> - Rig tab → **"4) Rig (Curl + Spread)"** (Wiggle removed). Tabs: **1) Process Footage /
>   2) Loaded Cache / 3) Fix Issues / 4) Rig (Curl + Spread) / Setup (tool paths)**.
> - Separator between **Build / Rebuild Skeleton** and the Smooth options in 2) Loaded Cache.
> - Internal parm NAMES unchanged, so old `.hip` files keep working.
>
> **What changed in v3.04 (user-approved 2026-07-15 — the re-blend feature):**
> - **Offline re-blend control** for the tracker's "which frames are valid / bridge the rest"
>   decision — for hard takes where a bad frame is used as a blend endpoint (under-repair / bad
>   anchors). The tracker now dumps **`mano_rgb/mano_raw.npz`** (raw per-frame pose ingredients:
>   `verts_det`/`go`/`hp`/`betas`/`palm`/`score`/`det`/`placed_ok`/`flag_nondepth`). **Tracking
>   output is BIT-IDENTICAL to v3.03** (the dump is additive; verified 0.0). New **`reblend.py`**
>   (venv, loads MANO only — no WiLoR/Depth Pro inference) re-runs ONLY the flag+bridge step with
>   user overrides and rewrites `mano_verts.npy` + `mano_repaired.npy`. HDA **"Re-blend Cache"**
>   button in 2) Loaded Cache + **Force Bad Frames** / **Force Good Frames** (1-indexed Houdini
>   output frames, e.g. `48-63, 120`) / **Flip Sensitivity** (`flip_k`). It re-blends, then
>   re-smooths + rebuilds the skeleton. Force Bad = drop those frames from the valid set and
>   bridge from the nearest good frames outside them.
> - **Blend visualization:** `deform` writes a **`@blending`** detail attribute (0/1 from
>   `mano_repaired.npy` at the current frame); the **Tint Blended Frames** toggle colours bridged
>   frames RED so you can see exactly when the hand is interpolating.
> - NOTE: re-blend recomputes the flag+bridge at OUTPUT frame rate (the raw dump is decimated),
>   so a no-override re-blend can differ from the original auto pass by ~1 borderline frame — not
>   a bug. VALID frames are preserved exactly (from `verts_det`).
>
> **Carried from v3.03..v3.01 (2026-07-15):** Smoothed Range wiggle slider (+`mano_repaired.npy`);
> versioned `<footage>_v###` output folders (`next_version_dir`); **outward** hand normals;
> native-res `Depth_Pro_Sequence` EXR; Input FPS + Output FPS parms; MANO Skin + DART Assets on
> the **Setup (tool paths)** tab; removed the Show Camera Code button, Frame Offset slider, "4)
> Export" tab.
>
> **v4.04 (this folder) is the APPROVED HERO (2026-07-16).**
> `…\v4.03`/`…\v4.02` (the previous hero)/`…\v4.01`/`…\v4.00`/`…\v3.06`/`…\v3.05`/`…\v3.04`/`…\v3.03`/`…\v3.00`
> are frozen fallbacks;
> `…\v3.01`/`…\v3.02` are intermediate forks; `…\v2.02` is the older frozen fallback. ⚠️ `…\v2.01`
> (fingertip IK) was **REJECTED by the user** (2026-07-05, "this version is not good"); v2.02 was
> forked from v2.0, NOT from v2.01.
>
> **Layout:** development happens in versioned snapshot folders (`vX.YZ`), each self-contained;
> this repository is a cleaned export of the v4.04 hero. `v1.00 … v1.08` are older frozen
> snapshots. The venv lives OUTSIDE the app at `%USERPROFILE%\.venvs\hand_mano310` (Python
> 3.10), built by `setup_env.py`. `dart_assets` is a separate licensed download — see
> `README.md`.

## What this is

A **Houdini SOP HDA** that turns **ordinary footage of a hand** into a tracked,
**rig-driveable 3D hand** for VFX. A venv pipeline tracks a **MANO** hand; the HDA loads it,
builds a **KineFX skeleton**, and deforms the mesh with an **additive rig** (curl/spread
sliders + interactive Rig Pose handles) layered on top of the tracking. It can show
**MANO (778)** or **DART (842, MANO + closed wrist)**, both driven by the same rig, with UVs
+ a one-click material.

**Three input types**, all through the same **Footage** parm:

| input | depth from | notes |
|---|---|---|
| **image sequence** (jpg/png/…) | Apple **Depth Pro** | the user's preferred input. Best measured results. |
| **video** (.mp4/.mov/…) | Apple **Depth Pro** | same, minus a compression round-trip |
| **Record3D `.r3d`** | iPhone **LiDAR** + ARKit gravity | legacy/reference. Most accurate, but needs the Record3D app. |

> **HARD USER CONSTRAINT (2026-07-10):** the user shoots on a **plain cellphone, with no
> special capture app**. Video/sequence is the primary path; `.r3d` is a reference path only.
> Do not design anything that requires Record3D.

Video and sequence require a **STATIC camera with a visible background** (they carry no camera
track, so the pipeline takes the world rotation from one frame and builds one fixed Houdini
camera). **A `.r3d` may use a MOVING camera** (v4.00): the `Camera` parm animates the Houdini
camera from the ARKit per-frame pose track — see the v4.00 header.

- Houdini **21.0.729** (KineFX). Build/verify headless with its **hython** (licensed).
- Pipeline venv: `%USERPROFILE%\.venvs\hand_mano310\Scripts\python.exe` (**Python 3.10**),
  built by `setup_env.py`.

## The one rule that matters most

**Never hand-edit `houdini/mano_to_houdini.hda`.** It is generated. Edit the builder
`houdini/build_mano_to_houdini_hda.py` (the source of truth: network wiring, parameters, the
`PythonModule`, and the SOP code strings), then rebuild:

```bash
HY="/c/Program Files/Side Effects Software/Houdini 21.0.729/bin/hython.exe"
"$HY" houdini/build_mano_to_houdini_hda.py
```

Then **verify headless** before claiming it works — this project has been built
verification-first, and the user expects concrete numbers, not assurances.

```python
# run with hython. Install ONE hda per process -- see the type-name trap at the top.
import hou; hou.hda.installFile(r"…/houdini/mano_to_houdini.hda")
n = hou.node("/obj").createNode("geo","g").createNode("mano_to_houdini::1.00","L")
n.parm("cachedir").set(r"<a take with mano_rgb/>"); hou.setFrame(20); n.cook(force=True)
print(len(n.geometry().points()), n.errors()[:1])     # 778, ()
```

Also check the rebuild did not bake absolute paths back in — this must print `0`:

```bash
grep -c "Users" houdini/mano_to_houdini.hda
```

Test data in this project's `R3D/`: `08_Hand_Stress_Test` (single hand, full cache),
`09_Two-Hands_Test` (has `right/` + `left/` subfolders — point `cachedir` at one),
`01_VFX_Pouring_Fluid_01` (the take most measurements below use — but ⚠️ it is TRIPOD-STATIC
with the hand in a 0.04 m depth band, so it structurally hides LiDAR background-latching; see
Traps), and **`10_Animated_Camera`** (**1.206 m of real camera travel**, palm depth 0.20–2.03 m —
the clip that exposes depth bugs AND the only one that can validate the v4.00 moving camera).
`Hand_Tracking_v008` is old and **lacks `meta.json`**.

## Running the tracker

```bash
PY="$USERPROFILE/.venvs/hand_mano310/Scripts/python.exe"
S="src/mano_from_rgb.py"

"$PY" "$S" "D:/shots/MyShot"            --out D:/out --fps_in 30    # jpg sequence (a FOLDER)
"$PY" "$S" "D:/shots/MyShot/f.0001.jpg" --out D:/out --fps_in 30    # …or any ONE frame of it
"$PY" "$S" "D:/shots/clip.mp4"          --out D:/out
"$PY" "$S" "R3D/08_Hand_Stress_Test.r3d" --out D:/out               # legacy LiDAR path
"$PY" "$S" "R3D/08_Hand_Stress_Test.r3d" --out D:/out --depth_pro_r3d   # + full-res Depth Pro (comp)
"$PY" "$S" <src> --info                 # frame count/fps/res as JSON, then exit
```

Writes **directly under `--out`** (the tracker writes where it's told; the HDA sets `--out`
to a fresh `<footage-name>_v###` folder, so on the CLI you pass the versioned path yourself):
`mano_rgb/` (verts/faces/joints/skel/meta + `preview_*.png`), `plate/`, `Depth_Pro_Sequence/`
(**Apple Depth Pro**, native-res float-EXR metric depth at the Output FPS; on an `.r3d` only with
`--depth_pro_r3d`), `LiDAR_Depth_Sequence/` (**`.r3d` only, always** — the LiDAR map tracking used),
and `houdini_camera_<take>.txt`. **Check the previews first** — if the dots sit on the hand, the
track is good.

## The depth anchor — the single most important design decision

`--depth_anchor` (HDA: **Depth Anchor**). Placement slides the mesh along the palm's **view
ray**, so lateral position comes from the 2D keypoints and is **independent of Z**. Only the
mesh's apparent **size** depends on Z. A wrong Z therefore does not misplace the hand — it
makes it **breathe** against the plate.

Scored on the real caches, `01_VFX_Pouring_Fluid_01` frames 80–260, vs LiDAR ground truth:
- `plate-lock` = std of (projected mesh width ÷ **YOLO hand bbox** width). The bbox never sees
  depth or `pred_cam`, so it is an independent read of whether the CG hand sticks to the footage.
- `f2f` = mean frame-to-frame change of that ratio → visible jitter/breathing.
- `swim` = corr(depth residual, `bbox_area × Z²`). `bbox_area × Z²` is distance-invariant, so
  it isolates **foreshortening** from depth. Large |swim| = the hand drifts in Z as it curls.

| `--depth_anchor` | plate-lock | f2f | swim | RMSE | verdict |
|---|---|---|---|---|---|
| *(r3d LiDAR — upper bound)* | 9.53% | 2.87% | — | 3.6 mm | needs Record3D |
| `wilor` | **7.00%** | 3.05% | **−0.89** | 15.5 mm | 2D-exact, but the hand SWIMS in 3D |
| `depth` | 9.72% | **3.66%** | −0.17 | 19.7 mm | good 3D, but it BREATHES |
| `hybrid` **(video/seq default)** | 9.57% | 3.07% | −0.20 | 18.8 mm | **matches LiDAR's lock** |
| `hybrid`, **jpg sequence** | **9.46%** | **2.78%** | −0.21 | 18.2 mm | beats the mp4 (no re-encode) |

**Why hybrid works.** WiLoR's `tz` is derived from the hand's apparent **size**, so its
high-frequency detail is exactly what keeps the render locked to the plate, while its error is
low-frequency **pose drift** (the swim). The depth map is the opposite: pose-independent but
noisy. So take the **slow trend from the depth map** and the **fast variation from `tz`**:

```
Z = lowpass(z_depth) × (z_tz / lowpass(z_tz))        # ~0.5 s Savitzky-Golay window
```

`auto` (default) = `depth` for `.r3d`, `hybrid` for video/sequence. Choosing `depth` on an
`.r3d` reproduces v2.02 **bit-for-bit** (verified: `max abs diff 0.0` on `mano_verts.npy`).

## What monocular depth can and cannot do — MEASURED. Read before "improving" it.

**GAIN is the metric that matters, not RMSE.** gain = slope of regressing (est − mean) on
(gt − mean). 1.0 reproduces real depth *travel*; 0.0 = hand frozen in Z. A flat line through a
small depth excursion scores **low RMSE and zero gain** — RMSE alone hid this for many iterations.

| window | real travel | WiLoR gain | Depth Pro gain |
|---|---|---|---|
| full clip | 113 mm | 0.80 | 1.34 |
| frames 80–260 | 41 mm | −0.03 | −0.24 |

**Monocular depth resolves ~10 cm of depth travel (20–35% gain error, ~20 mm RMSE) and cannot
resolve ~4 cm.** Not a Depth Pro flaw — WiLoR fails the same window. Only LiDAR gets it.
It does not matter much in practice: the hand stays locked to the plate and doesn't swim, and
the world is recentred anyway. But do not promise cm-accurate 3D interaction from video.

The hand renders **~4% small**: Depth Pro's focal ran 11% long (1530 px vs the true 1357 px)
and depth ∝ focal, leaving ~4% after recentring absorbs the rest.

## Traps — all measured. Do not re-derive.

- **Compare against palm-SURFACE depth, not WiLoR's wrist-root `tz`.** The root→palm offset
  swings **19–57 mm with pose**; using root depth flatters WiLoR (swim −0.81 not −0.91) and
  inverts the RMSE ranking. `ingest()` adds `kp3[PALM].mean(0)[2]` for exactly this reason.
- **WiLoR has NO independent 2D keypoints.** `pred_keypoints_2d` is `pred_keypoints_3d`
  projected through `pred_cam_t_full`. Any PnP against it is **circular** and just recovers
  `tz`. Genuinely improving relative depth needs an external 2D landmark detector (MediaPipe).
- **`depth_match_score` is bimodal** (p50 ≈ 40 mm, p75 ≈ 650 mm). When the mesh's projected
  footprint spills past the hand's silhouette in the low-res depth grid, those boundary pixels
  read the **background** (wall ~0.7 m behind). The more foreshortened the hand, the bigger
  that fraction. **MAD collapses** under the bimodality, so the threshold cannot separate the modes.
- **Latent bug inherited from v2.02, fixed here.** The `flag.sum() > 0.4*L` guard was the only
  thing disabling that broken oracle. `.r3d` pouring flags 87/181 (0.48) → guard trips → 0
  repairs. The video path flagged 70/181 (**0.39**) — just under — and "repaired" 70 good
  frames, slerping away real motion. **Guard tightened to 0.25.** Verified: `08_Hand_Stress_Test`
  still flags 39/301 (0.13), oracle still active, still repairs those 39 real flips.
- **`orient_faces` decides winding from the MIDDLE frame.** If that frame was repaired, the
  whole take's normals flip. This silently bit the first video run. Fragile — leave it alone or
  fix it properly.
- **Static-background affine alignment of Depth Pro made it WORSE** (scale+shift and
  scale-only, inverse-depth, against a reference frame). RMSE up, swim unmoved. Its per-frame
  wobble is not a global affine on the map. **Don't retry.**
- **⚠️ `01_VFX_Pouring_Fluid_01` STRUCTURALLY HIDES depth bugs — do not characterise an r3d depth
  change on it alone.** Its hand sits in a **0.04 m** depth band on a tripod (0.002 m travel), so
  it can never exhibit background-latching. v4.04's Depth Pro mask measures a **bit-identical
  no-op** on it (0/91 frames, 0.000 mm) and a **1.74 m fix** on `10_Animated_Camera` (1.206 m
  travel, **1.83 m** palm spread). Every older measurement in this file uses the pouring clip —
  that is fine for the *video* anchors it was chosen for, but **not** for anything about LiDAR
  sampling. Use **`10_Animated_Camera.r3d`**.
- **The LiDAR confidence map flags UNRELIABLE readings, NOT background ones.** A confidently
  measured distant surface is **conf==2**: it passes `sample_depth_robust`'s gate and can drag the
  5×5 median onto the background (frame 38 of `10_Animated_Camera`: palm placed at **2.011 m**
  when it is at **0.27 m**). Believing otherwise ("the confidence map already covers it") produced
  a wrong, shipped-in-draft conclusion that Depth Pro could never help the r3d track — refuted by
  that clip. v4.04's `--dp_mask` is what catches this. Note it is a **partial** fix: frame 37 of
  the same clip is still misplaced.
- **`--focal-normalize`** (rescale each frame's depth to the clip's median focal) cuts RMSE
  15.5 → 13.0 mm but drags swim −0.24 → −0.47, because Depth Pro's focal estimate itself moves
  with the hand. Off by default.
- **`VideoSource.rgb()` / `ImageSequenceSource.rgb()` must NOT trigger a Depth Pro forward.**
  The plate and preview passes re-read frames whose depth is never needed; the rgb and depth
  caches are separate on purpose. Merging them re-runs the network on every plate frame.
- **`--info` must stay cheap.** It short-circuits *before* constructing a mono source, because
  the constructor calibrates the focal (loads Depth Pro). Verified 0.19 s on 181 jpgs.

## Architecture

**Depth backend** (`depth_backend.py`) — one interface, three sources. `open_source()` picks by
what the path *is*: `is_sequence()` (a folder / an image file / a glob) → `ImageSequenceSource`;
`.r3d` → `R3DSource`; a video extension → `VideoSource`. The two mono sources share
`_MonoDepthMixin` (Depth Pro load, `_predict`, focal `_calibrate`, rgb/depth caches).

Mono depth is resized to a **256-long-side grid** so every existing constant downstream — the
5×5 robust-median window, `SX/SY`, the z-buffer in `depth_match_score` — keeps working
untouched. Record3D's own LiDAR is 192×256, i.e. this is the resolution that code was written for.
For the **saved** depth pass only, `depth_full(i)` returns Depth Pro's **native** full-res map
(cached from the same forward `depth(i)` ran), bypassing the 256 grid — that is what makes the
`Depth_Pro_Sequence/` EXRs sharp without a second network pass or perturbing tracking.

**Depth Pro on an `.r3d` — export only (v4.03).** `R3DDepthProExport` runs Depth Pro over the
`.r3d`'s RGB for the **exported** pass only, because the LiDAR EXR is a 192×256 map stretched 56×
(measured: it survives a round-trip through 192×256 with a 2.9% change, i.e. it holds no detail
beyond that grid; silhouette edge 13.5 px vs Depth Pro's 3.0 px). It is a **separate object** from
the `R3DSource` the tracker holds — deliberately, so Depth Pro **cannot** reach r3d placement, the
depth anchor, or the moving-camera track. Opt-in (`--depth_pro_r3d`) since it costs ~1.3 s/output
frame. Its map is scaled by `fx_ARKit / focal_dp_median` (ARKit intrinsics only, no LiDAR read):
raw is −12.4% off LiDAR, corrected −1.3%. `Depth_Pro_Sequence/` is now Depth Pro on every input
type; the r3d LiDAR moved to `LiDAR_Depth_Sequence/`.

No intrinsics in a video: `fx = fy =` **median** of Depth Pro's per-frame focal estimate (it
wobbles ~1.4%; a lens does not), `cx,cy =` frame centre — which is also what WiLoR assumes when
it builds `pred_keypoints_2d`, so the two agree. No ARKit: `R = identity`, or `--rot rx ry rz`.

**Camera placement (v4.00)** — `depth_backend` exposes the ARKit track: `R3DSource.pose(i)` →
`(R_i cam→world, t_i camera position)`; the base `DepthSource.pose()` returns `(self.R, 0)` so
mono sources degrade to static. In `mano_from_rgb`, **static** places every frame with one shared
`R` (`flip(V) @ Rᵀ + OFFSET`, unchanged); **moving** places per-frame `world_k = R_k @ flip(V_k) +
t_k`, recenters with one global `OFFSET`, and saves `mano_rgb/mano_cam.npz` (`R_frames`,
`off_frames = t_k + OFFSET`). `core.load_cam_track()` + `core.placement_at(k, R, OFF, …)` feed the
right `(R, offset)` per frame to `cam_to_world` in both SOPs; absent npz ⇒ the constant meta
pair ⇒ byte-identical to v3.06.

**Internal SOP network** (built by the builder) — single hand:
```
skel_ref ─► apply_sliders ─► pose_handles ─► deform ─► output0
(python T)   (python: curl/    (kinefx::       (python: additive LBS;
             spread → E)        rigpose)         in0=E, in1=T; reads mesh from disk)
skel_ref ───────────────────────────────────────► deform in1
```
- `skel_ref` — reference tracked skeleton `T` (points + `name` + world `transform` 3×3 +
  parent polylines) from `mano_joints.npy` under `<cachedir>/mano_rgb`.
- `apply_sliders` — curl/spread via FK → posed skeleton, then the **Wiggle** rigid wobble
  (`core.wiggle_xforms`, Amount 0 = exact bypass). v3.03: the wiggle amount is scaled per frame
  by `weight = 1 − sr·(1 − feather(mano_repaired))` so **Bad Frames Wiggle** (`sr`, parm still
  `wiggle_smoothrange`) localises it to the blended frames (reads `mano_rgb/mano_repaired.npy`;
  missing → weight 1). **v4.01:** fingers run for `n>=16`; when `n==17` (DART) a **wrist**
  local rotation (Bend/Side/Twist) is applied to joint 16.
- **DART wrist bone (v4.01)** — `skel_ref` appends `wrist_ctrl` (16, on the wrist joint = hinge) +
  `wrist_tip` (17, far end) in DART mode (`core.dart_wrist_frame`) → one straight bone wrist→tip
  (zero-length links skipped); `deform` builds an 18-column `W` binding the cap **rigidly** to
  `wrist_ctrl` with a thin feathered weld to joint 0 at the seam. MANO stays 16 joints.
  Additive-rig invariant kept: base pose (E==T) is the exact tracked mesh.
- `pose_handles` — `kinefx::rigpose`, interactive joint handles (locked HDA → *Allow Editing
  of Contents* + dive in to use).
- `deform` — `delta_j = E_j @ inv(T_j)` and additive LBS on the chosen mesh's verts+weights
  (+UVs). No edits `E==T` → output = tracked mesh exactly. v3.04: writes a `@blending` detail
  attr (0/1 from `mano_repaired.npy` at the frame) and, with **Tint Blended Frames** on, reds the
  bridged frames.

**Offline re-blend** (`reblend.py`, v3.04) — the tracker's valid/bridge selection is a track-time
decision baked into `mano_verts.npy`. To fix it without a GPU re-track, the tracker dumps
`mano_raw.npz` (raw pose ingredients); `reblend.py` re-runs ONLY the flag+bridge with **Force
Bad/Good Frames** + **Flip Sensitivity** overrides, loading just the MANO layer to re-forward the
bridged frames. VALID frames keep their exact `verts_det`; the HDA **Re-blend Cache** button
chains reblend → smooth → skeleton. Works at OUTPUT frame rate (see the header note).

Deform math lives in **`hand_rig_core.py`** (pure numpy, no `hou`) so the SOP and offline tests
share one implementation. SOPs `import hand_rig_core` from the app dir (= `dirname` of the
**Pipeline Script** parm) with `importlib.reload`.

## HDA parameter interface

Section **"1) Process Footage"**:
- **Footage** — parm is still internally named `r3d` (so callbacks and old `.hip` files keep
  working). Accepts `.r3d`, a video (mp4/mov/…), or **any one frame** of an image sequence.
- **Depth Anchor** — Auto / Hybrid / WiLoR / Depth map (see the table above).
- **Camera** (`camera`, v4.00) — Auto / Static / **Moving (.r3d required)**. Passed as `--camera`
  only when not Auto (mirrors Depth Anchor). Static = fixed camera (v3.06 behaviour). Moving =
  animate the camera from the `.r3d` ARKit track. Auto = Moving iff a `.r3d` moved > ~5 cm / 5°.
- **Depth Pro Export (.r3d)** (`depth_pro_r3d`, v4.03, **default OFF**) — passed as
  `--depth_pro_r3d` when on. `.r3d` ONLY: also export a native-full-res Apple Depth Pro pass to
  `Depth_Pro_Sequence/` for COMP, because the LiDAR map is 192×256 (56× fewer pixels than the
  plate) and its EXR is too soft for a matte. **EXPORT ONLY — tracking still uses the LiDAR and is
  bit-identical either way.** Costs ~1.3 s/output frame. Ignored on video/sequence (they always get
  a Depth Pro pass). The LiDAR map always goes to `LiDAR_Depth_Sequence/`.
- **Input FPS** (`fps_in`) — the rate the hand is TRACKED at. Auto-detected from a video/.r3d
  when you pick it (or click Detect Frame Range); manual for a still sequence (default 30).
- **Output FPS** (`fps_out`, default 30) — the rate the hand + plate + depth are WRITTEN at.
- Output Folder, Start/End, **Detect Frame Range**, **Process Footage**.

`footage_stem()` / `footage_ok()` / `next_version_dir()` in the `PythonModule` handle
folder-vs-file naming and versioning. `PROCESS_CB` computes `out_base =
next_version_dir(base, stem)` (a fresh `<stem>_v###`), passes it as `--out`, and always passes
`--fps_in`, `--fps` (= Output FPS), and `--depth_anchor` (when not auto). `cachedir` is set to
`out_base` and the auto-load sentinel lives there. `detect_range` auto-fills **Input FPS** from
the clip's fps (a no-op for a still sequence, which has none).

Section **"2) Loaded Cache"**: Take Output Folder, Build Mode, Build/Rebuild Skeleton,
*(separator)*, Smooth windows + Smooth Cache, *(separator, v3.06)*, Mesh Type, **Build DART Hand**
(v4.02: renamed from "Build DART Cache (fast)", moved above the material button, and it auto-sets
Mesh Type → DART), **Setup Material** (v4.03: renamed from "Setup MANO Material"; follows Mesh
Type — MANO skin parm vs the take's DART skin), ***(separator, v4.03 `mat_reload_sep`)***, Reload
Geometry, Create Camera, **Export Depth Pro** (v4.03). (The **Frame Offset** slider and **Show
Camera Code** button were removed in v3.01; the mesh always indexes frame-1.)

Section **"3) Fix Issues"** (v3.05 — everything that deals with bad/blended frames):
- Offline re-blend: **Force Bad Frames / Force Good Frames / Flip Sensitivity / Re-blend Cache**
  (`reblend_bad`/`reblend_good`/`reblend_flipk`/`reblend`) + **Tint Blended Frames** (`tint_blend`).
- The **Wiggle** group (moved here from the Rig tab): **Bad Frames Wiggle** (`wiggle_smoothrange`,
  the old "Smoothed Range"), Wiggle Amount/Position/Rotation/Frequency/Seed.

Section **"4) Rig (Fingers Curl + Spread, Wrist Orientation)"** (renamed v4.01): All Fingers Curl
+ per-finger curl/spread, then (v4.01) group label **"Wrist Orientation (DART)"** — **Wrist Bend /
Wrist Side / Wrist Twist** (`wrist_bend`/`wrist_side`/`wrist_twist`) drive the DART wrist bone
(joint 16), and **Wrist Blend** (`wrist_blend`, default **1.0** in v4.02) sets how far the wrist
fades into the hand (0 = hard/localized, higher = softer). All a no-op on MANO. The **"4) Export"** tab was
removed in v3.01 (use a ROP / File Cache SOP downstream to bake).

Section **"Setup (tool paths)"**: Python Exe, Pipeline Script, **MANO Skin (diffuse)**,
**DART Assets** (the last two moved here from Loaded Cache in v3.01).

## Key files

| File | Role |
|---|---|
| `houdini/build_mano_to_houdini_hda.py` | **SOURCE OF TRUTH** — generates the HDA |
| `houdini/mano_to_houdini.hda` | Generated asset — do not edit by hand |
| `houdini/README_HDA.md` | User-facing usage |
| `depth_backend.py` | `R3DSource` / `VideoSource` / `ImageSequenceSource`; **v4.00** `pose(i)` per-frame ARKit track; **v4.03** `R3DDepthProExport` (export-only Depth Pro for .r3d) |
| `mano_from_rgb.py` | The tracker (WiLoR + a depth source); `--info`; `--depth_anchor`; **`--camera`**; **`--depth_pro_r3d`** / **`--depth_pro_only`** (v4.03); dumps `mano_raw.npz` + **`mano_cam.npz`** |
| `reblend.py` | **v3.04** offline re-blend — override the valid/bridge selection, no GPU re-track |
| `hand_rig_core.py` | numpy deform core (cam_to_world, load_cam_track/placement_at (v4.00), **dart_wrist_frame / dart_wrist_skin / parents_for / MANO_PARENTS_DART** (v4.01), aim_frames, fk_edit, lbs, pack/unpack_transform, axis_angle, smooth_noise, wiggle_xforms) |
| `mano_smooth.py` | De-flicker: zero-lag Savitzky-Golay default; optional causal `--method oneeuro` |
| `export_skeleton.py` | Skeleton from verts via MANO `J_regressor` |
| `mano_to_dart.py` / `export_dart_uv.py` | DART mesh bake + UVs |
| `mano_uv.npy`, `mano_face_vt.npy`, `mano_tex_faces.npy`, `mano_skin/diffuse.png` | Shipped static MANO UV + skin |
| `dart_skins/*.png` | Curated DART skins (mano++ UV space) |

Cache layout per take: `mano_rgb/` (verts/faces/weights/joints/skel/meta + **`mano_repaired.npy`**
blended-frame mask + **`mano_raw.npz`** raw ingredients for the v3.04 re-blend), `plate/`,
`Depth_Pro_Sequence/` (Apple Depth Pro; on an `.r3d` only with the v4.03 toggle),
**`LiDAR_Depth_Sequence/`** (v4.03, `.r3d` only, always — the map tracking used),
and for the detail mesh `mano_dart/`. MANO/DART `verts.npy` are both **camera space**; `cam_to_world` aligns them
with the skeleton. `meta.json` carries `"depth_source": "r3d"|"video"|"seq"` and (v4.00)
`"camera": "static"|"moving"`; a **moving** cache also carries `mano_rgb/mano_cam.npz`
(`R_frames`, `off_frames`) for the per-frame camera placement.

## Conventions & decisions

- **Additive rig** (not rest-pose bone-deform): base = exact tracked mesh; edits are LBS deltas
  on top. Verified passthrough ≈ 2–3e-8 m. **Never regress this.**
- **Matrix convention:** the joint `transform` attribute is Houdini **row-vector** (rows = axes);
  our math uses **columns = axes**. Always cross the boundary with `core.pack_transform` (write)
  / `core.unpack_transform` (read). Getting this wrong makes Rig Pose handles rotate in
  "random" directions.
- **Env when shelling to the venv:** strip `PYTHONHOME/PYTHONPATH/PYTHONSTARTUP/
  HOUDINI_PYTHONHOME` (Houdini's `PYTHONHOME` breaks the 3.10 venv). Long runs go through a temp
  `.bat` ending in `pause`, launched with `CREATE_NEW_CONSOLE (0x10)`.
- **Per-finger curl/spread axes** (`apply_sliders`): **POSITIVE curl = fist.** Fingers curl
  about local **−X**, the **thumb about +X** (spread all +Y). Verified in the cooked HDA:
  All-Curl +50 → thumb tip 93→36 mm, index 84→77, middle 82→68, ring 72→62, pinky 63→58 mm
  toward the palm.
- **Mesh winding is REVERSED again in v3.02** (`deform` adds face corners in REVERSE file
  order → normals point OUTWARD, 25/25 convex-extreme). History: v2.0 outward → v2.02/v3.00/
  v3.01 forward/inward (0/25, user request 2026-07-05) → **v3.02 reversed back to outward
  (user request 2026-07-15).** This is a viewport/renderer preference the user flips as needed
  — **don't "fix" it either way without asking.** The lever is the corner-order loop in
  `DEFORM_CODE`; `orient_faces` in the tracker is untouched.
- **`refresh(node)` cooks the WHOLE chain — critical.** `skel_ref`/`deform` read `.npy` from
  disk and Houdini caches their output. Force-cooking only `deform` leaves `skel_ref` holding a
  stale (possibly empty) skeleton, and the mesh collapses to the origin. All refresh paths
  (RELOAD / BUILDSKEL / SMOOTH / auto-load) go through `hdaModule().refresh(node)`.
- **All heavy Python stays in the venv**, launched via the HDA's `PythonModule` helpers.
- **No VEX** — Python SOPs + a shared numpy core were sufficient and testable.
- **A SOP cook can't create an object, but a button callback can** — that's how **Create Camera**
  builds `/obj/hand_cam` by `exec`ing `houdini_camera_*.txt`.

## Current state — what works

**v4.04 is the HERO (user-approved 2026-07-16 — "it works better") — headless-verified.**
- **v4.04 Depth Pro hand mask (`--dp_mask`, auto = on for .r3d):** on `10_Animated_Camera.r3d` it
  fixes the LiDAR latching onto the background — frame 38 palm **2.011 m → 0.285 m** (neighbours
  ~0.27 m), max distance from the local trend **1740 mm → 29 mm**, catastrophic frames **2 → 1**,
  jitter **159.3 → 125.6 mm (−21%)**, 5/169 frames changed (rest sub-mm). ⚠️ It measures a
  **bit-identical no-op on `01_VFX_Pouring_Fluid_01`** (tripod, 0.04 m depth band) — that clip
  cannot show this bug. `--dp_mask off` is bit-identical to v4.03 (verts/repaired/raw all `0.0`).
- **v4.04 UI (verified):** both Depth Pro export controls removed (toggle + button); 1) Process
  Footage = Footage / Output / Start / End / **sep** / Input FPS / Output FPS / Detect /
  **PROCESS** / **sep** / Depth Anchor / Camera — order + both separators verified; PROCESS no
  longer passes `--depth_pro_r3d`; cook 778, no errors/warnings.
- Versioned type `hand_mesh_loader::4.04`; folders **1) Process Footage / 2) Loaded Cache /
  3) Fix Issues / 4) Rig (Fingers Curl + Spread, Wrist Orientation) / Setup (tool paths)**.
- **v4.03 Depth Pro export for .r3d (verified, two real tracker runs on `01_VFX_Pouring_Fluid_01`
  frames 100–160):**
  - **Isolation (the whole design):** `mano_verts` / `mano_faces` / `mano_repaired` /
    `mano_raw.npz` / `meta.json` all **BIT-IDENTICAL** toggle-on vs toggle-off (`0.0`); the HDA
    cook is also `0.0`. Depth Pro cannot touch the r3d track.
  - **Folders:** off ⇒ `Depth_Pro_Sequence/` 0 EXR + `LiDAR_Depth_Sequence/` 31; on ⇒ 31 + 31,
    matching the 31 plate frames.
  - **Resolution:** round-tripped through a 192×256 grid, the LiDAR EXR changes by only **2.9%**
    of its own variation (**no detail beyond 192×256**) vs **7.3%** for Depth Pro. Silhouette
    10–90% edge transition **13.5 px (LiDAR)** vs **3.0 px (Depth Pro)** = **4.5× crisper**.
  - **Scale:** raw Depth Pro **−12.4%** vs LiDAR; focal-corrected **−1.3%** (5-frame probe) /
    **−3.0%** (exported EXR, whole-frame median).
  - **HDA:** toggle on 1) Process Footage right after Camera, **default OFF**, callback passes
    `--depth_pro_r3d` only when on.
- **v4.03 UI (verified):** `Export Depth Pro` sits directly below Create Camera on 2) Loaded Cache
  and its late export is **bit-identical** to the up-front toggle (`0.0`, 31 EXRs, same filenames,
  WiLoR never loaded, **0/69** other files touched, idempotent); **Setup Material** renamed +
  Mesh-Type-aware (`/mat/mano_diffuse` vs `/mat/dart_<take>`, distinct, assigned to the geo, with
  a "Build DART Hand first" error when the DART skin is missing); `mat_reload_sep` sits exactly
  between Setup Material and Reload Geometry; a **fresh node opens 1) Process Footage**
  (`process_fld == 1`, no errors) while `loader_fld` stays closed. `meta.json` gains only
  `"source"` vs v4.02 (everything else equal).
- **v4.02 UI tweaks (verified):** Wrist Blend default **1.0** (`wrist_blend.eval()==1.0`); the
  **Build DART Hand** button is renamed + ordered **before** Setup MANO Material and its callback
  **sets Mesh Type → DART** (`node.parm("meshtype").set(1)` present in the callback). MANO cook
  still byte-identical to v4.00 (`0.0`); DART cooks 842 with the soft default blend.
- **DART wrist bone (v4.01):** verified on the `08_Hand_Stress_Test` DART cache — MANO cook
  **byte-identical to v4.00 (`0.0`)**; DART baseline (wrist=0) **additive-exact vs v4.00 (`3e-8`)**;
  DART skeleton = **18 joints incl `wrist_ctrl` + `wrist_tip`** → **one straight bone ~63 mm**
  wrist→tip (`wrist_ctrl` on the wrist joint; MANO = 16, none); **Wrist Bend 40°** → palm + fingers
  **0.0 mm**, seam **0.25 mm**, stump swings **rigidly** (pairwise-distance change among rigid verts
  **0.20 mm** = solid bone, no rubber); the wrist parms are a **no-op on MANO (`0.0`)**.
- **v4.00 moving camera (carried, still hero-level):** `Camera` parm Auto/Static/Moving; static
  bit-identical to v3.06, moving cooks + animates 61 cam keyframes. Real large-motion lock still
  unproven (no moving test clip) — see Known bugs.
- **Moving camera (v4.00):** `Camera` parm Auto/Static/Moving. Verified headlessly on the
  `08_Hand_Stress_Test` cache: static cook **bit-identical to v3.06 (`max diff 0.0`)**; a
  moving cache with a constant pose **reduces to static (`3e-8`)**; a moving cache built from the
  real ARKit track **cooks 778 pts, no errors**, adds no swim (centroid std 0.0049→0.0050), and
  the animated camera gets **61 keyframes** on `t`/`r`. Real large-motion lock is still unproven
  (no moving test clip) — see Known bugs.
- **v3.06 tweaks:** separator below Smooth Cache; "Bad Frames Blending" → "Bad Frames Wiggle"
  (verified label + `smooth_mesh_sep` right after the Smooth button). Behaviour identical.
- **Interface reorg (v3.05):** Fix Issues tab holds all re-blend controls + tint + every Wiggle
  parm; Rig has no Wiggle; separator between Build Skeleton and Smooth. Parm names unchanged.
- **Re-blend (v3.04, unchanged):** tracker output BIT-IDENTICAL to v3.03 (0.0); `reblend.py
  --force-bad "87-92"` bridged exactly those (all `@blending`=1, +2.07 mm vs tracked); untouched
  good frame bit-identical to `verts_det`; maskless cache → friendly "re-Process once" message.
- **Bad Frames Wiggle (v3.03 wiggle mask):** good frame 6.87 mm→0.00 mm as `sr` 0→1; blended
  frame stays 4.63 mm; maskless cache → whole-range.
- Carried & re-checked: normals 25/25 outward; `next_version_dir` increments; native-res depth EXR.
- Carried unchanged: positive-curl fist, animatable Wiggle, auto-load after Process (sentinel +
  `hou.ui.addEventLoopCallback` watcher), auto camera on load, friendly no-cache/no-skeleton
  warnings, Rig Pose handles, MANO material button, DART bake.

## Known bugs / limitations / gotchas

- **Video/sequence need a STATIC camera and a visible background.** They carry no camera track,
  so the world rotation is taken from one frame and the Houdini camera is fixed. A **`.r3d`** can
  use **Camera = Moving** (v4.00) to animate the camera from the ARKit track.
- **Moving camera (v4.00) — a REAL moving clip now EXISTS: `10_Animated_Camera.r3d`, 1.206 m of
  camera travel** (every other repo clip is ≤2.75 cm / ≤2.12°). `--camera auto` correctly selects
  **moving** on it and it tracks end-to-end (337 frames, `"camera": "moving"` in meta). Verified
  headlessly (older): static stays bit-identical to v3.06 (`0.0`); moving with a constant pose
  reduces to static (`3e-8`); moving with a real ARKit track cooks 778 pts and animates 61 camera
  keyframes. **STILL UNCONFIRMED:** that the hand stays visually locked while the camera orbits,
  and that ARKit's metric scale agrees with the LiDAR placement — nobody has looked at the render
  yet. That check is now cheap (the clip is in `R3D/`); do it before trusting Moving on a job.
- **Moving camera requires `.r3d`.** `--camera moving` on a video/sequence errors clearly.
- **No gravity levelling from a plain video.** `R = identity` unless you pass `--rot rx ry rz`
  on the CLI. **`--rot` is NOT exposed on the HDA yet.**
- **Depth Pro costs ~1.3 s/frame** (CUDA), on top of WiLoR. A 300-frame sequence ≈ 7 min. On an
  `.r3d` the **Depth Pro Export** toggle (v4.03) adds that cost per **OUTPUT** frame to a path that
  otherwise pays none — hence default OFF.
- **`Depth_Pro_Sequence/` changed meaning for `.r3d` in v4.03.** It is now **Apple Depth Pro** on
  every input type; the r3d **LiDAR** moved to **`LiDAR_Depth_Sequence/`**. v4.02 and earlier wrote
  the LiDAR into `Depth_Pro_Sequence/` on an `.r3d` (a misnomer — the r3d path never ran Depth Pro).
  **An old comp/.hip that reads `Depth_Pro_Sequence/` from an r3d take will now get Depth Pro, or
  an empty folder if the toggle is off — repoint it at `LiDAR_Depth_Sequence/`.** Video/sequence
  output is unchanged.
- **The r3d Depth Pro pass is EXPORT ONLY and must stay that way.** It is for comp (pulling the
  hand off the background). LiDAR does all r3d tracking, placement, the depth anchor and the v4.00
  moving-camera track — a direct user instruction (2026-07-16), and the reason
  `R3DDepthProExport` is a separate object from the tracker's `R3DSource`. **Do not wire it into
  the track**, and note the exported map is still monocular: −1.3% off LiDAR after the focal
  correction, and subject to every limit in "What monocular depth can and cannot do" above.
- **`transformers` was installed into the SHARED venv** `…\.venvs\hand_mano310` (2026-07-10).
  Purely additive (`transformers`, `tokenizers`, `regex`); nothing upgraded; WiLoR re-verified.
  v2.02 is unaffected. Depth Pro = `apple/DepthPro-hf`.
- **Rig Pose handles require Allow Editing of Contents** + diving into `pose_handles`.
- **Curl sign flipped vs v1.08**: positive curl now makes a fist. Old `.hip` files with keyed
  curl values from v1.08 need their curl keys negated (spread unchanged).
- **Normals flip outward again in v3.02** (match v2.0's direction, opposite v2.02/v3.00/v3.01).
  A `.hip` built against v3.00/v3.01 that added a `reverse` SOP to cope will now double-flip —
  remove that workaround.
- **MANO vs DART UV spaces differ** (original-mano vs mano++). `dart_skins/` are mano++ space;
  the shipped `mano_skin/diffuse.png` is original-mano. Not interchangeable. **v4.03: `Setup
  Material` follows Mesh Type** for this reason (MANO → the skin parm; DART → the take's
  `mano_dart/tex/diffuse.png`), so **click it again after switching Mesh Type**. ⚠️ Both textures
  are called `diffuse.png` — shader names MUST stay namespaced (`mano_<texture>` vs `dart_<take>`)
  or one mesh type overwrites the other's shader.
- **A collapsible folder's default open state can NOT be set via the ParmTemplate API.**
  `FolderParmTemplate(default_value=1)` and `setDefaultValue(1)` are accepted in memory and then
  **silently dropped** when the DialogScript is written; `groupcollapsible` has no `default` line,
  and injecting one by hand does nothing (all three verified 2026-07-16). Use an **`OnCreated`**
  section (as v4.03 does for `process_fld`). Don't re-derive this.
- **`Export Depth Pro` replays `meta.json`, not the Process-tab parms** — deliberately, so the
  EXR numbering matches the plate even if Footage/Start/End were repointed after tracking. Caches
  tracked before v4.03 have no `"source"` key, so it falls back to the **Footage parm and warns**;
  if that parm is wrong you get a depth pass from the wrong clip. It only writes
  `Depth_Pro_Sequence/` (verified: 0/69 other files touched, idempotent).
- **DART adds no geometric detail** over MANO (same 778 + wrist cap) — it's the closed-wrist
  textured variant. Its bake needs **`dart_assets/` (~1.9 GB)**, which only exists in `v0.12–v0.17`.
- **Empty mesh / "No cache" warning** usually = **Take Output Folder** points at the wrong path.
  The warning prints the path it checked — read it.
- **Auto-load is interactive-only.** The event-loop watcher can't be headless-verified and won't
  fire in a batch/hython cook. **Reload Geometry** is the fallback.
- **Wiggle is a rigid whole-hand wobble** (pos + rot about the wrist); it adds no finger
  articulation. Amount 0 bypasses exactly. Anything keyed on Amount bakes into a downstream cache.
  **Bad Frames Wiggle** (v3.03, in 3) Fix Issues; parm `wiggle_smoothrange`) needs a cache
  tracked by v3.03+ (`mano_repaired.npy`); older caches fall back to whole-range. At 1 you no
  longer keyframe Wiggle Amount over the tracking-loss gaps — a constant Amount only affects the
  blended frames.
- **The built-in Export tab is gone (v3.01).** To bake the posed result, wire a File Cache SOP
  or a ROP (Alembic/BGEO keep KineFX attrs; OBJ drops them) downstream of the node.
- **Versioned output folders (v3.02).** Each Process makes a new `<footage-name>_v###` under
  the Output Folder, so tracks never overwrite. Old versions accumulate — the user prunes them.
  (This replaced v3.01's flat "no subfolder", which overwrote on re-runs.)
- **Re-blend needs `mano_raw.npz` (v3.04).** Only caches tracked with v3.04+ have it; older ones
  show a "re-Process once" message. Re-blend loads the MANO layer (~15–20 s once, via WiLoR, no
  detection), then bridges in <1 s. It works at OUTPUT frame rate, so a no-override re-blend can
  shift ~1 borderline auto-flagged frame vs the original track (valid frames stay exact). After
  re-blend the button auto re-smooths + rebuilds the skeleton.
- **Two-hand capture was removed in v1.08** (didn't work well). Single hand only. The tracker
  still has `--hands both`, unused.
- **An older HDA library installed in the same session** shows up as a separate older version;
  remove it in the Asset Manager if the Tab menu offers both. Tell-tale of this build: the Tab
  entry is **"MANO to Houdini 1.00"**, **1) Process Footage opens by default** and ENDS with
  **Depth Anchor** + **Camera** below the PROCESS button (and has NO `Depth Pro Export` toggle),
  2) Loaded Cache has **"Build DART Hand"** + **"Setup Material"** and ends at **Create Camera**
  (no "Export Depth Pro"), the Rig tab is **"4) Rig
  (Fingers Curl + Spread, Wrist Orientation)"** with **Wrist Bend/Side/Twist + Wrist Blend**, hand
  normals point outward, and the Fix Issues tab has **Re-blend Cache** + **Bad Frames Wiggle**.
- **DART wrist bone is DART-only and needs the DART cache.** In MANO mode the skeleton is 16
  joints and Wrist Bend/Side/Twist do nothing. The bone (`wrist_ctrl`, joint 16) appears only
  when Mesh Type = DART **and** `mano_dart/verts.npy` exists. Anything keyed on the wrist parms is
  ignored on MANO. The cap seam is feathered to joint 0, so a big bend still keeps the weld — but
  extreme values will eventually stretch the seam ring; keep bends within a natural wrist range.

## Likely next steps

- **Finish the job `--dp_mask` started: frame 37 of `10_Animated_Camera` is still misplaced at
  2.031 m** (v4.04 fixes frame 38, 2 catastrophic frames → 1). Same failure — the palm window
  latched onto a confident background surface — but the mask didn't catch it. Worth finding out
  why (is the sample point itself off the hand, so `z_ref` is already background? then the mask
  has no correct reference and the fix is a different one). A cheap independent guard: reject a
  palm Z that jumps > ~0.5 m from the local trend.
- **The bad-frame oracle may also benefit from Depth Pro** — it is demonstrably broken on
  `01_VFX_Pouring_Fluid_01`: `depth_match_score` reads **p50 49 mm vs p75
  723 mm**, so 87/181 frames flag, the 0.25 guard trips, and the take gets **zero repairs**. The
  cause is documented: the mesh's projected footprint spills past the hand's silhouette on the
  192×256 grid and those pixels read the wall ~0.7 m behind. Depth Pro resolves the silhouette to
  3 px, so it could define the true hand region and exclude the spill. ⚠️ **Two traps** if
  attempting it: (1) the mask must be derived from the DATA (LiDAR + Depth Pro), **never from the
  mesh** — filtering by "the mesh agrees with Depth Pro" removes exactly the disagreement the
  oracle exists to detect, and would make bad frames score *good*; (2) this oracle has caused a
  latent bug twice (see Traps), so any change needs the flip-detection re-verified on
  `08_Hand_Stress_Test` (39/301 real flips) before it is trusted. Note this is a **different**
  mechanism from v4.04's sampling mask, which is a proven no-op.
- **Depth Pro stride** (biggest win). `hybrid` only consumes the depth map's *low-passed* trend,
  so running Depth Pro every ~5th frame and interpolating `z_dp` should cut the 1.3 s/frame cost
  ~5× with essentially no quality loss. Frames without a map get `score = nan` (the oracle
  already tolerates gaps). This falls out of the design; it is not a hack.
- **Expose `--rot` on the HDA** (world levelling for video, currently CLI-only).
- **Validate on genuinely uncontrolled phone footage.** Every number above comes from footage
  re-encoded out of Record3D takes, because that's the only place LiDAR ground truth exists. The
  thing to watch is whether Depth Pro's focal estimate stays sane on an unseen lens — a bad focal
  scales depth linearly.
- If the rigid Wiggle isn't enough for long tracking-loss gaps: per-finger articulation noise via
  the existing `local` rotations in `apply_sliders`.

## Working style the user expects

- Iterative, one milestone at a time; each change **verified with hython / against ground truth**
  and reported with concrete numbers before moving on.
- **Measure the right thing.** This project has twice been saved by questioning the metric
  (root-vs-palm depth; RMSE-vs-gain-vs-plate-lock). If a result looks good, check what it's
  actually measuring against.
- The user works in a **new take folder per project** and drives everything from the HDA buttons
  — keep new capabilities on the asset, not as manual CLI steps.
