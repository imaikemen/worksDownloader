from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from unittest import TestCase, main
from unittest.mock import patch


SOURCE = Path(__file__).resolve().parents[1] / "core/wechat-archive/scripts/wechat_archive.py"
SPEC = spec_from_file_location("android_download_core", SOURCE)
CORE = module_from_spec(SPEC)
SPEC.loader.exec_module(CORE)


class ShareLinks(TestCase):
    def test_markdown_share_uses_the_destination_and_drops_the_share_code(self):
        text = (
            "2- 长按复制此条消息，打开抖音搜索，查看TA的更多作品。 "
            "[https://v.douyin.com/3WTZfuEIRV4/](https://v.douyin.com/3WTZfuEIRV4/) "
            "[2@8.com](mailto:2@8.com) :8pm"
        )
        expected = ("https://v.douyin.com/3WTZfuEIRV4/", "douyin")
        self.assertEqual(CORE.shared_submission_url(text), expected)
        self.assertEqual(CORE.shared_submission_url(
            "查看 [https://v.douyin.com/label/](https:\\/\\/v.douyin.com\\/3WTZfuEIRV4\\/)"
        ), expected)

    def test_share_text_accepts_escaped_scheme_and_keeps_query(self):
        url, platform = CORE.shared_submission_url(
            "2- 长按复制，查看更多作品。\nhttps\\://v.douyin.com/Example/\n2@8.com :8pm"
        )
        self.assertEqual((url, platform), ("https://v.douyin.com/Example/", "douyin"))
        url, platform = CORE.shared_submission_url(
            "说明 https://example.org/ 【https://www.xiaohongshu.com/explore/64a000000000000000000001"
            "?xsec_token=sample%2Btoken%3D&amp;xsec_source=app_share】 小红书分享"
        )
        self.assertEqual((url, platform), (
            "https://www.xiaohongshu.com/explore/64a000000000000000000001"
            "?xsec_token=sample%2Btoken%3D&xsec_source=app_share", "xiaohongshu"
        ))
        with self.assertRaises(CORE.ArchiveError):
            CORE.shared_submission_url("长按复制纯口令 2@8.com :8pm")

    def test_redirect_is_normalized_before_requesting_target_page(self):
        cases = [
            ("https://v.douyin.com/Test/", "https://www.iesdouyin.com/share/user/MS4wDemo?sec_uid=MS4wDemo",
             "https://www.douyin.com/user/MS4wDemo", True),
            ("https://v.douyin.com/Test/", "https://www.iesdouyin.com/share/note/71900001/",
             "https://www.douyin.com/note/71900001", False),
            ("https://xhslink.com/a/Test", "https://www.rednote.com/user/profile/64a000000000000000000001?xsec_token=t",
             "https://www.rednote.com/user/profile/64a000000000000000000001?xsec_token=t", True),
            ("https://xhslink.cn/o/Test", "https://www.xiaohongshu.com/discovery/item/64a000000000000000000001?xsec_token=t",
             "https://www.xiaohongshu.com/discovery/item/64a000000000000000000001?xsec_token=t", False),
            ("https://b23.tv/Test", "https://m.bilibili.com/space/1700001",
             "https://space.bilibili.com/1700001/video", True),
            ("https://t.cn/Test", "https://m.weibo.cn/profile/1700001",
             "https://weibo.com/u/1700001", True),
            ("https://t.co/Test", "https://mobile.twitter.com/example_user/status/1770000001?ref=sample",
             "https://x.com/example_user/status/1770000001", False),
        ]

        for short, location, expected, creator in cases:
            with self.subTest(short=short, location=location):
                _, platform = CORE.submission_url(short)
                case = self

                def opening(handler):
                    class Opener:
                        def open(self, request, timeout):
                            handler.redirect_request(request, None, 302, "Found", {}, location)
                            case.fail("The share destination should be used without requesting its landing page")
                    return Opener()

                with patch.object(CORE, "assert_public_dns"), patch.object(CORE, "build_opener", side_effect=opening):
                    result = CORE.resolve_transparent_core_url(short, platform)
                self.assertEqual(result, expected)
                self.assertEqual(CORE.is_creator_profile_url(result, platform), creator)

    def test_short_link_rejects_unrelated_redirect(self):
        def opening(handler):
            class Opener:
                def open(self, request, timeout):
                    return handler.redirect_request(request, None, 302, "Found", {}, "https://example.org/user/1")
            return Opener()

        with patch.object(CORE, "assert_public_dns"), patch.object(CORE, "build_opener", side_effect=opening):
            with self.assertRaises(CORE.ArchiveError) as failure:
                CORE.resolve_transparent_core_url("https://v.douyin.com/Test/", "douyin")
        self.assertEqual(failure.exception.code, "host_not_allowed")


if __name__ == "__main__":
    main()
