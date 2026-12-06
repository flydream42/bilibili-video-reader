<div align="center">

<img src="./assets/bilibili-icon.svg" width="76" height="76" alt="Bilibili Video Reader" />

# bilibili-video-reader

**面向 AI Agent 的 B 站视频全本地读取技能与 CLI 工具**

**简体中文** | [English](./README_EN.md)

[![Platform](https://img.shields.io/badge/Bilibili-Agent%20Skill-00A1D6?logo=bilibili&logoColor=white)](https://github.com/flydream42/bilibili-video-reader)
[![Python](https://img.shields.io/badge/Python-3.9%2B%20Stdlib%20Only-3776AB?logo=python&logoColor=white)](./scripts/read_bili.py)
[![Whisper.cpp](https://img.shields.io/badge/ASR-whisper.cpp%20Metal-black?logo=apple&logoColor=white)](https://github.com/ggml-org/whisper.cpp)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](./LICENSE)

</div>

---

一个面向 AI Agent（**Alma / Claude Code / Codex** 等）的 B 站视频读取技能与独立命令行工具，采用**三级全本地自动兜底管线**，一站式覆盖官方/AI 软字幕、无字幕/外语硬字幕、以及纯画面无配音图文视频——**零云端音视频上传、零音频 Token 消耗、零第三方 Python 依赖**。

## 为什么做这个？

市面上大多数 B 站总结技能只拉取 B 站软字幕，一碰到下面几类高频场景就直接失效：
- **没有 CC / AI 字幕的视频**（例如压进画面的双语硬字幕科技评测、搬运熟肉）；
- **纯 BGM + 画面文字稿、没有人声配音的视频**（B 站科普/锐评区极为常见）；
- **不想为了看个视频折腾几百 MB 的 PyTorch + PaddleOCR 环境**，也不想把十几分钟的视频传到云端烧音频 Token。

`bilibili-video-reader` 用一条命令自动串联三级本地管线：

| 层级 | 方案 | 典型耗时（Apple Silicon） | 支持平台 |
|---|---|---|---|
| **1. 极速字幕** | 纯 Python WBI 签名直拉 B 站官方 / AI 字幕 | **1–2 秒** | macOS / Linux / Windows |
| **2. 离线语音转写** | `ffmpeg` + `whisper-cli`（Metal GPU，`--lang auto` 自动语种） | **约 30 秒** / 10 分钟视频 | macOS / Linux / Windows |
| **3. 离线画面 OCR** | `ffmpeg` 抽帧 + macOS 原生 `Vision` OCR + 连续帧去重 | **约 22 秒** / 5 分钟视频 | **仅 macOS**（暂不支持 Windows / Linux） |

> [!NOTE]
> **平台限制说明**：Tier 1（字幕直拉）与 Tier 2（离线 `whisper.cpp` 语音转写）支持 **macOS / Windows / Linux**；**Tier 3（无配音图文视频画面 OCR）依赖 Apple 原生 `Vision.framework`，目前暂不支持 Windows 和 Linux**。在 Windows / Linux 上使用默认 `--mode auto` 不会报错崩溃，仅跳过画面 OCR 兜底。

---

## 安装

### 1. 安装为 AI Agent 技能（Alma / Claude Code / Codex）

```bash
# 通过 skills.sh / npx skills 安装
npx skills add flydream42/bilibili-video-reader

# 或通过 Alma CLI 安装
alma skill install flydream42/bilibili-video-reader
```

### 2. 安装本地基础依赖（macOS / Apple Silicon）

```bash
brew install ffmpeg whisper-cpp
```

下载多语言 `whisper.cpp` 模型（推荐 `ggml-large-v3-turbo-q5_0.bin`，约 547 MB，原生支持中/英/日等 99 种语言）：

```bash
mkdir -p ~/.cache/whisper
curl -fL -o ~/.cache/whisper/ggml-large-v3-turbo-q5_0.bin \
  "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo-q5_0.bin"
```

> 国内环境也可从 ModelScope 下载同名 `.bin` 模型放进 `~/.cache/whisper/`，或通过环境变量 `WHISPER_MODEL=/path/to/model.bin` 指定路径。

### 3. 可选：一次性扫码登录（解锁 1–2 秒字幕极速通道）

B 站获取官方 / AI 字幕接口需要登录态（`SESSDATA`）。运行内置扫码脚本一次即可——同时解析 HTTP `Set-Cookie` 响应头和回调参数，自动保存至 `~/.config/bilibili-video-reader/credential.json`（权限 `600`），**完全不碰 Chrome 钥匙串或其他工具配置**：

```bash
uv run --with qrcode python3 scripts/bili_qr_login.py
```

---

## 用法

```bash
# 自动模式（推荐）：软字幕 → 离线 Whisper GPU 转写 → 无配音视频自动兜底 Vision OCR
python3 scripts/read_bili.py "https://b23.tv/xxxxxxx"
python3 scripts/read_bili.py "BV1xxxxxxxxx"

# 仅拉取标题、简介与热门评论（秒出）
python3 scripts/read_bili.py "BV1xxxxxxxxx" --mode meta --comments 10

# 强制走离线 Whisper 转写（适合外语硬字幕或无软字幕视频）
python3 scripts/read_bili.py "BV1xxxxxxxxx" --mode asr --lang auto

# 强制走 macOS 原生 Vision OCR（适合已知无配音的纯图文/PPT 视频）
python3 scripts/read_bili.py "BV1xxxxxxxxx" --mode ocr --ocr-interval 3

# 多 P 视频指定分 P + 保存到文件
python3 scripts/read_bili.py "BV1xxxxxxxxx" --page 2 --out /tmp/bili.md
```

---

## 实测耗时（Apple Silicon M5）

- **18 分 44 秒 中文视频（带 AI 字幕）**：`2.2 秒`（Tier 1 · WBI 字幕直拉）
- **18 分 44 秒 中文视频（离线语音转写）**：`67 秒`（Tier 2 · `whisper-cli` Metal GPU，`ggml-large-v3-turbo-q5_0.bin`）
- **10 分 05 秒 英文硬字幕科技评测（无软字幕）**：`29.6 秒`（Tier 2 · `--lang auto` 自动识别英文）
- **04 分 45 秒 纯 BGM 画面文字视频（无配音）**：`22 秒`（Tier 3 · `ffmpeg` + macOS 原生 Vision OCR）

---

## 平台说明

- **Tier 1（字幕直拉）** 与 **Tier 2（离线 Whisper 转写）** 跨平台通用（macOS / Linux / Windows）。
- **Tier 3（画面 OCR）** 调用 Apple 原生 `Vision.framework`（源码见 `scripts/vision_ocr.swift`），**目前仅支持 macOS，暂不支持 Windows / Linux**。首次运行 OCR 时自动编译缓存至 `~/.cache/bilibili-video-reader/vision_ocr`（需 macOS 与 Xcode Command Line Tools）；在 Windows / Linux 上运行 `--mode auto` 会自动跳过 OCR 兜底。

## 开源协议

[MIT License](./LICENSE)
