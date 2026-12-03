from contextlib import ExitStack
from io import BytesIO
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from PIL import Image


class Previews(TestCase):
    @classmethod
    def setUpClass(cls):
        stack = ExitStack()
        cls.addClassCleanup(stack.close)
        private = Path(stack.enter_context(TemporaryDirectory()))
        stack.enter_context(patch.dict("os.environ", {
            "WORKS_ASSISTANT_DATA": str(private / "settings"),
            "WORKS_DESTINATION_BASE": str(private / "archive"),
            "WORKS_ANDROID": "1",
        }))
        stack.enter_context(patch.object(sys, "path", [str(Path(__file__).resolve().parents[1] / "core"), *sys.path]))
        import engine
        cls.engine = engine
        gray = BytesIO()
        Image.new("RGB", (128, 96), "#7e7e7e").save(gray, "PNG")
        cls.png = gray.getvalue()

    def test_nonnumeric_platform_covers_are_cached_as_jpeg(self):
        cases = (
            ("bilibili", "BV1aa2bb3ccD", "https://i0.hdslb.com/bfs/archive/sample.png"),
            ("weibo", "QXk2Jp", "https://wx1.sinaimg.cn/large/sample.png"),
        )
        for platform, work_id, picture in cases:
            with self.subTest(platform=platform), TemporaryDirectory() as directory:
                root = Path(directory)
                item = {"id": work_id, "_platform": platform, "preview_urls": [picture]}
                opener = TestOpener(self.png)
                with patch.object(self.engine, "build_opener", return_value=opener), patch.object(
                    self.engine, "_http_opener_with_weibo_cookie", return_value=opener
                ):
                    preview = self.engine.cache_remote_preview(item, root=root)
                self.assertEqual(opener.addresses, [picture])
                self.assertEqual(preview, root / ".preview" / (work_id + ".jpg"))
                self.assertEqual(self.engine.preview_status([item], root=root)["ready"], [work_id])
                with Image.open(preview) as image:
                    self.assertEqual(image.format, "JPEG")
                    self.assertEqual(image.size, (128, 96))

    def test_invalid_work_id_cannot_write_outside_preview_directory(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            item = {"id": "../bad", "_platform": "weibo"}
            self.assertIsNone(self.engine.cache_remote_preview(item, (self.png, "image/png"), root=root))
            self.assertEqual(list(root.iterdir()), [])


class TestOpener:
    def __init__(self, body):
        self.body = body
        self.addresses = []

    def open(self, url, timeout):
        self.addresses.append(url)
        return BytesIO(self.body)
