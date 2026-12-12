"""Offline tests for the map decoder and the Xiaomi cloud client.

Run:  python -m pytest tests  (or)  python tests/test_offline.py
Needs: Pillow, cryptography, aiohttp. Home Assistant itself is not needed.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import struct
import sys
import types
import zlib
from pathlib import Path

COMPONENT = Path(__file__).resolve().parents[1] / "custom_components" / "xiaomi_s10_vacuum"
pkg = types.ModuleType("s10")
pkg.__path__ = [str(COMPONENT)]
sys.modules["s10"] = pkg

from s10 import dreame_map, xiaomi_cloud  # noqa: E402

OUT = Path(__file__).resolve().parent / "out"


def _run(coro):
    """Run a coroutine on a private loop (leaves any current loop alone)."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


# ---------------------------------------------------------------------------
# Synthetic map
# ---------------------------------------------------------------------------
W, H, GRID, LEFT, TOP = 120, 90, 50, -3000, -2000


def _frame_bytes(pixels: bytes, data: dict, robot=(500, 400, 90), charger=(-2500, -1500, 0)) -> bytes:
    header = struct.pack("<hhbhhhhhhhhhhh", 3, 7, ord("I"), *robot, *charger,
                         GRID, W, H, LEFT, TOP)
    assert len(header) == dreame_map.HEADER_SIZE
    return header + pixels + json.dumps(data).encode()


def _encode(raw: bytes, key: str | None = None, iv: str | None = None) -> str:
    blob = zlib.compress(raw)
    if key:
        from cryptography.hazmat.primitives import padding
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

        k = hashlib.sha256(key.encode()).hexdigest()[0:32].encode()
        padder = padding.PKCS7(128).padder()
        blob = padder.update(blob) + padder.finalize()
        enc = Cipher(algorithms.AES(k), modes.CBC(iv.encode()[:16])).encryptor()
        blob = enc.update(blob) + enc.finalize()
    return base64.b64encode(blob).decode().replace("/", "_").replace("+", "-").rstrip("=")


def _segmented_pixels() -> bytes:
    px = bytearray(W * H)
    for y in range(10, 80):
        for x in range(10, 110):
            if x in (10, 109) or y in (10, 79):
                px[y * W + x] = 0x80  # wall
            elif x < 50:
                px[y * W + x] = 1  # room 1
            elif x == 50:
                px[y * W + x] = 0x80 | 2  # room border of room 2
            elif y < 45:
                px[y * W + x] = 2
            else:
                px[y * W + x] = 3
    return bytes(px)


SEG_INF = {
    "1": {"name": base64.b64encode("Living Room".encode()).decode(), "type": 1},
    "2": {"name": "", "type": 4},
    "3": {"type": 0},
}
EXTRA = {
    "seg_inf": SEG_INF,
    "sa": [[2]],
    "tr": "M-2500,-1500L100,0L0,100L500,0W0,0",
    "vw": {"rect": [[1000, 0, 1500, 800]], "line": [[-2000, 1000, -1000, 1000]],
           "mop": [[2000, -1000, 2500, -500]]},
}


def test_header_size():
    assert struct.calcsize("<hhbhhhhhhhhhhh") == 27


def test_decode_and_render_segmented():
    text = _encode(_frame_bytes(_segmented_pixels(), EXTRA))
    frame, saved = dreame_map.decode_map(text)
    assert saved is None
    assert (frame.width, frame.height, frame.grid) == (W, H, GRID)
    assert frame.robot == (500, 400, 90)
    vm = dreame_map.render_map(frame, saved)
    names = {r.id: r.name for r in vm.rooms.values()}
    assert names == {1: "Living Room", 2: "Kitchen", 3: "Room 3"}, names
    assert vm.active_rooms == [2]
    attrs = vm.attributes()
    json.dumps(attrs)  # must be JSON serialisable for HA
    assert len(vm.path) == 1 and vm.path[0][1] == (-2400, -1500)
    # Round trip robot position mm -> px -> mm
    rx, ry = vm.mm_to_px(500, 400)
    mx, my = dreame_map.px_to_mm(vm.calibration, rx, ry)
    assert abs(mx - 500) <= 1 and abs(my - 400) <= 1, (mx, my)
    # Every room rect lies inside the image and rect areas add up to the room size
    for room in vm.rooms.values():
        total = 0
        for x, y, w, h in room.rects:
            assert 0 <= x and 0 <= y and x + w <= vm.image_width and y + h <= vm.image_height
            total += w * h
        assert total == room.pixels * vm.calibration["scale"] ** 2, room.id
    OUT.mkdir(exist_ok=True)
    (OUT / "map_segmented.png").write_bytes(vm.image)
    (OUT / "map_segmented.json").write_text(json.dumps(attrs, indent=1))


