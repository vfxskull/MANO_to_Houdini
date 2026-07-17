"""
hand_pipeline_gui.py -- desktop interface for the Record3D -> MANO/DART hand pipeline.

Pure standard-library (tkinter); runs under any Python with Tk. It does NOT import
torch -- it shells out to the project venv for the heavy stages, so it launches even
before the environment is set up.

Launch:  run_gui.bat   (or:  python hand_pipeline_gui.py)
"""
import os, sys, json, zipfile, threading, queue, subprocess, glob, tempfile
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

HERE = os.path.dirname(os.path.abspath(__file__))
VENV_PY = os.path.join(os.path.expanduser("~"), ".venvs", "hand_mano310", "Scripts", "python.exe")

def read_r3d_info(path):
    with zipfile.ZipFile(path) as z:
        m = json.loads(z.read("metadata"))
    return {"frames": len(m["frameTimestamps"]), "fps": m["fps"], "w": m["w"], "h": m["h"]}

class App:
    def __init__(self, root):
        self.root = root
        root.title("Hand Tracking Pipeline")
        root.geometry("900x720")
        self.q = queue.Queue()
        self.running = False
        self.proc = None          # current subprocess (for Stop)
        self.stopped = False
        self.nframes = 0
        self._thumbs = []

        pad = {"padx": 6, "pady": 3}
        frm = ttk.Frame(root); frm.pack(fill="x", **pad)

        # --- input file ---
        row = ttk.Frame(frm); row.pack(fill="x")
        ttk.Label(row, text="Record3D file (.r3d):", width=20).pack(side="left")
        self.r3d_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.r3d_var).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Browse…", command=self.pick_r3d).pack(side="left")
        self.info_lbl = ttk.Label(frm, text="No file selected.", foreground="#555")
        self.info_lbl.pack(anchor="w")

        # --- output folder ---
        row = ttk.Frame(frm); row.pack(fill="x")
        ttk.Label(row, text="Output folder:", width=20).pack(side="left")
        self.out_var = tk.StringVar()
        ttk.Entry(row, textvariable=self.out_var).pack(side="left", fill="x", expand=True)
        ttk.Button(row, text="Browse…", command=self.pick_out).pack(side="left")

        # --- frame range ---
        row = ttk.Frame(frm); row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text="Frame range:", width=20).pack(side="left")
        self.start_var = tk.IntVar(value=0)
        self.end_var = tk.IntVar(value=0)
        self.start_sb = tk.Spinbox(row, from_=0, to=0, textvariable=self.start_var, width=8)
        self.start_sb.pack(side="left")
        ttk.Label(row, text="to").pack(side="left", padx=4)
        self.end_sb = tk.Spinbox(row, from_=0, to=0, textvariable=self.end_var, width=8)
        self.end_sb.pack(side="left")
        ttk.Button(row, text="Full range", command=self.full_range).pack(side="left", padx=6)
        ttk.Button(row, text="Quick test (20)", command=self.test_range).pack(side="left")

        # --- hand type ---
        row = ttk.Frame(frm); row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text="Hand type:", width=20).pack(side="left")
        self.hand_var = tk.StringVar(value="MANO (fast)")
        ttk.Combobox(row, textvariable=self.hand_var, state="readonly", width=22,
                     values=["MANO (fast)", "DART (textured)"]).pack(side="left")
        self.tex_var = tk.BooleanVar(value=True)
        ttk.Checkbutton(row, text="Export textures", variable=self.tex_var).pack(side="left", padx=12)
        ttk.Label(row, text="Hands:").pack(side="left", padx=(8, 2))
        self.hands_var = tk.StringVar(value="Auto")
        ttk.Combobox(row, textvariable=self.hands_var, state="readonly", width=16,
                     values=["Auto", "Right only", "Left only"]).pack(side="left")
        ttk.Label(row, text="Output fps:").pack(side="left", padx=(8, 2))
        self.fps_var = tk.StringVar(value="30")
        ttk.Combobox(row, textvariable=self.fps_var, state="readonly", width=4, values=["30", "60"]).pack(side="left")

        # --- smoothing ---
        row = ttk.Frame(frm); row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text="Smoothing (zero-lag):", width=20).pack(side="left")
        ttk.Label(row, text="position").pack(side="left")
        self.pos_var = tk.IntVar(value=15)
        ttk.Scale(row, from_=3, to=51, variable=self.pos_var, command=lambda e: self.pos_var.set(int(float(e))//2*2+1)).pack(side="left", fill="x", expand=True, padx=4)
        self.pos_lbl = ttk.Label(row, width=3); self.pos_lbl.pack(side="left")
        ttk.Label(row, text="fingers").pack(side="left")
        self.art_var = tk.IntVar(value=7)
        ttk.Scale(row, from_=3, to=31, variable=self.art_var, command=lambda e: self.art_var.set(int(float(e))//2*2+1)).pack(side="left", fill="x", expand=True, padx=4)
        self.art_lbl = ttk.Label(row, width=3); self.art_lbl.pack(side="left")

        # --- exposure (plate + preview) ---
        row = ttk.Frame(frm); row.pack(fill="x", pady=(6, 0))
        ttk.Label(row, text="Plate exposure (stops):", width=20).pack(side="left")
        self.exp_var = tk.DoubleVar(value=0.0)
        ttk.Scale(row, from_=-3.0, to=1.0, variable=self.exp_var,
                  command=lambda e: self.exp_var.set(round(float(e) * 4) / 4)).pack(side="left", fill="x", expand=True, padx=4)
        self.exp_lbl = ttk.Label(row, width=6); self.exp_lbl.pack(side="left")

        # --- buttons ---
        row = ttk.Frame(frm); row.pack(fill="x", pady=(8, 0))
        self.run_btn = ttk.Button(row, text="▶  Run", command=self.run_pipeline)
        self.run_btn.pack(side="left")
        self.stop_btn = ttk.Button(row, text="■ Stop", command=self.stop, state="disabled")
        self.stop_btn.pack(side="left", padx=4)
        ttk.Button(row, text="Setup / repair environment", command=self.run_setup).pack(side="left", padx=6)
        ttk.Button(row, text="Open output folder", command=self.open_out).pack(side="left")
        ttk.Button(row, text="Backplate thumbnails…", command=self.thumb_folder).pack(side="left", padx=6)
        ttk.Button(row, text="Generate preview", command=self.gen_preview).pack(side="left")
        ttk.Button(row, text="Export plate only", command=self.export_plate).pack(side="left", padx=6)
        self.env_lbl = ttk.Label(row, text="")
        self.env_lbl.pack(side="left", padx=10)

        # --- log ---
        ttk.Label(root, text="Log:").pack(anchor="w", padx=6)
        self.log = tk.Text(root, height=14, bg="#111", fg="#ddd", insertbackground="#ddd")
        self.log.pack(fill="both", expand=True, padx=6, pady=3)

        # --- previews ---
        ttk.Label(root, text="Preview (mesh projected on footage):").pack(anchor="w", padx=6)
        self.prev_frame = ttk.Frame(root); self.prev_frame.pack(fill="x", padx=6, pady=3)

        self.check_env()
        self.tick_labels()
        self.root.after(120, self.drain)

    # ---------- helpers ----------
    def tick_labels(self):
        self.pos_lbl.config(text=str(self.pos_var.get()))
        self.art_lbl.config(text=str(self.art_var.get()))
        self.exp_lbl.config(text=f"{self.exp_var.get():+.2f}")
        self.root.after(150, self.tick_labels)

    def check_env(self):
        if os.path.exists(VENV_PY):
            self.env_lbl.config(text="env: ready ✓", foreground="#0a0")
        else:
            self.env_lbl.config(text="env: not set up — click Setup", foreground="#c00")

    def pick_r3d(self):
        p = filedialog.askopenfilename(filetypes=[("Record3D", "*.r3d"), ("All", "*.*")])
        if not p: return
        self.r3d_var.set(p)
        if not self.out_var.get():
            self.out_var.set(os.path.dirname(p))
        try:
            info = read_r3d_info(p)
            self.nframes = info["frames"]
            self.info_lbl.config(text=f"{info['frames']} frames  •  {info['fps']} fps  •  {info['w']}x{info['h']}")
            self.start_sb.config(to=info["frames"] - 1); self.end_sb.config(to=info["frames"] - 1)
            self.start_var.set(0); self.end_var.set(info["frames"] - 1)
        except Exception as e:
            self.info_lbl.config(text=f"Could not read file: {e}", foreground="#c00")
        self._preview_backplate(p)

    def pick_out(self):
        p = filedialog.askdirectory()
        if p: self.out_var.set(p)

    def _preview_backplate(self, r3d):
        """Show a middle-frame thumbnail of the selected .r3d (needs the venv for cv2)."""
        if not os.path.exists(VENV_PY):
            return
        out = os.path.join(tempfile.gettempdir(), "r3d_bp_preview.png")
        def work():
            try:
                if os.path.exists(out): os.remove(out)
                subprocess.run([VENV_PY, os.path.join(HERE, "preview_r3d.py"), r3d, out,
                                "--exposure", str(self.exp_var.get())],
                               cwd=HERE, capture_output=True, text=True, timeout=40)
                if os.path.exists(out): self.q.put(("bpreview", out))
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()

    def thumb_folder(self):
        """Batch: write a backplate thumbnail for every .r3d in a chosen folder."""
        if self.running: return
        if not os.path.exists(VENV_PY):
            messagebox.showerror("Environment", "Run Setup first (env not built)."); return
        d = filedialog.askdirectory(title="Folder containing .r3d files")
        if not d: return
        self.logln(f"\n=== backplate thumbnails: {d} ===")
        def work():
            try:
                p = subprocess.Popen([VENV_PY, os.path.join(HERE, "preview_r3d.py"), "--folder", d,
                                      "--exposure", str(self.exp_var.get())],
                                     cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
                for line in p.stdout: self.q.put(("log", line.rstrip()))
                p.wait()
                self.q.put(("openfolder", os.path.join(d, "_r3d_thumbnails")))
            except Exception as ex:
                self.q.put(("log", f"!! error: {ex}"))
        threading.Thread(target=work, daemon=True).start()

    def gen_preview(self):
        """Build a full-sequence preview video from the selected .r3d and open it."""
        r3d = self.r3d_var.get()
        if not r3d or not os.path.exists(r3d):
            messagebox.showerror("Missing", "Pick a valid .r3d file."); return
        if not os.path.exists(VENV_PY):
            messagebox.showerror("Environment", "Run Setup first (env not built)."); return
        out = os.path.splitext(r3d)[0] + "_preview.mp4"
        self.logln("\n=== generating full-sequence preview (decodes every frame, give it a bit)…")
        def work():
            final = out
            try:
                p = subprocess.Popen([VENV_PY, os.path.join(HERE, "preview_r3d.py"), "--video", r3d, out,
                                      "--exposure", str(self.exp_var.get())],
                                     cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
                for line in p.stdout:
                    line = line.rstrip(); self.q.put(("log", line))
                    if line.startswith("PREVIEW:"): final = line[len("PREVIEW:"):].strip()
                p.wait()
                self.q.put(("openfile", final))
            except Exception as ex:
                self.q.put(("log", f"!! error: {ex}"))
        threading.Thread(target=work, daemon=True).start()

    def _show_image(self, path):
        for w in self.prev_frame.winfo_children(): w.destroy()
        self._thumbs = []
        try:
            img = tk.PhotoImage(file=path); self._thumbs.append(img)
            ttk.Label(self.prev_frame, image=img).pack(side="left", padx=4)
        except Exception:
            pass

    def full_range(self):
        if self.nframes: self.start_var.set(0); self.end_var.set(self.nframes - 1)

    def test_range(self):
        if self.nframes:
            mid = self.nframes // 2
            self.start_var.set(max(0, mid - 10)); self.end_var.set(min(self.nframes - 1, mid + 9))

    def open_out(self):
        out = self.out_var.get()
        if out and os.path.isdir(out): os.startfile(out)

    def logln(self, s):
        self.log.insert("end", s + "\n"); self.log.see("end")

    # ---------- run ----------
    def run_setup(self):
        if self.running: return
        self.start_worker([[sys.executable, os.path.join(HERE, "setup_env.py")]], label="environment setup")

    def run_pipeline(self):
        if self.running: return
        r3d = self.r3d_var.get(); out = self.out_var.get()
        if not r3d or not os.path.exists(r3d):
            messagebox.showerror("Missing", "Pick a valid .r3d file."); return
        if not os.path.exists(VENV_PY):
            messagebox.showerror("Environment", "Run Setup first (env not built)."); return
        out = out or os.path.dirname(r3d)
        base = os.path.join(out, os.path.splitext(os.path.basename(r3d))[0])   # <out>/<r3d-name>/
        s, e = self.start_var.get(), self.end_var.get()
        pos, art = self.pos_var.get(), self.art_var.get()
        hands = self.hands_var.get().split()[0].lower()      # auto / right / left
        track = [VENV_PY, os.path.join(HERE, "mano_from_rgb.py"), r3d, "--out", out,
                 "--start", str(s), "--end", str(e), "--preview", "4",
                 "--exposure", str(self.exp_var.get()), "--fps", self.fps_var.get()]
        if hands != "auto":
            track += ["--hands", hands]
        steps = [track]
        steps.append([VENV_PY, os.path.join(HERE, "mano_smooth.py"), "--dir", base,
                      "--pos", str(pos), "--art", str(art)])
        ht = self.hand_var.get()
        detail = "mano_to_dart.py" if ht.startswith("DART") else None
        if detail:
            if not os.path.exists(os.path.join(HERE, detail)):
                messagebox.showerror("Not available", f"{detail} isn't in this version yet."); return
            step = [VENV_PY, os.path.join(HERE, detail), "--dir", base, "--pos", str(pos), "--art", str(art)]
            if not self.tex_var.get():
                step.append("--no-tex")
            steps.append(step)
        self.start_worker(steps, label=self.hand_var.get(), out=base)

    def export_plate(self):
        """Re-extract only the backplate (exposure + fps) without tracking."""
        r3d = self.r3d_var.get()
        if not r3d or not os.path.exists(r3d):
            messagebox.showerror("Missing", "Pick a valid .r3d file."); return
        if not os.path.exists(VENV_PY):
            messagebox.showerror("Environment", "Run Setup first (env not built)."); return
        out = self.out_var.get() or os.path.dirname(r3d)
        s, e = self.start_var.get(), self.end_var.get()
        cmd = [VENV_PY, os.path.join(HERE, "mano_from_rgb.py"), r3d, "--out", out,
               "--start", str(s), "--end", str(e), "--plate-only",
               "--exposure", str(self.exp_var.get()), "--fps", self.fps_var.get()]
        self.start_worker([cmd], label="export plate only", out=None)

    def start_worker(self, steps, label, out=None):
        self.running = True; self.stopped = False
        self.run_btn.config(state="disabled")
        self.stop_btn.config(state="normal")
        self.logln(f"\n=== {label} ===")
        threading.Thread(target=self.worker, args=(steps, out), daemon=True).start()

    def stop(self):
        if not self.running:
            return
        self.stopped = True
        self.logln("stopping…")
        p = self.proc
        if p is not None and p.poll() is None:
            try:    # kill the whole process tree (pip / downloads spawn children)
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True)
            except Exception:
                try: p.terminate()
                except Exception: pass

    def worker(self, steps, out):
        ok = True
        for cmd in steps:
            if self.stopped:
                ok = False; break
            self.q.put(("log", "> " + os.path.basename(cmd[1] if len(cmd) > 1 else cmd[0]) + " " + " ".join(cmd[2:])))
            try:
                p = subprocess.Popen(cmd, cwd=HERE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     text=True, bufsize=1)
                self.proc = p
                for line in p.stdout:
                    self.q.put(("log", line.rstrip()))
                p.wait(); self.proc = None
                if self.stopped:
                    ok = False; self.q.put(("log", "!! stopped by user")); break
                if p.returncode != 0:
                    ok = False; self.q.put(("log", f"!! step failed (exit {p.returncode})")); break
            except Exception as ex:
                ok = False; self.q.put(("log", f"!! error: {ex}")); break
        self.proc = None
        self.q.put(("done", (ok, out)))

    def drain(self):
        try:
            while True:
                kind, payload = self.q.get_nowait()
                if kind == "log":
                    self.logln(payload)
                elif kind == "bpreview":
                    self._show_image(payload)
                elif kind == "openfolder":
                    self.logln("thumbnails done")
                    try: os.startfile(payload)
                    except Exception: pass
                elif kind == "openfile":
                    self.logln("preview ready: " + payload)
                    try: os.startfile(payload)
                    except Exception: pass
                elif kind == "done":
                    ok, out = payload
                    self.running = False
                    self.run_btn.config(state="normal")
                    self.stop_btn.config(state="disabled")
                    self.check_env()
                    self.logln("=== stopped ===" if self.stopped else ("=== done ===" if ok else "=== finished with errors ==="))
                    if ok and not self.stopped and out:
                        self.show_previews(out)
        except queue.Empty:
            pass
        self.root.after(120, self.drain)

    def show_previews(self, out):
        for w in self.prev_frame.winfo_children(): w.destroy()
        self._thumbs = []
        pngs = sorted(glob.glob(os.path.join(out, "mano_rgb", "preview_*.png")))[:4]
        for p in pngs:
            try:
                img = tk.PhotoImage(file=p)
                self._thumbs.append(img)
                ttk.Label(self.prev_frame, image=img).pack(side="left", padx=4)
            except Exception:
                pass
        if not pngs:
            ttk.Label(self.prev_frame, text="(no previews)").pack(side="left")

if __name__ == "__main__":
    root = tk.Tk()
    App(root)
    root.mainloop()
