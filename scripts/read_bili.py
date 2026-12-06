#!/usr/bin/env python3
"""
Read Bilibili (B站) video content via a 3-tier local-first pipeline:
1. Fast path (~1-2s): Fetch official / AI subtitles using pure-Python WBI API
   (with optional `bili` CLI fallback) when local credentials exist.
2. Offline ASR (~1 min per 18 min on Apple Silicon): Download lowest-bitrate
   DASH audio -> ffmpeg 16kHz mono WAV -> local whisper-cli (`--lang auto`).
3. Silent / BGM-only OCR fallback (macOS): Download ~720p video stream ->
   ffmpeg sampled frames -> native macOS Vision OCR (auto-compiled on first use)
   with consecutive-frame deduplication.

Zero cloud upload, zero external Python dependencies, automatic /tmp cleanup.
"""

import argparse
import difflib
import glob
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
import zlib
from datetime import datetime, timedelta, timezone

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

CRED_CANDIDATES = [
    os.path.expanduser("~/.config/bilibili-video-reader/credential.json"),
    os.path.expanduser("~/.bilibili-cli/credential.json"),
]

MODEL_SEARCH_DIRS = [
    os.path.expanduser("~/.cache/whisper"),
    os.path.expanduser("~/Library/Application Support/alma/whisper_models"),
    os.path.expanduser("~/.local/share/whisper"),
]

# Standard Bilibili WBI mixin key permutation table
MIXIN_KEY_ENC_TAB = [
    46, 47, 18, 2, 53, 8, 23, 32, 15, 50, 10, 31, 58, 3, 45, 35,
    27, 43, 5, 49, 33, 9, 42, 19, 29, 28, 14, 39, 12, 38, 41, 13,
    37, 48, 7, 16, 24, 55, 40, 61, 26, 17, 0, 1, 60, 51, 30, 4,
    22, 25, 54, 21, 56, 59, 6, 63, 57, 62, 11, 36, 20, 34, 44, 52,
]


def resolve_input(raw: str):
    """Extract (bvid, optional_page) from b23.tv short link, full URL, or bare BV ID."""
    raw = raw.strip()
    m = re.search(r"(BV[0-9A-Za-z]{10})", raw)
    page_from_url = None
    if m and "b23.tv" not in raw:
        pm = re.search(r"[?&]p=(\d+)", raw)
        if pm:
            page_from_url = int(pm.group(1))
        return m.group(1), page_from_url

    url = raw if raw.startswith("http") else f"https://{raw}"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=15) as resp:
        final_url = resp.geturl()
    m = re.search(r"(BV[0-9A-Za-z]{10})", final_url)
    if not m:
        raise ValueError(f"Could not extract BV id from resolved URL: {final_url}")
    pm = re.search(r"[?&]p=(\d+)", final_url)
    if pm:
        page_from_url = int(pm.group(1))
    return m.group(1), page_from_url


def load_cookie_header() -> str:
    """Load Bilibili Cookie header from BILI_COOKIE env or saved credential JSON."""
    env_cookie = os.environ.get("BILI_COOKIE", "").strip()
    if env_cookie:
        return env_cookie
    for cred_file in CRED_CANDIDATES:
        if not os.path.isfile(cred_file):
            continue
        try:
            data = json.load(open(cred_file, "r", encoding="utf-8"))
            parts = []
            for key, ck in [
                ("sessdata", "SESSDATA"),
                ("bili_jct", "bili_jct"),
                ("buvid3", "buvid3"),
                ("buvid4", "buvid4"),
                ("dedeuserid", "DedeUserID"),
            ]:
                val = data.get(key) or data.get(ck)
                if val:
                    parts.append(f"{ck}={val}")
            if parts:
                return "; ".join(parts)
        except Exception:
            continue
    return ""


