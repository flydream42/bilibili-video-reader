# bilibili-video-reader

An AI Agent Skill & standalone CLI to read, transcribe, OCR, and summarize **any** Bilibili (B站) video locally — covering soft subtitles, hardcoded foreign-language videos, and silent/BGM-only text videos with **zero cloud media upload** and **zero Python third-party dependencies**.

一个面向 AI Agent（Alma / Claude Code / Codex 等）的 B 站视频读取技能与独立命令行工具，采用**三级全本地自动兜底管线**，覆盖官方字幕、无字幕/外语硬字幕、以及纯画面无配音图文视频，全程零云端上传、零音频 Token 消耗。

---

## Why This Exists / 为什么做这个

Most existing Bilibili skills only fetch soft subtitles — they break on:
- Videos without CC/AI subtitles (e.g. translated tech reviews with burned-in bilingual subtitles)
- Silent / BGM-only on-screen text videos (very common on Bilibili)
- Users who don't want to install heavy `PyTorch` + `PaddleOCR` stacks or upload 20-minute videos to cloud APIs

`bilibili-video-reader` solves all three in one command:

| Tier | Strategy | Typical Speed (Apple Silicon) | Works On |
|---|---|---|---|
| **1. Fast Path** | Pure-Python WBI official/AI subtitle API | **1–2s** | macOS / Linux / Windows |
| **2. Offline ASR** | `ffmpeg` + `whisper-cli` (Metal GPU, `--lang auto`) | **~30s** per 10 min video | macOS / Linux / Windows |
| **3. Offline OCR** | `ffmpeg` frame sampling + native macOS `Vision` OCR + dedup | **~22s** per 5 min video | macOS |

---

## Installation / 安装

### As an Agent Skill (Alma / Claude Code / Codex)

```bash
# Via skills.sh / npx skills
npx skills add flydream42/bilibili-video-reader

# Or via Alma CLI
alma skill install flydream42/bilibili-video-reader
```

### Local Dependencies (macOS / Apple Silicon)

```bash
brew install ffmpeg whisper-cpp
```

Download a multilingual `whisper.cpp` model (recommended: `ggml-large-v3-turbo-q5_0.bin`, ~547 MB, supports 99 languages including Chinese/English/Japanese):

```bash
mkdir -p ~/.cache/whisper
curl -fL -o ~/.cache/whisper/ggml-large-v3-turbo-q5_0.bin \
  "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin"
```

> Mainland China mirror (ModelScope): you can also place the `.bin` model into `~/.cache/whisper/` or point `WHISPER_MODEL=/path/to/model.bin`.

### Optional: One-Time QR Login (Unlocks 1–2s Subtitle Fast Path)

Bilibili requires login cookies (`SESSDATA`) to access official/AI subtitles. Run the bundled QR login script once (extracts cookies from both HTTP `Set-Cookie` headers and callback URL, saves to `~/.bilibili-cli/credential.json` with `chmod 600`, and never touches Chrome Keychain):

```bash
uv run --with qrcode python3 scripts/bili_qr_login.py
```

---

## Usage / 用法

```bash
# Auto mode: Subtitle -> Offline Whisper ASR -> Auto OCR fallback for silent videos
python3 scripts/read_bili.py "https://b23.tv/xxxxxxx"
python3 scripts/read_bili.py "BV1xxxxxxxxx"

# Metadata & top comments only (instant)
python3 scripts/read_bili.py "BV1xxxxxxxxx" --mode meta --comments 10

# Force offline Whisper ASR (e.g. English/Japanese hardcoded-subtitle videos)
python3 scripts/read_bili.py "BV1xxxxxxxxx" --mode asr --lang auto

# Force macOS Vision OCR directly (for silent / BGM-only text videos)
python3 scripts/read_bili.py "BV1xxxxxxxxx" --mode ocr --ocr-interval 3

# Multi-part video + save to file
python3 scripts/read_bili.py "BV1xxxxxxxxx" --page 2 --out /tmp/bili.md
```

---

## Benchmarks (Apple Silicon M5) / 实测参考

- **18m 44s Chinese video (with AI subtitle)**: `2.2s` via Tier 1 (`WBI subtitle`)
- **18m 44s Chinese video (offline ASR)**: `67s` via Tier 2 (`whisper-cli` Metal GPU, `ggml-large-v3-turbo-q5_0.bin`)
- **10m 05s English video (hardcoded bilingual subtitles, no soft CC)**: `29.6s` via Tier 2 (`--lang auto`)
- **04m 45s silent / BGM-only on-screen text video**: `22s` via Tier 3 (`ffmpeg` + native macOS `Vision` OCR)

---

## Platform Notes

- **Tier 1 (Subtitles)** and **Tier 2 (Offline Whisper ASR)** work cross-platform (macOS, Linux, Windows).
- **Tier 3 (Vision OCR)** uses Apple's native `Vision.framework` (`scripts/vision_ocr.swift`), compiled automatically on first OCR run into `~/.cache/bilibili-video-reader/vision_ocr` (requires macOS + Xcode Command Line Tools).

## License

[MIT](./LICENSE)
