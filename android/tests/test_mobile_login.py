from importlib.util import module_from_spec, spec_from_file_location
from http.cookiejar import HTTPONLY_ATTR
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import Mock, patch


SOURCE = Path(__file__).resolve().parents[1] / "core/wechat-archive/scripts/wechat_archive.py"
SPEC = spec_from_file_location("mobile_login_core", SOURCE)
CORE = module_from_spec(SPEC)
SPEC.loader.exec_module(CORE)


def cookie(name, domain, path="/", value="fixture"):
    return {"name": name, "domain": domain, "path": path, "value": value, "secure": True,
            "host_only": not domain.startswith("."), "httponly": True}


def json_reply(body):
    response = BytesIO(body)
    response.headers = {}
    return response


class MobileLogin(TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.enterContext(patch.object(CORE, "local_data_root", return_value=self.root))
        self.enterContext(patch.dict("os.environ", {"WORKS_ANDROID": "1"}))

    def save(self, platform, *records, mobile_sync=True):
        return CORE.save_webview_cookies(platform, list(records), self.root, mobile_sync=mobile_sync)

    def assertNeedsLogin(self, platform, *records):
        with self.assertRaises(CORE.ArchiveError) as failure:
            self.save(platform, *records)
        self.assertEqual(failure.exception.code, "mobile_login_context_missing")

    def test_old_visitor_cookie_is_marked_incomplete(self):
        for platform, record in (
            ("douyin", cookie("ttwid", "www.douyin.com")),
            ("weibo", cookie("SUB", "passport.weibo.com")),
        ):
            with self.subTest(platform=platform):
                self.save(platform, record, mobile_sync=False)
                state = CORE.cookie_status_summary()[platform]
                self.assertTrue(state["needs_sync"])
                self.assertFalse(state["has_session"])
                self.assertNeedsLogin(platform, record)

    def test_douyin_uses_scoped_identity_and_retains_previous_session(self):
        token = cookie("sessionid", ".douyin.com")
        identifier = cookie("UIFID", "www.douyin.com", "/aweme/v1/web/", "fixture==")
        self.assertTrue(self.save("douyin", token, identifier)["ok"])
        saved = CORE.platform_cookie_jar("douyin")
        before = saved.read_bytes()
        jar = CORE.load_saved_platform_cookies("douyin")
        identity = next(item for item in jar if item.name == "UIFID")
        self.assertFalse(identity.domain_specified)
        self.assertEqual(identity.path, "/aweme/v1/web/")
        self.assertTrue(identity.has_nonstandard_attr(HTTPONLY_ATTR))
        self.assertIsNone(identity.expires)
        self.assertNotIn("UIFID", CORE._request_cookie_values(jar, "https://www.douyin.com/"))
        self.assertEqual(CORE._request_cookie_values(jar, CORE._DOUYIN_INVENTORY_URL)["UIFID"], "fixture==")
        self.assertNeedsLogin("douyin", token, cookie("UIFID", "sso.douyin.com"))
        self.assertNeedsLogin("douyin", token, cookie("UIFID", "www.douyin.com", "/passport/"))
        self.assertNeedsLogin("douyin", identifier)
        self.assertEqual(saved.read_bytes(), before)

    def test_legacy_cookie_expiry_zero_is_read_as_a_session(self):
        saved = CORE.platform_cookie_jar("douyin")
        saved.parent.mkdir()
        saved.write_text(
            "# Netscape HTTP Cookie File\n"
            "www.douyin.com\tFALSE\t/aweme/\tTRUE\t0\tUIFID\tfixture\n"
            ".douyin.com\tTRUE\t/\tTRUE\t0\tsessionid\tfixture\n"
            "www.douyin.com\tFALSE\t/\tTRUE\t1\texpired\tfixture\n", encoding="utf-8",
        )
        jar = CORE.load_saved_platform_cookies("douyin")
        values = CORE._request_cookie_values(jar, CORE._DOUYIN_INVENTORY_URL)
        self.assertEqual(set(values), {"UIFID", "sessionid"})
        self.assertTrue(CORE.cookie_status_summary()["douyin"]["has_session"])

    def test_weibo_checks_main_site_and_defers_overwrite_until_verified(self):
        records = (
            cookie("SUB", "weibo.com", "/ajax/"),
            cookie("XSRF-TOKEN", "passport.weibo.com", value="different-fixture"),
            cookie("XSRF-TOKEN", "weibo.com", "/ajax/", "main-fixture"),
        )
        opener = Mock()
        with patch.object(CORE, "build_opener", return_value=opener):
            opener.open.return_value = json_reply(b'{"ok":1,"data":{"login":true}}')
            self.assertTrue(self.save("weibo", *records)["ok"])
            request = opener.open.call_args.args[0]
            self.assertEqual(request.full_url, CORE._WEIBO_SESSION_URL)
            self.assertEqual(request.get_header("X-xsrf-token"), "main-fixture")
            saved = CORE.platform_cookie_jar("weibo")
            before = saved.read_bytes()
            opener.open.return_value = json_reply(b'{"ok":-100,"msg":"visitor"}')
            self.assertNeedsLogin("weibo", cookie("SUB", "weibo.com", value="visitor-fixture"))
            self.assertEqual(saved.read_bytes(), before)
        state = CORE.cookie_status_summary()["weibo"]
        self.assertTrue(state["has_session"])
        self.assertFalse(state["unverified"])

    def test_xiaohongshu_and_rednote_remain_separate(self):
        for platform in ("xiaohongshu", "rednote"):
            self.assertTrue(self.save(platform, cookie("a1", "." + platform + ".com"),
                                     cookie("web_session", "." + platform + ".com"))["ok"])
        domains = CORE.cookie_status_summary()["xiaohongshu"]["domains"]
        self.assertTrue(domains["xhs"]["has_session"])
        self.assertTrue(domains["rednote"]["has_session"])