def http_json(url: str, referer: str = "https://www.bilibili.com/", cookie: str = ""):
    hdrs = {"User-Agent": UA, "Referer": referer}
    if cookie:
        hdrs["Cookie"] = cookie
    req = urllib.request.Request(url, headers=hdrs)
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def fetch_meta(bvid: str, page: int, cookie: str):
    data = http_json(f"https://api.bilibili.com/x/web-interface/view?bvid={bvid}", cookie=cookie)
    if data.get("code") != 0:
        raise RuntimeError(f"Bilibili view API error: {data}")
    d = data["data"]
    pages = d.get("pages") or []
    idx = max(0, min(page - 1, len(pages) - 1)) if pages else 0
    cid = pages[idx]["cid"] if pages else d.get("cid")
    part_title = pages[idx].get("part", "") if pages else ""
    duration = pages[idx].get("duration", d.get("duration", 0)) if pages else d.get("duration", 0)
    pub_ts = d.get("pubdate", 0)
    pub_str = (
        datetime.fromtimestamp(pub_ts, tz=timezone(timedelta(hours=8))).strftime("%Y-%m-%d %H:%M")
        if pub_ts
        else ""
    )
    return {
        "bvid": bvid,
        "aid": d.get("aid"),
        "cid": cid,
        "page": idx + 1,
        "total_pages": len(pages) or 1,
        "part_title": part_title,
        "title": d.get("title", ""),
        "owner": (d.get("owner") or {}).get("name", ""),
        "pubdate": pub_str,
        "duration": duration,
        "stat": d.get("stat") or {},
        "desc": (d.get("desc") or "").strip(),
    }


def fetch_comments(aid: int, bvid: str, limit: int, cookie: str):
    if limit <= 0:
        return []
    try:
        rd = http_json(
            f"https://api.bilibili.com/x/v2/reply?type=1&oid={aid}&sort=2&ps={limit}",
            referer=f"https://www.bilibili.com/video/{bvid}",
            cookie=cookie,
        )
        replies = (rd.get("data") or {}).get("replies") or []
        out = []
        for rep in replies[:limit]:
            u = (rep.get("member") or {}).get("uname", "")
            like = rep.get("like", 0)
            msg = ((rep.get("content") or {}).get("message") or "").replace("\n", " ").strip()
            out.append(f"[{like}赞] {u}: {msg[:240]}")
        return out
    except Exception:
        return []


