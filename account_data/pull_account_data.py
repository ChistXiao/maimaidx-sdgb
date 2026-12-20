#!/usr/bin/env python3
"""Pull read-only account data from a Title server after QR login.

All deployment-specific values (URL, API hash parts, AES key/IV, Aime URL/salt,
chip ID, ...) must be put in `.env`.  No real IDs/keys/addresses are in this file.

Usage:
    python pull_account_data.py --qr "<84-char QR text>" --out data
    python pull_account_data.py --qr-file qr.txt --out data

Only read APIs are called after login. The session is closed with UserLogoutApi.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import zlib
from email.utils import parsedate_to_datetime
from pathlib import Path

import requests
import urllib3
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

urllib3.disable_warnings()
ROOT = Path(__file__).resolve().parent


def _load_dotenv() -> None:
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


def env(name: str, default: str | None = None) -> str:
    v = os.environ.get(name, default)
    if v is None or v == "" or "change_me" in str(v).lower():
        raise RuntimeError(f"missing/invalid config: {name} (put it in .env; see .env.example)")
    return v


def tls_verify() -> bool:
    return os.environ.get("TLS_VERIFY", "0").lower() in ("1", "true", "yes", "on")


def api_hash(name: str) -> str:
    raw = name + env("TITLE_API_PREFIX") + env("TITLE_API_PARAM")
    return hashlib.md5(raw.encode()).hexdigest()


def enc(obj) -> bytes:
    data = json.dumps(obj, separators=(",", ":")).encode("utf-8")
    comp = zlib.compress(data, 6)
    padlen = 16 - len(comp) % 16
    padded = comp + bytes([padlen]) * padlen
    key = env("TITLE_AES_KEY").encode()
    iv = env("TITLE_AES_IV").encode()
    e = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    return e.update(padded) + e.finalize()


def dec(raw: bytes) -> bytes:
    key = env("TITLE_AES_KEY").encode()
    iv = env("TITLE_AES_IV").encode()
    d = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
    out = d.update(raw) + d.finalize()
    out = out[:-out[-1]]
    try:
        return zlib.decompress(out)
    except Exception:
        return zlib.decompress(out[2:-4], -15)


def call(sess: requests.Session, name: str, obj, jsid: str | None = None,
         uid: int | None = None, timeout: int = 30):
    h = api_hash(name)
    headers = {
        "User-Agent": h + "#" + str(uid if uid is not None else env("CHIP_ID")),
        "Mai-Encoding": os.environ.get("MAI_ENCODING", "1.60"),
        "Accept": "*/*", "Accept-Encoding": "", "Charset": "UTF-8",
        "Content-Encoding": "deflate", "Content-Type": "application/json",
    }
    if jsid:
        headers["Cookie"] = "JSESSIONID=" + jsid
    base = env("TITLE_BASE_URL").rstrip("/") + "/"
    r = sess.post(base + h, data=enc(obj), headers=headers, timeout=timeout,
                  verify=tls_verify(), stream=True)
    raw = r.raw.read(decode_content=False)
    try:
        return r.status_code, json.loads(dec(raw)), raw
    except Exception:
        return r.status_code, None, raw


def server_now() -> dt.datetime:
    """Use the Date header of TIME_SYNC_URL to correct the local clock (UTC aware)."""
    try:
        r = requests.get(env("TIME_SYNC_URL"), timeout=10, verify=tls_verify())
        return parsedate_to_datetime(r.headers["Date"]).astimezone(dt.timezone.utc)
    except Exception:
        return dt.datetime.now(dt.timezone.utc)


def aime_exchange(qr: str) -> tuple[str, int]:
    qr = qr.strip()
    if len(qr) != 84 or not re.fullmatch(r"[0-9A-Fa-f]{64}", qr[20:]):
        raise ValueError("QR text must be 84 chars (20 prefix + 64 hex)")
    now = dt.datetime.now(dt.timezone.utc)
    off = (server_now() - now).total_seconds() + 0.3
    tz_off = float(os.environ.get("AIME_TZ_OFFSET_HOURS", "8"))
    ts = (now + dt.timedelta(seconds=off) + dt.timedelta(hours=tz_off)).strftime("%y%m%d%H%M%S")
    chip = env("CHIP_ID")
    key = hashlib.sha256((chip + ts + env("AIME_SALT")).encode()).hexdigest().upper()
    body = {
        "chipID": chip, "openGameID": env("AIME_OPEN_GAME_ID"),
        "titlekey": env("AIME_TITLE_KEY"), "key": key,
        "qrCode": qr[20:], "timestamp": ts,
    }
    r = requests.post(env("AIME_GET_DATA_URL"), data=json.dumps(body, separators=(",", ":")).encode(),
                      headers={"User-Agent": env("AIME_USER_AGENT"), "Content-Type": "application/json"},
                      timeout=20)
    try:
        j = r.json()
    except Exception:
        raise RuntimeError(f"Aime reply HTTP {r.status_code}: {r.text[:200]}")
    if j.get("errorID") != 0:
        raise RuntimeError(f"Aime errorID={j.get('errorID')}")
    return str(j["token"]), int(j["userID"])


def login(sess: requests.Session, uid: int, token: str) -> tuple[str, dict, int]:
    chip = env("CHIP_ID")
    st, pv, _ = call(sess, "GetUserPreviewApi",
                     {"userId": uid, "segaIdAuthKey": "", "token": token, "clientId": chip}, uid=uid)
    if not isinstance(pv, dict) or pv.get("errorId") != 0:
        raise RuntimeError(f"preview failed: {None if pv is None else pv.get('errorId')}")
    if pv.get("isLogin"):
        raise RuntimeError("account is already logged-in elsewhere (isLogin=true); wait or logout first")
    if pv.get("banState") != 0:
        raise RuntimeError(f"banState={pv.get('banState')}")
    login_ts = int(server_now().timestamp())
    req = {"userId": uid, "accessCode": "", "regionId": 0, "placeId": 0, "clientId": chip,
           "dateTime": login_ts - 600, "loginDateTime": login_ts, "isContinue": False,
           "genericFlag": 0, "token": token}
    st, lg, _ = call(sess, "UserLoginApi", req, uid=uid)
    if not isinstance(lg, dict) or lg.get("returnCode") != 1:
        raise RuntimeError(f"login failed: {None if lg is None else lg.get('returnCode')}")
    jsid = sess.cookies.get("JSESSIONID")
    if not jsid:
        raise RuntimeError("login reply is missing JSESSIONID")
    return jsid, lg, login_ts


def make_read_tests(uid: int, token: str, chip: str) -> dict:
    """The same read-only getter set that was verified earlier."""
    tests = {
        "GetGameChargeApi": {"isAll": True},
        "GetGameEventApi": {"type": 0, "isAllEvent": True},
        "GetGameFestaApi": {"placeId": 0},
        "GetGameKaleidxScopeApi": {},
        "GetGameMusicScoreApi": {"musicId": 8, "level": 0, "type": 0},
        "GetGameNgMusicIdApi": {},
        "GetGameRankingApi": {"type": 0},
        "GetGameSettingApi": {"placeId": 0, "clientId": chip},
        "GetGameTournamentInfoApi": {},
        "GetGameWeeklyDataApi": {},
        "GetPlaceCircleDataApi": {"placeId": 0},
        "GetTransferFriendApi": {"userId": uid},
        "GetUserActivityApi": {"userId": uid},
        "GetUserCardApi": {"userId": uid, "nextIndex": 0, "maxCount": 20},
        "GetUserCharacterApi": {"userId": uid},
        "GetUserChargeApi": {"userId": uid},
        "GetUserCircleDataApi": {"userId": uid},
        "GetUserCirclePointDataApi": {"userId": uid, "circleId": 0},
        "GetUserCirclePointRankingApi": {"userId": uid, "circleId": 0},
        "GetUserCourseApi": {"userId": uid, "nextIndex": 0},
        "GetUserDataApi": {"userId": uid},
        "GetUserExtendApi": {"userId": uid},
        "GetUserFestaApi": {"userId": uid},
        "GetUserFriendBonusApi": {"userId": uid},
        "GetUserFriendCheckApi": {"userId1": uid, "userId2": uid},
        "GetUserFriendSeasonRankingApi": {"userId": uid, "nextIndex": 0, "maxCount": 20},
        "GetUserGhostApi": {"userId": uid},
        "GetUserIntimateApi": {"userId": uid},
        "GetUserKaleidxScopeApi": {"userId": uid},
        "GetUserLoginBonusApi": {"userId": uid, "nextIndex": 0, "maxCount": 20},
        "GetUserMapApi": {"userId": uid, "nextIndex": 0, "maxCount": 20},
        "GetUserMissionDataApi": {"userId": uid},
        "GetUserMusicApi": {"userId": uid, "nextIndex": 0, "maxCount": 2000},
        "GetUserOptionApi": {"userId": uid},
        "GetUserPortraitApi": {"userId": uid},
        "GetUserPreviewApi": {"userId": uid, "segaIdAuthKey": "", "token": token, "clientId": chip},
        "GetUserRatingApi": {"userId": uid},
        "GetUserRecommendRateMusicApi": {"userId": uid},
        "GetUserRecommendSelectMusicApi": {"userId": uid},
        "GetUserRegionApi": {"userId": uid},
        "GetUserRivalDataApi": {"userId": uid, "rivalId": 0},
        "GetUserRivalMusicApi": {"userId": uid, "rivalId": 0, "nextIndex": 0, "userRivalMusicLevelList": []},
        "GetUserScoreRankingApi": {"userId": uid, "competitionId": 0},
        "GetUserShopStockApi": {"userId": uid, "shopItemIdList": []},
        "Ping": {},
    }
    return tests


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", s)[:80]


def pull(uid: int, sess: requests.Session, jsid: str, token: str, login_ts: int, outdir: Path) -> None:
    outdir.mkdir(parents=True, exist_ok=True)
    results: list[dict] = []
    cache: dict[str, object] = {}
    summary = {"started_at": dt.datetime.now().isoformat(timespec="seconds"),
               "userId": uid, "calls": []}

    def rec(api: str, payload: dict, note: str = "", suffix: str = ""):
        try:
            st, j, raw = call(sess, api, payload, jsid=jsid, uid=uid)
        except Exception as e:
            print(f"{api:34} EXC {type(e).__name__}: {e}")
            results.append({"api": api, "note": note, "http": None, "json": False, "error": str(e)})
            return None
        fn = _slug(api + (("__" + suffix) if suffix else ""))
        if isinstance(j, dict):
            (outdir / (fn + ".json")).write_text(json.dumps(j, ensure_ascii=False), encoding="utf-8")
            row = {"api": api, "note": note, "http": st, "json": True,
                   "errorId": j.get("errorId"), "keys": list(j.keys())[:12],
                   "bytes": len(raw), "file": fn + ".json"}
        else:
            (outdir / (fn + ".bin")).write_bytes(raw)
            row = {"api": api, "note": note, "http": st, "json": False,
                   "bytes": len(raw), "file": fn + ".bin"}
        results.append(row)
        print(f"{api:34} http={st:3} json={row['json']} bytes={row['bytes']:7} {note}" +
              (f" err={row['errorId']}" if row.get("errorId") is not None else ""))
        return j

    try:
        # get userData first so GetUserNewItemListApi can use it
        ud = rec("GetUserDataApi", {"userId": uid}, suffix="core")
        u = (ud or {}).get("userData") if isinstance(ud, dict) else None
        if isinstance(u, dict):
            # optional: new-item check after gameplay; can fail when not after a play
            rec("GetUserNewItemApi", {"userId": uid, "version": 1060001, "userPlaylogList": []}, suffix="core")
            rec("GetUserNewItemListApi", {"userId": uid, "version": 1060001, "userData": u,
                                          "userPlaylogList": []}, suffix="core")

        tests = make_read_tests(uid, token, env("CHIP_ID"))
        for api in sorted(tests):
            if api == "GetUserDataApi":
                continue
            rec(api, tests[api])

        # item families
        item_kinds = ["Plate", "Title", "Icon", "Present", "Music", "MusicMas", "MusicRem",
                      "MusicSrg", "Character", "Partner", "Frame", "Ticket", "Mile",
                      "IntimateItem", "KaleidxScopeKey"]
        for k in range(1, 16):
            rec("GetUserItemApi", {"userId": uid, "nextIndex": k * 10000000000, "maxCount": 100},
                note=item_kinds[k - 1], suffix=item_kinds[k - 1])
        for kind in [1, 2, 3, 10, 11]:
            rec("GetUserFavoriteApi", {"userId": uid, "itemKind": kind}, note=f"itemKind={kind}", suffix=str(kind))
        for kind in [0, 1, 2, 3, 4, 5]:
            rec("GetUserFavoriteItemApi", {"userId": uid, "kind": kind, "nextIndex": 0, "maxCount": 20,
                                           "isAllFavoriteItem": True}, note=f"kind={kind}", suffix=str(kind))
    finally:
        # best-effort logout
        try:
            req = {"userId": uid, "accessCode": "", "regionId": 0, "placeId": 0, "clientId": env("CHIP_ID"),
                   "loginDateTime": login_ts, "type": 1, "token": token}
            st, o, _ = call(sess, "UserLogoutApi", req, jsid=jsid, uid=uid)
            print("UserLogoutApi", st, o)
            summary["logout"] = {"http": st, "response": o}
        except Exception as e:
            print("logout error", e)
        summary["finished_at"] = dt.datetime.now().isoformat(timespec="seconds")
        summary["calls"] = results
        (outdir / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1), encoding="utf-8")
        print("saved", len(results), "calls ->", outdir)


def main() -> int:
    ap = argparse.ArgumentParser(description="Pull read-only account data via QR login")
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--qr", help="84-char QR text")
    g.add_argument("--qr-file", help="file containing the QR text")
    ap.add_argument("--out", help="output dir (default: data/<timestamp>)")
    args = ap.parse_args()
    qr = args.qr if args.qr else Path(args.qr_file).read_text(encoding="utf-8").strip()
    outdir = Path(args.out) if args.out else ROOT / "data" / time.strftime("%Y%m%d_%H%M%S")
    sess = requests.Session()
    token, uid = aime_exchange(qr)
    print("Aime OK, userId", uid)
    jsid, lg, login_ts = login(sess, uid, token)
    print("login OK, loginId", lg.get("loginId"), "lastLoginDate", lg.get("lastLoginDate"))
    pull(uid, sess, jsid, token, login_ts, outdir)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as e:
        print("ERROR:", type(e).__name__, e, file=sys.stderr)
        sys.exit(1)
