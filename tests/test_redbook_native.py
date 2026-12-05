import base64
import hashlib
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import app_runtime
import engine
from core import redbook_native as rn

CORE = engine.get_mod()
PROJECT = Path(__file__).resolve().parents[1]

_REV_CUSTOM_TRANS = str.maketrans(rn.CUSTOM_BASE64, rn.STANDARD_BASE64)
_REV_X3_TRANS = str.maketrans(rn.X3_BASE64, rn.STANDARD_BASE64)


def _decode_custom_b64(value: str) -> bytes:
    return base64.b64decode(value.translate(_REV_CUSTOM_TRANS))


def _decode_x3_b64(value: str) -> bytes:
    return base64.b64decode(value.translate(_REV_X3_TRANS))


class RedbookCryptoAndSigningTests(unittest.TestCase):
    def test_aes128_matches_nist_fips197_and_sp800_38a_and_vendored_ytdlp(self):
        # NIST FIPS-197 Appendix B single-block vector
        key = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
        pt = bytes.fromhex("00112233445566778899aabbccddeeff")
        rk = rn._aes128_expand_key(key)
        ct = rn._aes128_encrypt_block(pt, rk)
        self.assertEqual(ct.hex(), "69c4e0d86a7b0430d8cdb78070b4c55a")

        # NIST SP 800-38A F.2.1 CBC-AES128.Encrypt (first 2 blocks + PKCS#7 padding block)
        cbc_key = bytes.fromhex("2b7e151628aed2a6abf7158809cf4f3c")
        cbc_iv = bytes.fromhex("000102030405060708090a0b0c0d0e0f")
        cbc_pt = bytes.fromhex(
            "6bc1bee22e409f96e93d7e117393172a"
            "ae2d8a571e03ac9c9eb76fac45af8e51"
        )
        cbc_ct = rn.aes128_cbc_encrypt_pkcs7(cbc_pt, cbc_key, cbc_iv)
        self.assertEqual(
            cbc_ct[:32].hex(),
            "7649abac8119b246cee98e9b12e9197d"
            "5086cb9b507219ee95db113a917678b2",
        )
        self.assertEqual(len(cbc_ct), 48)  # 32 bytes + 16-byte PKCS#7 block

        # Cross-check against vendored yt_dlp.aes.aes_cbc_encrypt
        vendor_dir = PROJECT / "android" / "core" / "wechat-archive" / "vendor" / "transparent-core"
        if vendor_dir.is_dir():
            sys.path.insert(0, str(vendor_dir))
            try:
                from yt_dlp.aes import aes_cbc_encrypt
                from yt_dlp.utils import bytes_to_intlist, intlist_to_bytes

                sample = b"x1=deadbeef;x2=0|0|1;x3=test_a1_value;x4=1760000000000;"
                ours = rn.aes128_cbc_encrypt_pkcs7(sample, rn.XYW_AES_KEY, rn.XYW_AES_IV)
                theirs = intlist_to_bytes(
                    aes_cbc_encrypt(
                        bytes_to_intlist(sample),
                        bytes_to_intlist(rn.XYW_AES_KEY),
                        bytes_to_intlist(rn.XYW_AES_IV),
                    )
                )
                self.assertEqual(ours, theirs)
            finally:
                sys.path.remove(str(vendor_dir))

    def test_sign_main_api_xys_and_xyw_envelopes_and_payload_layout(self):
        a1 = "1900000000000000000000000000000000000000000000000001"
        cookies = {"a1": a1, "web_session": "ws_demo_token"}
        ts = 1760000000.123
        det = {
            "seed": 0x11223344,
            "time_offset": 25,
            "sequence_value": 30,
            "window_props_length": 1100,
            "b3_trace_id": "0123456789abcdef",
            "xray_trace_id": "0000000000000001fedcba9876543210",
        }
        headers = rn.sign_main_api(
            "GET",
            "/api/sns/web/v2/user_posted",
            cookies,
            params={"num": 30, "cursor": "", "user_id": "660000000000000000000001", "image_formats": "jpg,webp,avif"},
            timestamp=ts,
            sign_location="https://www.xiaohongshu.com/explore",
            sign_format="xys",
            _deterministic=det,
        )
        self.assertEqual(set(headers.keys()), {"x-s", "x-s-common", "x-t", "x-b3-traceid", "x-xray-traceid"})
        self.assertEqual(headers["x-t"], "1760000000123")
        self.assertTrue(headers["x-s"].startswith("XYS_"))

        # Decode XYS_ -> signatureData JSON -> mns0301_ -> 144-byte XOR payload
        sig_obj = json.loads(_decode_custom_b64(headers["x-s"][4:]).decode("utf-8"))
        self.assertEqual(sig_obj["x0"], rn.SDK_VERSION)
        self.assertEqual(sig_obj["x1"], rn.APP_ID)
        self.assertEqual(sig_obj["x2"], rn.PLATFORM_NAME)
        self.assertEqual(sig_obj["x4"], "object")
        self.assertTrue(sig_obj["x3"].startswith("mns0301_"))
        xored = _decode_x3_b64(sig_obj["x3"][len("mns0301_"):])
        self.assertEqual(len(xored), 144)
        plain = rn.xor_transform(xored)
        self.assertEqual(tuple(plain[0:4]), rn.VERSION_BYTES)
        self.assertEqual(struct.unpack_from("<I", plain, 4)[0], 0x11223344)
        self.assertEqual(struct.unpack_from("<Q", plain, 8)[0], 1760000000123)
        self.assertEqual(plain[44], 52)
        self.assertEqual(plain[45:97], a1.encode("utf-8"))
        self.assertEqual(plain[97], 10)
        self.assertEqual(plain[98:108], b"xhs-pc-web")
        self.assertEqual(tuple(plain[124:128]), rn.A3_PREFIX)

        # Decode x-s-common and verify CRC32(b1) == x9
        xs_common = json.loads(_decode_custom_b64(headers["x-s-common"]).decode("utf-8"))
        self.assertEqual(xs_common["s0"], 5)
        self.assertEqual(xs_common["x5"], a1)
        self.assertEqual(xs_common["x9"], rn.crc32_js_int(xs_common["x8"]))

        # Verify XYW_ format envelope
        xyw_headers = rn.sign_main_api(
            "GET",
            "/api/sns/web/v2/user_posted",
            cookies,
            params={"num": 30, "cursor": ""},
            timestamp=ts,
            sign_format="xyw",
        )
        self.assertTrue(xyw_headers["x-s"].startswith("XYW_"))
        xyw_env = json.loads(base64.b64decode(xyw_headers["x-s"][4:]).decode("utf-8"))
        self.assertEqual(xyw_env["signSvn"], "56")
        self.assertEqual(xyw_env["signType"], "x2")
        self.assertEqual(xyw_env["appId"], "xhs-pc-web")
        self.assertEqual(xyw_env["signVersion"], "1")
        self.assertRegex(xyw_env["payload"], r"^[0-9a-f]+$")
        self.assertEqual(len(bytes.fromhex(xyw_env["payload"])) % 16, 0)

    def test_query_encoding_and_url_parsers(self):
        uri = rn.build_get_uri(
            "/api/sns/web/v2/user_posted",
            {"image_formats": "jpg,webp,avif", "keyword": "测试!*(1)"},
        )
        self.assertEqual(
            uri,
            "/api/sns/web/v2/user_posted?image_formats=jpg,webp,avif&keyword=%E6%B5%8B%E8%AF%95%21%2A%281%29",
        )
        parsed_note = rn.parse_note_url(
            "https://www.rednote.com/explore/6600000000000000000000aa?xsec_token=tok123&xsec_source=pc_user"
        )
        self.assertEqual(parsed_note, {"noteId": "6600000000000000000000aa", "xsecToken": "tok123", "xsecSource": "pc_user"})
        parsed_user = rn.parse_user_profile_arg(
            "https://www.xiaohongshu.com/user/profile/6600000000000000000000bb?xsec_token=utok"
        )
        self.assertEqual(parsed_user, {"userId": "6600000000000000000000bb", "xsecToken": "utok", "xsecSource": "pc_search"})
        with self.assertRaises(ValueError):
            rn.parse_user_profile_arg("123456789")

    def test_optional_live_parity_against_node_signing_js(self):
        node_exe = shutil.which("node")
        signing_js = (
            PROJECT / "android" / "core" / "runtime" / "redbook" / "node_modules"
            / "@lucasygu" / "redbook" / "dist" / "lib" / "signing.js"
        )
        if not node_exe or not signing_js.is_file():
            self.skipTest("Node runtime not installed locally")
        js_code = f"""
import {{ pathToFileURL }} from "node:url";
const mod = await import(pathToFileURL({json.dumps(str(signing_js))}).href);
const headers = mod.signMainApi(
    "GET",
    "/api/sns/web/v2/user_posted",
    {{ a1: "1900000000000000000000000000000000000000000000000001", web_session: "ws" }},
    {{ num: 30, cursor: "", image_formats: "jpg,webp,avif" }},
    undefined,
    1760000000.123,
    "https://www.xiaohongshu.com/explore",
    "xyw"
);
console.log(JSON.stringify(headers));
"""
        proc = subprocess.run([node_exe, "--input-type=module", "-e", js_code], capture_output=True, text=True, timeout=15)
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        js_headers = json.loads(proc.stdout.strip())
        py_headers = rn.sign_main_api(
            "GET",
            "/api/sns/web/v2/user_posted",
            {"a1": "1900000000000000000000000000000000000000000000000001", "web_session": "ws"},
            params={"num": 30, "cursor": "", "image_formats": "jpg,webp,avif"},
            timestamp=1760000000.123,
            sign_location="https://www.xiaohongshu.com/explore",
            sign_format="xyw",
        )
        self.assertEqual(py_headers["x-s"], js_headers["x-s"])
        self.assertEqual(py_headers["x-t"], js_headers["x-t"])