def fetch_danmaku(cid: int, bvid: str, sample_count: int):
    if sample_count <= 0:
        return []
    try:
        req = urllib.request.Request(
            f"https://api.bilibili.com/x/v1/dm/list.so?oid={cid}",
            headers={"User-Agent": UA, "Referer": f"https://www.bilibili.com/video/{bvid}"},
        )
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw = resp.read()
        try:
            xml_bytes = zlib.decompress(raw, -zlib.MAX_WBITS)
        except Exception:
            xml_bytes = raw
        root = ET.fromstring(xml_bytes.decode("utf-8", errors="ignore"))
        dms = []
        for el in root.findall("d"):
            p = (el.attrib.get("p") or "").split(",")
            t = float(p[0]) if p and p[0] else 0.0
            txt = (el.text or "").strip()
            if txt:
                dms.append((t, txt))
        dms.sort(key=lambda x: x[0])
        if not dms:
            return []
        step = max(1, len(dms) // sample_count)
        out = []
        for t, txt in dms[::step][:sample_count]:
            mm, ss = divmod(int(t), 60)
            out.append(f"[{mm:02d}:{ss:02d}] {txt}")
        return out
    except Exception:
        return []


def _sign_wbi(params: dict, cookie: str) -> str:
    """Sign query parameters using Bilibili's WBI keys from /x/web-interface/nav."""
    nav = http_json("https://api.bilibili.com/x/web-interface/nav", cookie=cookie)
    wbi = (nav.get("data") or {}).get("wbi_img") or {}
    img_key = os.path.splitext(os.path.basename(wbi.get("img_url", "")))[0]
    sub_key = os.path.splitext(os.path.basename(wbi.get("sub_url", "")))[0]
    raw_key = img_key + sub_key
    mixin_key = "".join(raw_key[i] for i in MIXIN_KEY_ENC_TAB if i < len(raw_key))[:32]

    signed = dict(params)
    signed["wts"] = str(int(time.time()))
    filtered = {}
    for k in sorted(signed.keys()):
        v = re.sub(r"[!'()*]", "", str(signed[k]))
        filtered[k] = v
    query = urllib.parse.urlencode(filtered)
    w_rid = hashlib.md5((query + mixin_key).encode("utf-8")).hexdigest()
    return f"{query}&w_rid={w_rid}"


def try_wbi_subtitle(aid: int, cid: int, bvid: str, cookie: str):
    """Fetch official or AI subtitle directly via Bilibili WBI player API (zero deps)."""
    if not cookie or "SESSDATA=" not in cookie:
        return None
    try:
        qs = _sign_wbi({"aid": aid, "cid": cid}, cookie)
        data = http_json(
            f"https://api.bilibili.com/x/player/wbi/v2?{qs}",
            referer=f"https://www.bilibili.com/video/{bvid}",
            cookie=cookie,
        )
        subs = ((data.get("data") or {}).get("subtitle") or {}).get("subtitles") or []
        if not subs:
            return None
        # Prefer human Chinese/English subtitles over AI subtitles when both exist
        subs.sort(key=lambda s: (1 if str(s.get("lan", "")).startswith("ai-") else 0))
        sub_url = subs[0].get("subtitle_url") or ""
        if not sub_url:
            return None
        if sub_url.startswith("//"):
            sub_url = "https:" + sub_url
        body = http_json(sub_url, referer=f"https://www.bilibili.com/video/{bvid}").get("body") or []
        text = "\n".join(
            (item.get("content") or "").strip()
            for item in body
            if isinstance(item, dict) and (item.get("content") or "").strip()
        ).strip()
        return text if len(text) > 20 else None
    except Exception:
        return None


def try_bili_cli_subtitle(bvid: str, page: int):
    """Optional fallback to `bili` CLI if installed and credential file exists."""
    if not any(os.path.isfile(p) for p in CRED_CANDIDATES):
        return None
    bili_bin = shutil.which("bili")
    if not bili_bin:
        return None
    cmd = [bili_bin, "video", bvid, "--subtitle", "--json"]
    if page > 1:
        cmd.extend(["--page", str(page)])
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=25)
        if res.returncode != 0 or not res.stdout.strip():
            return None
        payload = json.loads(res.stdout)
        if not payload.get("ok"):
            return None
        sub = (payload.get("data") or {}).get("subtitle")
        if isinstance(sub, dict):
            if not sub.get("available", True):
                return None
            txt = (sub.get("text") or "").strip()
            if len(txt) > 20:
                return txt
            items = sub.get("items") or []
            joined = "\n".join(
                (it.get("content") or it.get("text") or "").strip()
                for it in items
                if isinstance(it, dict) and (it.get("content") or it.get("text"))
            ).strip()
            return joined if len(joined) > 20 else None
        if isinstance(sub, str) and len(sub.strip()) > 20:
            return sub.strip()
        return None
    except Exception:
        return None


def find_whisper_model(explicit_path: str = "") -> str:
    """Locate a whisper.cpp ggml .bin model from flag, env vars, or standard cache dirs."""
    for p in [
        explicit_path,
        os.environ.get("WHISPER_MODEL", ""),
        os.environ.get("ALMA_WHISPER_MODEL", ""),
    ]:
        if p and os.path.isfile(os.path.expanduser(p)):
            return os.path.expanduser(p)

    found = []
    for d in MODEL_SEARCH_DIRS:
        if os.path.isdir(d):
            found.extend(glob.glob(os.path.join(d, "*.bin")))
    if not found:
        raise FileNotFoundError(
            "No whisper.cpp ggml .bin model found. Download ggml-large-v3-turbo-q5_0.bin "
            "into ~/.cache/whisper/ or pass --model / set WHISPER_MODEL."
        )
    # Prefer large-v3-turbo models when multiple exist
    found.sort(key=lambda p: (0 if "large-v3-turbo" in os.path.basename(p) else 1, os.path.basename(p)))
    return found[0]


