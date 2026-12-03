from contextlib import closing
from io import BytesIO
from pathlib import Path
import tempfile
import time
import unittest
from unittest.mock import patch

from PIL import Image

import app_runtime
import download_history
import engine
import favorite_authors
import server


PLATFORM = "xiaohongshu"
CREATOR_ID = "600000000000000000000001"
FIRST_ID = "610000000000000000000001"
SECOND_ID = "610000000000000000000002"
PROFILE = {"id": CREATOR_ID, "name": "春风作者", "account": "888",
           "url": f"https://www.xiaohongshu.com/user/profile/{CREATOR_ID}"}


def inventory(items, captured="2026-11-20T00:00:00Z"):
    return {"platform": PLATFORM, "creator": PROFILE,
            "inventory": {"complete": True, "captured_at": captured, "items": items}}


def work(work_id, title):
    return {"id": work_id, "title": title, "published_at": 1795147200,
            "url": f"https://www.xiaohongshu.com/explore/{work_id}", "media_kind": "image_gallery"}


class UpdateAndHistoryTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        data = self.root / "data"
        data.mkdir()
        self.enterContext(patch.object(app_runtime, "DATA_DIR", data))
        self.enterContext(patch.object(engine, "get_destination_base", return_value=self.root))
        self.enterContext(patch.object(engine, "ARCHIVE_ROOT", self.root))
        self.enterContext(patch.object(engine, "_EXPLICIT_ROOT", ""))
        self.enterContext(patch.object(engine, "JOB_ROOTS", {}))

    def wait_for_automatic_work(self, runner):
        until = time.monotonic() + 8
        while runner.automatic_view()["active"] and time.monotonic() < until:
            time.sleep(0.02)
        self.assertFalse(runner.automatic_view()["active"])

    def test_automatic_work_waits_uses_originals_and_preserves_manual_resume(self):
        key = favorite_authors.keep("baseline", inventory([{"id": "old"}]), "firefox")
        records = favorite_authors._read()
        records[key].pop("auto_download")
        app_runtime.atomic_json(favorite_authors._path(), records)
        items = [work(FIRST_ID, "湖畔新作"), work(SECOND_ID, "森林新作")]
        runner = server.DownloadRunner()

        def check():
            favorite_authors._check_all(list(favorite_authors._read().values()),
                                        lambda *_: (PROFILE, items), None, None,
                                        on_updates=runner.queue_automatic)

        check()
        self.assertFalse(favorite_authors.view()["authors"][0]["auto_download"])
        self.assertFalse(runner.automatic_view()["active"])
        self.assertIsNone(favorite_authors.automatic_batch(key))

        favorite_authors.set_auto_download(key, True)
        runner.state.update(job_id="earlier-manual", status="paused", finished=True)
        runner.persist()
        manual_state = runner.snapshot()
        saved_resume = runner.state_path().read_bytes()
        core = engine.get_mod()
        image = BytesIO()
        Image.new("RGB", (24, 16), "red").save(image, "PNG")
        original_a = "https://ci.xiaohongshu.com/sample-a"
        original_b = "https://ci.xiaohongshu.com/sample-b"
        derivative = "https://ci.xiaohongshu.com/sample-b!thumbnail"
        sources = {FIRST_ID: original_a, SECOND_ID: derivative}

        def info(manifest, root, url, browser):
            source = sources[manifest["content_id"]]
            return {"id": manifest["content_id"], "title": manifest["title"], "_xhs_note_type": "normal",
                    "thumbnails": [{"url": source, "original_urls": [source], "width": 24, "height": 16}]}, url

        with patch.object(core, "xhs_work_source", side_effect=lambda manifest: (manifest["source"], "firefox")), \
                patch.object(core, "xhs_work_info", side_effect=info), \
                patch.object(core, "fetch_limited", side_effect=lambda url, **_: (image.getvalue(), "image/png", url)) as fetch:
            with runner.idle:
                runner.running = True
            try:
                check()
                self.assertTrue(runner.automatic_view()["active"])
                self.assertFalse(runner.automatic_view()["running"])
                self.assertEqual(download_history.automatic_page()["total"], 0)
            finally:
                with runner.idle:
                    runner.running = False
                    runner.idle.notify_all()
            self.wait_for_automatic_work(runner)

            ready = download_history.automatic_page()["items"]
            self.assertEqual([row["work_id"] for row in ready], [FIRST_ID])
            self.assertEqual(ready[0]["author_name"], PROFILE["name"])
            self.assertIn("原画质", ready[0]["quality"])
            folder = engine.get_archive_root(PLATFORM) / "春风作者（888）"
            self.assertEqual(Path(ready[0]["folder"]), folder)
            self.assertEqual(len(list(folder.glob("*.png"))), 1)
            self.assertIsNotNone(download_history.entry(PLATFORM, SECOND_ID, failure=True))
            self.assertEqual([item["id"] for item in favorite_authors.automatic_batch(key)[2]], [SECOND_ID])

            favorite_authors.record_inventory("manual-new-baseline", PLATFORM, PROFILE,
                                              lambda _: inventory(items, "2026-11-21T00:00:00Z"))
            self.assertTrue(favorite_authors.view()["authors"][0]["auto_download"])
            sources[SECOND_ID] = original_b
            check()
            self.wait_for_automatic_work(runner)
            self.assertEqual(download_history.automatic_page()["total"], 2)
            self.assertEqual(len(list(folder.glob("*.png"))), 2)
            self.assertIsNone(favorite_authors.automatic_batch(key))
            self.assertIsNone(download_history.entry(PLATFORM, SECOND_ID, failure=True))
            self.assertEqual([call.args[0] for call in fetch.call_args_list], [original_a, original_b])
        self.assertEqual(runner.snapshot(), manual_state)
        self.assertEqual(runner.state_path().read_bytes(), saved_resume)

    def test_canceling_opt_in_clears_pending_work(self):
        key = favorite_authors.keep("baseline", inventory([{"id": "old"}]), "firefox")
        favorite_authors.set_auto_download(key, True)
        queued = []
        favorite_authors._check_all(list(favorite_authors._read().values()),
                                    lambda *_: (PROFILE, [work(FIRST_ID, "湖畔新作")]), None, None,
                                    on_updates=queued.extend)
        self.assertEqual(queued, [key])
        favorite_authors.set_auto_download(key, False)
        self.assertFalse(favorite_authors.view()["authors"][0]["auto_download"])
        self.assertIsNone(favorite_authors.automatic_batch(key))

    def test_searches_both_statuses_beyond_first_page_and_recovers_legacy_names(self):
        rows = [(PLATFORM, str(i), "普通作品", "success", f"2026-11-23T{(i % 24):02}:00:00Z", "", "", "")
                for i in range(28)]
        rows.extend([
            (PLATFORM, FIRST_ID, "湖畔散步", "success", "2026-11-22T00:00:00Z", "", "", ""),
            (PLATFORM, SECOND_ID, "松林小径", "failure", "2026-11-21T00:00:00Z", "failed", "", ""),
        ])
        download_history.save(rows)
        self.assertNotIn(FIRST_ID, {item["work_id"] for item in download_history.page()["success"]["items"]})
        path = self.root / "jobs" / "batch-20261120T000000Z-abcd1234" / "manifest.json"
        app_runtime.atomic_json(path, inventory([work(FIRST_ID, "湖畔散步"), work(SECOND_ID, "松林小径")]))
        with closing(download_history.connect()) as database, database:
            database.execute("INSERT INTO imported_author_roots VALUES (?)", (str(self.root),))
        download_history.import_author_links([self.root])
        by_author = download_history.page(query="春")
        self.assertEqual([item["work_id"] for item in by_author["success"]["items"]], [FIRST_ID])
        self.assertEqual([item["work_id"] for item in by_author["failure"]["items"]], [SECOND_ID])
        by_title = download_history.page(query="湖")
        self.assertEqual(by_title["success"]["items"][0]["author_name"], PROFILE["name"])
        self.assertEqual(by_title["failure"]["total"], 0)
        self.assertEqual(by_title["failure"]["all_total"], 1)
        self.assertEqual(download_history.page(query="湖散")["success"]["total"], 1)
        self.assertEqual(download_history.automatic_page()["total"], 0)
