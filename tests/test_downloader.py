import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

spec = importlib.util.spec_from_file_location(
    "gva", Path(__file__).resolve().parents[1] / "src/gva_downloader_2.1.py"
)
gva = importlib.util.module_from_spec(spec)
sys.modules["gva"] = gva
spec.loader.exec_module(gva)


class Downloads(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.ui = MagicMock()
        self.history = MagicMock()
        self.urls = [f"https://example.org/{i}" for i in range(3)]

    def test_playlist_range_and_final_audio_history(self):
        dl = gva.PlaylistDownloader(self.ui, MagicMock(), self.history)
        path = self.root / "recording.mp3"
        path.touch()

        def engine(opts):
            opts["post_hooks"][-1](str(path))
            return MagicMock()

        entries = [{"url": self.urls[0], "title": "Demo"}] * 7
        with patch.object(gva.yt_dlp, "YoutubeDL", side_effect=engine) as mock:
            dl._process_playlist_loop(entries, [5, 6, 7], {"outtmpl": "%(playlist_index)s"},
                                      "192", "audio", "mp3")
        self.assertEqual([c.args[0] for c in self.ui.rule.call_args_list],
                         ["[1/3] Demo", "[2/3] Demo", "[3/3] Demo"])
        self.assertEqual(mock.call_args.args[0]["outtmpl"], "7")
        self.assertEqual(self.history.add.call_args.kwargs["output_path"], str(path))
        self.assertEqual(self.history.add.call_args.kwargs["fmt"], "mp3")

    def test_missing_file_is_not_success(self):
        with patch.object(gva.yt_dlp, "YoutubeDL") as engine:
            engine.return_value.__enter__.return_value.prepare_filename.return_value = str(self.root / "missing")
            with self.assertRaises(FileNotFoundError):
                gva.download_file(self.urls[0], {})

    def test_pause_retry_and_clear_queue(self):
        dl = gva.BatchDownloader(self.ui, MagicMock(), self.history)
        queue = self.root / "pending.json"
        with patch.object(gva.Downloader, "run", side_effect=[True, None, KeyboardInterrupt]):
            dl.process(queue, "video", self.urls)
        data = json.loads(queue.read_text())
        self.assertEqual(data["urls"], self.urls[1:])
        with patch.object(gva.Downloader, "run", return_value=True) as run:
            dl.process(queue, **data)
        self.assertEqual(run.call_count, 2)
        self.assertFalse(queue.exists())

    def test_bad_saved_link_rejected(self):
        dl = gva.BatchDownloader(self.ui, MagicMock(), self.history)
        with patch.object(gva.AudioDownloader, "run") as run:
            dl.process(self.root / "pending.json", "audio", ["invalid"])
        run.assert_not_called()


class Navigation(unittest.TestCase):
    def test_main_and_submenus(self):
        import shutil
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            # Start at the menu so an optional FFmpeg warning cannot consume the first key.
            shutil.copy(gva.__file__, Path(tmp) / "downloader.py")
            # Every submenu must return immediately, without a second Enter.
            inputs = ["1", "0", "2", "0", "3", "0", "4", "0", "5", "0", "6", "0",
                      "7", "2", "0", "6", "0", "0", "8", "1", "0", "5", "0", "0",
                      "9", "0", "0"]
            result = subprocess.run(
                [sys.executable, "-X", "utf8", "-c",
                 "from downloader import Application; Application().main_loop()"], cwd=tmp,
                input="\n".join(inputs) + "\n", capture_output=True, encoding="utf-8",
                timeout=20, check=True,
            )
            self.assertEqual(result.stdout.count("Select an option"), 10)
            self.assertIn("See you soon", result.stdout)
            self.assertNotIn("Press Enter or 0", result.stdout)
            self.assertNotIn("Invalid URL", result.stdout)
            self.assertNotIn("History cleared", result.stdout)
            self.assertNotIn("Download folder updated", result.stdout)

    def test_back_keeps_pending_links(self):
        with tempfile.TemporaryDirectory() as tmp:
            queue = Path(tmp) / "pending.json"
            batch = gva.BatchDownloader(MagicMock(), MagicMock(), MagicMock())
            urls = ["https://example.org/1", "https://example.org/2"]
            with patch.object(gva.Downloader, "run", side_effect=[True, gva.GoBack]):
                with self.assertRaises(gva.GoBack):
                    batch.process(queue, "video", urls)
            self.assertEqual(json.loads(queue.read_text())["urls"], urls[1:])

    def test_confirmation_and_old_back_keys(self):
        for key in ("0", "b", "back"):
            with self.subTest(key=key), patch.object(gva.Prompt, "ask", return_value=key):
                with self.assertRaises(gva.GoBack):
                    gva.confirm("Overwrite?", default=True)
