import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "t34"))
import check_package
import manage
import package


class DeliveryTests(unittest.TestCase):
    def test_archive_matches_frozen_app_and_excludes_sessions(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "delivery.zip"
            first = package.build(ROOT, path)
            second = package.build(ROOT, path)
            self.assertEqual(first["sha256"], second["sha256"])
            report = check_package.verify(path)
            self.assertTrue(report["passed"])
            manifest = json.loads((ROOT / "config/research-manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(report["release_id"], manifest["release_id"])
            self.assertEqual(report["external_confirmation"], "pending")
            with zipfile.ZipFile(path) as archive:
                for relative in ("pyproject.toml", "generation/pyproject.toml", "retrieval/pyproject.toml",
                                 "docs/T27-ai-dev.md", "scripts/evaluate-ai-dev.py", "scripts/replay-t17-dev.py"):
                    self.assertIn(package.PREFIX + relative, archive.namelist())
                self.assertFalse(any(name.endswith((".sqlite", ".jsonl", ".csv", "/.env")) for name in archive.namelist()))

    def test_credentials_and_private_paths_are_rejected(self):
        key = ("AI" + "za" + "x" * 35).encode()
        for name, data in (("example.txt", key), (".env", b"test"), ("data/research/session.json", b"{}"), ("../escape", b"test")):
            with self.assertRaises(ValueError):
                package.scan(name, data)

    def test_changed_archive_content_is_detected(self):
        with TemporaryDirectory() as directory:
            original, changed = Path(directory) / "ok.zip", Path(directory) / "changed.zip"
            package.build(ROOT, original)
            with zipfile.ZipFile(original) as src, zipfile.ZipFile(changed, "w") as dst:
                for name in src.namelist():
                    content = b"changed" if name.endswith("/frontend/app.mjs") else src.read(name)
                    dst.writestr(name, content)
            with self.assertRaises(ValueError):
                check_package.verify(changed)

    def test_reset_archives_only_the_requested_rehearsal_run(self):
        with TemporaryDirectory() as directory, patch.object(manage, "ROOT", Path(directory)):
            root = Path(directory)
            run = root / "data/rehearsal/hieu-01"
            run.mkdir(parents=True)
            (run / "app.sqlite").write_bytes(b"test database")
            research = root / "data/research/study-01"
            research.mkdir(parents=True)
            (research / "app.sqlite").write_bytes(b"research remains")
            archived = manage.archive_run("hieu-01")
            self.assertFalse(run.exists())
            self.assertEqual((archived / "app.sqlite").read_bytes(), b"test database")
            self.assertEqual((research / "app.sqlite").read_bytes(), b"research remains")
            for name in ("../research", "archive", "a/b"):
                with self.assertRaises(ValueError):
                    manage.run_directory(name)