def test_live_frame_with_rism_and_encryption():
    saved_raw = _frame_bytes(_segmented_pixels(), {"seg_inf": SEG_INF})
    live_px = bytes((1 if p and not p & 0x80 else 2 if p else 0) for p in _segmented_pixels())
    key, iv = "abc123", "0123456789abcdef"
    live = _frame_bytes(live_px, {"ris": 2, "rism": _encode(saved_raw, key, iv),
                                  "tr": "M0,0L300,300"}, robot=(0, 0, 45))
    text = _encode(live, key, iv)
    name, k = dreame_map.split_object_name('["ali_dreame/obj/123,abc123"]')
    assert (name, k) == ("ali_dreame/obj/123", "abc123")
    try:
        dreame_map.decode_map(text, k, None)
        raise AssertionError("expected MapDecodeError without IV")
    except dreame_map.MapDecodeError as err:
        assert "encrypted" in str(err)
    frame, saved = dreame_map.decode_map(text, k, iv)
    assert saved is not None and saved.data["seg_inf"]
    vm = dreame_map.render_map(frame, saved)
    assert set(vm.rooms) == {1, 2, 3}
    assert vm.frame.robot == (0, 0, 45)
    (OUT / "map_live_rism.png").write_bytes(vm.image)


# ---------------------------------------------------------------------------
# Cloud client
# ---------------------------------------------------------------------------
def test_rc4_known_vector():
    assert xiaomi_cloud._RC4(b"Key").crypt(b"Plaintext").hex().upper() == "BBF316E8D940AF0AD3"


def test_rc4_roundtrip_and_signature():
    nonce = xiaomi_cloud.generate_nonce()
    s = xiaomi_cloud.signed_nonce(base64.b64encode(b"x" * 16).decode(), nonce)
    enc = xiaomi_cloud.encrypt_rc4(s, '{"a":1}')
    assert xiaomi_cloud.decrypt_rc4(s, enc) == b'{"a":1}'
    sig = xiaomi_cloud.enc_signature("https://de.api.io.mi.com/app/home/device_list", "POST", s, {"data": "x"})
    assert len(base64.b64decode(sig)) == 20


def test_parse_session_json():
    data = xiaomi_cloud.parse_session_json('&&&START&&&{"code":0,"ssecurity":"abc","location":"https://x"}')
    assert data["ssecurity"] == "abc"


def test_browser_login_and_api_call():
    """Fake Xiaomi: sts redirect sets serviceToken; API echoes decrypted data."""
    from aiohttp import web

    ssecurity = base64.b64encode(b"s" * 16).decode()
    seen: dict = {}

    async def sts(request: web.Request):
        seen.setdefault("sts_calls", []).append(dict(request.query))
        raise web.HTTPFound("/sts2")

    async def sts2(request: web.Request):
        resp = web.Response(text="ok")
        resp.set_cookie("serviceToken", "TOKEN123")
        return resp

    async def api(request: web.Request):
        form = request.query  # parameters travel in the query string
        s_nonce = xiaomi_cloud.signed_nonce(form["ssecurity"], form["_nonce"])
        payload = json.loads(xiaomi_cloud.decrypt_rc4(s_nonce, form["data"]))
        seen["payload"] = payload
        seen["cookie"] = request.headers.get("Cookie", "")
        if request.path.endswith("/v2/homeroom/gethome"):
            result = {"homelist": [{"id": "77", "uid": 42}]}
        elif request.path.endswith("/v2/home/home_device_list"):
            result = {"device_info": [{"did": "1", "model": "dreame.vacuum.r2211o"}]}
        else:
            result = {"list": []}
        body = json.dumps({"code": 0, "result": result})
        return web.Response(text=xiaomi_cloud.encrypt_rc4(s_nonce, body))

    async def run():
        app = web.Application()
        app.router.add_get("/sts", sts)
        app.router.add_get("/sts2", sts2)
        app.router.add_post("/app/v2/homeroom/gethome", api)
        app.router.add_post("/app/v2/home/home_device_list", api)
        app.router.add_post("/app/home/device_list", api)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        port = site._server.sockets[0].getsockname()[1]
        base = f"http://127.0.0.1:{port}"
        import aiohttp

        async with aiohttp.ClientSession() as http:
            cloud = xiaomi_cloud.XiaomiCloud(http, xiaomi_cloud.XiaomiSession(), "de")
            pasted = "&&&START&&&" + json.dumps({
                "code": 0, "ssecurity": ssecurity, "nonce": 12345, "userId": 42,
                "cUserId": "c42", "passToken": "PT", "location": f"{base}/sts?d=1"})
            await cloud.async_login_from_browser_json(pasted)
            assert cloud.session.service_token == "TOKEN123"
            assert cloud.session.pass_token == "PT" and cloud.session.user_id == "42"
            # The location link is used exactly as Xiaomi returned it
            assert seen["sts_calls"] == [{"d": "1"}], seen["sts_calls"]
            type(cloud).api_url = property(lambda self: f"{base}/app")  # point API at fake (url contains no 'com')
            xiaomi_cloud_enc = xiaomi_cloud.enc_signature
            xiaomi_cloud.enc_signature = lambda url, m, s, p: xiaomi_cloud_enc(url.replace(base, "https://de.api.io.mi.com"), m, s, p)
            try:
                devices = await cloud.async_get_devices()
            finally:
                xiaomi_cloud.enc_signature = xiaomi_cloud_enc
            assert devices[0]["model"] == "dreame.vacuum.r2211o"
            assert seen["payload"]["home_id"] == 77 and seen["payload"]["home_owner"] == 42
            assert "serviceToken=TOKEN123" in seen["cookie"]
        await runner.cleanup()

    _run(run())


