---
name: bilibili-video-reader
description: Read, transcribe, OCR, and summarize Bilibili (B站) videos from b23.tv short links, bilibili.com URLs, or BV IDs. Uses a 3-tier local-first pipeline — official/AI subtitles (1-2s) -> local whisper-cli GPU speech-to-text (multilingual auto-detect) -> macOS native Vision OCR for silent / BGM-only text videos — with zero cloud upload and zero media token cost. Use whenever the user shares a Bilibili link or asks to watch, transcribe, or summarize a B站 video.
license: MIT
allowed-tools:
  - Bash
---

# Bilibili Video Reader

One-command, local-first skill for reading any Bilibili video (Chinese, English, Japanese, hardcoded subtitles, or silent/BGM-only text videos) without uploading media to cloud APIs.

## Prerequisites

- **Required**: `python3` (standard library only), `ffmpeg`
- **For offline ASR**: `whisper-cli` (`brew install whisper-cpp`) + a ggml model (e.g. `ggml-large-v3-turbo-q5_0.bin` in `~/.cache/whisper/` or `WHISPER_MODEL`)
- **For silent/text video OCR**: macOS (`swiftc` from Xcode Command Line Tools; `vision_ocr.swift` compiles automatically on first use into `~/.cache/bilibili-video-reader/vision_ocr`)
- **Optional (1-2s subtitle fast path)**: Bilibili login credentials at `~/.bilibili-cli/credential.json` (run `scripts/bili_qr_login.py` once)

## Default Command

Locate `scripts/read_bili.py` inside this skill's directory and run:

```bash
python3 <skill_dir>/scripts/read_bili.py "<url_or_bvid>"
```

What `--mode auto` (default) does:
1. Resolves `b23.tv` short links, full URLs, or bare `BV` IDs (including `?p=N`).
2. Fetches metadata (title, UP主, publish date, duration, stats, description) and top comments.
3. **Tier 1 — Subtitles (~1-2s)**: If local Bilibili credentials exist, fetches official/AI subtitles directly via WBI API (pure Python, no external deps).
4. **Tier 2 — Offline ASR**: If no soft subtitles exist, downloads the lowest-bitrate DASH audio stream, converts to 16 kHz mono WAV via `ffmpeg`, and transcribes locally with `whisper-cli` (`--lang auto`).
5. **Tier 3 — Native Vision OCR (macOS)**: If ASR detects no meaningful speech (silent / BGM-only text videos), automatically downloads the ~720p video stream, samples frames, runs macOS Vision OCR with consecutive-frame deduplication, and cleans up `/tmp`.

## Useful Flags

- `--mode meta` — Metadata + comments only (instant).
- `--mode subtitle` — Only try subtitles; skip ASR/OCR.
- `--mode asr` — Force local `whisper-cli` speech-to-text.
- `--mode ocr` — Force frame sampling + macOS Vision OCR directly (saves time when you already know the video has no voiceover).
- `--ocr-interval N` — Sampling interval in seconds for OCR mode (default `3`).
- `--lang auto|zh|en|ja` — Whisper language code (default `auto`).
- `--model /path/to/model.bin` — Override Whisper ggml model path.
- `--srt` — Output timestamped SRT during offline ASR.
- `--page N` — Select a specific part of a multi-part video.
- `--comments N` — Number of top comments to include (default `8`, `0` to skip).
- `--danmaku N` — Sample `N` timeline danmaku lines (default `0`).
- `--out /tmp/bili.md` — Save long transcripts to disk to avoid stdout truncation.

## One-Time QR Login (Optional)

To enable 1-2 second official/AI subtitle fetching without touching browser Keychain:

```bash
uv run --with qrcode python3 <skill_dir>/scripts/bili_qr_login.py
```
