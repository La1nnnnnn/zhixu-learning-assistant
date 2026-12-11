from _support import TEMP
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import prepare_model


class ModelPreparationTests(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory(prefix="model-preparation-", dir=TEMP)
        self.addCleanup(self.work.cleanup)
        self.folder = Path(self.work.name) / "model"
        self.payloads = {"tokenizer.json": b"synthetic-tokenizer", "onnx/model.onnx": b"synthetic-weights"}
        self.release = {"repository": "public/demo", "revision": "fixed-commit", "files": {
            name: (len(data), hashlib.sha256(data).hexdigest()) for name, data in self.payloads.items()}}
        self.pins = patch.dict(prepare_model.MODEL_RELEASES, {"synthetic": self.release})
        self.pins.start()
        self.addCleanup(self.pins.stop)

    def seed(self):
        for name, data in self.payloads.items():
            path = self.folder / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        manifest = {"repository": "public/demo", "revision": "fixed-commit", "files": {
            name: {"bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()} for name, data in self.payloads.items()}}
        raw = (json.dumps(manifest, indent=4) + "\n").encode()
        (self.folder / "manifest.json").write_bytes(raw)
        return raw

    def test_download_uses_fixed_revision_and_verified_bytes(self):
        def response(url, **kwargs):
            self.assertTrue(url.startswith("https://huggingface.co/public/demo/resolve/fixed-commit/"))
            return io.BytesIO(self.payloads[url.split("fixed-commit/", 1)[1]])
        with patch("prepare_model.urllib.request.urlopen", side_effect=response) as remote:
            prepare_model.prepare(self.folder, "synthetic", attempts=1)
        self.assertEqual(remote.call_count, 2)
        self.assertEqual((self.folder / "onnx/model.onnx").read_bytes(), self.payloads["onnx/model.onnx"])
        self.assertTrue((self.folder / "manifest.json").is_file())

    def test_bad_download_is_not_committed_as_a_model(self):
        with patch("prepare_model.urllib.request.urlopen", return_value=io.BytesIO(b"wrong")):
            with self.assertRaisesRegex(ValueError, "checksum mismatch"):
                prepare_model.prepare(self.folder, "synthetic", attempts=1)
        self.assertFalse((self.folder / "manifest.json").exists())
        self.assertFalse((self.folder / "tokenizer.json").exists())
        self.assertFalse(list(self.folder.rglob("*.partial")))

    def test_existing_model_skips_network_and_preserves_index_identity(self):
        original = self.seed()
        with patch("prepare_model.urllib.request.urlopen", side_effect=AssertionError("network forbidden")):
            prepare_model.prepare(self.folder, "synthetic")
        self.assertEqual((self.folder / "manifest.json").read_bytes(), original)

    def test_other_revision_is_not_silently_replaced(self):
        self.seed()
        path = self.folder / "manifest.json"
        path.write_text(path.read_text().replace("fixed-commit", "other-commit"))
        original = path.read_bytes()
        with self.assertRaisesRegex(ValueError, "version differs"):
            prepare_model.prepare(self.folder, "synthetic")
        self.assertEqual(path.read_bytes(), original)

    def test_corrupt_existing_weights_are_reported_without_overwrite(self):
        self.seed()
        path = self.folder / "onnx/model.onnx"
        path.write_bytes(b"corrupt")
        with self.assertRaisesRegex(ValueError, "integrity check failed"):
            prepare_model.prepare(self.folder, "synthetic")
        self.assertEqual(path.read_bytes(), b"corrupt")

    def test_interrupted_download_has_no_success_manifest(self):
        class Interrupted(io.BytesIO):
            def read(self, size=-1):
                raise OSError("synthetic interruption")
        with patch("prepare_model.urllib.request.urlopen", return_value=Interrupted()):
            with self.assertRaisesRegex(OSError, "interruption"):
                prepare_model.prepare(self.folder, "synthetic", attempts=1)
        self.assertFalse((self.folder / "manifest.json").exists())
        self.assertFalse(list(self.folder.rglob("*.partial")))

    def test_verified_local_reuse_preserves_manifest(self):
        original = self.seed()
        target = self.folder.parent / "reused"
        with patch("prepare_model.urllib.request.urlopen", side_effect=AssertionError("network forbidden")):
            prepare_model.prepare(target, "synthetic", local_source=self.folder)
        self.assertEqual((target / "manifest.json").read_bytes(), original)

    def test_unknown_model_does_not_create_output(self):
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            prepare_model.prepare(self.folder, "not-supported")
        self.assertFalse(self.folder.exists())
