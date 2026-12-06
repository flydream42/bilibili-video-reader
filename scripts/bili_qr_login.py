#!/usr/bin/env python3
"""
Standalone Bilibili Web QR login helper.

Extracts SESSDATA / bili_jct / DedeUserID from BOTH HTTP Set-Cookie headers
(via CookieJar) and the callback URL query string, fetches buvid3/buvid4,
and saves to ~/.config/bilibili-video-reader/credential.json (chmod 600)
without touching browser Keychain or other tools' configuration files.
"""

import glob
import http.cookiejar
import json
import os
import sys
import time
import urllib.parse
import urllib.request

# Optional: reuse qrcode from a uv-installed bilibili-cli venv if not in system Python
for sp in glob.glob(
    os.path.expanduser("~/.local/share/uv/tools/bilibili-cli/lib/python*/site-packages")
):
    if sp not in sys.path:
        sys.path.append(sp)

try:
    import qrcode
except ImportError:
    qrcode = None

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)
CRED_DIR = os.path.expanduser("~/.config/bilibili-video-reader")
CRED_FILE = os.path.join(CRED_DIR, "credential.json")


def render_compact_qr(url: str) -> str:
    """Render a compact terminal QR code using Unicode half-block characters."""
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_L)
    qr.add_data(url)
    qr.make(fit=True)
    matrix = qr.get_matrix()
    size = len(matrix)
    padded = [[False] * (size + 2)]
    for row in matrix:
        padded.append([False] + list(row) + [False])
    padded.append([False] * (size + 2))
    lines = []
    for y in range(0, len(padded), 2):
        top_row = padded[y]
        bot_row = padded[y + 1] if y + 1 < len(padded) else [False] * len(top_row)
        line = []
        for t, b in zip(top_row, bot_row):
            if t and b:
                line.append("█")
            elif t and not b:
                line.append("▀")
            elif not t and b:
                line.append("▄")
            else:
                line.append(" ")
        lines.append("".join(line))
    return "\n".join(lines)


def main():
    cj = http.cookiejar.CookieJar()
    opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
    opener.addheaders = [
        ("User-Agent", UA),
        ("Referer", "https://www.bilibili.com/"),
    ]

    gen_url = (
        "https://passport.bilibili.com/x/passport-login/web/qrcode/generate"
        "?source=main-fe-header"
    )
    with opener.open(gen_url, timeout=15) as r:
        gen = json.loads(r.read().decode("utf-8"))
    if gen.get("code") != 0:
        print("Failed to generate QR code:", gen, file=sys.stderr)
        sys.exit(1)

    qr_url = gen["data"]["url"]
    qr_key = gen["data"]["qrcode_key"]

    if qrcode is not None:
        print("\nScan this QR code with the Bilibili mobile app:\n")
        print(render_compact_qr(qr_url))
    else:
        print("\nPython package `qrcode` is not installed.")
        print("Tip: run `uv run --with qrcode python3 scripts/bili_qr_login.py`")
        print(f"Or open this login URL in a QR generator:\n  {qr_url}")
    print("\nWaiting for scan & confirmation...\n")

    scanned_shown = False
    while True:
        poll_url = (
            "https://passport.bilibili.com/x/passport-login/web/qrcode/poll"
            f"?qrcode_key={urllib.parse.quote(qr_key)}&source=main-fe-header"
        )
        with opener.open(poll_url, timeout=15) as r:
            res = json.loads(r.read().decode("utf-8"))
        data = res.get("data") or {}
        code = data.get("code")

        if code == 86101:
            time.sleep(2)
            continue
        if code == 86090:
            if not scanned_shown:
                print("Scanned! Please confirm login on your phone...")
                scanned_shown = True
            time.sleep(2)
            continue
        if code == 86038:
            print("QR code expired. Please run again.", file=sys.stderr)
            sys.exit(1)
        if code != 0:
            print(f"Unexpected status ({code}): {data.get('message')}", file=sys.stderr)
            sys.exit(1)

        cookies = {c.name: c.value for c in cj}
        cb_url = data.get("url") or ""
        if "?" in cb_url:
            qs = urllib.parse.parse_qs(urllib.parse.urlparse(cb_url).query)
            for k, vals in qs.items():
                if vals and k not in cookies:
                    cookies[k] = vals[0]

        buvid3 = cookies.get("buvid3", "")
        buvid4 = cookies.get("buvid4", "")
        if not buvid3 or not buvid4:
            try:
                with opener.open(
                    "https://api.bilibili.com/x/frontend/finger/spi", timeout=10
                ) as sr:
                    spi = json.loads(sr.read().decode("utf-8"))
                    sd = spi.get("data") or {}
                    buvid3 = buvid3 or sd.get("b_3", "")
                    buvid4 = buvid4 or sd.get("b_4", "")
            except Exception:
                pass

        sessdata = cookies.get("SESSDATA", "")
        bili_jct = cookies.get("bili_jct", "")
        dedeuserid = cookies.get("DedeUserID", "") or cookies.get("dedeuserid", "")
        ac_time_value = data.get("refresh_token", "")

        if not sessdata:
            print("Login callback succeeded but SESSDATA was missing.", file=sys.stderr)
            sys.exit(1)

        os.makedirs(CRED_DIR, exist_ok=True)
        payload = {
            "sessdata": sessdata,
            "bili_jct": bili_jct,
            "ac_time_value": ac_time_value,
            "buvid3": buvid3,
            "buvid4": buvid4,
            "dedeuserid": dedeuserid,
            "saved_at": time.time(),
        }
        with open(CRED_FILE, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2, ensure_ascii=False)
        os.chmod(CRED_FILE, 0o600)

        cookie_hdr = "; ".join(
            f"{k}={v}"
            for k, v in [
                ("SESSDATA", sessdata),
                ("bili_jct", bili_jct),
                ("DedeUserID", dedeuserid),
                ("buvid3", buvid3),
                ("buvid4", buvid4),
            ]
            if v
        )
        req = urllib.request.Request(
            "https://api.bilibili.com/x/web-interface/nav",
            headers={
                "User-Agent": UA,
                "Referer": "https://www.bilibili.com/",
                "Cookie": cookie_hdr,
            },
        )
        with urllib.request.urlopen(req, timeout=10) as nr:
            nav = json.loads(nr.read().decode("utf-8"))
        nd = nav.get("data") or {}
        if nd.get("isLogin"):
            print(f"Login succeeded: {nd.get('uname')} (UID: {nd.get('mid')})")
            print(f"Saved credentials to {CRED_FILE}")
        else:
            print(f"Credentials saved to {CRED_FILE}, but nav check did not confirm login.")
        return


if __name__ == "__main__":
    main()
