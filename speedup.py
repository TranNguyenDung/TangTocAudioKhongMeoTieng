# -*- coding: utf-8 -*-
"""
Lõi xử lý tăng/giảm tốc audio KHÔNG méo tiếng bằng FFmpeg.

Ý tưởng chính:
  - Dùng filter `rubberband` (nếu ffmpeg có) => time-stretch chất lượng cao,
    giữ nguyên cao độ (pitch), ít artifact hơn `atempo` rất nhiều.
  - Nếu không có rubberband (hoặc người dùng chọn) => ghép chuỗi `atempo`,
    vì atempo chỉ nhận khoảng 0.5 - 2.0 mỗi lần.
  - KHÔNG dùng asetrate/aresample để đổi tốc (cách đó đổi cả cao độ -> "tiếng vịt").

Module này dùng được như thư viện (import) hoặc CLI:

    python speedup.py input.mp3 -s 1.5
    python speedup.py "*.mp3" -s 2.5 -o out --format mp3
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from typing import Callable, Iterable, Optional

# --------------------------------------------------------------------------- #
#  Hằng số cấu hình
# --------------------------------------------------------------------------- #

AUDIO_EXTS = {
    ".mp3", ".wav", ".flac", ".m4a", ".aac", ".ogg", ".oga", ".opus",
    ".wma", ".aiff", ".aif", ".alac", ".mka", ".mp4", ".mkv", ".mov", ".webm",
}

# Đuôi file theo định dạng đầu ra
FORMAT_EXT = {
    "mp3": ".mp3",
    "m4a": ".m4a",
    "aac": ".aac",
    "wav": ".wav",
    "flac": ".flac",
    "ogg": ".ogg",
    "opus": ".opus",
    "copy": "",  # giữ nguyên định dạng gốc
}

# Tham số encoder theo (định dạng, mức chất lượng)
# quality: "cao" | "cân bằng" | "nhỏ"
ENCODER_ARGS = {
    "mp3": {
        "cao": ["-c:a", "libmp3lame", "-q:a", "0"],
        "cân bằng": ["-c:a", "libmp3lame", "-q:a", "2"],
        "nhỏ": ["-c:a", "libmp3lame", "-b:a", "128k"],
    },
    "m4a": {
        "cao": ["-c:a", "aac", "-b:a", "256k"],
        "cân bằng": ["-c:a", "aac", "-b:a", "192k"],
        "nhỏ": ["-c:a", "aac", "-b:a", "128k"],
    },
    "aac": {
        "cao": ["-c:a", "aac", "-b:a", "256k"],
        "cân bằng": ["-c:a", "aac", "-b:a", "192k"],
        "nhỏ": ["-c:a", "aac", "-b:a", "128k"],
    },
    "wav": {
        "cao": ["-c:a", "pcm_s24le"],
        "cân bằng": ["-c:a", "pcm_s16le"],
        "nhỏ": ["-c:a", "pcm_s16le"],
    },
    "flac": {
        "cao": ["-c:a", "flac", "-compression_level", "8"],
        "cân bằng": ["-c:a", "flac", "-compression_level", "5"],
        "nhỏ": ["-c:a", "flac", "-compression_level", "3"],
    },
    "ogg": {
        "cao": ["-c:a", "libvorbis", "-q:a", "7"],
        "cân bằng": ["-c:a", "libvorbis", "-q:a", "5"],
        "nhỏ": ["-c:a", "libvorbis", "-q:a", "3"],
    },
    "opus": {
        "cao": ["-c:a", "libopus", "-b:a", "192k"],
        "cân bằng": ["-c:a", "libopus", "-b:a", "128k"],
        "nhỏ": ["-c:a", "libopus", "-b:a", "96k"],
    },
}

QUALITY_LEVELS = ["cao", "cân bằng", "nhỏ"]
FORMATS = ["copy", "mp3", "m4a", "wav", "flac", "ogg", "opus"]

# Mức chất lượng rubberband -> tham số filter.
#
# CẢNH BÁO (đã đo đạc thực nghiệm): KHÔNG dùng `transients=crisp` (đây là mặc
# định của ffmpeg) và KHÔNG dùng `formant=preserved`. Chúng gây hiện tượng
# "rung giọng" (warble) rất nặng — cao độ dao động tới 46-257 Hz trên âm có
# cao độ ổn định (nốt nhạc, giọng nói kéo dài), nghe rất sai.
# `transients=mixed` cho cao độ gần như tuyệt đối ổn định.
RUBBERBAND_PRESETS = {
    "cao": "transients=mixed:pitchq=quality",
    "cân bằng": "transients=mixed",
    "nhanh": "transients=mixed:pitchq=speed",
}


class FFmpegError(RuntimeError):
    pass


# --------------------------------------------------------------------------- #
#  Tìm ffmpeg / ffprobe
# --------------------------------------------------------------------------- #

def _which(name: str) -> Optional[str]:
    p = shutil.which(name)
    if p:
        return p
    # Thử cạnh file script (nếu người dùng copy ffmpeg.exe vào cùng thư mục)
    here = os.path.dirname(os.path.abspath(__file__))
    for cand in (name, name + ".exe"):
        p = os.path.join(here, cand)
        if os.path.isfile(p):
            return p
    return None


def find_ffmpeg() -> str:
    p = _which("ffmpeg")
    if not p:
        raise FFmpegError(
            "Không tìm thấy ffmpeg. Hãy cài ffmpeg và thêm vào PATH, "
            "hoặc đặt ffmpeg.exe cạnh file speedup.py."
        )
    return p


def find_ffprobe() -> Optional[str]:
    return _which("ffprobe")


def has_rubberband(ffmpeg: Optional[str] = None) -> bool:
    """Kiểm tra ffmpeg có filter rubberband không."""
    ffmpeg = ffmpeg or find_ffmpeg()
    try:
        out = subprocess.run(
            [ffmpeg, "-hide_banner", "-filters"],
            capture_output=True, text=True, errors="ignore",
            creationflags=_NO_WINDOW,
        ).stdout
    except Exception:
        return False
    return bool(re.search(r"\brubberband\b", out))


_NO_WINDOW = 0x08000000 if os.name == "nt" else 0


# --------------------------------------------------------------------------- #
#  Xây dựng filter / lệnh
# --------------------------------------------------------------------------- #

def atempo_chain(tempo: float) -> str:
    """Ghép nhiều atempo để đạt hệ số bất kỳ (mỗi atempo chỉ nhận 0.5..2.0)."""
    if tempo <= 0:
        raise ValueError("tempo phải > 0")
    parts = []
    remaining = float(tempo)
    # tăng tốc: chia dần cho 2
    while remaining > 2.0:
        parts.append("atempo=2.0")
        remaining /= 2.0
    # giảm tốc: chia dần cho 0.5
    while remaining < 0.5:
        parts.append("atempo=0.5")
        remaining /= 0.5
    parts.append("atempo=%.6f" % remaining)
    return ",".join(parts)


def build_filter(
    tempo: float,
    pitch: float = 1.0,
    engine: str = "atempo",
    quality: str = "cao",
    sample_rate: Optional[int] = None,
    sample_rate_in: Optional[int] = None,
) -> str:
    """
    Trả về chuỗi -filter:a.

    engine:
      - "atempo" (mặc định, KHUYÊN DÙNG): dùng atempo. Đã đo đạc cho thấy chất
        lượng tốt nhất và giữ transient tốt nhất trên ffmpeg.
      - "rubberband": dùng rubberband (thử nghiệm — xem cảnh báo ở trên).
      - "auto": hiện tại = "atempo".
    pitch: hệ số cao độ (1.0 = giữ nguyên)
    sample_rate: nếu đặt, ép aresample về mức này ở cuối (giữ nguyên nếu None)
    sample_rate_in: sample rate của file vào (chỉ cần khi đổi cao độ bằng atempo)
    """
    if engine == "auto":
        engine = "atempo"

    rb_ok = engine != "rubberband" or has_rubberband()
    if engine == "rubberband" and not rb_ok:
        raise FFmpegError("ffmpeg của bạn không có filter rubberband.")

    chain: list[str] = []
    preset = RUBBERBAND_PRESETS.get(quality, RUBBERBAND_PRESETS["cao"])

    if abs(pitch - 1.0) > 1e-9:
        if engine == "rubberband":
            chain.append("rubberband=tempo=%.6f:pitch=%.6f:%s"
                         % (tempo, pitch, preset))
        elif sample_rate_in:
            # Đổi cao độ bằng asetrate (chuẩn xác, không cần rubberband):
            #   asetrate = SR*P  -> tăng cao độ P lần (và tăng tốc P lần)
            #   aresample = SR   -> trả lại sample rate gốc
            #   atempo = T/P     -> chỉnh tốc độ về đúng T
            chain.append("asetrate=%d" % int(round(sample_rate_in * pitch)))
            chain.append("aresample=%d" % sample_rate_in)
            chain.append(atempo_chain(tempo / pitch))
        else:
            # Không biết sample rate -> đành dùng rubberband cho phần cao độ
            chain.append("rubberband=pitch=%.6f:transients=mixed" % pitch)
            chain.append(atempo_chain(tempo))
    elif engine == "rubberband":
        chain.append("rubberband=tempo=%.6f:%s" % (tempo, preset))
    else:
        chain.append(atempo_chain(tempo))

    if sample_rate:
        chain.append("aresample=%d" % sample_rate)
    return ",".join(chain)


def probe_sample_rate(path: str, ffprobe: Optional[str] = None) -> Optional[int]:
    """Lấy sample rate (Hz) của stream audio đầu tiên."""
    ffprobe = ffprobe or find_ffprobe()
    if not ffprobe:
        return None
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-select_streams", "a:0",
             "-show_entries", "stream=sample_rate",
             "-of", "default=nw=1:nk=1", path],
            capture_output=True, text=True, errors="ignore",
            creationflags=_NO_WINDOW,
        ).stdout.strip()
        return int(out) if out else None
    except Exception:
        return None


def probe_duration(path: str, ffprobe: Optional[str] = None) -> Optional[float]:
    """Lấy thời lượng (giây) của file. Trả None nếu không lấy được."""
    ffprobe = ffprobe or find_ffprobe()
    if not ffprobe:
        return None
    try:
        out = subprocess.run(
            [ffprobe, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=nw=1:nk=1", path],
            capture_output=True, text=True, errors="ignore",
            creationflags=_NO_WINDOW,
        ).stdout.strip()
        return float(out) if out else None
    except Exception:
        return None


@dataclass
class Job:
    """Mô tả một lần xử lý."""
    src: str
    dst: str
    tempo: float = 1.5
    pitch: float = 1.0
    engine: str = "atempo"
    quality: str = "cao"
    fmt: str = "copy"
    out_quality: str = "cân bằng"
    sample_rate: Optional[int] = None
    overwrite: bool = True
    extra_args: list = field(default_factory=list)

    def command(self, ffmpeg: str) -> list:
        sri = None
        if abs(self.pitch - 1.0) > 1e-9 and self.engine != "rubberband":
            sri = probe_sample_rate(self.src)
        filt = build_filter(
            self.tempo, self.pitch, self.engine, self.quality,
            self.sample_rate, sri,
        )
        cmd = [ffmpeg, "-hide_banner", "-nostdin"]
        cmd += ["-y"] if self.overwrite else ["-n"]
        cmd += ["-i", self.src, "-vn", "-filter:a", filt]

        fmt = self.fmt
        if fmt == "copy":
            ext = os.path.splitext(self.src)[1].lower()
            fmt = {".m4a": "m4a", ".aac": "aac", ".wav": "wav", ".flac": "flac",
                   ".ogg": "ogg", ".oga": "ogg", ".opus": "opus"}.get(ext, "mp3")
        cmd += ENCODER_ARGS.get(fmt, ENCODER_ARGS["mp3"])[self.out_quality]
        cmd += self.extra_args
        cmd += [self.dst]
        return cmd


def output_path(src: str, out_dir: Optional[str], tempo: float, fmt: str,
                suffix: Optional[str] = None) -> str:
    base = os.path.basename(src)
    stem, ext = os.path.splitext(base)
    if fmt != "copy":
        ext = FORMAT_EXT.get(fmt, ext)
    tag = suffix if suffix is not None else "_%.4gx" % tempo
    if out_dir is None:
        out_dir = os.path.dirname(os.path.abspath(src))
    return os.path.join(out_dir, stem + tag + ext)


# --------------------------------------------------------------------------- #
#  Chạy ffmpeg
# --------------------------------------------------------------------------- #

def run_job(
    job: Job,
    ffmpeg: Optional[str] = None,
    on_progress: Optional[Callable[[float], None]] = None,
    on_log: Optional[Callable[[str], None]] = None,
) -> str:
    """
    Chạy 1 job. Trả về đường dẫn file ra.
    on_progress: callback(phần trăm 0..100)
    on_log: callback(text) để in log
    """
    ffmpeg = ffmpeg or find_ffmpeg()
    os.makedirs(os.path.dirname(os.path.abspath(job.dst)), exist_ok=True)

    duration = probe_duration(job.src)
    cmd = job.command(ffmpeg) + ["-progress", "pipe:1", "-nostats"]

    if on_log:
        on_log("> " + " ".join(_q(c) for c in job.command(ffmpeg)))

    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        text=True, errors="ignore", bufsize=1,
        creationflags=_NO_WINDOW,
    )

    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.strip()
        if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
            try:
                us = int(line.split("=", 1)[1])
                if duration and on_progress:
                    pct = max(0.0, min(100.0, (us / 1_000_000.0) / duration * 100.0))
                    on_progress(pct)
            except ValueError:
                pass
    proc.wait()

    err = proc.stderr.read() if proc.stderr else ""
    if proc.returncode != 0:
        tail = "\n".join(err.strip().splitlines()[-15:])
        raise FFmpegError(f"ffmpeg lỗi (mã {proc.returncode}):\n{tail}")

    if on_progress:
        on_progress(100.0)
    return job.dst


def _q(s: str) -> str:
    return f'"{s}"' if " " in s else s


# --------------------------------------------------------------------------- #
#  CLI
# --------------------------------------------------------------------------- #

def _iter_inputs(items: Iterable[str]) -> list:
    import glob as _glob
    out = []
    for it in items:
        if any(ch in it for ch in "*?[") :
            out.extend(sorted(_glob.glob(it)))
        else:
            out.append(it)
    return out


def _fix_console_encoding():
    """Console Windows mặc định cp1252 -> đổi sang utf-8 để in tiếng Việt."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore
        except Exception:
            pass


