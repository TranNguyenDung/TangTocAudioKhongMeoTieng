# Tăng tốc Audio Không Méo Tiếng (FFmpeg)

Ứng dụng tăng/giảm tốc độ file audio **giữ nguyên cao độ** (không bị "tiếng vịt"),
dùng FFmpeg. Có cả **giao diện (GUI)** và **dòng lệnh (CLI)**.

## Vì sao lệnh gốc chưa đủ tốt?

```bat
ffmpeg -i input.mp3 -filter:a "atempo=1.5" output.mp3
```

Lệnh trên **đúng hướng** (atempo giữ cao độ) nhưng có 3 hạn chế:

1. **Chỉ nhận 0.5 – 2.0**. Muốn 3x/4x phải ghép chuỗi `atempo=2.0,atempo=1.5`.
2. **Chất lượng giới hạn** — ở mức 1.5x–2x, giọng nói/nhạc dễ bị rè, đớt chữ (artifact).
3. **Không tối ưu encode** — dễ làm giảm chất lượng file ra.

Ứng dụng này xử lý cả 3 điểm trên.

## Điểm cốt lõi để "không méo tiếng"

- Mặc định dùng **`atempo`** — đây là phương pháp cho chất lượng tốt nhất trên
  ffmpeg: giữ nguyên cao độ, giữ transient tốt, không "rung giọng".
- Tự động **ghép chuỗi `atempo`** khi tốc độ ngoài khoảng 0.5–2.0
  (ví dụ 3x = `atempo=2.0,atempo=1.5`).
- Có tùy chọn **`rubberband`** (thử nghiệm). Lưu ý quan trọng: **KHÔNG** dùng
  mặc định của ffmpeg (`transients=crisp`) vì nó gây "rung giọng" (warble)
  nặng — cao độ dao động tới 46–257 Hz trên âm có cao độ ổn định. App này đã
  đổi sang `transients=mixed`.
- **Giữ nguyên cao độ** (pitch), không dùng `asetrate` để đổi tốc (cách đó đổi
  cả cao độ → "tiếng vịt"). `asetrate` chỉ dùng khi bạn *chủ động* đổi cao độ.
- Encode ở chất lượng cao (MP3 `-q:a 0`, hoặc chọn WAV/FLAC để không mất dữ liệu).

### Kết quả đo đạc (round-trip trên giọng nói thật, 1.5x rồi giãn lại)

| Bộ xử lý | Sai lệch phổ (nhỏ = tốt) |
|---|---|
| **atempo** | **0.039** |
| rubberband (mặc định `crisp`) | 0.404 |
| rubberband (`transients=mixed`) | 0.480 |

→ Vì vậy `atempo` được đặt làm mặc định.

## Cách dùng

### Giao diện

Nháy đúp `run.bat`, hoặc:

```bat
python app.py
```

Trong app: **Thêm file → chọn tốc độ → BẮT ĐẦU**. Có thể thêm cả thư mục để xử lý hàng loạt.

### Dòng lệnh

```bat
python speedup.py input.mp3 -s 1.5
python speedup.py "nhac\*.mp3" -s 2.5 -o output --format mp3
python speedup.py ghi-am.wav -s 1.25 --format flac --quality cao
```

Tùy chọn chính:

| Tùy chọn | Ý nghĩa |
|---|---|
| `-s, --speed` | hệ số tốc độ (mặc định 1.5) |
| `-p, --pitch` | hệ số cao độ, `1.0` = giữ nguyên |
| `-o, --outdir` | thư mục ra |
| `--format` | `copy` (giữ định dạng gốc), `mp3`, `m4a`, `wav`, `flac`, `ogg`, `opus` |
| `--quality` | mức xử lý rubberband: `cao` / `cân bằng` / `nhanh` |
| `--out-quality` | chất lượng encode: `cao` / `cân bằng` / `nhỏ` |
| `--engine` | `atempo` (mặc định, khuyên dùng) hoặc `rubberband` (thử nghiệm) |

## Gợi ý chất lượng

- **Giọng nói / podcast**: tốc độ 1.25–2.0x, mức xử lý **cao** → rõ, tự nhiên.
- **Nhạc**: 1.1–1.5x. Tăng quá cao sẽ nghe "gấp gáp" dù cao độ đúng.
- Muốn **không mất dữ liệu**: chọn định dạng ra **WAV** hoặc **FLAC**.
- File gốc là MP3 mà xuất lại MP3 → có mất mát nhẹ (do encode lại). Chọn `-q:a 0` (mức **cao**)
  để gần như trong suốt.

## Yêu cầu

- FFmpeg + FFprobe trong PATH (hoặc đặt `ffmpeg.exe` cạnh file `.py`).
- Python 3.8+ (GUI dùng `tkinter` có sẵn).

## File

- `app.py` — giao diện.
- `speedup.py` — lõi xử lý + CLI.
- `run.bat` — chạy nhanh GUI trên Windows.
