import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app_runtime
import download_history
import engine
import favorite_authors

CORE = engine.get_mod()
PROJECT = Path(__file__).resolve().parents[1]


class V200PublicReleaseTests(unittest.TestCase):
    def test_app_branding_isolation_and_version(self):
        self.assertEqual(app_runtime.APP_NAME, "作品鉴赏downloader")
        self.assertEqual(app_runtime.VERSION, "2.1.1")
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("WORKS_ASSISTANT_DATA", None)
            default_data = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData/Local") / "WorksAppreciationDownloader"
            self.assertEqual(default_data.name, "WorksAppreciationDownloader")
            self.assertEqual(CORE.local_data_root().name, "WorksAppreciationDownloader")
        with tempfile.TemporaryDirectory() as td:
            with patch.dict(os.environ, {"WORKS_ASSISTANT_DATA": td}, clear=False):
                self.assertEqual(CORE.local_data_root(), Path(td))
        html = (PROJECT / "index.html").read_text("utf-8")
        self.assertIn("<title>作品下载助手 v2.1.1</title>", html)
        self.assertIn("<h1>作品下载助手 v2.1.1</h1>", html)
        self.assertIn('href="https://github.com/imaikemen/worksdownloader" target="_blank"', html)
        self.assertIn('id="archive-root"', html)
        self.assertIn('id="ext-sync-dialog"', html)
        self.assertTrue((PROJECT / "app_icon.ico").is_file())
        self.assertTrue((PROJECT / "app_icon.png").is_file())
        self.assertTrue((PROJECT / "browser-extension" / "manifest.json").is_file())
        self.assertTrue((PROJECT / "browser-extension" / "popup.html").is_file())
        self.assertTrue((PROJECT / "browser-extension" / "popup.js").is_file())

    def test_personal_upgrade_reuses_existing_data(self):
        with tempfile.TemporaryDirectory() as td:
            personal = Path(td) / "WorksDownloader"
            public = Path(td) / "WorksAppreciationDownloader"
            personal.mkdir()
            (personal / "favorite-authors.json").write_text("{}", encoding="utf-8")
            with patch.dict(os.environ, {"LOCALAPPDATA": td}, clear=False):
                self.assertEqual(app_runtime.windows_data_dir(), personal)
                public.mkdir()
                (public / "settings.json").write_text("{}", encoding="utf-8")
                self.assertEqual(app_runtime.windows_data_dir(), public)

    def test_five_platforms_enabled_and_clean_core_layout(self):
        expected_platforms = {"douyin", "xiaohongshu", "weibo", "x", "bilibili"}
        self.assertEqual(engine.PLATFORMS, expected_platforms)
        self.assertEqual(set(engine.AUTHOR_PLATFORMS.keys()), expected_platforms)
        self.assertEqual(favorite_authors.PLATFORMS, expected_platforms)
        self.assertEqual(download_history.PLATFORMS, expected_platforms)

        self.assertTrue((PROJECT / "core" / "media_archive.py").is_file())
        self.assertFalse((PROJECT / "wechat-archive").exists())
        self.assertTrue((CORE.transparent_core_root() / "yt_dlp" / "__init__.py").is_file())

        for unsupported in (
            "https://www.youtube.com/watch?v=demo",
            "https://www.tiktok.com/@demo",
        ):
            with self.assertRaises(CORE.ArchiveError) as ctx:
                CORE.submission_url(unsupported)
            self.assertEqual(ctx.exception.code, "unsupported_url", unsupported)

    def test_default_download_path_uses_drive_worksdownloader_not_personal_path(self):
        default_dir = engine._DEFAULT_DOWNLOAD_DIR.resolve()
        self.assertEqual(default_dir.name, "WorksDownloader")
        if sys.platform == "win32":
            self.assertEqual(default_dir.parent, Path(default_dir.anchor))
            self.assertNotIn("\\Users\\", str(default_dir))
        with tempfile.TemporaryDirectory() as td:
            cfg = Path(td) / "settings.json"
            clean_env = {k: v for k, v in os.environ.items() if k not in {"WORKS_ARCHIVE_ROOT", "WECHAT_ARCHIVE_ROOT", "WORKS_DESTINATION_BASE"}}
            with patch.dict(os.environ, clean_env, clear=True), \
                    patch.object(engine, "_EXPLICIT_ROOT", ""), \
                    patch.object(app_runtime, "CONFIG_PATH", cfg), \
                    patch.object(engine, "_CONFIG_PATH", cfg), \
                    patch.object(engine, "_DESTINATION", default_dir):
                self.assertFalse(engine.is_destination_configured())
                self.assertEqual(engine.get_destination_base(), default_dir)
                self.assertEqual(set(engine.platform_paths_for_base().keys()), {"douyin", "xiaohongshu", "weibo", "x", "bilibili"})
        html = (PROJECT / "index.html").read_text("utf-8")
        self.assertNotIn("drive + '作品提取'", html)
        self.assertNotIn("drive + 'workdownloader'", html)
        self.assertIn("drive + 'WorksDownloader'", html)

    def test_privacy_and_compliance_audit_passes(self):
        audit_script = PROJECT / "scripts" / "privacy_audit.py"
        self.assertTrue(audit_script.is_file())
        res = subprocess.run([sys.executable, str(audit_script)], cwd=str(PROJECT), capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("0 issues", res.stdout)


if __name__ == "__main__":
    unittest.main()