def main(argv: Optional[list] = None) -> int:
    import argparse
    _fix_console_encoding()
    ap = argparse.ArgumentParser(
        description="Tăng tốc audio không méo tiếng bằng FFmpeg (rubberband).")
    ap.add_argument("inputs", nargs="+", help="file vào (hỗ trợ ký tự đại diện)")
    ap.add_argument("-s", "--speed", type=float, default=1.5,
                    help="hệ số tốc độ (mặc định 1.5)")
    ap.add_argument("-p", "--pitch", type=float, default=1.0,
                    help="hệ số cao độ, 1.0 = giữ nguyên (mặc định 1.0)")
    ap.add_argument("-o", "--outdir", default=None, help="thư mục ra")
    ap.add_argument("--format", default="copy", choices=FORMATS,
                    help="định dạng ra (copy = giữ định dạng gốc)")
    ap.add_argument("--quality", default="cao", choices=QUALITY_LEVELS,
                    help="chất lượng xử lý rubberband")
    ap.add_argument("--out-quality", default="cân bằng", choices=QUALITY_LEVELS,
                    help="chất lượng encode")
    ap.add_argument("--engine", default="atempo",
                    choices=["atempo", "rubberband", "auto"],
                    help="bộ xử lý: atempo (khuyên dùng) hoặc rubberband (thử nghiệm)")
    ap.add_argument("--sr", type=int, default=None, help="ép sample rate")
    ap.add_argument("--suffix", default=None, help="hậu tố tên file ra")
    ap.add_argument("--no-overwrite", action="store_true")
    args = ap.parse_args(argv)

    try:
        ffmpeg = find_ffmpeg()
    except FFmpegError as e:
        print("LỖI:", e, file=sys.stderr)
        return 2

    if args.engine == "rubberband" and not has_rubberband(ffmpeg):
        print("(!) ffmpeg không có rubberband -> dùng atempo.", file=sys.stderr)
        args.engine = "atempo"

    files = _iter_inputs(args.inputs)
    if not files:
        print("Không có file đầu vào hợp lệ.", file=sys.stderr)
        return 2

    rc = 0
    for i, src in enumerate(files, 1):
        dst = output_path(src, args.outdir, args.speed, args.format, args.suffix)
        job = Job(src=src, dst=dst, tempo=args.speed, pitch=args.pitch,
                  engine=args.engine, quality=args.quality, fmt=args.format,
                  out_quality=args.out_quality, sample_rate=args.sr,
                  overwrite=not args.no_overwrite)
        print(f"[{i}/{len(files)}] {os.path.basename(src)} -> {os.path.basename(dst)}")

        def _p(pct: float):
            sys.stdout.write("\r    %5.1f%%" % pct)
            sys.stdout.flush()

        try:
            run_job(job, ffmpeg, on_progress=_p)
            print("\r    xong.          ")
        except FFmpegError as e:
            print("\n    LỖI:", e, file=sys.stderr)
            rc = 1
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