def transcribe_offline(
    bvid: str, cid: int, title: str, cookie: str, lang: str, extra_prompt: str, srt: bool, model_arg: str
):
    whisper_bin = shutil.which("whisper-cli")
    ffmpeg_bin = shutil.which("ffmpeg")
    if not whisper_bin:
        raise RuntimeError("whisper-cli not found in PATH (macOS: `brew install whisper-cpp`)")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg not found in PATH (macOS: `brew install ffmpeg`)")
    model_path = find_whisper_model(model_arg)

    play = http_json(
        f"https://api.bilibili.com/x/player/playurl?bvid={bvid}&cid={cid}&qn=16&fnval=16",
        referer=f"https://www.bilibili.com/video/{bvid}",
        cookie=cookie,
    )
    if play.get("code") != 0:
        raise RuntimeError(f"playurl API failed: {play}")
    audios = ((play.get("data") or {}).get("dash") or {}).get("audio") or []
    if not audios:
        raise RuntimeError("No DASH audio stream available for this video")
    audios.sort(key=lambda x: x.get("bandwidth", 0))
    audio_url = audios[0]["baseUrl"]

    work = tempfile.mkdtemp(prefix="bili-reader-asr-")
    try:
        m4s = os.path.join(work, "audio.m4s")
        wav = os.path.join(work, "audio.wav")
        out_base = os.path.join(work, "transcript")

        hdrs = {"User-Agent": UA, "Referer": f"https://www.bilibili.com/video/{bvid}"}
        if cookie:
            hdrs["Cookie"] = cookie
        req = urllib.request.Request(audio_url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=90) as resp, open(m4s, "wb") as f:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                f.write(chunk)

        subprocess.run(
            [ffmpeg_bin, "-v", "error", "-y", "-i", m4s, "-vn", "-ac", "1", "-ar", "16000", wav],
            check=True,
        )

        wcmd = [whisper_bin, "-m", model_path, "-l", lang, "-of", out_base]
        if extra_prompt.strip():
            wcmd.extend(["--prompt", extra_prompt.strip()])
        elif lang == "zh":
            wcmd.extend(["--prompt", f"以下是普通话简体中文视频解说，标题为：{title}。"])
        wcmd.append("-osrt" if srt else "-otxt")
        wcmd.append(wav)
        res = subprocess.run(wcmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"whisper-cli failed ({res.returncode}): {res.stderr[-400:]}")

        ext = ".srt" if srt else ".txt"
        with open(out_base + ext, "r", encoding="utf-8", errors="ignore") as f:
            return f.read().strip()
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _has_meaningful_speech(text: str, duration: int) -> bool:
    if not text:
        return False
    cleaned = re.sub(r"\d{2}:\d{2}:\d{2},\d{3}\s*-->\s*\d{2}:\d{2}:\d{2},\d{3}", " ", text)
    cleaned = re.sub(r"[\[\(（【][^\]\)）】]{1,20}[\]\)）】]", " ", cleaned)
    cleaned = re.sub(r"[♪♫\s\W_]+", "", cleaned)
    min_chars = 30 if duration >= 30 else 8
    return len(cleaned) >= min_chars


def ensure_vision_ocr_bin() -> str:
    """Compile vision_ocr.swift once into ~/.cache/bilibili-video-reader/vision_ocr on macOS."""
    if sys.platform != "darwin":
        raise RuntimeError("Native Vision OCR is only supported on macOS.")
    swift_src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "vision_ocr.swift")
    if not os.path.isfile(swift_src):
        raise FileNotFoundError(f"Missing vision_ocr.swift at {swift_src}")

    cache_dir = os.path.expanduser("~/.cache/bilibili-video-reader")
    os.makedirs(cache_dir, exist_ok=True)
    bin_path = os.path.join(cache_dir, "vision_ocr")

    needs_build = (
        not os.path.isfile(bin_path)
        or not os.access(bin_path, os.X_OK)
        or os.path.getmtime(swift_src) > os.path.getmtime(bin_path)
    )
    if needs_build:
        swiftc = shutil.which("swiftc")
        if not swiftc:
            raise RuntimeError("swiftc not found (install Xcode Command Line Tools: `xcode-select --install`)")
        subprocess.run([swiftc, "-O", swift_src, "-o", bin_path], check=True)
    return bin_path


