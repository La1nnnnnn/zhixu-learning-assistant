"""Prepare fixed, verified public Embedding files; never download at runtime."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import time
import urllib.request

MODEL_RELEASES = {
    "bge-small-zh-v1.5": {
        "repository": "Xenova/bge-small-zh-v1.5",
        "revision": "75c43b069aac4d136ba6bc1122f995fedcfd2781",
        "files": {
            "tokenizer.json": (439125, "48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26"),
            "onnx/model.onnx": (94851877, "69a0b846f4f116b5e6aabf9546ea6754d02264f3211a13a1bd69b31b8040749a"),
        },
    },
    "all-MiniLM-L6-v2": {
        "repository": "sentence-transformers/all-MiniLM-L6-v2",
        "revision": "1110a243fdf4706b3f48f1d95db1a4f5529b4d41",
        "files": {
            "tokenizer.json": (466247, "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037"),
            "onnx/model.onnx": (90405214, "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452"),
        },
    },
}


def digest(path):
    value = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            value.update(block)
    return value.hexdigest()


def matches(path, size, checksum):
    return path.is_file() and path.stat().st_size == size and digest(path) == checksum


def verify(folder, release):
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8-sig"))
    if (manifest.get("repository"), manifest.get("revision")) != (release["repository"], release["revision"]):
        raise ValueError("Local model version differs from the verified release; existing files were not changed.")
    files = manifest.get("files", {})
    for name, (size, checksum) in release["files"].items():
        if files.get(name, {}).get("sha256") != checksum or not matches(folder / name, size, checksum):
            raise ValueError("Local model integrity check failed: " + name + "; existing files were not changed.")
    for name, expected in files.items():
        path = (folder / name).resolve()
        if not path.is_relative_to(folder.resolve()) or not matches(path, expected["bytes"], expected["sha256"]):
            raise ValueError("Local model manifest is invalid: " + name)
    return manifest


def prepare(destination, model_name, local_source=None, attempts=3):
    if model_name not in MODEL_RELEASES:
        raise ValueError("Unsupported local Embedding model: " + model_name)
    release = MODEL_RELEASES[model_name]
    folder = Path(destination)
    if (folder / "manifest.json").is_file():
        manifest = verify(folder, release)
        print("Existing fixed model verified; manifest and index identity preserved.", flush=True)
        return manifest
    if local_source is not None and (Path(local_source) / "manifest.json").is_file():
        source = Path(local_source)
        manifest = verify(source, release)
        for name in manifest["files"]:
            target = folder / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / name, target)
        shutil.copyfile(source / "manifest.json", folder / "manifest.json")
        print("Reused locally verified fixed model: " + model_name, flush=True)
        return manifest
    folder.mkdir(parents=True, exist_ok=True)
    records = {}
    for name, (size, checksum) in release["files"].items():
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        if not matches(target, size, checksum):
            partial = target.with_suffix(target.suffix + ".partial")
            url = "https://huggingface.co/" + release["repository"] + "/resolve/" + release["revision"] + "/" + name
            for attempt in range(attempts):
                try:
                    print("Downloading fixed model file: " + name, flush=True)
                    with urllib.request.urlopen(url, timeout=90) as response, partial.open("wb") as output:
                        shutil.copyfileobj(response, output, 1024 * 1024)
                    if not matches(partial, size, checksum):
                        raise ValueError("Downloaded model checksum mismatch: " + name)
                    os.replace(partial, target)
                    break
                except Exception:
                    partial.unlink(missing_ok=True)
                    if attempt + 1 >= attempts:
                        raise
                    time.sleep(1)
        records[name] = {"bytes": size, "sha256": checksum}
        print("Verified " + name, flush=True)
    manifest = {"repository": release["repository"], "revision": release["revision"], "files": records}
    partial_manifest = folder / "manifest.json.partial"
    partial_manifest.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    os.replace(partial_manifest, folder / "manifest.json")
    print("Fixed local model ready; no model download is needed at runtime.", flush=True)
    return manifest


if __name__ == "__main__":
    from config import ROOT, MODEL, MODEL_NAME
    local_source = ROOT.parent / "validation" / ("model-bge" if MODEL_NAME.startswith("bge") else "model")
    prepare(MODEL, MODEL_NAME, local_source=local_source)
