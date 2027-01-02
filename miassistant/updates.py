import base64
import json
import re
import sys
import urllib.parse

import pyaes
import requests

from miassistant.ui import error, fail, message, warning


HTTP_TIMEOUT = (10, 30)
_account_auth = None


def get_account_auth(device):
    global _account_auth
    if _account_auth is not None:
        return _account_auth

    try:
        import migate
    except ImportError:
        error("Xiaomi account login needs the migate package.")
        message("Install it with: pip install migate")
        return None

    if device.endswith("_global"):
        sid = "miuiota_intl"
        endpoint = "https://update.intl.miui.com/updates/miotaV3.php"
    else:
        sid = "miuiromota"
        endpoint = "https://update.miui.com/updates/miotaV3.php"

    params = {"sid": sid}
    try:
        pass_token = migate.get_passtoken(params)
        service = migate.get_service(pass_token, params) if pass_token else None
    except Exception:
        error("Xiaomi account login failed.")
        return None

    if not pass_token or not service:
        error("Xiaomi account login failed.")
        return None

    user_id = str(pass_token.get("userId") or "")
    service_token = service.get("cookies", {}).get("serviceToken")
    security = service.get("servicedata", {}).get("ssecurity")
    if not user_id or not service_token or not security:
        error("Xiaomi account login failed.")
        return None

    try:
        key = base64.b64decode(security, validate=True)
    except (ValueError, TypeError):
        error("Xiaomi account login failed.")
        return None
    if len(key) not in (16, 24, 32):
        error("Xiaomi account login failed.")
        return None

    _account_auth = {
        "user_id": user_id,
        "service_token": service_token,
        "key": key,
        "endpoint": endpoint,
    }
    return _account_auth


def _aes_encrypt(key, text):
    iv = b"0102030405060708"
    encrypter = pyaes.Encrypter(pyaes.AESModeOfOperationCBC(key, iv=iv))
    encrypted = encrypter.feed(text.encode()) + encrypter.feed()
    return base64.b64encode(encrypted).decode()


def _aes_decrypt(key, text):
    iv = b"0102030405060708"
    decrypter = pyaes.Decrypter(pyaes.AESModeOfOperationCBC(key, iv=iv))
    decrypted = decrypter.feed(base64.b64decode(text)) + decrypter.feed()
    return decrypted.decode("utf-8", errors="ignore")


def validate_request(info, pkg=None, auth=None):
    m = re.search(r"\.([A-Z]{7})(?:\.|$)", info["version"])
    if m:
        codebase = str(ord(m.group(1)[0]) - ord("M") + 6)
    else:
        codebase = info["codebase"]
    if m and m.group(1)[3:5] != "CN" and not info["device"].endswith("_global"):
        info["device"] += "_global"
    if codebase != info["codebase"]:
        warning(
            f"Your device reports Android {info['codebase']}, but it is actually Android {codebase}.\n"
            " This is a bug in the device software."
        )

    payload = {
        "d": info["device"], "v": info["version"], "c": codebase, "b": info["branch"],
        "sn": info["sn"], "f": "1",
        "options": {"zone": int(info["romzone"])},
    }
    if pkg:
        payload["pkg"] = pkg

    if auth:
        payload["l"] = "en-US"
        payload["id"] = auth["user_id"]
        payload["options"]["previewPlan"] = "1"
        key = auth["key"]
        endpoint = auth["endpoint"]
        data = {
            "q": _aes_encrypt(key, json.dumps(payload, separators=(",", ":"))),
            "t": auth["service_token"],
            "s": "2",
        }
        uid = _aes_encrypt(key, auth["user_id"])
        cookie = "serviceToken={}; uid={}; s=1;".format(
            urllib.parse.quote(auth["service_token"], safe=""),
            urllib.parse.quote(uid, safe=""),
        )
        headers = {
            "Content-Type": "application/x-www-form-urlencoded",
            "Cache-Control": "no-cache",
            "Cookie": cookie,
        }
    else:
        key = b"miuiotavalided11"
        endpoint = "http://update.miui.com/updates/miotaV3.php"
        q = urllib.parse.quote(_aes_encrypt(key, json.dumps(payload)))
        data = f"q={q}&t=&s=1"
        headers = {
            "User-Agent": "MiTunes_UserAgent_v3.0",
            "Content-Type": "application/x-www-form-urlencoded",
        }

    try:
        resp = requests.post(endpoint, data=data, headers=headers, timeout=HTTP_TIMEOUT)
        resp.raise_for_status()
        return json.loads(_aes_decrypt(key, resp.text.strip()))
    except requests.RequestException as e:
        fail(f"Network error while contacting the Xiaomi update server: {e}")
    except ValueError:
        fail("Unexpected response from the Xiaomi update server.")


def extract_roms(data, source=None):
    result = []
    seen = set()
    def walk(obj):
        if isinstance(obj, dict):
            if obj.get('Validate') and obj.get('md5'):
                rom = {
                    'version': obj.get('version'),
                    'md5': obj['md5'],
                    'Validate': obj['Validate'],
                    'Erase': obj.get('Erase'),
                    'filename': obj.get('filename'),
                    'isBeta': obj.get('isBeta'),
                    'branch': obj.get('branch'),
                    'device': obj.get('device'),
                    'mirrors': data.get('MirrorList', []),
                }
                key = (rom['md5'], rom['Validate'], str(rom['Erase']))
                if key not in seen:
                    seen.add(key)
                    result.append(rom)
            for value in obj.values():
                walk(value)
        elif isinstance(obj, list):
            for item in obj:
                walk(item)
    walk(data if source is None else source)
    return result


def matching_pkg_rom(data, md5):
    roms = extract_roms(data, data.get("PkgRom", {}))
    matches = [rom for rom in roms if rom["md5"].lower() == md5.lower()]
    return matches[0] if matches else None


def server_error(data):
    code = data.get("Code", data.get("code"))
    message = data.get("Desc") or data.get("desc")
    if isinstance(code, dict):
        message = message or code.get("message")
        code = code.get("code")
    if not message:
        message = data.get("message")
    try:
        code = int(code)
    except (TypeError, ValueError):
        pass
    return code, message
