from _support import TEMP
import json
from pathlib import Path
import tempfile
import unittest
import zipfile

from prepare_source_offer import DESKTOP_FILES, PREFIX, prepare


class SourceOfferTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory(prefix="source-offer-", dir=TEMP)
        self.addCleanup(self.work.cleanup)
        self.root = Path(self.work.name)
        self.files = {"LICENSE": "synthetic-license", "COPYRIGHT.md": "synthetic copyright",
                      "SOURCE_AVAILABILITY.md": "synthetic source description", "server.py": "# synthetic application",
                      "prepare_source_offer.py": "# synthetic source builder", "frontend/index.html": "synthetic homepage",
                      "backend/models/database.py": "# legitimate database model source, not model weights",
                      "README.md": "synthetic readme", ".env.example": "LLM_API_KEY=\n"}
        for name, content in self.files.items():
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content)
        self.manifest = {"files": sorted([*self.files, "SOURCE_MANIFEST.json"]),
                         "operational_files": ["server.py", "prepare_source_offer.py", "frontend/index.html"]}
        self.save_manifest()

    def save_manifest(self):
        (self.root / "SOURCE_MANIFEST.json").write_text(json.dumps(self.manifest))

    def test_combined_export_is_allowlisted_and_rejects_credentials(self):
        import shutil
        with tempfile.TemporaryDirectory(dir=self.root) as work:
            base = Path(work)
            app = base / "app"
            for name in self.manifest["files"]:
                (app / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(self.root / name, app / name)
            for name in DESKTOP_FILES | {"desktop/private/api.bin", "lab/data.db", "app/.env"}:
                (base / name).parent.mkdir(parents=True, exist_ok=True)
                (base / name).write_text("fixture")
            with zipfile.ZipFile(prepare(app)) as archive:
                self.assertEqual(set(archive.namelist()), {PREFIX + name for name in DESKTOP_FILES}
                                 | {PREFIX + "app/" + name for name in self.manifest["files"]})
            (app / ".env.example").write_text("LLM_API_KEY=fixture\n")
            with self.assertRaises(ValueError):
                prepare(app)

    def test_export_contains_expected_source_and_excludes_private_data(self):
        (self.root / ".env").write_text("private-key-DO-NOT-EXPORT")
        (self.root / "data").mkdir()
        (self.root / "data/learning.db").write_text("private-learning-DO-NOT-EXPORT")
        with zipfile.ZipFile(prepare(self.root)) as archive:
            self.assertEqual(set(archive.namelist()), {PREFIX + name for name in self.manifest["files"]})
            self.assertFalse(any(b"DO-NOT-EXPORT" in archive.read(name) for name in archive.namelist()))

    def test_sensitive_or_external_manifest_entries_are_rejected(self):
        for name in (".env", "data/learning.db", "DATA/private.md", "data./private.md", "runtime/pkg.py", "models/tokenizer.json", "../private.py", "C:/private.py", "frontend/source.zip"):
            with self.subTest(name=name):
                original = list(self.manifest["files"])
                self.manifest["files"].append(name)
                self.save_manifest()
                with self.assertRaises(ValueError):
                    prepare(self.root)
                self.manifest["files"] = original

    def test_nonempty_api_key_example_is_not_exported(self):
        (self.root / ".env.example").write_text("LLM_API_KEY=private-example-DO-NOT-EXPORT\n")
        with self.assertRaisesRegex(ValueError, "must be blank"):
            prepare(self.root)
        self.assertFalse((self.root / "frontend/source.zip").exists())

    def test_changed_application_regenerates_matching_offer(self):
        for name in ("server.py", "README.md"):
            with self.subTest(name=name):
                prepare(self.root)
                (self.root / name).write_text("modified synthetic source")
                with zipfile.ZipFile(prepare(self.root)) as archive:
                    self.assertEqual(archive.read(PREFIX + name), b"modified synthetic source")

    def test_complete_prebuilt_offer_works_in_portable_layout(self):
        expected = prepare(self.root).read_bytes()
        (self.root / "README.md").unlink()
        self.assertEqual(prepare(self.root).read_bytes(), expected)

    def test_stale_prebuilt_offer_with_missing_source_is_not_reused(self):
        prepare(self.root)
        (self.root / "README.md").unlink()
        (self.root / "server.py").write_text("# new source")
        with self.assertRaisesRegex(ValueError, "Complete matching source"):
            prepare(self.root)

    def test_corrupt_offer_is_rebuilt_with_available_source(self):
        output = prepare(self.root)
        output.write_bytes(b"not a zip")
        with zipfile.ZipFile(prepare(self.root)) as archive:
            self.assertIsNone(archive.testzip())
