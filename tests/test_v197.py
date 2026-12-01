import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import app_runtime
import engine
import favorite_authors
import server

CORE = engine.get_mod()
SOURCE = Path(__file__).resolve().parents[1]


class V197FeatureTests(unittest.TestCase):
    def test_version_ui_help_and_download_rate_tip(self):
        self.assertRegex(app_runtime.VERSION, r"^\d+\.\d+\.\d+$")
        html = (SOURCE / "index.html").read_text(encoding="utf-8")
        self.assertIn(f"<title>作品下载助手 v{app_runtime.VERSION}</title>", html)
        self.assertIn(f"<h1>作品下载助手 v{app_runtime.VERSION}</h1>", html)
        self.assertIn("<strong>建议每3小时一次性下载不超120条作品</strong>", html)
        self.assertIn('id="btn-help"', html)
        self.assertIn('data-tip="帮助"', html)
        self.assertIn('id="help-dialog"', html)
        for n in range(1, 9):
            self.assertIn(f"{n}. ", html)
        self.assertIn('id="btn-pause"', html)
        self.assertIn('id="author-history-dialog"', html)
        self.assertIn('id="ext-sync-dialog"', html)
        self.assertIn("右上角「开发者模式」", html)
        self.assertIn("加载未打包的扩展程序", html)
        self.assertIn("右下角「开发人员模式」", html)
        self.assertIn("加载解压缩的扩展", html)
        self.assertIn("drive + 'WorksDownloader'", html)
        self.assertTrue((SOURCE / "app_icon.ico").is_file())
        self.assertTrue((SOURCE / "app_icon.png").is_file())
        self.assertTrue((SOURCE / "browser-extension" / "manifest.json").is_file())

    def test_favorite_author_history_tracks_changes_and_legacy(self):
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td)
            with patch.object(app_runtime, "DATA_DIR", data_dir):
                manifest_v1 = {
                    "platform": "douyin",
                    "creator": {
                        "id": "u_1001",
                        "name": "旧昵称",
                        "account": "old_acct",
                        "avatar": "https://p3-pc.douyinpic.com/avatar1.jpg",
                        "url": "https://www.douyin.com/user/u_1001",
                    },
                    "inventory": {"captured_at": "2026-11-20T10:00:00Z", "complete": True, "items": [{"id": "w1"}]},
                }
                key = favorite_authors.keep("batch-1", manifest_v1, "firefox")
                manifest_v2 = {
                    "platform": "douyin",
                    "creator": {
                        "id": "u_1001",
                        "name": "新昵称",
                        "account": "new_acct",
                        "avatar": "https://p3-pc.douyinpic.com/avatar2.jpg",
                        "url": "https://www.douyin.com/user/u_1001",
                    },
                    "inventory": {"captured_at": "2026-11-25T10:00:00Z", "complete": True, "items": [{"id": "w1"}, {"id": "w2"}]},
                }
                favorite_authors.record_inventory("batch-2", "douyin", manifest_v2["creator"], lambda _: manifest_v2, "firefox")
                hist = favorite_authors.get_history(key)
                self.assertIsNotNone(hist)
                self.assertEqual(len(hist["history"]), 2)
                self.assertEqual(hist["history"][0]["name"], "新昵称")
                self.assertEqual(hist["history"][0]["account"], "new_acct")
                self.assertEqual(hist["history"][1]["name"], "旧昵称")
                self.assertEqual(hist["history"][1]["account"], "old_acct")

    def test_pause_and_cross_reboot_restore_and_resume_prep(self):
        with tempfile.TemporaryDirectory() as td:
            data_dir = Path(td) / "data"
            data_dir.mkdir()
            root = Path(td) / "archive"
            job_id = "batch-20261125T080000Z-abcdef12"
            child_id = "content-20261125T080001Z-12345678"
            (root / "jobs" / job_id).mkdir(parents=True)
            (root / "jobs" / child_id).mkdir(parents=True)
            (root / "jobs" / job_id / "manifest.json").write_text(
                json.dumps({
                    "kind": "creator_batch",
                    "platform": "douyin",
                    "status": "processing",
                    "selection": {"ids": ["1", "2"]},
                    "inventory": {"items": [{"id": "1", "child_job_id": child_id}, {"id": "2", "child_job_id": None}]},
                }),
                encoding="utf-8",
            )
            (root / "jobs" / child_id / "manifest.json").write_text(
                json.dumps({"platform": "douyin", "status": "waiting_for_reauthentication", "retry_at": 9999999999}),
                encoding="utf-8",
            )
            # Simulate saved paused state before reboot
            (data_dir / "last-download.json").write_text(
                json.dumps({
                    "job_id": job_id,
                    "ids": ["1", "2"],
                    "platform": "douyin",
                    "archive_root": str(root),
                    "total": 2,
                    "completed": 0,
                    "failed": 0,
                    "processing": 2,
                    "status": "paused",
                    "finished": True,
                    "running": False,
                    "prepared": True,
                }),
                encoding="utf-8",
            )
            with patch.object(app_runtime, "DATA_DIR", data_dir), patch.dict(engine.JOB_ROOTS, {}, clear=True):
                runner = server.DownloadRunner()
                snap = runner.snapshot()
                self.assertEqual(snap["status"], "paused")
                self.assertEqual(snap["job_id"], job_id)
                self.assertEqual(engine.JOB_ROOTS.get(job_id), root.resolve())
                prep = engine.prepare_resume_selection(job_id, ["1", "2"], archive_root=str(root), browser="builtin")
                self.assertTrue(prep["ok"])
                self.assertEqual(prep["requeued"], 1)
                updated_child = json.loads((root / "jobs" / child_id / "manifest.json").read_text(encoding="utf-8"))
                self.assertEqual(updated_child["status"], "queued")
                self.assertEqual(updated_child["retry_at"], 0)

    def test_five_platform_extension_and_manual_cookie_sync(self):
        with tempfile.TemporaryDirectory() as td:
            cookie_dir = Path(td) / "cookies"
            root = Path(td) / "archive"
            with patch.object(CORE, "platform_cookie_jar", side_effect=lambda p: cookie_dir / f"{p}.txt"):
                for plat, dom, cname in (
                    ("douyin", ".douyin.com", "sessionid"),
                    ("xiaohongshu", ".xiaohongshu.com", "web_session"),
                    ("weibo", ".weibo.com", "SUB"),
                    ("x", ".x.com", "auth_token"),
                    ("bilibili", ".bilibili.com", "SESSDATA"),
                ):
                    res = CORE.save_extension_cookies(
                        plat,
                        [{"name": cname, "value": "val_123", "domain": dom, "path": "/", "secure": True, "httponly": True}],
                        root,
                        source_browser="chrome",
                    )
                    self.assertTrue(res["ok"], plat)
                    jar = CORE.extract_platform_browser_cookies(plat, "builtin")
                    self.assertIn(cname, {c.name for c in jar})
                summary = CORE.cookie_status_summary()
                self.assertEqual(set(summary.keys()), {"douyin", "xiaohongshu", "weibo", "x", "bilibili"})
                for plat in summary:
                    self.assertTrue(summary[plat]["imported"], plat)
                    self.assertEqual(summary[plat]["source"], "chrome")

    def test_bilibili_guest_seasons_series_fallback_on_412(self):
        def fake_api_get(opener, cookie_header, path, query, *, referer="", sign_wbi=False):
            if path == "/x/web-interface/card":
                return {"card": {"name": "测试UP", "face": "https://i0.hdslb.com/bfs/face/demo.jpg", "sign": "bio"}}
            if path == "/x/space/wbi/arc/search":
                raise CORE.ArchiveError("bilibili_rate_limited", "HTTP 412", 69)
            if path == "/x/polymer/web-space/home/seasons_series":
                return {
                    "items_lists": {
                        "seasons_list": [
                            {
                                "meta": {"season_id": 100},
                                "archives": [
                                    {"bvid": "BV1ab411c7mD", "title": "合集视频1", "pubdate": 1700000000, "pic": "https://i0.hdslb.com/bfs/archive/1.jpg"}
                                ],
                            }
                        ],
                        "series_list": [],
                    }
                }
            if path == "/x/polymer/web-space/seasons_archives_list":
                return {"archives": []}
            return {}

        with patch.object(CORE, "_bili_ensure_guest_buvid", return_value={"b3": "x", "b4": "y", "b_nut": "1"}), \
                patch.object(CORE, "_bili_api_get", side_effect=fake_api_get), \
                patch.object(CORE, "bilibili_creator_collections", return_value=[]):
            creator, items, _ = CORE.bilibili_creator_inventory("https://space.bilibili.com/946974", guest_only=True)
        self.assertEqual(creator["name"], "测试UP")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["id"], "BV1ab411c7mD")

    def test_first_time_default_dir_uses_drive_workdownloader(self):
        if sys.platform == "win32":
            with patch.object(engine.Path, "is_dir", autospec=True,
                              side_effect=lambda p: str(p).upper() in {"C:\\", "D:\\"}), \
                    patch("ctypes.windll.kernel32.GetDriveTypeW",
                          side_effect=lambda root: 3 if root in {"C:\\", "D:\\"} else 1):
                d = engine._default_download_dir()
                self.assertEqual(d.name, "WorksDownloader")
                self.assertEqual(d.parent, Path(d.anchor))


if __name__ == "__main__":
    unittest.main()
