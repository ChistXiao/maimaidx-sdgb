#!/usr/bin/env python3
"""PowerOn machine-info query — local proxy + small browser UI.

This public copy contains no real chip IDs, endpoint addresses, keys or store data.
All deployment-specific values must be supplied through `.env` (ignored by git).
"""
from __future__ import annotations

import json
import os
import random
import re
import sys
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

import requests
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad

ROOT = Path(__file__).resolve().parent
HOST = "127.0.0.1"
PORT = int(os.environ.get("POWERON_PORT", "18787"))


def _load_dotenv() -> None:
    """Minimal .env loader: KEY=VALUE lines, '#' comments. Never overrides real env."""
    fp = ROOT / ".env"
    if not fp.exists():
        return
    for line in fp.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip().strip('"').strip("'")
        os.environ.setdefault(k.strip(), v)


_load_dotenv()


class ConfigError(RuntimeError):
    pass


def _cfg(name: str, example_marker: str = "change_me") -> str:
    v = (os.environ.get(name) or "").strip()
    if not v or example_marker in v:
        raise ConfigError(f"缺少配置 {name}，请在 .env 中填写")
    return v


def _aes_cbc_encrypt(plaintext: str) -> bytes:
    """32 zero bytes + query string, PKCS#7 pad, AES-CBC."""
    key = bytes.fromhex(_cfg("POWERON_AUTH_KEY_HEX"))
    iv = bytes.fromhex(_cfg("POWERON_AUTH_IV_HEX"))
    raw = bytes(32) + plaintext.encode("utf-8")
    return AES.new(key, AES.MODE_CBC, iv).encrypt(pad(raw, 16))


def _aes_cbc_decrypt(data: bytes) -> str:
    key = bytes.fromhex(_cfg("POWERON_AUTH_KEY_HEX"))
    iv = bytes.fromhex(_cfg("POWERON_AUTH_IV_HEX"))
    raw = unpad(AES.new(key, AES.MODE_CBC, iv).decrypt(data), 16)
    text = raw.decode("utf-8", "replace")
    i = text.find("result=")
    if i < 0:
        raise ValueError("PowerOn response has no result field")
    return text[i:].strip("\x00 \r\n\t")


def _parse_form(text: str) -> dict[str, str]:
    fields: dict[str, str] = {}
    for part in text.split("&"):
        if "=" in part:
            k, v = part.split("=", 1)
            fields[k] = unquote(v)   # unquote, not unquote_plus: preserve +0800
    return fields


def _derive(fields: dict[str, str]) -> dict[str, object]:
    out: dict[str, object] = {}
    raw_place = fields.get("place_id", "")
    try:
        out["placeId"] = int(raw_place, 16)   # place_id is hex, e.g. 000a -> 10
    except ValueError:
        out["placeId"] = None
    out["placeIdRaw"] = raw_place
    out["placeName"] = fields.get("name", "")
    out["nickname"] = fields.get("nickname", "")
    try:
        out["regionId"] = int(fields.get("region0", ""))
    except ValueError:
        out["regionId"] = fields.get("region0", "")
    out["regionName"] = fields.get("region_name0", "")
    out["country"] = fields.get("country", "")
    out["setting"] = fields.get("setting", "")
    out["resVer"] = fields.get("res_ver", "")
    out["token"] = fields.get("token", "")
    out["uri1"] = fields.get("uri1", "")
    out["uri2"] = fields.get("uri2", "")
    out["utcTime"] = fields.get("utc_time", "")
    tz = fields.get("client_timezone", "") or "+0800"
    out["clientTimezone"] = tz
    m = re.fullmatch(r"([+-])(\d{2})(\d{2})", tz)
    sign, tzh, tzm = 1, 0, 0
    if m:
        sign = 1 if m.group(1) == "+" else -1
        tzh, tzm = int(m.group(2)), int(m.group(3))
    try:
        dt = datetime.strptime(out["utcTime"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        local = dt.astimezone(timezone(sign * timedelta(hours=tzh, minutes=tzm)))
        out["gameDay"] = local.strftime("%Y-%m-%d")
        out["authDateTime"] = int(dt.timestamp())
    except (ValueError, TypeError):
        out["gameDay"] = ""
        out["authDateTime"] = None
    out["fetchedAt"] = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
    return out


def poweron(client_id: str, title_ver: str = "1.60") -> dict[str, object]:
    """Send one PowerOn request. All sensitive values come from environment/.env."""
    url = _cfg("POWERON_URL", "example.invalid")
    title_id = _cfg("POWERON_TITLE_ID", "YOUR_TITLE_ID")
    ua = (os.environ.get("POWERON_USER_AGENT") or f"{title_id};Windows/Lite").strip()
    token = str(random.SystemRandom().randint(100000000, 999999999))
    plain = f"title_id={title_id}&title_ver={title_ver}&client_id={client_id}&token={token}"
    ciphertext = _aes_cbc_encrypt(plain)
    r = requests.post(url, data=ciphertext, timeout=15,
                      headers={"User-Agent": ua, "Content-Type": "application/x-www-form-urlencoded"})
    if r.status_code != 200:
        raise RuntimeError(f"PowerOn HTTP {r.status_code}")
    text = _aes_cbc_decrypt(r.content)
    fields = _parse_form(text)
    result = fields.get("result", "")
    out: dict[str, object] = {
        "ok": result == "1",
        "clientId": client_id,
        "titleVer": title_ver,
        "result": result,
        "fields": fields,
    }
    out.update(_derive(fields))
    if result != "1":
        out["error"] = f"PowerOn result={result}（请检查 title_ver/端点配置）"
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "PowerOnTool/1.0"

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, code: int, obj: object) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def do_GET(self) -> None:  # noqa: N802
        u = urlparse(self.path)
        if u.path in ("/", "/poweron.html"):
            try:
                self._send(200, (ROOT / "poweron.html").read_bytes(), "text/html; charset=utf-8")
            except FileNotFoundError:
                self._send(404, b"poweron.html not found", "text/plain; charset=utf-8")
        elif u.path == "/api/poweron":
            q = parse_qs(u.query)
            chip = q.get("client_id", [""])[0].strip().upper().replace("-", "").replace(" ", "")
            ver = (q.get("title_ver", ["1.60"])[0].strip() or "1.60")
            if not re.fullmatch(r"[A-Z0-9]{11}", chip) or chip == "EXAMPLE0000":
                self._json(400, {"ok": False, "error": "请填写有效的 11 位机台编号"})
                return
            if not re.fullmatch(r"[0-9A-Za-z._-]{1,16}", ver):
                self._json(400, {"ok": False, "error": "bad title_ver"})
                return
            try:
                self._json(200, poweron(chip, ver))
            except ConfigError as e:
                self._json(500, {"ok": False, "error": str(e)})
            except Exception as e:  # noqa: BLE001
                self._json(502, {"ok": False, "error": f"{type(e).__name__}: {e}"})
        elif u.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
        else:
            self._send(404, b"not found", "text/plain; charset=utf-8")

    def log_message(self, fmt: str, *args: object) -> None:
        sys.stderr.write("[%s] %s\n" % (self.address_string(), fmt % args))


def main() -> None:
    print(f"PowerOn tool: http://{HOST}:{PORT}/")
    print("Press Ctrl+C to stop.")
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()


if __name__ == "__main__":
    main()
