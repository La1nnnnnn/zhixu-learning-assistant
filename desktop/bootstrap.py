"""Install the desktop source distribution without importing app.config."""
from importlib.metadata import distributions
import hashlib
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "app"
RUNTIME = ROOT / "_runtime"
EMBED_URL = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
SHA256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
PATHS = ["python312.zip", ".", "../app", "../app/runtime"]


def runtime():
    if not RUNTIME.exists():
        with tempfile.TemporaryDirectory(dir=ROOT / "temp") as work:
            archive = Path(work, "embed.zip")
            with urlopen(EMBED_URL, timeout=90) as src, archive.open("wb") as dest:
                shutil.copyfileobj(src, dest)
            if hashlib.sha256(archive.read_bytes()).hexdigest() != SHA256:
                raise ValueError("Python runtime checksum mismatch")
            folder = Path(work, "runtime")
            with ZipFile(archive) as package:
                package.extractall(folder)
            (folder / "python312._pth").write_text("\n".join(PATHS) + "\n", encoding="ascii")
            folder.rename(RUNTIME)
    paths = (RUNTIME / "python312._pth").read_text(encoding="ascii").splitlines()
    if paths != PATHS or not (RUNTIME / "pythonw.exe").is_file():
        raise ValueError("Unexpected _runtime layout. Use a fresh source folder.")
    subprocess.run([RUNTIME / "python.exe", "-B", "-c",
                    "import sys; assert sys.version_info[:2] == (3, 12) and sys.maxsize > 2**32"],
                   check=True)


def normalize(name):
    return re.sub(r"[-_.]+", "-", name).lower()


def dependencies(lock, target):
    wanted = dict(line.strip().split("==") for line in lock.read_text("utf-8-sig").splitlines()
                  if line.strip() and not line.lstrip().startswith("#"))
    if not target.exists() or not any(target.iterdir()):
        with tempfile.TemporaryDirectory(dir=ROOT / "temp") as work:
            stage = Path(work, "packages")
            subprocess.run([sys.executable, "-I", "-m", "pip", "--isolated", "install",
                            "--disable-pip-version-check", "--index-url", "https://pypi.org/simple",
                            "--no-compile", "--target", stage, "-r", lock], check=True)
            if target.exists():
                target.rmdir()  # empty directories only
            stage.rename(target)
    installed = {normalize(pkg.name): pkg.version for pkg in distributions(path=[str(target)])}
    mismatch = [name for name, version in wanted.items() if installed.get(normalize(name)) != version]
    if mismatch:
        raise ValueError(f"Use a fresh source folder. Incompatible packages in {target}: {mismatch}")


def main():
    if sys.platform != "win32" or sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
        raise SystemExit("Use Windows x64 and Python 3.12 x64.")
    for name in ("temp", "models", "lab", "validation"):
        folder = ROOT / name
        if folder.resolve() != folder:
            raise ValueError(f"Linked directory refused: {name}")
        folder.mkdir(exist_ok=True)
    runtime()
    dependencies(APP / "requirements-lock.txt", APP / "runtime")
    dependencies(ROOT / "desktop/requirements.txt", ROOT / "desktop/deps")
    sys.path.insert(0, str(APP))
    import prepare_model
    import prepare_reranker
    import prepare_source_offer
    prepare_model.prepare(ROOT / "models/bge-small-zh-v1.5", "bge-small-zh-v1.5")
    prepare_reranker.prepare(ROOT / "models/bge-reranker-base")
    prepare_source_offer.prepare(APP)
    subprocess.run([RUNTIME / "python.exe", "-B", "-c",
                    "import sys; sys.path.insert(0,'desktop/deps'); "
                    "import webview, flask, chromadb, onnxruntime, pymupdf, docx, pptx"],
                   cwd=ROOT, check=True)


if __name__ == "__main__":
    main()
