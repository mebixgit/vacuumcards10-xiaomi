"""Xiaomi cloud client: browser (Google) sign-in session, signed MIoT API calls.

Signing in with Google happens on Xiaomi's own sign-in page in the user's
browser; Home Assistant never sees the Google credentials. After signing in,
the user opens ``BROWSER_SESSION_URL`` in the same browser, which returns a
small JSON document (``ssecurity``, ``nonce``, ``location``, ``userId``,
``passToken`` ...). That JSON is pasted into the config flow and exchanged
here for a ``serviceToken``. The ``passToken`` is kept so the session can be
renewed later without signing in again.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import random
import string
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote, urljoin

import aiohttp

from .const import ACCOUNT_BASE, LOGIN_SID

_LOGGER = logging.getLogger(__name__)

USER_AGENT = "{agent_id} APP/com.xiaomi.mihome APPV/10.5.201"
QR_LOGIN_URL = f"{ACCOUNT_BASE}/longPolling/loginUrl"
STS_CALLBACK = "https://sts.api.io.mi.com/sts"
JSON_PREFIX = "&&&START&&&"


class XiaomiCloudError(Exception):
    """Generic cloud failure."""


class XiaomiAuthError(XiaomiCloudError):
    """The session is missing, expired or was rejected."""


# ---------------------------------------------------------------------------
# Crypto helpers
# ---------------------------------------------------------------------------
class _RC4:
    """Minimal RC4 stream cipher (used by Xiaomi's encrypted API)."""

    def __init__(self, key: bytes) -> None:
        s = list(range(256))
        j = 0
        for i in range(256):
            j = (j + s[i] + key[i % len(key)]) & 0xFF
            s[i], s[j] = s[j], s[i]
        self._s = s
        self._i = 0
        self._j = 0

    def crypt(self, data: bytes) -> bytes:
        s = self._s
        i, j = self._i, self._j
        out = bytearray(len(data))
        for n, byte in enumerate(data):
            i = (i + 1) & 0xFF
            j = (j + s[i]) & 0xFF
            s[i], s[j] = s[j], s[i]
            out[n] = byte ^ s[(s[i] + s[j]) & 0xFF]
        self._i, self._j = i, j
        return bytes(out)


def _rc4(key_b64: str) -> _RC4:
    cipher = _RC4(base64.b64decode(key_b64))
    cipher.crypt(bytes(1024))  # Xiaomi drops the first 1024 bytes of keystream
    return cipher


def encrypt_rc4(key_b64: str, payload: str) -> str:
    return base64.b64encode(_rc4(key_b64).crypt(payload.encode())).decode()


def decrypt_rc4(key_b64: str, payload: str) -> bytes:
    return _rc4(key_b64).crypt(base64.b64decode(payload))


def generate_nonce() -> str:
    millis = int(time.time() * 1000)
    raw = os.urandom(8) + int(millis / 60000).to_bytes(4, byteorder="big")
    return base64.b64encode(raw).decode()


def signed_nonce(ssecurity: str, nonce: str) -> str:
    digest = hashlib.sha256(base64.b64decode(ssecurity) + base64.b64decode(nonce))
    return base64.b64encode(digest.digest()).decode()


def enc_signature(url: str, method: str, s_nonce: str, params: dict[str, str]) -> str:
    path = url.split("com", 1)[1].replace("/app/", "/")
    parts = [method.upper(), path]
    parts.extend(f"{k}={v}" for k, v in params.items())
    parts.append(s_nonce)
    return base64.b64encode(hashlib.sha1("&".join(parts).encode()).digest()).decode()


def client_sign(nonce: Any, ssecurity: str) -> str:
    raw = f"nonce={nonce}&{ssecurity}".encode()
    return base64.b64encode(hashlib.sha1(raw).digest()).decode()


def random_device_id() -> str:
    return "".join(random.choice(string.ascii_letters) for _ in range(16))


def parse_session_json(text: str) -> dict[str, Any]:
    """Parse the JSON returned by account.xiaomi.com/pass/serviceLogin."""
    text = (text or "").strip()
    if text.startswith(JSON_PREFIX):
        text = text[len(JSON_PREFIX):]
    # Be forgiving with what users paste (e.g. surrounding quotes or prose).
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise XiaomiAuthError("No JSON object found in the pasted text")
    try:
        data = json.loads(text[start : end + 1])
    except ValueError as err:
        raise XiaomiAuthError(f"Pasted text is not valid JSON: {err}") from err
    if not isinstance(data, dict):
        raise XiaomiAuthError("Pasted JSON is not an object")
    return data


# ---------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------
@dataclass
class XiaomiSession:
    user_id: str = ""
    c_user_id: str = ""
    pass_token: str = ""
    service_token: str = ""
    ssecurity: str = ""
    device_id: str = field(default_factory=random_device_id)

    @property
    def valid(self) -> bool:
        return bool(self.user_id and self.service_token and self.ssecurity)


class XiaomiCloud:
    """Async client for the Xiaomi (Mi Home) cloud."""

    def __init__(
        self,
        http: aiohttp.ClientSession,
        session: XiaomiSession,
        country: str,
    ) -> None:
        self._http = http
        self.session = session
        self.country = country
        self._agent_id = (
            "".join(random.choice(string.ascii_lowercase) for _ in range(18))
            + "-"
            + "".join(random.choice("ABCDE") for _ in range(13))
        )
        self._timeout = aiohttp.ClientTimeout(total=20)
        self._last_poll_reply = ""

    # -- auth ---------------------------------------------------------------
    async def async_login_from_browser_json(self, text: str) -> None:
        """Finish a browser sign-in with the JSON the user pasted."""
        data = parse_session_json(text)
        code = data.get("code")
        if code not in (0, "0", None) or not data.get("ssecurity"):
            raise XiaomiAuthError(
                "The Xiaomi page did not return a signed-in session "
                f"(code={code}, desc={data.get('desc')!r}). Sign in first, "
                "then open the session link again."
            )
        await self._async_finish_login(data)

    async def async_refresh(self) -> None:
        """Renew the serviceToken using the stored passToken."""
        if not (self.session.pass_token and self.session.user_id):
            raise XiaomiAuthError("No passToken stored; sign in again")
        cookies = {
            "userId": str(self.session.user_id),
            "passToken": self.session.pass_token,
            "deviceId": self.session.device_id,
            "sdkVersion": "accountsdk-18.8.15",
        }
        url = f"{ACCOUNT_BASE}/pass/serviceLogin?sid={LOGIN_SID}&_json=true"
        async with self._http.get(
            url,
            headers=self._headers(cookies),
            timeout=self._timeout,
        ) as resp:
            text = await resp.text()
        data = parse_session_json(text)
        if not data.get("ssecurity") or not data.get("location"):
            raise XiaomiAuthError(
                f"Xiaomi rejected the stored session (code={data.get('code')})"
            )
        await self._async_finish_login(data)

    async def _async_finish_login(self, data: dict[str, Any]) -> None:
        ssecurity = data["ssecurity"]
        location = data.get("location")
        if not location:
            raise XiaomiAuthError("Xiaomi's reply has no 'location' link")

        # Xiaomi's location link normally works as-is (as in Xiaomi Cloud Tokens
        # Extractor). Only if that yields no token, retry with a clientSign.
        candidates = [location]
        nonce = data.get("nonce")
        if nonce is not None and "clientSign=" not in location:
            sep = "&" if "?" in location else "?"
            candidates.append(
                f"{location}{sep}clientSign={quote(client_sign(nonce, ssecurity))}"
            )
        service_token = None
        statuses: list[int] = []
        for url in candidates:
            service_token = await self._async_follow_for_service_token(url, statuses)
            if service_token:
                break
        if not service_token:
            raise XiaomiAuthError(
                "Xiaomi did not issue a serviceToken (HTTP "
                f"{', '.join(map(str, statuses)) or 'no response'}). The session link "
                "works only once and expires within minutes: open it again and paste "
                "the new text right away, or use QR code sign-in."
            )
        self.session.ssecurity = ssecurity
        self.session.service_token = service_token
        self.session.user_id = str(data.get("userId") or self.session.user_id)
        self.session.c_user_id = str(data.get("cUserId") or self.session.c_user_id)
        if data.get("passToken"):
            self.session.pass_token = data["passToken"]

    async def _async_follow_for_service_token(
        self, url: str, statuses: list[int] | None = None
    ) -> str | None:
        headers = self._headers({})
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        for _ in range(6):
            async with self._http.get(
                url,
                headers=headers,
                allow_redirects=False,
                timeout=self._timeout,
            ) as resp:
                if statuses is not None:
                    statuses.append(resp.status)
                morsel = resp.cookies.get("serviceToken")
                if morsel is not None and morsel.value:
                    return morsel.value
                for header in resp.headers.getall("Set-Cookie", []):
                    if header.startswith("serviceToken="):
                        value = header.split(";", 1)[0].split("=", 1)[1]
                        if value:
                            return value
                if resp.status in (301, 302, 303, 307, 308) and "Location" in resp.headers:
                    url = urljoin(url, resp.headers["Location"])
                    continue
                return None
        return None

    # -- QR code sign-in (works for Google / Apple / Facebook accounts) ------
    async def async_start_qr_login(self) -> dict[str, Any]:
        """Ask Xiaomi for a sign-in QR code. Returns qr, loginUrl, lp, timeout."""
        params = {
            "_qrsize": "480",
            "qs": "%3Fsid%3Dxiaomiio%26_json%3Dtrue",
            "callback": STS_CALLBACK,
            "_hasLogo": "false",
            "sid": LOGIN_SID,
            "serviceParam": "",
            "_locale": "en_GB",
            "_dc": str(int(time.time() * 1000)),
        }
        try:
            async with self._http.get(
                QR_LOGIN_URL, params=params, headers=self._headers({}), timeout=self._timeout
            ) as resp:
                text = await resp.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise XiaomiCloudError(f"Could not reach account.xiaomi.com: {err}") from err
        data = parse_session_json(text)
        if not data.get("qr") or not data.get("lp"):
            raise XiaomiCloudError(
                f"Xiaomi did not return a QR code (code={data.get('code')}, "
                f"desc={data.get('desc')!r})"
            )
        return data

    async def async_fetch_bytes(self, url: str) -> bytes:
        async with self._http.get(url, headers=self._headers({}), timeout=self._timeout) as resp:
            if resp.status != 200:
                raise XiaomiCloudError(f"Download failed: HTTP {resp.status}")
            return await resp.read()

    async def async_poll_qr_login(self, lp_url: str, wait: float = 20) -> bool:
        """Wait up to ``wait`` seconds for the QR code to be confirmed.

        Returns True once signed in, False if nothing happened yet.
        """
        try:
            async with self._http.get(
                lp_url, headers=self._headers({}),
                timeout=aiohttp.ClientTimeout(total=wait),
            ) as resp:
                status = resp.status
                text = await resp.text()
        except TimeoutError:
            return False
        except aiohttp.ClientError as err:
            _LOGGER.debug("QR long poll error: %s", err)
            return False
        if status != 200:
            _LOGGER.debug("QR long poll returned HTTP %s", status)
            return False
        try:
            data = parse_session_json(text)
        except XiaomiAuthError:
            return False
        if not data.get("ssecurity"):
            # Not signed in yet (or a keep-alive answer): keep waiting.
            self._last_poll_reply = f"code={data.get('code')}, desc={data.get('desc')!r}"
            _LOGGER.debug("Sign-in not confirmed yet (%s)", self._last_poll_reply)
            return False
        await self._async_finish_login(data)
        return True

    async def async_wait_qr_login(self, lp_url: str, timeout: float = 300) -> None:
        """Keep long-polling until the sign-in is confirmed or the link expires."""
        deadline = time.monotonic() + timeout
        self._last_poll_reply = ""
        while (remaining := deadline - time.monotonic()) > 1:
            if await self.async_poll_qr_login(lp_url, wait=min(30.0, remaining)):
                return
            await asyncio.sleep(1)
        raise XiaomiAuthError(
            "The sign-in link expired before the sign-in was finished"
            + (f" (last reply: {self._last_poll_reply})" if self._last_poll_reply else "")
        )

    # -- API ----------------------------------------------------------------
    @property
    def api_url(self) -> str:
        prefix = "" if self.country == "cn" else f"{self.country}."
        return f"https://{prefix}api.io.mi.com/app"

    def _headers(self, cookies: dict[str, str]) -> dict[str, str]:
        headers = {
            "User-Agent": USER_AGENT.format(agent_id=self._agent_id),
            "Accept-Encoding": "identity",
        }
        if cookies:
            headers["Cookie"] = "; ".join(f"{k}={v}" for k, v in cookies.items())
        return headers

    async def async_request(self, path: str, data: dict[str, Any], *, retry: bool = True) -> Any:
        """Signed + RC4 encrypted POST to the Mi Home API; returns ``result``."""
        if not self.session.valid:
            if retry:
                await self.async_refresh()
                return await self.async_request(path, data, retry=False)
            raise XiaomiAuthError("Not signed in")

        url = f"{self.api_url}{path}"
        nonce = generate_nonce()
        s_nonce = signed_nonce(self.session.ssecurity, nonce)
        params: dict[str, str] = {"data": json.dumps(data, separators=(",", ":"))}
        params["rc4_hash__"] = enc_signature(url, "POST", s_nonce, params)
        params = {k: encrypt_rc4(s_nonce, v) for k, v in params.items()}
        params["signature"] = enc_signature(url, "POST", s_nonce, params)
        params["ssecurity"] = self.session.ssecurity
        params["_nonce"] = nonce

        headers = self._headers(
            {
                "userId": str(self.session.user_id),
                "yetAnotherServiceToken": self.session.service_token,
                "serviceToken": self.session.service_token,
                "locale": "en_GB",
                "timezone": "GMT+02:00",
                "is_daylight": "1",
                "dst_offset": "3600000",
                "channel": "MI_APP_STORE",
            }
        )
        headers.update(
            {
                "Content-Type": "application/x-www-form-urlencoded",
                "x-xiaomi-protocal-flag-cli": "PROTOCAL-HTTP2",
                "MIOT-ENCRYPT-ALGORITHM": "ENCRYPT-RC4",
            }
        )
        try:
            # Parameters go in the query string, like the Mi Home app does.
            async with self._http.post(
                url, params=params, headers=headers, timeout=self._timeout
            ) as resp:
                status = resp.status
                body = await resp.text()
        except (aiohttp.ClientError, TimeoutError) as err:
            raise XiaomiCloudError(f"Request to {path} failed: {err}") from err

        if status in (401, 403):
            return await self._async_retry_after_auth(path, data, retry, status)
        if status != 200:
            raise XiaomiCloudError(f"{path} returned HTTP {status}")

        try:
            decoded = json.loads(decrypt_rc4(s_nonce, body))
        except Exception:  # noqa: BLE001 - some errors come back unencrypted
            try:
                decoded = json.loads(body)
            except ValueError as err:
                raise XiaomiCloudError(f"Unreadable response from {path}") from err

        code = decoded.get("code")
        if code in (2, 3) or "auth err" in str(decoded.get("message", "")).lower():
            return await self._async_retry_after_auth(path, data, retry, code)
        if code not in (0, None):
            raise XiaomiCloudError(f"{path} failed: code={code} {decoded.get('message')}")
        return decoded.get("result")

    async def _async_retry_after_auth(self, path, data, retry, why) -> Any:
        if not retry:
            raise XiaomiAuthError(f"Session rejected by Xiaomi ({why})")
        _LOGGER.debug("Xiaomi session expired (%s), renewing", why)
        await self.async_refresh()
        return await self.async_request(path, data, retry=False)

    # -- device helpers -------------------------------------------------------
    async def async_get_devices(self) -> list[dict[str, Any]]:
        """All devices in the account (homes API, falling back to the old list)."""
        devices: dict[str, dict[str, Any]] = {}
        try:
            homes = await self.async_request(
                "/v2/homeroom/gethome",
                {"fg": True, "fetch_share": True, "fetch_share_dev": True,
                 "limit": 300, "app_ver": 7},
            )
            for home in (homes or {}).get("homelist") or []:
                result = await self.async_request(
                    "/v2/home/home_device_list",
                    {"home_owner": home.get("uid"), "home_id": int(home["id"]),
                     "limit": 200, "get_split_device": True, "support_smart_home": True},
                )
                for dev in (result or {}).get("device_info") or []:
                    devices[str(dev.get("did"))] = dev
        except XiaomiAuthError:
            raise
        except (XiaomiCloudError, KeyError, ValueError, TypeError) as err:
            _LOGGER.debug("Homes API failed (%s); using the old device list", err)
        if not devices:
            result = await self.async_request(
                "/home/device_list",
                {"getVirtualModel": True, "getHuamiDevices": 1,
                 "get_split_device": False, "support_smart_home": True},
            )
            for dev in (result or {}).get("list") or []:
                devices[str(dev.get("did"))] = dev
        return list(devices.values())

    async def async_get_props(self, did: str, props: list[tuple[int, int]]) -> dict[tuple[int, int], Any]:
        result = await self.async_request(
            "/miotspec/prop/get",
            {"datasource": 1,
             "params": [{"did": did, "siid": s, "piid": p} for s, p in props]},
        )
        values: dict[tuple[int, int], Any] = {}
        for item in result or []:
            if item.get("code", 0) == 0 and "value" in item:
                values[(item["siid"], item["piid"])] = item["value"]
        return values

    async def async_set_prop(self, did: str, prop: tuple[int, int], value: Any) -> Any:
        return await self.async_request(
            "/miotspec/prop/set",
            {"params": [{"did": did, "siid": prop[0], "piid": prop[1], "value": value}]},
        )

    async def async_action(
        self, did: str, action: tuple[int, int], params: list[dict[str, Any]] | None = None
    ) -> Any:
        result = await self.async_request(
            "/miotspec/action",
            {"params": {"did": did, "siid": action[0], "aiid": action[1],
                        "in": params or []}},
        )
        if isinstance(result, dict) and result.get("code", 0) not in (0, 1):
            raise XiaomiCloudError(f"Action {action} rejected: code={result.get('code')}")
        return result

    async def async_get_last_prop_value(self, did: str, prop: tuple[int, int]) -> Any:
        """Latest reported value of a property from the cloud history."""
        result = await self.async_request(
            "/user/get_user_device_data",
            {"did": did, "key": f"{prop[0]}.{prop[1]}", "type": "prop",
             "time_start": 0, "time_end": 9999999999, "limit": 1},
        )
        if isinstance(result, list) and result:
            return result[0].get("value")
        return None

    async def async_get_file_url(self, obj_name: str) -> str | None:
        result = await self.async_request(
            "/v2/home/get_interim_file_url", {"obj_name": obj_name}
        )
        if isinstance(result, dict):
            return result.get("url")
        return None

    async def async_download_text(self, url: str) -> str:
        async with self._http.get(url, timeout=self._timeout) as resp:
            if resp.status != 200:
                raise XiaomiCloudError(f"Map download failed: HTTP {resp.status}")
            return (await resp.read()).decode("utf-8", "replace")
