# -*- coding: utf-8 -*-
"""Card Studio's Video window (2026-12-31): give a finished card a moving background, preview it, export a looping MP4.
Works on a snapshot of the card. Never writes cards.json; the choices are kept in card_videos.json."""
import json, os, queue, shutil, threading, time, traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from PIL import Image, ImageTk
import claws_engine as E
import claws_video as V

VIEW = (456, 612)


# ---- saved choices, one entry per card id
def load_all(path):
    try:
        d = json.loads(Path(path).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except FileNotFoundError:
        return {}


def load_for(path, spec):
    st = V.default_settings(spec)
    try: st.update({k: v for k, v in (load_all(path).get(spec.get("id")) or {}).items() if k in V.DEFAULTS})
    except (ValueError, AttributeError): pass      # unreadable file: start from the defaults (save_for keeps the bad file)
    return st


def save_for(path, cid, st):
    path = Path(path)
    try: d = load_all(path)
    except ValueError:
        shutil.copy2(path, path.with_name(f"{path.stem}_unreadable_{time.strftime('%Y%m%d_%H%M%S')}.json")); d = {}
    if d.get(cid) == st: return
    d[cid] = st
    tmp = path.with_suffix(".tmp"); tmp.write_text(json.dumps(d, indent=1, ensure_ascii=False), encoding="utf-8"); os.replace(tmp, path)


def import_video(p, sha):
    """Copy a picked video into assets/video, so the studio keeps working if the original moves. Returns the stored path."""
    p = Path(p).resolve()
    try: return p.relative_to(Path(E.ROOT).resolve()).as_posix()
    except ValueError: pass
    d = Path(E.ROOT) / "video"; d.mkdir(parents=True, exist_ok=True)
    dest = d / p.name; n = 1
    while dest.exists() and (dest.stat().st_size != p.stat().st_size or sha(dest.read_bytes()) != sha(p.read_bytes())):
        dest = d / f"{p.stem}_{n}{p.suffix}"; n += 1
    if not dest.exists(): shutil.copy2(p, dest)
    return dest.relative_to(E.ROOT).as_posix()


class VideoWindow:
    def __init__(self, app, row, cfg):
        """cfg: json (settings file), title (app title), lock (render lock), log, sha."""
        self.app, self.row, self.cfg = app, row, cfg
        self.q = queue.Queue(); self.cancel = None; self.job = None; self.thumbs = {}; self.n = 0; self.photo = None
        self.shown = None; self.t0 = time.time(); self.last_export = None; self.last_error = None; self.loading = True
        w = self.win = tk.Toplevel(app.root); w.title(f"Video: {row.get('title') or row.get('id')}")
        w.configure(bg="#221a17"); w.transient(app.root); w.resizable(False, False); w.protocol("WM_DELETE_WINDOW", self.close)
        f = ttk.Frame(w, padding=10); f.grid(row=0, column=0, sticky="n")
        self.canvas = tk.Canvas(w, width=VIEW[0], height=VIEW[1], bg="#140f0d", highlightthickness=0); self.canvas.grid(row=0, column=1, padx=(0, 10), pady=10)
        st = load_for(cfg["json"], row); blank = V.blank_video(row)
        if st["source"] == "blank" and blank is None: st["source"] = "builtin"
        self.v = {k: tk.StringVar(value=str(st[k])) for k in ("source", "file", "speed", "start", "zoom", "dx", "dy")}
        self.sheen_on = tk.BooleanVar(value=float(st["sheen"]) > 0); self.sheen = tk.DoubleVar(value=float(st["sheen"]) or V.GEM_SHEEN)
        ttk.Label(f, text="The background and the holo sheen can move. The art and text stay still.", style="Dim.TLabel", wraplength=330).grid(row=0, column=0, sticky="w", pady=(0, 8))
        a = ttk.LabelFrame(f, text="Moving background", padding=8); a.grid(row=1, column=0, sticky="ew", pady=(0, 8)); a.columnconfigure(0, weight=1)
        b = ttk.Radiobutton(a, text="Animated blank", value="blank", variable=self.v["source"], command=self._changed); b.grid(row=0, column=0, sticky="w")
        if blank is None: b.state(["disabled"])
        try: name = Path(E.blank_for(E.normalize(dict(row)))).stem + ".mp4"
        except Exception: name = "the blank's name + .mp4"
        ttk.Label(a, text=(f"{blank.name}" if blank else f"None yet for this card. Put {name} next to the still blank and it shows up here."),
                  style="Dim.TLabel", wraplength=320, justify="left").grid(row=1, column=0, columnspan=2, sticky="w", padx=(22, 0), pady=(0, 6))
        ttk.Radiobutton(a, text="Built-in animation of this card", value="builtin", variable=self.v["source"], command=self._changed).grid(row=2, column=0, sticky="w", pady=(0, 6))
        ttk.Radiobutton(a, text="Still background, only the holo sheen moves", value="still", variable=self.v["source"], command=self._still).grid(row=5, column=0, columnspan=2, sticky="w", pady=(6, 0))
        ttk.Radiobutton(a, text="A video file", value="file", variable=self.v["source"], command=self._changed).grid(row=3, column=0, sticky="w")
        self.b_browse = ttk.Button(a, text="Browse...", command=self.browse); self.b_browse.grid(row=3, column=1, sticky="e")
        self.file_lbl = ttk.Label(a, text="", style="Dim.TLabel", wraplength=320, justify="left"); self.file_lbl.grid(row=4, column=0, columnspan=2, sticky="w", padx=(22, 0))
        s = self.speed_box = ttk.LabelFrame(f, text="Speed", padding=8); s.grid(row=2, column=0, sticky="ew", pady=(0, 8))
        self.r_slow = ttk.Radiobutton(s, text="Slow", value="slow", variable=self.v["speed"], command=self._changed); self.r_slow.pack(side="left")
        self.r_fast = ttk.Radiobutton(s, text="Lively", value="fast", variable=self.v["speed"], command=self._changed); self.r_fast.pack(side="left", padx=12)
        h = ttk.LabelFrame(f, text="Holo sheen on the trim", padding=8); h.grid(row=3, column=0, sticky="ew", pady=(0, 8)); h.columnconfigure(1, weight=1)
        ttk.Checkbutton(h, text="On", variable=self.sheen_on, command=self._changed).grid(row=0, column=0, sticky="w")
        self.sheen_sc = ttk.Scale(h, from_=.5, to=4, variable=self.sheen, command=lambda _v: self._changed()); self.sheen_sc.grid(row=0, column=1, sticky="ew", padx=8)
        self.sheen_lbl = ttk.Label(h, text="", width=4); self.sheen_lbl.grid(row=0, column=2)
        p = ttk.LabelFrame(f, text="Fit the video file", padding=8); p.grid(row=4, column=0, sticky="ew", pady=(0, 8)); self.fit_w = []
        for i, (k, t, lo, hi, inc) in enumerate((("start", "Start at (seconds)", 0, 3600, .5), ("zoom", "Zoom %", 20, 400, 5), ("dx", "Move left/right", -1200, 1200, 10), ("dy", "Move up/down", -1600, 1600, 10))):
            ttk.Label(p, text=t).grid(row=i // 2, column=i % 2 * 2, sticky="w", pady=2, padx=(0 if i % 2 == 0 else 10, 4))
            sp = ttk.Spinbox(p, from_=lo, to=hi, increment=inc, textvariable=self.v[k], width=6); sp.grid(row=i // 2, column=i % 2 * 2 + 1); self.fit_w.append(sp)
            self.v[k].trace_add("write", lambda *_: self._changed())
        self.msg = tk.StringVar(); ttk.Label(f, textvariable=self.msg, wraplength=340, justify="left").grid(row=5, column=0, sticky="w")
        self.bar = ttk.Progressbar(f, mode="determinate"); self.bar.grid(row=6, column=0, sticky="ew", pady=6)
        bf = ttk.Frame(f); bf.grid(row=7, column=0, sticky="ew")
        self.b_prev = ttk.Button(bf, text="Preview", command=self.preview); self.b_prev.pack(side="left")
        self.b_exp = ttk.Button(bf, text="Export video", command=self.export, style="Accent.TButton"); self.b_exp.pack(side="left", padx=4)
        self.b_stop = ttk.Button(bf, text="Stop", command=self.stop); self.b_stop.pack(side="left")
        ttk.Button(bf, text="Open folder", command=self.open_folder).pack(side="right")
        self.loading = False; self._changed(); self.msg.set("Press Preview to see it move.")
        self._tick()
        if not app.selftest: w.grab_set()

    # ---- choices
    def settings(self):
        def num(k):
            try: return float(self.v[k].get())
            except ValueError: return float(V.DEFAULTS[k])
        st = {"source": self.v["source"].get(), "file": self.v["file"].get(), "speed": self.v["speed"].get(),
              "sheen": round(float(self.sheen.get()), 1) if self.sheen_on.get() else 0.0, "start": max(0.0, num("start")),
              "zoom": min(400, max(20, round(num("zoom")))), "dx": round(num("dx")), "dy": round(num("dy"))}
        return st

    def _still(self):
        self.sheen_on.set(True); self._changed()

    def _changed(self):
        if self.loading: return
        src = self.v["source"].get(); on = lambda w, y: w.state(["!disabled"] if y else ["disabled"])
        on(self.b_browse, src == "file"); on(self.r_slow, src in ("builtin", "file")); on(self.r_fast, src in ("builtin", "file")); on(self.sheen_sc, self.sheen_on.get())
        self.r_fast.configure(text="As it is" if src == "file" else "Lively"); self.r_slow.configure(text="Slow (half speed)" if src == "file" else "Slow")
        for w in self.fit_w: on(w, src == "file")
        self.sheen_lbl.configure(text=f"{self.sheen.get():.1f}" if self.sheen_on.get() else "off")
        self.file_lbl.configure(text=(Path(self.v["file"].get()).name or "No file picked yet.") + f"  (the first {V.MAX_CLIP:g} seconds from the start point are used)")
        if self.thumbs and self.settings() != self.shown and self.job is None: self.msg.set("Settings changed. Press Preview to see them.")

    def browse(self):
        p = filedialog.askopenfilename(parent=self.win, title="Pick a video", filetypes=V.VIDEO_TYPES)
        if not p: return
        try: self.v["file"].set(import_video(p, self.cfg["sha"]))
        except OSError as ex: messagebox.showerror(self.cfg["title"], f"The video couldn't be copied into the studio.\n\n{ex}", parent=self.win); return
        for k in ("start", "zoom", "dx", "dy"): self.v[k].set(str(V.DEFAULTS[k]))
        self._changed()

    def _save(self):
        try: save_for(self.cfg["json"], self.row.get("id"), self.settings())
        except OSError as ex: self.cfg["log"]("video settings " + traceback.format_exc()); self.msg.set(f"The video settings couldn't be saved: {ex}")

    # ---- work, off the window's thread. Everything it wants to show goes through self.q.
    def _start(self, kind, work):
        self.stop(); cancel = self.cancel = threading.Event(); job = self.job = object(); st = self.settings()
        self.last_error = None; self.bar.configure(value=0, maximum=1); put = lambda *a: self.q.put((job, *a))
        def run():
            vc = None
            try:
                with self.cfg["lock"]: card = E.render_image(dict(self.row))
                vc = V.VideoCard(card, self.row, st, cancel, lambda s: put("msg", s)); work(vc, put, cancel)
            except V.Cancelled: put("end", None)
            except V.VideoError as ex: put("error", str(ex))
            except Exception as ex: self.cfg["log"](kind + " " + traceback.format_exc()); put("error", f"{ex}\n(details in studio_log.txt)")
            finally:
                if vc is not None: vc.close()
        self.msg.set("Drawing the card..."); threading.Thread(target=run, daemon=True).start(); return st

    def preview(self):
        self.thumbs = {}; self.n = 0
        def work(vc, put, cancel):
            put("n", vc.n); put("msg", "Preview: getting smoother as more frames come in."); order = []
            for step in (16, 8, 4, 2, 1): order += [k for k in range(0, vc.n, step) if step == 16 or k % (step * 2)]
            def one(k): put("thumb", k, Image.fromarray(vc.frame(k)).resize(VIEW, Image.Resampling.LANCZOS))
            with ThreadPoolExecutor(V.workers()) as ex:
                fs = [ex.submit(one, k) for k in order]
                try:
                    for f in fs: f.result()
                finally:
                    for f in fs: f.cancel()
            how = "" if vc.v is None or vc.st["source"] == "blank" else (" The video shows a card frame, so it was lined up with this card's frame." if vc.aligned else " The video fills the whole card behind the frame.")
            put("end", "This is the finished loop." + how)
        self.shown = self._start("video preview", work); self._save()

    def export(self):
        base = self.app.out_root()
        if base is None: return
        dest = self.dest(base); cid = self.row.get("id")
        if self.row.get("hold") and not self.app._ask(f"This card is on hold ({self.row['hold']}). Export its video anyway?"): return
        def work(vc, put, cancel):
            put("msg", "Writing the video...")
            part = V.export(vc, dest, lambda i, n: put("prog", i, n)); old = None
            try:
                if dest.exists():
                    d = self.app._archive_root() / f"{E.safe_filename(str(cid))}_{time.strftime('%Y%m%d_%H%M%S')}"; d.mkdir(parents=True, exist_ok=True)
                    old = d / dest.name; shutil.move(str(dest), str(old))
                os.replace(part, dest)
            except OSError as ex:
                if old is not None and old.exists() and not dest.exists(): shutil.move(str(old), str(dest))
                part.unlink(missing_ok=True)
                raise V.VideoError(f"The old video of this card is in use, so it wasn't replaced. Close Tabletop Simulator or the video player and export again.\n\n{ex}")
            put("done", dest, f"{vc.n / V.FPS:.0f}-second loop saved:\n{dest}" + ("\nThe earlier version moved to _older_versions." if old else ""))
        self._start("video export", work); self._save()

    def dest(self, base):
        return Path(base) / "_VIDEO" / E.safe_filename(str(self.row.get("group") or "misc")) / V.out_name(self.row)

    def open_folder(self):
        base = self.app.out_root()
        if base is not None: self.app._open(self.dest(base).parent)

    def stop(self):
        if self.cancel is not None: self.cancel.set()
        if self.job is not None: self.msg.set("Stopped.")
        self.cancel = self.job = None

    # ---- window updates
    def _tick(self):
        try:
            while True:
                job, kind, *a = self.q.get_nowait()
                if job is not self.job: continue
                if kind == "msg": self.msg.set(a[0])
                elif kind == "n": self.n = a[0]; self.bar.configure(maximum=self.n); self.t0 = time.time()
                elif kind == "thumb": self.thumbs[a[0]] = a[1]; self.bar.configure(value=len(self.thumbs))
                elif kind == "prog": self.bar.configure(maximum=a[1], value=a[0]); self.msg.set(f"Writing the video: {a[0]} of {a[1]} frames")
                elif kind == "done": self.last_export = a[0]; self.msg.set(a[1]); self.job = None
                elif kind == "end":
                    self.job = None
                    if a[0]: self.msg.set(a[0])
                elif kind == "error":
                    self.job = None; self.last_error = a[0]; self.msg.set("That didn't work.")
                    if not self.app.selftest: messagebox.showerror(self.cfg["title"], a[0], parent=self.win)
        except queue.Empty:
            pass
        if self.thumbs and self.n:
            k = int((time.time() - self.t0) * V.FPS) % self.n
            for _ in range(self.n):                      # newest frame that is ready
                if k in self.thumbs: break
                k = (k - 1) % self.n
            if k != getattr(self, "_k", None) or self.photo is None:
                self._k = k; ph = ImageTk.PhotoImage(self.thumbs[k], master=self.win)
                self.canvas.delete("all"); self.canvas.create_image(0, 0, anchor="nw", image=ph); self.photo = ph
        self._after = self.win.after(20, self._tick)

    def close(self):
        self.stop(); self._save(); self.win.after_cancel(self._after); self.app.video_win = None; self.win.destroy()