def test_qr_login():
    """Fake Xiaomi QR flow: loginUrl -> long poll (first times out) -> sts."""
    from aiohttp import web

    ssecurity = base64.b64encode(b"q" * 16).decode()
    state = {"polls": 0}

    async def run():
        nonlocal base

        async def login_url(request: web.Request):
            assert request.query["sid"] == "xiaomiio"
            assert request.query["callback"] == "https://sts.api.io.mi.com/sts"
            body = {"qr": f"{base}/qr.png", "loginUrl": f"{base}/approve", "lp": f"{base}/lp",
                    "timeout": 300, "code": 0}
            return web.Response(text="&&&START&&&" + json.dumps(body))

        async def lp(request: web.Request):
            state["polls"] += 1
            if state["polls"] == 1:
                await asyncio.sleep(2)  # not scanned yet: client gives up after 1 s
                return web.Response(text="{}")
            body = {"code": 0, "ssecurity": ssecurity, "userId": 7, "cUserId": "c7",
                    "passToken": "QRPT", "location": f"{base}/sts?q=1"}
            return web.Response(text="&&&START&&&" + json.dumps(body))

        async def sts(request: web.Request):
            resp = web.Response(text="ok")
            resp.set_cookie("serviceToken", "QRTOKEN")
            return resp

        async def qr(request: web.Request):
            return web.Response(body=b"\x89PNG fake", content_type="image/png")

        app = web.Application()
        app.router.add_get("/longPolling/loginUrl", login_url)
        app.router.add_get("/lp", lp)
        app.router.add_get("/sts", sts)
        app.router.add_get("/qr.png", qr)
        runner = web.AppRunner(app)
        await runner.setup()
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        nonlocal_base = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
        base = nonlocal_base
        import aiohttp

        orig = xiaomi_cloud.QR_LOGIN_URL
        xiaomi_cloud.QR_LOGIN_URL = f"{nonlocal_base}/longPolling/loginUrl"
        try:
            async with aiohttp.ClientSession() as http:
                cloud = xiaomi_cloud.XiaomiCloud(http, xiaomi_cloud.XiaomiSession(), "de")
                info = await cloud.async_start_qr_login()
                assert info["lp"].endswith("/lp")
                assert (await cloud.async_fetch_bytes(info["qr"])).startswith(b"\x89PNG")
                assert await cloud.async_poll_qr_login(info["lp"], wait=1) is False
                assert await cloud.async_poll_qr_login(info["lp"], wait=5) is True
                assert cloud.session.service_token == "QRTOKEN"
                assert cloud.session.pass_token == "QRPT" and cloud.session.user_id == "7"
        finally:
            xiaomi_cloud.QR_LOGIN_URL = orig
            await runner.cleanup()

    base = None  # noqa: F841 - set inside run()
    _run(run())


if __name__ == "__main__":
    failed = 0
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            try:
                fn()
                print("PASS", name)
            except Exception as err:  # noqa: BLE001
                failed += 1
                import traceback

                traceback.print_exc()
                print("FAIL", name, err)
    sys.exit(1 if failed else 0)
