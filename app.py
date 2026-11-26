# -*- coding: utf-8 -*-
"""
Tăng tốc Audio Không Méo Tiếng - GUI
Dùng FFmpeg (rubberband) để đổi tốc độ mà giữ nguyên cao độ.

Chạy:  python app.py   (hoặc nháy đúp run.bat)
"""

from __future__ import annotations

import os
import queue
import subprocess
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import speedup as core

SPEED_PRESETS = [0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0, 2.5, 3.0, 4.0]
FMT_LABEL = {
    "copy": "Giữ nguyên định dạng gốc",
    "mp3": "MP3 (.mp3)",
    "m4a": "M4A / AAC (.m4a)",
    "wav": "WAV không nén (.wav)",
    "flac": "FLAC không mất dữ liệu (.flac)",
    "ogg": "Ogg Vorbis (.ogg)",
    "opus": "Opus (.opus)",
}


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Tăng tốc Audio Không Méo Tiếng - FFmpeg")
        self.geometry("760x640")
        self.minsize(720, 600)

        self.files: list[str] = []
        self.worker: threading.Thread | None = None
        self.log_q: "queue.Queue[tuple]" = queue.Queue()

        self._build()
        self.after(100, self._drain_log)
        self.after(200, self._check_env)

    # ---------------- Giao diện ---------------- #
    def _build(self):
        pad = dict(padx=10, pady=6)

        # --- Danh sách file ---
        box = ttk.LabelFrame(self, text="1. Chọn file audio")
        box.pack(fill="both", expand=False, **pad)

        self.listbox = tk.Listbox(box, height=6, selectmode="extended")
        self.listbox.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=8)
        sb = ttk.Scrollbar(box, command=self.listbox.yview)
        sb.pack(side="left", fill="y", pady=8)
        self.listbox.config(yscrollcommand=sb.set)

        btns = ttk.Frame(box)
        btns.pack(side="left", fill="y", padx=8, pady=8)
        ttk.Button(btns, text="Thêm file...", command=self.add_files).pack(fill="x")
        ttk.Button(btns, text="Thêm thư mục...", command=self.add_folder).pack(fill="x", pady=4)
        ttk.Button(btns, text="Xóa mục chọn", command=self.remove_selected).pack(fill="x")
        ttk.Button(btns, text="Xóa hết", command=self.clear_files).pack(fill="x", pady=4)

        # --- Tùy chọn ---
        opt = ttk.LabelFrame(self, text="2. Tùy chọn tốc độ")
        opt.pack(fill="both", expand=False, **pad)

        row = ttk.Frame(opt); row.pack(fill="x", padx=8, pady=(8, 2))
        ttk.Label(row, text="Tốc độ:").pack(side="left")
        self.speed = tk.DoubleVar(value=1.5)
        self.speed_lbl = ttk.Label(row, text="1.50x", width=7,
                                   font=("Segoe UI", 11, "bold"))
        self.speed_lbl.pack(side="left", padx=(6, 0))
        self.slider = ttk.Scale(row, from_=0.5, to=4.0, variable=self.speed,
                                command=self._on_speed)
        self.slider.pack(side="left", fill="x", expand=True, padx=8)
        self.spin = ttk.Spinbox(row, from_=0.1, to=16.0, increment=0.05,
                                width=6, textvariable=self.speed,
                                command=self._on_speed)
        self.spin.pack(side="left")
        self.spin.bind("<Return>", lambda e: self._on_speed())
        self.spin.bind("<FocusOut>", lambda e: self._on_speed())

        prow = ttk.Frame(opt); prow.pack(fill="x", padx=8, pady=2)
        ttk.Label(prow, text="Nhanh:").pack(side="left")
        for v in SPEED_PRESETS:
            ttk.Button(prow, text=f"{v:g}x", width=5,
                       command=lambda v=v: self._set_speed(v)).pack(side="left", padx=1)

        # --- Chất lượng / engine ---
        q = ttk.LabelFrame(self, text="3. Chất lượng (chống méo)")
        q.pack(fill="both", expand=False, **pad)

        r1 = ttk.Frame(q); r1.pack(fill="x", padx=8, pady=(8, 2))
        ttk.Label(r1, text="Bộ xử lý:").pack(side="left")
        self.engine = tk.StringVar(value="atempo")
        ttk.Radiobutton(r1, text="Atempo (khuyên dùng, chất lượng tốt nhất)",
                        value="atempo", variable=self.engine).pack(side="left", padx=6)
        ttk.Radiobutton(r1, text="Rubberband (thử nghiệm)", value="rubberband",
                        variable=self.engine).pack(side="left", padx=6)

        r2 = ttk.Frame(q); r2.pack(fill="x", padx=8, pady=2)
        ttk.Label(r2, text="Mức xử lý (chỉ cho Rubberband):").pack(side="left")
        self.quality = tk.StringVar(value="cao")
        for lvl in core.QUALITY_LEVELS:
            ttk.Radiobutton(r2, text=lvl, value=lvl,
                            variable=self.quality).pack(side="left", padx=6)
        ttk.Label(r2, text="   Cao độ (1.0 = giữ nguyên):").pack(side="left", padx=(12, 0))
        self.pitch = tk.DoubleVar(value=1.0)
        ttk.Spinbox(r2, from_=0.5, to=2.0, increment=0.05, width=6,
                    textvariable=self.pitch).pack(side="left")

        r3 = ttk.Frame(q); r3.pack(fill="x", padx=8, pady=(2, 8))
        ttk.Label(r3, text="Định dạng ra:").pack(side="left")
        self.fmt = tk.StringVar(value="copy")
        fmt_cb = ttk.Combobox(r3, state="readonly", width=24,
                              values=[FMT_LABEL[k] for k in core.FORMATS])
        fmt_cb.current(0)
        fmt_cb.pack(side="left", padx=6)
        self.fmt_cb = fmt_cb
        ttk.Label(r3, text="Chất lượng file:").pack(side="left", padx=(12, 0))
        self.out_quality = tk.StringVar(value="cân bằng")
        ttk.Combobox(r3, state="readonly", width=10, textvariable=self.out_quality,
                     values=core.QUALITY_LEVELS).pack(side="left", padx=6)

        # --- Thư mục ra ---
        o = ttk.Frame(self); o.pack(fill="x", padx=10, pady=2)
        self.same_dir = tk.BooleanVar(value=True)
        ttk.Checkbutton(o, text="Lưu cạnh file gốc", variable=self.same_dir,
                        command=self._toggle_outdir).pack(side="left")
        self.outdir = tk.StringVar(value="")
        self.outdir_entry = ttk.Entry(o, textvariable=self.outdir, width=40)
        self.outdir_entry.pack(side="left", padx=6, fill="x", expand=True)
        self.outdir_btn = ttk.Button(o, text="Chọn...", command=self.pick_outdir)
        self.outdir_btn.pack(side="left")

        # --- Nút chạy + tiến trình ---
        run = ttk.Frame(self); run.pack(fill="x", padx=10, pady=(6, 2))
        self.run_btn = ttk.Button(run, text="▶  BẮT ĐẦU", command=self.start)
        self.run_btn.pack(side="left")
        ttk.Button(run, text="Mở thư mục ra", command=self.open_outdir).pack(side="left", padx=6)
        self.progress = ttk.Progressbar(run, mode="determinate", maximum=100)
        self.progress.pack(side="left", fill="x", expand=True, padx=8)
        self.pct_lbl = ttk.Label(run, text="0%", width=6)
        self.pct_lbl.pack(side="left")

        self.status = ttk.Label(self, text="Sẵn sàng.", anchor="w",
                                foreground="#0a0")
        self.status.pack(fill="x", padx=12)

        self.log = tk.Text(self, height=8, wrap="word", state="disabled",
                           background="#111", foreground="#ddd",
                           font=("Consolas", 9))
        self.log.pack(fill="both", expand=True, padx=10, pady=(4, 10))

    # ---------------- Sự kiện nhỏ ---------------- #
    def _on_speed(self, *_):
        try:
            v = float(self.spin.get())
        except (ValueError, tk.TclError):
            return
        v = max(0.1, min(16.0, v))
        self.speed.set(v)
        self.speed_lbl.config(text=f"{v:.2f}x")

    def _set_speed(self, v):
        self.speed.set(v)
        self.spin.delete(0, "end"); self.spin.insert(0, f"{v:g}")
        self._on_speed()

    def _toggle_outdir(self):
        st = "disabled" if self.same_dir.get() else "normal"
        self.outdir_entry.config(state=st)
        self.outdir_btn.config(state=st)

    def _selected_fmt(self) -> str:
        label = self.fmt_cb.get()
        for k, v in FMT_LABEL.items():
            if v == label:
                return k
        return "copy"

    # ---------------- File ---------------- #
    def add_files(self):
        paths = filedialog.askopenfilenames(
            title="Chọn file audio",
            filetypes=[("Audio/Video", "*.mp3 *.wav *.flac *.m4a *.aac *.ogg *.opus "
                                       "*.wma *.aiff *.mp4 *.mkv *.mov *.webm"),
                       ("Tất cả", "*.*")])
        self._add(list(paths))

    def add_folder(self):
        d = filedialog.askdirectory(title="Chọn thư mục chứa audio")
        if not d:
            return
        found = []
        for root, _, names in os.walk(d):
            for n in names:
                if os.path.splitext(n)[1].lower() in core.AUDIO_EXTS:
                    found.append(os.path.join(root, n))
        self._add(found)

    def _add(self, paths):
        added = 0
        for p in paths:
            if p and p not in self.files:
                self.files.append(p)
                self.listbox.insert("end", p)
                added += 1
        self.status.config(text=f"Đã thêm {added} file. Tổng: {len(self.files)}",
                           foreground="#0a0")

    def remove_selected(self):
        for i in reversed(self.listbox.curselection()):
            self.listbox.delete(i)
            del self.files[i]

    def clear_files(self):
        self.listbox.delete(0, "end")
        self.files.clear()

    def pick_outdir(self):
        d = filedialog.askdirectory(title="Chọn thư mục lưu")
        if d:
            self.outdir.set(d)

    def open_outdir(self):
        d = self.outdir.get() if not self.same_dir.get() else (
            os.path.dirname(self.files[0]) if self.files else "")
        if d and os.path.isdir(d):
            if os.name == "nt":
                os.startfile(d)  # type: ignore[attr-defined]
            else:
                subprocess.Popen(["xdg-open", d])
        else:
            messagebox.showinfo("Thông báo", "Chưa có thư mục để mở.")

    # ---------------- Log / tiến trình ---------------- #
    def _log(self, text: str):
        self.log_q.put(("log", text))

    def _set_pct(self, pct: float):
        self.log_q.put(("pct", pct))

    def _set_status(self, text: str, color="#0a0"):
        self.log_q.put(("status", (text, color)))

    def _drain_log(self):
        try:
            while True:
                kind, val = self.log_q.get_nowait()
                if kind == "log":
                    self.log.config(state="normal")
                    self.log.insert("end", val + "\n")
                    self.log.see("end")
                    self.log.config(state="disabled")
                elif kind == "pct":
                    self.progress["value"] = val
                    self.pct_lbl.config(text=f"{val:.0f}%")
                elif kind == "status":
                    text, color = val
                    self.status.config(text=text, foreground=color)
                elif kind == "done":
                    self.run_btn.config(state="normal")
                    self.progress["value"] = 0
                    self.pct_lbl.config(text="0%")
        except queue.Empty:
            pass
        self.after(100, self._drain_log)

    # ---------------- Kiểm tra môi trường ---------------- #
    def _check_env(self):
        try:
            ff = core.find_ffmpeg()
        except core.FFmpegError as e:
            self._log("LỖI: " + str(e))
            self._set_status("Không tìm thấy ffmpeg!", "#c00")
            messagebox.showerror("Thiếu FFmpeg", str(e))
            return
        rb = core.has_rubberband(ff)
        self._log(f"FFmpeg: {ff}")
        self._log("Bộ xử lý mặc định: atempo (chất lượng tốt nhất, giữ cao độ).")
        self._log("Rubberband: " + ("có (tùy chọn thử nghiệm)" if rb
                                    else "không có"))
        if not rb:
            self._set_status("Rubberband không có, chỉ dùng được atempo.", "#c80")

    # ---------------- Chạy ---------------- #
    def start(self):
        if self.worker and self.worker.is_alive():
            return
        if not self.files:
            messagebox.showwarning("Thiếu file", "Hãy thêm ít nhất 1 file audio.")
            return
        try:
            ff = core.find_ffmpeg()
        except core.FFmpegError as e:
            messagebox.showerror("Thiếu FFmpeg", str(e))
            return

        speed = float(self.speed.get())
        pitch = float(self.pitch.get())
        engine = self.engine.get()
        quality = self.quality.get()
        fmt = self._selected_fmt()
        out_quality = self.out_quality.get()
        out_dir = None if self.same_dir.get() else (self.outdir.get() or None)

        jobs = []
        for src in self.files:
            dst = core.output_path(src, out_dir, speed, fmt)
            jobs.append(core.Job(src=src, dst=dst, tempo=speed, pitch=pitch,
                                 engine=engine, quality=quality, fmt=fmt,
                                 out_quality=out_quality))

        self.run_btn.config(state="disabled")
        self._log("=" * 60)
        self._set_status(f"Đang xử lý {len(jobs)} file ở {speed:g}x ...", "#08c")

        self.worker = threading.Thread(target=self._run_all,
                                       args=(ff, jobs), daemon=True)
        self.worker.start()

    def _run_all(self, ff, jobs):
        ok, fail = 0, 0
        for i, job in enumerate(jobs, 1):
            self._log(f"[{i}/{len(jobs)}] {os.path.basename(job.src)}  ->  "
                      f"{os.path.basename(job.dst)}")
            try:
                core.run_job(job, ff,
                             on_progress=self._set_pct,
                             on_log=self._log)
                ok += 1
            except core.FFmpegError as e:
                fail += 1
                self._log("LỖI: " + str(e))
        self._set_status(
            f"Hoàn tất: {ok} thành công, {fail} lỗi.",
            "#0a0" if fail == 0 else "#c80")
        self.log_q.put(("done", None))


if __name__ == "__main__":
    App().mainloop()
