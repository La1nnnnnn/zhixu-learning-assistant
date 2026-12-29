"""Produce a new source-only directory. Never merge with previous exports."""
import hashlib
from pathlib import Path
import shutil
import sys
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
sys.path.insert(0, str(APP))
from prepare_source_offer import PREFIX, combined_manifest, prepare, valid_offer


def export():
    archive = prepare(APP)
    files = combined_manifest(APP)
    if not valid_offer(ROOT, archive, files, files):
        raise ValueError("Incomplete source offer")
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    dest = ROOT / "releases" / ("source-" + digest[:12])
    if dest.resolve() != dest:
        raise ValueError("Linked destination refused")
    dest.mkdir(parents=True, exist_ok=False)
    output = dest / "zhixu-windows-beta-source.zip"
    shutil.copyfile(archive, output)
    with ZipFile(output) as package:
        package.extractall(dest)
    tree = dest / PREFIX
    if not valid_offer(tree, output, files, files):
        raise ValueError("Export differs from source")
    print(f"{len(files)} files. SHA-256 {digest}")
    print(tree)


if __name__ == "__main__":
    export()
