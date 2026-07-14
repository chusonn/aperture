#!/usr/bin/env python3
"""
image_tool.pyw — a modern point-and-click front end for the batch image engine.

Double-click to open (the .pyw extension opens it with no console window).
Features: resize / convert / rename / strip-EXIF, a logo or text watermark,
a live before/after preview, a progress bar with summary, a built-in contact
sheet, and saveable presets.

It shares the exact same processing code as batch_images.py, so results match
the command line perfectly.
"""

import json
import queue
import sys
import threading
from pathlib import Path
from tkinter import filedialog

try:
    import customtkinter as ctk
except ImportError:
    sys.exit("CustomTkinter is required.  Install it with:  pip install customtkinter")

from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parent))
import batch_images as engine
import contact_sheet

HERE = Path(__file__).resolve().parent
PRESET_FILE = HERE / "presets.json"

RESIZE_LABELS = {
    "No resize": "none",
    "Fit inside (keep aspect)": "fit",
    "Fill / crop to size": "fill",
    "Exact size (may stretch)": "exact",
    "Scale by percent": "scale",
    "Max longest side": "max",
}
LABEL_FOR_MODE = {v: k for k, v in RESIZE_LABELS.items()}
FORMATS = ["Keep original", "jpg", "png", "webp"]
PREVIEW_W, PREVIEW_H = 360, 240

BUILTIN_PRESETS = {
    "Web — 1280×900 JPG": {
        "resize": "Fit inside (keep aspect)", "w": 1280, "h": 900,
        "format": "jpg", "quality": 88, "strip": True, "rename_on": False,
    },
    "Thumbnails — 400px WEBP": {
        "resize": "Max longest side", "max_side": 400,
        "format": "webp", "quality": 82, "strip": True, "rename_on": True, "rename": "thumb_###",
    },
}