def ocr_video_offline(bvid: str, cid: int, cookie: str, interval: int = 3):
    ffmpeg_bin = shutil.which("ffmpeg")
    if not ffmpeg_bin:
        raise RuntimeError("ffmpeg not found in PATH")
    ocr_bin = ensure_vision_ocr_bin()

    play = http_json(
        f"https://api.bilibili.com/x/player/playurl?bvid={bvid}&cid={cid}&qn=64&fnval=16",
        referer=f"https://www.bilibili.com/video/{bvid}",
        cookie=cookie,
    )
    if play.get("code") != 0:
        raise RuntimeError(f"playurl API failed: {play}")
    videos = ((play.get("data") or {}).get("dash") or {}).get("video") or []
    if not videos:
        raise RuntimeError("No DASH video stream available for OCR")
    videos.sort(key=lambda x: (abs((x.get("height") or 0) - 720), x.get("bandwidth") or 0))
    video_url = videos[0]["baseUrl"]

    interval = max(1, int(interval))
    work = tempfile.mkdtemp(prefix="bili-reader-ocr-")
    try:
        m4s = os.path.join(work, "video.m4s")
        frames_dir = os.path.join(work, "frames")
        os.makedirs(frames_dir, exist_ok=True)

        hdrs = {"User-Agent": UA, "Referer": f"https://www.bilibili.com/video/{bvid}"}
        if cookie:
            hdrs["Cookie"] = cookie
        req = urllib.request.Request(video_url, headers=hdrs)
        with urllib.request.urlopen(req, timeout=90) as resp, open(m4s, "wb") as f:
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                f.write(chunk)

        subprocess.run(
            [
                ffmpeg_bin, "-v", "error", "-y", "-i", m4s,
                "-vf", f"fps=1/{interval}", "-q:v", "3",
                os.path.join(frames_dir, "f_%04d.jpg"),
            ],
            check=True,
        )

        res = subprocess.run([ocr_bin, frames_dir], capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(f"vision_ocr failed ({res.returncode}): {res.stderr[-400:]}")

        prev_text = ""
        out_lines = []
        for idx, raw in enumerate(res.stdout.splitlines()):
            raw = raw.strip()
            if not raw:
                continue
            try:
                obj = json.loads(raw)
            except Exception:
                continue
            flines = [l.strip() for l in (obj.get("lines") or []) if l.strip()]
            txt = " ".join(flines)
            if not txt:
                continue
            if prev_text and difflib.SequenceMatcher(None, prev_text, txt).ratio() > 0.85:
                continue
            prev_text = txt
            mm, ss = divmod(idx * interval, 60)
            out_lines.append(f"[{mm:02d}:{ss:02d}] " + " | ".join(flines))
        return "\n".join(out_lines).strip()
    finally:
        shutil.rmtree(work, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser(
        description="Read Bilibili videos via subtitles, local whisper-cli, or macOS Vision OCR."
    )
    ap.add_argument("target", help="Bilibili URL, b23.tv short link, or BV id")
    ap.add_argument("--page", "-p", type=int, default=0, help="Part number for multi-part videos (1-indexed)")
    ap.add_argument("--mode", choices=["auto", "subtitle", "asr", "ocr", "meta"], default="auto")
    ap.add_argument("--lang", default="auto", help="Whisper language code (default: auto)")
    ap.add_argument("--model", default="", help="Path to whisper.cpp ggml .bin model")
    ap.add_argument("--prompt", default="", help="Optional initial prompt for whisper-cli")
    ap.add_argument("--srt", action="store_true", help="Output timestamped SRT when running offline ASR")
    ap.add_argument("--ocr-interval", type=int, default=3, help="Frame sampling interval in seconds for OCR (default: 3)")
    ap.add_argument("--comments", type=int, default=0, help="Number of top comments to include (default: 0; opt-in)")
    ap.add_argument("--danmaku", type=int, default=0, help="Number of sampled danmaku lines to include (0 to skip)")
    ap.add_argument("--out", default="", help="Optional path to save full markdown output")
    args = ap.parse_args()

    bvid, url_page = resolve_input(args.target)
    page = args.page if args.page > 0 else (url_page or 1)
    cookie = load_cookie_header()
    meta = fetch_meta(bvid, page, cookie)

    mm, ss = divmod(int(meta["duration"] or 0), 60)
    st = meta["stat"]
    lines = [
        f"# {meta['title']}",
        f"- **BV**: `{meta['bvid']}` (P{meta['page']}/{meta['total_pages']}"
        + (f" · {meta['part_title']}" if meta["total_pages"] > 1 and meta["part_title"] else "")
        + ")",
        f"- **UP 主**: {meta['owner']} | **发布**: {meta['pubdate']} | **时长**: {mm:02d}:{ss:02d}",
        f"- **数据**: 播放 {st.get('view', 0)} · 点赞 {st.get('like', 0)} · 投币 {st.get('coin', 0)} · 收藏 {st.get('favorite', 0)} · 评论 {st.get('reply', 0)}",
    ]
    if meta["desc"]:
        lines.append(f"- **简介**: {meta['desc']}")

    transcript = None
    source = "none"

    if args.mode in ("auto", "subtitle"):
        sub = try_wbi_subtitle(meta["aid"], meta["cid"], bvid, cookie)
        if sub:
            transcript = sub
            source = "bilibili-subtitle (WBI)"
        else:
            sub = try_bili_cli_subtitle(bvid, page)
            if sub:
                transcript = sub
                source = "bilibili-subtitle (bili CLI)"
            elif args.mode == "subtitle":
                source = "subtitle-unavailable (login required or no subtitle)"

    if transcript is None and args.mode == "ocr":
        transcript = ocr_video_offline(bvid, meta["cid"], cookie, interval=args.ocr_interval)
        source = f"local-vision-ocr (every {args.ocr_interval}s)"

    if transcript is None and args.mode in ("auto", "asr"):
        asr_err = None
        try:
            asr_text = transcribe_offline(
                bvid, meta["cid"], meta["title"], cookie, args.lang, args.prompt, args.srt, args.model
            )
        except Exception as e:
            asr_text = ""
            asr_err = e

        if args.mode == "auto" and not _has_meaningful_speech(asr_text, int(meta["duration"] or 0)):
            if sys.platform == "darwin":
                transcript = ocr_video_offline(bvid, meta["cid"], cookie, interval=args.ocr_interval)
                source = f"local-vision-ocr (auto-fallback: no speech, every {args.ocr_interval}s)"
            else:
                if asr_err is not None:
                    raise asr_err
                transcript = asr_text
                source = "local-whisper-cli (no speech detected; Vision OCR requires macOS)"
        else:
            if asr_err is not None:
                raise asr_err
            transcript = asr_text
            source = "local-whisper-cli"

    lines.append(f"- **正文来源**: {source}")

    if args.comments > 0:
        cmts = fetch_comments(meta["aid"], bvid, args.comments, cookie)
        if cmts:
            lines.append("\n## 热门评论")
            lines.extend(f"- {c}" for c in cmts)

    if args.danmaku > 0:
        dms = fetch_danmaku(meta["cid"], bvid, args.danmaku)
        if dms:
            lines.append("\n## 抽样弹幕")
            lines.extend(f"- {d}" for d in dms)

    if transcript:
        lines.append("\n## 完整文字稿")
        lines.append(transcript)

    output = "\n".join(lines) + "\n"
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(output)
        print(f"SAVED: {args.out} ({len(output)} chars, source={source})")
    else:
        print(output)


if __name__ == "__main__":
    main()
