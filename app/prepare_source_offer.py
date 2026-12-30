"""Generate a source offer from an explicit allowlist, never the learning data."""
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import zipfile

PREFIX = "zhixu-learning-assistant-beta/"
METADATA = {"LICENSE", "COPYRIGHT.md", "SOURCE_AVAILABILITY.md", "SOURCE_MANIFEST.json"}
REQUIRED_CODE = {"server.py", "frontend/index.html", "prepare_source_offer.py"}
PRIVATE_PARTS = {"data", "runtime", "_runtime", ".git", "test-output", "validation", "versions", "releases", ".venv", "__pycache__", "node_modules", "build-tools", "build", "dist", "backups"}
EXTENSIONS = {".py", ".md", ".js", ".css", ".html", ".svg", ".txt", ".json", ".yml", ".ps1", ".bat"}


def safe_names(values):
    if not isinstance(values, list) or not values or not all(isinstance(name, str) for name in values) or len(values) != len(set(values)):
        raise ValueError("Invalid source manifest file list")
    for name in values:
        path = PurePosixPath(name)
        if ("\\" in name or ":" in name or path.is_absolute()
                or ".." in path.parts or any(part != part.rstrip(" .") for part in path.parts)
                or {part.casefold() for part in path.parts} & PRIVATE_PARTS
                or (path.parts and path.parts[0].casefold() == "models")
                or path.name in {".env", ".python-path"}
                or (path.suffix not in EXTENSIONS and name not in {"LICENSE", ".env.example", ".gitignore", ".gitattributes"})):
            raise ValueError("Private or invalid path in source manifest")
    return set(values)


def manifest(root):
    data = json.loads((root / "SOURCE_MANIFEST.json").read_text(encoding="utf-8-sig"))
    files, code = safe_names(data["files"]), safe_names(data["operational_files"])
    if not METADATA <= files or not REQUIRED_CODE <= code or not code <= files:
        raise ValueError("Source manifest lacks required code or license information")
    return files, code | METADATA


def source_path(root, name):
    target = (root / name).resolve()
    if not target.is_relative_to(root.resolve()):
        raise ValueError("Source path points outside the program directory")
    relative = target.relative_to(root.resolve())
    if ({part.casefold() for part in relative.parts} & PRIVATE_PARTS
            or (relative.parts and relative.parts[0].casefold() == "models")
            or target.name.casefold() in {".env", ".python-path"}):
        raise ValueError("Source path resolves to private program data")
    return target


def empty_key_example(data):
    for line in data.decode("utf-8-sig").splitlines():
        if re.match(r"\s*(?:LLM_API_KEY|DEEPSEEK_API_KEY|API_KEY)\s*=", line):
            if line.split("=", 1)[1].strip().strip('\"\''):
                raise ValueError("The API key example must be blank before sharing source")


def valid_offer(root, output, files, compared):
    try:
        with zipfile.ZipFile(output) as archive:
            names = archive.namelist()
            if len(names) != len(files) or set(names) != {PREFIX + name for name in files} or archive.testzip() is not None:
                return False
            if ".env.example" in files:
                empty_key_example(archive.read(PREFIX + ".env.example"))
            if "app/.env.example" in files:
                empty_key_example(archive.read(PREFIX + "app/.env.example"))
            return all(archive.read(PREFIX + name) == source_path(root, name).read_bytes() for name in compared)
    except (OSError, ValueError, KeyError, zipfile.BadZipFile):
        return False


# Fixed public files only. Never walk the developer or user's workspace.
DESKTOP_FILES = frozenset({
    ".gitignore", ".github/workflows/tests.yml", "LICENSE", "COPYRIGHT.md",
    "README.md", "THIRD_PARTY_NOTICES.md", "setup-desktop.ps1",
    "desktop/.gitignore", "desktop/Launcher.cs", "desktop/build.ps1",
    "desktop/bootstrap.py", "desktop/main.py", "desktop/start_server.py",
    "desktop/service.py", "desktop/win_settings.py", "desktop/requirements.txt",
    "desktop/check_exe.ps1", "desktop/check_profiles.py", "desktop/check_api.py",
    "desktop/check_reminders.py", "desktop/check_citations.py", "desktop/check_files.py",
    "desktop/check.py", "desktop/体验资料-学习方法.md",
    "tools/offline.py", "tools/verify.py", "tools/export_source.py",
    "tools/build_portable.py", "desktop/portable.py", "PORTABLE.md",
    "tools/distribution.py", "notices/packages.json", "notices/sources.json",
    "notices/SDK-LICENSE.txt", "notices/SDK-NOTICE.txt", "notices/proxy-license.txt",
    "notices/PyMuPDF-COPYING.txt", "notices/MuPDF-COPYING.txt",
    "notices/layout-LICENSE.txt", "notices/4llm-LICENSE.txt", "notices/BUILD.md",
})


def combined_manifest(app):
    files, _ = manifest(app)
    return DESKTOP_FILES | {"app/" + name for name in files}


def prepare(root):
    root = Path(root).resolve()
    files, compared = manifest(root)
    output = root / "frontend/source.zip"
    if root.name == "app" and (root.parent / "desktop/start_server.py").is_file():
        files = compared = combined_manifest(root)
        root = root.parent
        for name in files:
            if source_path(root, name) != root / name:
                raise ValueError("Linked files are not allowed in a desktop source release")
    # A complete checkout also refreshes changed build/docs material. A portable
    # layout may use a prebuilt full offer if its current code/licenses match.
    if all(source_path(root, name).is_file() for name in files):
        compared = files
    if output.exists() and valid_offer(root, output, files, compared):
        return output
    data = {}
    for name in sorted(files):
        path = source_path(root, name)
        if not path.is_file():
            raise ValueError("Complete matching source is unavailable; use a complete source release")
        data[name] = path.read_bytes()
    if ".env.example" in data:
        empty_key_example(data[".env.example"])
    if "app/.env.example" in data:
        empty_key_example(data["app/.env.example"])
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name, content in data.items():
            item = zipfile.ZipInfo(PREFIX + name)
            item.external_attr = 0o100644 << 16
            archive.writestr(item, content, compress_type=zipfile.ZIP_DEFLATED, compresslevel=9)
    output.parent.mkdir(parents=True, exist_ok=True)
    partial = output.with_suffix(".zip.partial")
    try:
        partial.write_bytes(buffer.getvalue())
        if not valid_offer(root, partial, files, compared):
            raise ValueError("Generated source offer does not match the current application")
        os.replace(partial, output)
    finally:
        partial.unlink(missing_ok=True)
    return output


if __name__ == "__main__":
    prepare(Path(__file__).resolve().parent)
    print("Matching application source offer prepared; personal data and credentials excluded.")