class App(ctk.CTk):
    def __init__(self):
        super().__init__()
        ctk.set_appearance_mode("dark")
        ctk.set_default_color_theme("blue")

        self.title("Batch Image Tool")
        self.geometry("1040x720")
        self.minsize(960, 640)

        self.sample_path = None          # image used for the live preview
        self.before_img = None           # CTkImage refs (must be kept alive)
        self.after_img = None
        self.log_q = queue.Queue()
        self.presets = self._load_presets()

        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(1, weight=1)

        self._build_header()
        self._build_controls()
        self._build_preview_panel()

        self._refresh_preset_menu()
        self.sync_fields()
        self.after(80, self._drain_log)

    # ------------------------------------------------------------------ UI --
    def _build_header(self):
        bar = ctk.CTkFrame(self, corner_radius=0, height=56)
        bar.grid(row=0, column=0, columnspan=2, sticky="ew")
        bar.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(bar, text="  Batch Image Tool",
                     font=ctk.CTkFont(size=20, weight="bold")).grid(row=0, column=0, padx=12, pady=10, sticky="w")

        right = ctk.CTkFrame(bar, fg_color="transparent")
        right.grid(row=0, column=2, padx=12, sticky="e")
        self.preset_var = ctk.StringVar(value="Presets…")
        self.preset_menu = ctk.CTkOptionMenu(right, variable=self.preset_var, width=180,
                                             values=["Presets…"], command=self._apply_preset)
        self.preset_menu.pack(side="left", padx=(0, 6))
        ctk.CTkButton(right, text="Save preset", width=90, command=self._save_preset).pack(side="left", padx=(0, 12))
        self.mode_switch = ctk.CTkSwitch(right, text="Dark", command=self._toggle_mode)
        self.mode_switch.select()
        self.mode_switch.pack(side="left")

    def _build_controls(self):
        panel = ctk.CTkScrollableFrame(self, width=430, label_text="Settings")
        panel.grid(row=1, column=0, sticky="nsew", padx=(12, 6), pady=12)
        panel.grid_columnconfigure(0, weight=1)

        # Folders
        card = self._card(panel, "Folders")
        self.in_var = ctk.StringVar()
        self.out_var = ctk.StringVar()
        self._folder_row(card, "Input", self.in_var, self._pick_in)
        self._folder_row(card, "Output", self.out_var, self._pick_out)
        self.recursive_var = ctk.BooleanVar(value=False)
        self.persub_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(card, text="Include sub-folders", variable=self.recursive_var).pack(anchor="w", padx=12, pady=(2, 2))
        ctk.CTkCheckBox(card, text="One output folder per sub-folder", variable=self.persub_var).pack(anchor="w", padx=12, pady=(0, 10))

        # Resize
        card = self._card(panel, "Resize")
        self.resize_var = ctk.StringVar(value="Fit inside (keep aspect)")
        ctk.CTkOptionMenu(card, variable=self.resize_var, values=list(RESIZE_LABELS),
                          command=lambda _=None: self.sync_fields()).pack(fill="x", padx=12, pady=(4, 6))
        row = ctk.CTkFrame(card, fg_color="transparent"); row.pack(fill="x", padx=12, pady=(0, 4))
        ctk.CTkLabel(row, text="W").pack(side="left")
        self.w_entry = ctk.CTkEntry(row, width=64); self.w_entry.insert(0, "1280"); self.w_entry.pack(side="left", padx=(4, 10))
        ctk.CTkLabel(row, text="H").pack(side="left")
        self.h_entry = ctk.CTkEntry(row, width=64); self.h_entry.insert(0, "900"); self.h_entry.pack(side="left", padx=(4, 10))
        ctk.CTkLabel(row, text="Scale%").pack(side="left")
        self.scale_entry = ctk.CTkEntry(row, width=56); self.scale_entry.insert(0, "50"); self.scale_entry.pack(side="left", padx=(4, 10))
        ctk.CTkLabel(row, text="Max").pack(side="left")
        self.max_entry = ctk.CTkEntry(row, width=64); self.max_entry.insert(0, "1600"); self.max_entry.pack(side="left", padx=4)

        # Output format
        card = self._card(panel, "Output")
        row = ctk.CTkFrame(card, fg_color="transparent"); row.pack(fill="x", padx=12, pady=(4, 6))
        ctk.CTkLabel(row, text="Save as").pack(side="left")
        self.fmt_var = ctk.StringVar(value="jpg")
        ctk.CTkOptionMenu(row, variable=self.fmt_var, values=FORMATS, width=140).pack(side="left", padx=8)
        self.q_label = ctk.CTkLabel(card, text="Quality: 88")
        self.q_label.pack(anchor="w", padx=12)
        self.q_slider = ctk.CTkSlider(card, from_=40, to=100, number_of_steps=60,
                                      command=lambda v: self.q_label.configure(text=f"Quality: {int(v)}"))
        self.q_slider.set(88); self.q_slider.pack(fill="x", padx=12, pady=(0, 8))
        self.strip_var = ctk.BooleanVar(value=True)
        ctk.CTkCheckBox(card, text="Strip EXIF / metadata (GPS, device, timestamps)",
                        variable=self.strip_var).pack(anchor="w", padx=12, pady=(0, 6))
        rowr = ctk.CTkFrame(card, fg_color="transparent"); rowr.pack(fill="x", padx=12, pady=(0, 10))
        self.rename_var = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(rowr, text="Rename:", variable=self.rename_var,
                        command=self.sync_fields).pack(side="left")
        self.rename_entry = ctk.CTkEntry(rowr, width=150); self.rename_entry.insert(0, "photo_###")
        self.rename_entry.pack(side="left", padx=8)

        # Watermark
        card = self._card(panel, "Watermark")
        self.wm_mode = ctk.CTkSegmentedButton(card, values=["Off", "Logo", "Text"],
                                              command=lambda _=None: self.sync_fields())
        self.wm_mode.set("Off"); self.wm_mode.pack(fill="x", padx=12, pady=(4, 8))
        self.wm_logo_row = ctk.CTkFrame(card, fg_color="transparent"); self.wm_logo_row.pack(fill="x", padx=12, pady=2)
        self.wm_logo_path = ctk.StringVar(value="")
        ctk.CTkButton(self.wm_logo_row, text="Choose logo…", width=110, command=self._pick_logo).pack(side="left")
        ctk.CTkLabel(self.wm_logo_row, textvariable=self.wm_logo_path, anchor="w").pack(side="left", padx=8)
        self.wm_text_entry = ctk.CTkEntry(card, placeholder_text="Watermark text (e.g. your business name)")
        self.wm_text_entry.pack(fill="x", padx=12, pady=2)
        row = ctk.CTkFrame(card, fg_color="transparent"); row.pack(fill="x", padx=12, pady=(6, 2))
        ctk.CTkLabel(row, text="Position").pack(side="left")
        self.wm_pos = ctk.StringVar(value="bottom-right")
        ctk.CTkOptionMenu(row, variable=self.wm_pos, values=engine.WM_POSITIONS, width=150).pack(side="left", padx=8)
        self.wm_op_label = ctk.CTkLabel(card, text="Opacity: 0.60"); self.wm_op_label.pack(anchor="w", padx=12, pady=(4, 0))
        self.wm_op = ctk.CTkSlider(card, from_=0.1, to=1.0,
                                   command=lambda v: self.wm_op_label.configure(text=f"Opacity: {v:.2f}"))
        self.wm_op.set(0.6); self.wm_op.pack(fill="x", padx=12)
        self.wm_sz_label = ctk.CTkLabel(card, text="Size: 18%"); self.wm_sz_label.pack(anchor="w", padx=12, pady=(4, 0))
        self.wm_sz = ctk.CTkSlider(card, from_=0.05, to=0.5,
                                   command=lambda v: self.wm_sz_label.configure(text=f"Size: {int(v*100)}%"))
        self.wm_sz.set(0.18); self.wm_sz.pack(fill="x", padx=12, pady=(0, 10))

    def _build_preview_panel(self):
        right = ctk.CTkFrame(self)
        right.grid(row=1, column=1, sticky="nsew", padx=(6, 12), pady=12)
        right.grid_columnconfigure(0, weight=1)
        right.grid_rowconfigure(4, weight=1)

        head = ctk.CTkFrame(right, fg_color="transparent"); head.grid(row=0, column=0, sticky="ew", padx=12, pady=(10, 4))
        head.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(head, text="Live preview", font=ctk.CTkFont(size=15, weight="bold")).grid(row=0, column=0, sticky="w")
        ctk.CTkButton(head, text="↻ Refresh", width=90, command=self.update_preview).grid(row=0, column=1, sticky="e")

        prev = ctk.CTkFrame(right, fg_color="transparent"); prev.grid(row=1, column=0, sticky="ew", padx=12)
        prev.grid_columnconfigure((0, 1), weight=1)
        ctk.CTkLabel(prev, text="Before").grid(row=0, column=0)
        ctk.CTkLabel(prev, text="After").grid(row=0, column=1)
        self.before_lbl = ctk.CTkLabel(prev, text="pick an input folder", width=PREVIEW_W, height=PREVIEW_H,
                                       fg_color=("gray85", "gray20"), corner_radius=8)
        self.before_lbl.grid(row=1, column=0, padx=(0, 6), pady=6)
        self.after_lbl = ctk.CTkLabel(prev, text="", width=PREVIEW_W, height=PREVIEW_H,
                                      fg_color=("gray85", "gray20"), corner_radius=8)
        self.after_lbl.grid(row=1, column=1, padx=(6, 0), pady=6)

        actions = ctk.CTkFrame(right, fg_color="transparent"); actions.grid(row=2, column=0, sticky="ew", padx=12, pady=(6, 4))
        actions.grid_columnconfigure(0, weight=1)
        self.run_btn = ctk.CTkButton(actions, text="Run", height=40,
                                     font=ctk.CTkFont(size=15, weight="bold"), command=self.run)
        self.run_btn.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ctk.CTkButton(actions, text="Contact sheet", height=40, width=140,
                      fg_color="gray30", hover_color="gray25", command=self.make_contact_sheet).grid(row=0, column=1)

        self.progress = ctk.CTkProgressBar(right); self.progress.set(0)
        self.progress.grid(row=3, column=0, sticky="ew", padx=12, pady=(4, 2))
        self.status = ctk.CTkLabel(right, text="Ready.", anchor="w")
        self.status.grid(row=3, column=0, sticky="e", padx=16)

        self.log = ctk.CTkTextbox(right, height=150); self.log.grid(row=4, column=0, sticky="nsew", padx=12, pady=(6, 12))
        self.log.configure(state="disabled")

    def _card(self, parent, title):
        f = ctk.CTkFrame(parent)
        f.pack(fill="x", pady=(0, 10))
        ctk.CTkLabel(f, text=title, font=ctk.CTkFont(size=13, weight="bold")).pack(anchor="w", padx=12, pady=(8, 2))
        return f

    def _folder_row(self, parent, label, var, cmd):
        row = ctk.CTkFrame(parent, fg_color="transparent"); row.pack(fill="x", padx=12, pady=3)
        ctk.CTkLabel(row, text=label, width=50, anchor="w").pack(side="left")
        ctk.CTkEntry(row, textvariable=var).pack(side="left", fill="x", expand=True, padx=6)
        ctk.CTkButton(row, text="Browse…", width=80, command=cmd).pack(side="left")

    # ------------------------------------------------------------- behavior --
    def _toggle_mode(self):
        dark = self.mode_switch.get()
        ctk.set_appearance_mode("dark" if dark else "light")
        self.mode_switch.configure(text="Dark" if dark else "Light")

    def sync_fields(self):
        mode = RESIZE_LABELS.get(self.resize_var.get(), "none")
        self.w_entry.configure(state="normal" if mode in ("fit", "fill", "exact") else "disabled")
        self.h_entry.configure(state="normal" if mode in ("fit", "fill", "exact") else "disabled")
        self.scale_entry.configure(state="normal" if mode == "scale" else "disabled")
        self.max_entry.configure(state="normal" if mode == "max" else "disabled")
        self.rename_entry.configure(state="normal" if self.rename_var.get() else "disabled")
        wm = self.wm_mode.get()
        for w in self.wm_logo_row.winfo_children():
            try: w.configure(state="normal" if wm == "Logo" else "disabled")
            except Exception: pass
        self.wm_text_entry.configure(state="normal" if wm == "Text" else "disabled")

    def _int(self, entry, default):
        try: return int(float(entry.get()))
        except Exception: return default

    def current_options(self) -> engine.Options:
        opt = engine.Options()
        opt.resize_mode = RESIZE_LABELS.get(self.resize_var.get(), "none")
        opt.width = self._int(self.w_entry, 1280)
        opt.height = self._int(self.h_entry, 900)
        try: opt.scale = float(self.scale_entry.get())
        except Exception: opt.scale = 50.0
        opt.max_side = self._int(self.max_entry, 1600)
        opt.out_format = None if self.fmt_var.get() == "Keep original" else self.fmt_var.get()
        opt.quality = int(self.q_slider.get())
        opt.strip_exif = bool(self.strip_var.get())
        opt.rename = self.rename_entry.get().strip() if self.rename_var.get() else None
        wm = self.wm_mode.get()
        if wm == "Logo" and self.wm_logo_path.get():
            opt.wm_logo = self.wm_logo_path.get()
        elif wm == "Text" and self.wm_text_entry.get().strip():
            opt.wm_text = self.wm_text_entry.get().strip()
        opt.wm_position = self.wm_pos.get()
        opt.wm_opacity = float(self.wm_op.get())
        opt.wm_scale = float(self.wm_sz.get())
        return opt

    # --------------------------------------------------------------- pickers --
    def _pick_in(self):
        d = filedialog.askdirectory(title="Choose the input folder")
        if not d: return
        self.in_var.set(d)
        if not self.out_var.get():
            self.out_var.set(str(Path(d).parent / (Path(d).name + "_processed")))
        imgs = engine.gather_files(d, recursive=True)
        self.sample_path = imgs[0] if imgs else None
        self.update_preview()

    def _pick_out(self):
        d = filedialog.askdirectory(title="Choose the output folder")
        if d: self.out_var.set(d)

    def _pick_logo(self):
        f = filedialog.askopenfilename(title="Choose a logo (PNG with transparency works best)",
                                       filetypes=[("Images", "*.png *.jpg *.jpeg *.webp"), ("All files", "*.*")])
        if f:
            self.wm_logo_path.set(f)
            self.wm_mode.set("Logo"); self.sync_fields(); self.update_preview()

    # --------------------------------------------------------------- preview --
    def _to_ctk(self, pil_img):
        img = pil_img.copy()
        img.thumbnail((PREVIEW_W, PREVIEW_H), Image.LANCZOS)
        return ctk.CTkImage(light_image=img, dark_image=img, size=img.size)

    def update_preview(self):
        if not self.sample_path or not Path(self.sample_path).exists():
            return
        try:
            with Image.open(self.sample_path) as im:
                im = ImageOps.exif_transpose(im).convert("RGB")
                work = im.copy()
                work.thumbnail((1200, 1200), Image.LANCZOS)  # keep preview snappy
            self.before_img = self._to_ctk(work)
            self.before_lbl.configure(image=self.before_img, text="")
            after = engine.render(work, self.current_options())
            if after.mode == "RGBA":
                after = after.convert("RGB")
            self.after_img = self._to_ctk(after)
            self.after_lbl.configure(image=self.after_img, text="")
        except Exception as e:
            self._log(f"preview error: {e}\n")

    # ------------------------------------------------------------------ run --
    def run(self):
        src, dst = self.in_var.get().strip(), self.out_var.get().strip()
        if not src or not Path(src).is_dir():
            self._log("! Please choose a valid input folder.\n"); return
        if not dst:
            self._log("! Please choose an output folder.\n"); return
        self.run_btn.configure(state="disabled", text="Working…")
        self._clear_log()
        opt = self.current_options()
        threading.Thread(target=self._run_worker,
                         args=(opt, src, dst, self.persub_var.get(), self.recursive_var.get()),
                         daemon=True).start()

    def _run_worker(self, opt, src, dst, per_sub, recursive):
        try:
            groups = []
            if per_sub:
                subs = [p for p in sorted(Path(src).iterdir()) if p.is_dir()]
                if subs:
                    for p in subs:
                        groups.append((engine.gather_files(p, recursive), Path(dst) / p.name, p.name))
                else:
                    groups.append((engine.gather_files(src, recursive), Path(dst), None))
            else:
                groups.append((engine.gather_files(src, recursive), Path(dst), None))

            total = sum(len(f) for f, _, _ in groups)
            if total == 0:
                self.log_q.put(("log", "No images found.\n")); self.log_q.put(("done", "No images found.")); return

            done = ok = skipped = 0
            for files, ddir, name in groups:
                if name:
                    self.log_q.put(("log", f"\n=== {name} ===\n"))
                for i, f in enumerate(files, start=opt.start):
                    try:
                        out_name, (w, h) = engine.process_image(f, ddir, opt, index=i, total=len(files))
                        self.log_q.put(("log", f"  ok  {f.name}  →  {out_name}  ({w}×{h})\n"))
                        ok += 1
                    except Exception as e:
                        self.log_q.put(("log", f"  !!  {f.name}: {e}\n"))
                        skipped += 1
                    done += 1
                    self.log_q.put(("progress", (done / total, f"{done}/{total}")))

            vids = engine.count_videos(src, recursive=True) if per_sub else engine.count_videos(src, recursive)
            summary = f"Done. {ok} processed"
            if skipped: summary += f", {skipped} skipped"
            if vids: summary += f", {vids} video(s) ignored"
            self.log_q.put(("log", f"\n{summary}.\n"))
            self.log_q.put(("done", summary))
        except Exception as e:
            self.log_q.put(("log", f"\nERROR: {e}\n")); self.log_q.put(("done", "Error"))

    def make_contact_sheet(self):
        src = self.in_var.get().strip()
        if not src or not Path(src).is_dir():
            self._log("! Choose a valid input folder first.\n"); return
        self._log("Building contact sheet…\n")
        def work():
            try:
                out, placed = contact_sheet.build_contact_sheet(src, recursive=self.recursive_var.get())
                self.log_q.put(("log", f"Contact sheet: {placed} image(s) → {out}\n"))
                self.log_q.put(("status", "Contact sheet done."))
            except Exception as e:
                self.log_q.put(("log", f"Contact sheet error: {e}\n"))
        threading.Thread(target=work, daemon=True).start()

    # -------------------------------------------------------------- presets --
    def _load_presets(self):
        data = dict(BUILTIN_PRESETS)
        if PRESET_FILE.exists():
            try: data.update(json.loads(PRESET_FILE.read_text(encoding="utf-8")))
            except Exception: pass
        return data

    def _refresh_preset_menu(self):
        self.preset_menu.configure(values=["Presets…"] + sorted(self.presets))

    def _apply_preset(self, name):
        p = self.presets.get(name)
        if not p: return
        self.resize_var.set(p.get("resize", "Fit inside (keep aspect)"))
        if "w" in p: self.w_entry.delete(0, "end"); self.w_entry.insert(0, str(p["w"]))
        if "h" in p: self.h_entry.delete(0, "end"); self.h_entry.insert(0, str(p["h"]))
        if "max_side" in p: self.max_entry.delete(0, "end"); self.max_entry.insert(0, str(p["max_side"]))
        self.fmt_var.set(p.get("format", "jpg"))
        self.q_slider.set(p.get("quality", 88)); self.q_label.configure(text=f"Quality: {p.get('quality', 88)}")
        self.strip_var.set(p.get("strip", True))
        self.rename_var.set(p.get("rename_on", False))
        if "rename" in p: self.rename_entry.delete(0, "end"); self.rename_entry.insert(0, p["rename"])
        self.sync_fields(); self.update_preview()

    def _save_preset(self):
        dlg = ctk.CTkInputDialog(text="Name this preset:", title="Save preset")
        name = dlg.get_input()
        if not name: return
        self.presets[name] = {
            "resize": self.resize_var.get(),
            "w": self._int(self.w_entry, 1280), "h": self._int(self.h_entry, 900),
            "max_side": self._int(self.max_entry, 1600),
            "format": self.fmt_var.get(), "quality": int(self.q_slider.get()),
            "strip": bool(self.strip_var.get()),
            "rename_on": bool(self.rename_var.get()), "rename": self.rename_entry.get().strip(),
        }
        user = {k: v for k, v in self.presets.items() if k not in BUILTIN_PRESETS}
        try:
            PRESET_FILE.write_text(json.dumps(user, indent=2), encoding="utf-8")
            self._log(f"Saved preset '{name}'.\n")
        except Exception as e:
            self._log(f"Could not save preset: {e}\n")
        self._refresh_preset_menu()

    # ----------------------------------------------------------- log/queue --
    def _log(self, text):
        self.log.configure(state="normal"); self.log.insert("end", text)
        self.log.see("end"); self.log.configure(state="disabled")

    def _clear_log(self):
        self.log.configure(state="normal"); self.log.delete("1.0", "end"); self.log.configure(state="disabled")

    def _drain_log(self):
        try:
            while True:
                kind, payload = self.log_q.get_nowait()
                if kind == "log":
                    self._log(payload)
                elif kind == "progress":
                    frac, txt = payload
                    self.progress.set(frac); self.status.configure(text=txt)
                elif kind == "status":
                    self.status.configure(text=payload)
                elif kind == "done":
                    self.progress.set(1.0); self.status.configure(text=payload)
                    self.run_btn.configure(state="normal", text="Run")
        except queue.Empty:
            pass
        self.after(80, self._drain_log)


if __name__ == "__main__":
    App().mainloop()
