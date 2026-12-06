<div align="center">

<img src="./assets/bilibili-icon.svg" width="76" height="76" alt="Bilibili Video Reader" />

# bilibili-video-reader

**Local-first AI Agent Skill & CLI to Read Any Bilibili (B站) Video**

[简体中文](./README.md) | **English**

[![Platform](https://img.shields.io/badge/Bilibili-Agent%20Skill-00A1D6?logo=bilibili&logoColor=white)](https://github.com/flydream42/bilibili-video-reader)
[![Python](https://img.shields.io/badge/Python-3.9%2B%20Stdlib%20Only-3776AB?logo=python&logoColor=white)](./scripts/read_bili.py)
[![Whisper.cpp](https://img.shields.io/badge/ASR-whisper.cpp%20Metal-black?logo=apple&logoColor=white)](https://github.com/ggml-org/whisper.cpp)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)

</div>

---

An AI Agent Skill (**Alma / Claude Code / Codex**) and standalone CLI to read, transcribe, OCR, and summarize **any** Bilibili (B站) video locally — covering soft subtitles, hardcoded foreign-language videos, and silent/BGM-only on-screen text videos with **zero cloud media upload**, **zero audio token cost**, and **zero third-party Python dependencies**.

## Why This Exists

Most existing Bilibili skills only fetch soft subtitles — they fail on:
- Videos without CC/AI subtitles (e.g., translated tech reviews with burned-in bilingual subtitles)
- Silent / BGM-only on-screen text videos (very common on Bilibili)
- Environments where installing heavy `PyTorch` + `PaddleOCR` stacks or uploading long videos to cloud APIs is undesirable

`bilibili-video-reader` solves all three automatically in one command:

| Tier | Strategy | Typical Speed (Apple Silicon) | Supported OS |
|---|---|---|---|
| **1. Fast Path** | Pure-Python WBI official/AI subtitle API | **1–2s** | macOS / Linux / Windows |
| **2. Offline ASR** | `ffmpeg` + `whisper-cli` (Metal GPU, `--lang auto`) | **~30s** per 10 min video | macOS / Linux / Windows |
| **3. Offline OCR** | `ffmpeg` frame sampling + native macOS `Vision` OCR + dedup | **~22s** per 5 min video | **macOS only** (Windows / Linux not yet supported) |

> [!NOTE]
> **Platform Limitation**: Tier 1 (Subtitles) and Tier 2 (Offline `whisper.cpp` ASR) support **macOS / Windows / Linux**. **Tier 3 (On-screen Vision OCR for silent / BGM-only text videos) relies on Apple's native `Vision.framework` and is not yet supported on Windows or Linux.** Under `--mode auto`, non-macOS systems skip the OCR fallback gracefully instead of crashing.

---

## Installation

### 1. Install as an Agent Skill (Alma / Claude Code / Codex)

```bash
# Via skills.sh / npx skills
npx skills add flydream42/bilibili-video-reader

# Or via Alma CLI
alma skill install flydream42/bilibili-video-reader
```

### 2. Local Dependencies (macOS / Apple Silicon)

```bash
brew install ffmpeg whisper-cpp
```

Download a multilingual `whisper.cpp` model (recommended: `ggml-large-v3-turbo-q5_0.bin`, ~547 MB, supports 99 languages including Chinese, English, and Japanese):

```bash
mkdir -p ~/.cache/whisper
curl -fL -o ~/.cache/whisper/ggml-large-v3-turbo-q5_0.bin \
  "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin"
```

> You can also place any `.bin` model into `~/.cache/whisper/` or set `WHISPER_MODEL=/path/to/model.bin`.

### 3. Optional: One-Time QR Login (Unlocks 1–2s Subtitle Fast Path)

Bilibili requires login cookies (`SESSDATA`) to access official/AI subtitles. Run the bundled QR login helper once — it captures cookies from both HTTP `Set-Cookie` headers and the callback URL, saves to `~/.config/bilibili-video-reader/credential.json` (`chmod 600`), and never touches Chrome Keychain or other tools' configuration files:

```bash
uv run --with qrcode python3 scripts/bili_qr_login.py
```

---

## Usage

```bash
# Auto mode: Subtitle -> Offline Whisper ASR -> Auto Vision OCR fallback for silent videos
python3 scripts/read_bili.py "https://b23.tv/xxxxxxx"
python3 scripts/read_bili.py "BV1xxxxxxxxx"

# Metadata & top comments only (instant)
python3 scripts/read_bili.py "BV1xxxxxxxxx" --mode meta --comments 10

# Force offline Whisper ASR (e.g., English/Japanese hardcoded-subtitle videos)
python3 scripts/read_bili.py "BV1xxxxxxxxx" --mode asr --lang auto

# Force macOS Vision OCR directly (for silent / BGM-only text videos)
python3 scripts/read_bili.py "BV1xxxxxxxxx" --mode ocr --ocr-interval 3

# Multi-part video + save to file
python3 scripts/read_bili.py "BV1xxxxxxxxx" --page 2 --out /tmp/bili.md
```

---

## Benchmarks (Apple Silicon M5)

- **18m 44s Chinese video (with AI subtitle)**: `2.2s` via Tier 1 (`WBI subtitle`)
- **18m 44s Chinese video (offline ASR)**: `67s` via Tier 2 (`whisper-cli` Metal GPU, `ggml-large-v3-turbo-q5_0.bin`)
- **10m 05s English video (hardcoded bilingual subtitles, no soft CC)**: `29.6s` via Tier 2 (`--lang auto`)
- **04m 45s silent / BGM-only on-screen text video**: `22s` via Tier 3 (`ffmpeg` + native macOS `Vision` OCR)

---

## Platform Notes

- **Tier 1 (Subtitles)** and **Tier 2 (Offline Whisper ASR)** work cross-platform (macOS, Linux, Windows).
- **Tier 3 (Vision OCR)** uses Apple's native `Vision.framework` (`scripts/vision_ocr.swift`), and is **currently macOS-only (Windows / Linux not yet supported)**. It compiles automatically on first OCR run into `~/.cache/bilibili-video-reader/vision_ocr` (requires macOS + Xcode Command Line Tools); on Windows / Linux, `--mode auto` skips the OCR fallback gracefully.

## License

[MIT](./LICENSE)
