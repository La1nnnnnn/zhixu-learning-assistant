"""Assemble the Windows x64 portable preview from a clean, verified install."""
import argparse
import base64
import hashlib
import importlib.metadata as metadata
import json
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "tools"))
import prepare_model
import prepare_reranker
import prepare_source_offer as offer
from distribution import verify_program, source_archive, skip_component

PY_FILES = """_asyncio.pyd _bz2.pyd _ctypes.pyd _decimal.pyd _elementtree.pyd _hashlib.pyd
_lzma.pyd _msi.pyd _multiprocessing.pyd _overlapped.pyd _queue.pyd _socket.pyd _sqlite3.pyd
_ssl.pyd _uuid.pyd _wmi.pyd _zoneinfo.pyd libcrypto-3.dll libffi-8.dll libssl-3.dll LICENSE.txt
pyexpat.pyd python.cat python.exe python3.dll python312._pth python312.dll python312.zip
pythonw.exe select.pyd sqlite3.dll unicodedata.pyd vcruntime140_1.dll vcruntime140.dll winsound.pyd""".split()


def normalize(name):
    return re.sub("[-_.]+", "-", name).lower()


def packages(folder, lock):
    targets = {normalize(pkg.name): pkg for pkg in metadata.distributions(path=[str(folder)])}
    for entry in (ROOT / lock).read_text("utf-8-sig").splitlines():
        if not entry.strip() or entry.startswith("#"):
            continue
        name, version = entry.strip().split("==")
        pkg = targets[normalize(name)]
        if pkg.version != version or not pkg.files:
            raise ValueError(f"Missing or incompatible distribution: {name}")
        for record in pkg.files:
            path = PurePosixPath(record)
            if skip_component(path.as_posix()):
                continue
            # pip executable wrappers embed the build machine's interpreter path.
            if ".." in path.parts or path.parts[0] in {"bin", "Scripts"}:
                continue
            if path.is_absolute() or ":" in str(path) or "\\" in str(path):
                raise ValueError(str(path))
            if set(path.parts) & {"__pycache__", "tests", "test"} or path.suffix.lower() in {".pyc", ".pyo"}:
                continue
            if path.name in {".env", "direct_url.json", ".python-path"} or path.suffix.lower() in {
                    ".key", ".db", ".sqlite", ".sqlite3", ".log", ".pfx", ".exe"}:
                raise ValueError(str(path))
            src = folder / path
            if src.resolve() != src:
                raise ValueError(f"Linked dependency: {path}")
            data = src.read_bytes()
            if record.hash:
                digest = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).decode().rstrip("=")
                if record.hash.mode != "sha256" or record.hash.value != digest:
                    raise ValueError(f"Dependency checksum mismatch: {path}")
            elif path.name != "RECORD":
                raise ValueError(f"Unverified dependency: {path}")
            yield path.as_posix(), data


def models(folder):
    embed = "bge-small-zh-v1.5"
    for name, files, repo, revision in [
        (embed, prepare_model.MODEL_RELEASES[embed]["files"], prepare_model.MODEL_RELEASES[embed]["repository"],
         prepare_model.MODEL_RELEASES[embed]["revision"]),
        ("bge-reranker-base", prepare_reranker.FILES, prepare_reranker.REPOSITORY, prepare_reranker.REVISION)
    ]:
        source = folder / name
        meta = json.loads((source / "manifest.json").read_text("utf-8-sig"))
        if meta["repository"] != repo or meta["revision"] != revision or set(meta["files"]) != set(files):
            raise ValueError(f"Model release mismatch: {name}")
        for file, (size, digest) in files.items():
            if not prepare_model.matches(source / file, size, digest) or meta["files"][file]["sha256"] != digest:
                raise ValueError(f"Model checksum mismatch: {file}")
            yield name + "/" + file, source / file
        yield name + "/manifest.json", source / "manifest.json"
    yield "bge-reranker-base/model-source.txt", folder / "bge-reranker-base/model-source.txt"


def assemble(inputs, output, source_inputs):
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_suffix(".zip.partial")
    if output.exists() or partial.exists():
        raise FileExistsError("Choose a new ZIP name")
    subprocess.run(["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
                    str(ROOT / "desktop/build.ps1"), "-Portable"], cwd=ROOT, check=True)
    src_zip = offer.prepare(ROOT / "app")
    files = offer.combined_manifest(ROOT / "app")
    if not offer.valid_offer(ROOT, src_zip, files, files):
        raise ValueError("Mismatched source")
    companion = source_archive(ROOT, source_inputs, output.parent)
    pth = (inputs / "_runtime/python312._pth").read_text("ascii").splitlines()
    if pth != ["python312.zip", ".", "../app", "../app/runtime"]:
        raise ValueError("Unexpected interpreter paths")
    seen = set()
    with zipfile.ZipFile(partial, "x", zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        def put(path, content):
            key = "知序/" + path
            if key.casefold() in seen:
                raise ValueError(f"Duplicate path: {key}")
            seen.add(key.casefold())
            if isinstance(content, Path):
                if content.resolve() != content:
                    raise ValueError(f"Linked input: {path}")
                z.write(content, key)
            else:
                z.writestr(key, content)

        put("知序.exe", ROOT / "desktop/portable.exe")
        put("使用说明.txt", (ROOT / "PORTABLE.md").read_text("utf-8").encode("utf-8-sig"))
        put("示例资料.md", ROOT / "app/examples/demo-course.md")
        put("program/desktop/portable.flag", b"1\n")
        put("program/desktop/zhixu.ico", ROOT / "desktop/zhixu.ico")
        put("program/app/frontend/source.zip", src_zip)
        for file in sorted(files):
            if file.startswith("notices/") or file in {"LICENSE", "COPYRIGHT.md", "THIRD_PARTY_NOTICES.md", "desktop/main.py",
                        "desktop/start_server.py", "desktop/service.py", "desktop/portable.py",
                        "desktop/win_settings.py", "desktop/requirements.txt"} or (
                    file.startswith("app/") and not file.startswith(("app/tests/", "app/tools/", "app/.github/", "app/docs/portable-", "app/licenses/portable/tcl-", "app/licenses/portable/tk-", "app/licenses/portable/PyInstaller-", "app/licenses/portable/python-frozen-"))
                    and (not file.endswith((".bat", ".ps1")) or file.endswith("windows_ocr.ps1"))):
                put("program/" + file, ROOT / file)
        for filename in PY_FILES:
            put("program/_runtime/" + filename, inputs / "_runtime" / filename)
        for dest, lock in [("desktop/deps", "desktop/requirements.txt"), ("app/runtime", "app/requirements-lock.txt")]:
            for name, data in packages(inputs / dest, lock):
                put(f"program/{dest}/{name}", data)
            print("Verified and packed " + dest, flush=True)
        for name, path in models(inputs / "models"):
            put("program/models/" + name, path)
            print("Verified and packed " + name, flush=True)
    with zipfile.ZipFile(partial) as z:
        verify_program(z, companion)
        if z.testzip() is not None or len(seen) != len(z.namelist()):
            raise ValueError("ZIP verification failed")
    partial.rename(output)
    with output.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    output.with_suffix(".zip.sha256").write_text(f"{digest}  {output.name}\n", encoding="utf8")
    print(json.dumps(dict(files=len(seen), bytes=output.stat().st_size, sha256=digest)), flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--inputs", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--source-inputs", type=Path, required=True, help="Directory with the exact upstream source archives listed in notices/sources.json")
    args = parser.parse_args()
    assemble(args.inputs.resolve(), args.output.resolve(), args.source_inputs.resolve())