class RedbookClientProtocolTests(unittest.TestCase):
    def setUp(self):
        self.cookies = {
            "a1": "1900000000000000000000000000000000000000000000000001",
            "web_session": "ws_valid_session",
        }

    def test_406_xys_to_xyw_fallback_and_cache(self):
        seen_formats = []

        def fake_transport(method, url, headers, body, timeout):
            xs = headers["x-s"]
            seen_formats.append("xyw" if xs.startswith("XYW_") else "xys")
            if xs.startswith("XYS_"):
                return rn.HttpResponse(406, {}, json.dumps({"success": False, "code": 406}).encode("utf-8"))
            return rn.HttpResponse(200, {}, json.dumps({"success": True, "data": {"ok": 1}}).encode("utf-8"))

        client = rn.XhsClient(self.cookies, rn.PLATFORMS["xhs"], transport=fake_transport, sleep_fn=lambda _: None)
        self.assertEqual(client.main_api_get("/api/sns/web/v2/user/me"), {"ok": 1})
        self.assertEqual(client.main_api_get("/api/sns/web/v2/user/me"), {"ok": 1})
        # First call tries xys -> 406 -> xyw; second call uses cached xyw directly
        self.assertEqual(seen_formats, ["xys", "xyw", "xyw"])

    def test_user_notes_v2_to_v1_fallback_and_rednote_v1_direct(self):
        xhs_paths = []

        def xhs_transport(method, url, headers, body, timeout):
            xhs_paths.append(url)
            if "/v2/user_posted" in url:
                return rn.HttpResponse(406, {}, json.dumps({"success": False, "code": 406}).encode("utf-8"))
            return rn.HttpResponse(
                200,
                {},
                json.dumps({"success": True, "data": {"notes": [{"note_id": "660000000000000000000001"}], "has_more": False, "cursor": ""}}).encode("utf-8"),
            )

        xhs_client = rn.XhsClient(self.cookies, rn.PLATFORMS["xhs"], transport=xhs_transport, sleep_fn=lambda _: None)
        res = xhs_client.get_user_notes("660000000000000000000000")
        self.assertEqual(len(res["notes"]), 1)
        self.assertTrue(any("/v2/user_posted" in u for u in xhs_paths))
        self.assertTrue(any("/v1/user_posted" in u for u in xhs_paths))

        rn_urls = []

        def rednote_transport(method, url, headers, body, timeout):
            rn_urls.append(url)
            return rn.HttpResponse(
                200,
                {},
                json.dumps({"success": True, "data": {"notes": [], "has_more": False, "cursor": ""}}).encode("utf-8"),
            )

        rn_client = rn.XhsClient(self.cookies, rn.PLATFORMS["rednote"], transport=rednote_transport, sleep_fn=lambda _: None)
        rn_client.get_user_notes("660000000000000000000000")
        self.assertEqual(len(rn_urls), 1)
        self.assertTrue(rn_urls[0].startswith("https://webapi.rednote.com/api/sns/web/v1/user_posted"))

    def test_retry_on_429_and_captcha_461(self):
        attempts = {"count": 0}

        def retry_transport(method, url, headers, body, timeout):
            attempts["count"] += 1
            if attempts["count"] == 1:
                return rn.HttpResponse(429, {}, b"rate limited")
            return rn.HttpResponse(200, {}, json.dumps({"success": True, "data": {"retried": True}}).encode("utf-8"))

        client = rn.XhsClient(self.cookies, transport=retry_transport, sleep_fn=lambda _: None)
        self.assertEqual(client.main_api_get("/api/sns/web/v2/user/me"), {"retried": True})
        self.assertEqual(attempts["count"], 2)

        captcha_client = rn.XhsClient(
            self.cookies,
            transport=lambda *a: rn.HttpResponse(461, {"verifytype": "102", "verifyuuid": "abc-123"}, b""),
            sleep_fn=lambda _: None,
        )
        with self.assertRaises(rn.NeedVerifyError) as ctx:
            captcha_client.main_api_get("/api/sns/web/v2/user/me")
        self.assertEqual(ctx.exception.verify_type, "102")
        self.assertEqual(ctx.exception.verify_uuid, "abc-123")

    def test_read_note_html_fallback_and_user_posts_known_stop(self):
        note_id = "6600000000000000000000aa"
        html_page = (
            '<html><script>window.__INITIAL_STATE__={"note":{"noteDetailMap":{"'
            + note_id
            + '":{"note":{"noteId":"'
            + note_id
            + '","title":"HTML兜底作品","imageList":[{"urlDefault":"https://sns-img-bd.xhscdn.com/a.jpg"}]}}}},'
            '"extra":new Set(),"emptyMap":new Map(),"undef":undefined};</script></html>'
        )

        def note_transport(method, url, headers, body, timeout):
            if "/api/sns/web/v1/feed" in url:
                return rn.HttpResponse(200, {}, json.dumps({"success": False, "code": 300015}).encode("utf-8"))
            return rn.HttpResponse(200, {}, html_page.encode("utf-8"))

        client = rn.XhsClient(self.cookies, transport=note_transport, sleep_fn=lambda _: None)
        note = rn.read_note_with_client(
            client,
            f"https://www.xiaohongshu.com/explore/{note_id}?xsec_token=tok1&xsec_source=pc_feed",
        )
        self.assertEqual(note["title"], "HTML兜底作品")
        self.assertIn("xsec_token=tok1", note["webUrl"])

        # Pagination + knownIds early stop
        pages_requested = []

        def posts_transport(method, url, headers, body, timeout):
            if "/user/otherinfo" in url:
                return rn.HttpResponse(
                    200,
                    {},
                    json.dumps({"success": True, "data": {"basic_info": {"nickname": "测试作者", "red_id": "998877"}}}).encode("utf-8"),
                )
            pages_requested.append(url)
            if "cursor=p2" in url:
                return rn.HttpResponse(
                    200,
                    {},
                    json.dumps({
                        "success": True,
                        "data": {
                            "notes": [
                                {"note_id": "660000000000000000000002", "xsec_token": "t2"},
                                {"note_id": "660000000000000000000003", "xsec_token": "t3"},
                            ],
                            "has_more": True,
                            "cursor": "p3",
                        },
                    }).encode("utf-8"),
                )
            return rn.HttpResponse(
                200,
                {},
                json.dumps({
                    "success": True,
                    "data": {
                        "notes": [
                            {"note_id": "660000000000000000000001", "xsec_token": "t1"},
                        ],
                        "has_more": True,
                        "cursor": "p2",
                    },
                }).encode("utf-8"),
            )

        posts_client = rn.XhsClient(self.cookies, transport=posts_transport, sleep_fn=lambda _: None)
        result = rn.read_user_posts_with_client(
            posts_client,
            "https://www.xiaohongshu.com/user/profile/660000000000000000000099",
            {
                "knownIds": ["660000000000000000000002", "660000000000000000000003"],
                "delayMs": 0,
                "withProfile": True,
            },
            sleep_fn=lambda _: None,
        )
        self.assertEqual(len(pages_requested), 2)  # stopped on page 2 because new_in_page == 0
        self.assertEqual([n["note_id"] for n in result["notes"]], ["660000000000000000000001"])
        self.assertEqual(result["profile"]["basic_info"]["nickname"], "测试作者")
        self.assertIn("xsec_token=t1", result["notes"][0]["webUrl"])


class CoreZeroSubprocessIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_data = app_runtime.DATA_DIR
        self.old_cfg = app_runtime.CONFIG_PATH
        app_runtime.DATA_DIR = Path(self.tmp.name)
        app_runtime.CONFIG_PATH = Path(self.tmp.name) / "settings.json"
        CORE.invalidate_redbook_cache()

    def tearDown(self):
        CORE.invalidate_redbook_cache()
        app_runtime.DATA_DIR = self.old_data
        app_runtime.CONFIG_PATH = self.old_cfg
        self.tmp.cleanup()

    def test_ios_mode_forbids_subprocess_for_read_note_and_user_posts_both_domains(self):
        note_id_xhs = "660000000000000000000011"
        note_id_rn = "660000000000000000000022"
        uid = "660000000000000000000088"
        cookies = {"a1": "1900000000000000000000000000000000000000000000000001", "web_session": "ws_ios_ok"}

        def fake_transport(method, url, headers, body, timeout):
            if "/api/sns/web/v1/feed" in url:
                req_json = json.loads(body.decode("utf-8"))
                nid = req_json["source_note_id"]
                return rn.HttpResponse(
                    200,
                    {},
                    json.dumps({
                        "success": True,
                        "data": {
                            "items": [{
                                "note_card": {
                                    "note_id": nid,
                                    "title": f"原生拉取-{nid[-2:]}",
                                    "type": "normal",
                                    "image_list": [{"url_default": "https://sns-img-bd.xhscdn.com/orig.jpg", "width": 1080, "height": 1440}],
                                    "user": {"nickname": "iOS测试作者", "user_id": uid},
                                }
                            }]
                        },
                    }).encode("utf-8"),
                )
            if "/user/otherinfo" in url:
                return rn.HttpResponse(
                    200,
                    {},
                    json.dumps({"success": True, "data": {"basic_info": {"nickname": "iOS测试作者", "red_id": "ios_001"}}}).encode("utf-8"),
                )
            if "user_posted" in url:
                return rn.HttpResponse(
                    200,
                    {},
                    json.dumps({
                        "success": True,
                        "data": {
                            "notes": [
                                {"note_id": note_id_xhs, "display_title": "盘点作品1", "type": "normal", "xsec_token": "tok_x1"},
                            ],
                            "has_more": False,
                            "cursor": "",
                        },
                    }).encode("utf-8"),
                )
            raise AssertionError(f"Unexpected URL: {url}")

        mock_backend = rn.NativeRedbookBackend(
            client_factory=lambda c, p: rn.XhsClient(c, p, transport=fake_transport, sleep_fn=lambda _: None)
        )

        with patch.dict(os.environ, {"WORKS_IOS": "1"}, clear=False), \
                patch.object(subprocess, "Popen", side_effect=AssertionError("iOS sandbox forbids Popen!")), \
                patch.object(subprocess, "run", side_effect=AssertionError("iOS sandbox forbids subprocess.run!")), \
                patch.object(CORE, "run_background_process", side_effect=AssertionError("iOS sandbox forbids background process!")), \
                patch.object(CORE, "_load_xhs_domain_cookies", return_value=cookies), \
                patch.object(CORE, "_rednote_page_note", return_value=None), \
                patch.object(rn, "_DEFAULT_BACKEND", mock_backend):
            # 1. _redbook_command reports ready without node/cli.js
            self.assertEqual(CORE._redbook_command(), ["native:redbook"])

            # 2. Mainland xiaohongshu read_note
            note_xhs = CORE._redbook_read_note(
                f"https://www.xiaohongshu.com/explore/{note_id_xhs}?xsec_token=tok_x1",
                "builtin",
            )
            self.assertEqual(note_xhs["title"], "原生拉取-11")

            # 3. Overseas rednote read_note
            note_rn = CORE._redbook_read_note(
                f"https://www.rednote.com/explore/{note_id_rn}?xsec_token=tok_r2",
                "builtin",
            )
            self.assertEqual(note_rn["title"], "原生拉取-22")

            # 4. Full inventory scan (zero subprocess!)
            creator, items = CORE._xiaohongshu_full_inventory(
                f"https://www.xiaohongshu.com/user/profile/{uid}",
                "builtin",
                include_profile=True,
            )
            self.assertEqual(creator["name"], "iOS测试作者")
            self.assertEqual(creator["account"], "ios_001")
            self.assertEqual([it["id"] for it in items], [note_id_xhs])

    def test_ios_mode_preserves_auth_and_captcha_errors(self):
        uid = "660000000000000000000089"
        cookies = {"a1": "1900000000000000000000000000000000000000000000000001", "web_session": "expired"}

        expired_backend = rn.NativeRedbookBackend(
            client_factory=lambda c, p: rn.XhsClient(
                c,
                p,
                transport=lambda *a: rn.HttpResponse(200, {}, json.dumps({"success": False, "code": -100}).encode("utf-8")),
                sleep_fn=lambda _: None,
            )
        )
        with patch.dict(os.environ, {"WECHAT_REDBOOK_NATIVE": "1"}, clear=False), \
                patch.object(subprocess, "Popen", side_effect=AssertionError("forbid Popen")), \
                patch.object(subprocess, "run", side_effect=AssertionError("forbid run")), \
                patch.object(CORE, "_load_xhs_domain_cookies", return_value=cookies), \
                patch.object(rn, "_DEFAULT_BACKEND", expired_backend):
            with self.assertRaises(CORE.ArchiveError) as ctx:
                CORE._xiaohongshu_full_inventory(f"https://www.xiaohongshu.com/user/profile/{uid}", "builtin")
            self.assertEqual(ctx.exception.code, "reauthentication_required")

        captcha_backend = rn.NativeRedbookBackend(
            client_factory=lambda c, p: rn.XhsClient(
                c,
                p,
                transport=lambda *a: rn.HttpResponse(461, {"verifytype": "102", "verifyuuid": "u1"}, b""),
                sleep_fn=lambda _: None,
            )
        )
        with patch.dict(os.environ, {"WECHAT_REDBOOK_NATIVE": "1"}, clear=False), \
                patch.object(subprocess, "Popen", side_effect=AssertionError("forbid Popen")), \
                patch.object(subprocess, "run", side_effect=AssertionError("forbid run")), \
                patch.object(CORE, "_load_xhs_domain_cookies", return_value=cookies), \
                patch.object(rn, "_DEFAULT_BACKEND", captcha_backend):
            with self.assertRaises(CORE.ArchiveError) as ctx:
                CORE._redbook_read_note(
                    "https://www.xiaohongshu.com/explore/660000000000000000000033?xsec_token=t3",
                    "builtin",
                )
            self.assertEqual(ctx.exception.code, "reauthentication_required")

    def test_default_windows_mode_uses_native_and_allows_opt_out(self):
        env_clean = {k: v for k, v in os.environ.items() if k not in {"WORKS_IOS", "WECHAT_REDBOOK_NATIVE"}}
        with patch.dict(os.environ, env_clean, clear=True):
            self.assertTrue(CORE._use_native_redbook())
        with patch.dict(os.environ, {**env_clean, "WECHAT_REDBOOK_NATIVE": "0"}, clear=True):
            self.assertFalse(CORE._use_native_redbook())


if __name__ == "__main__":
    unittest.main()
