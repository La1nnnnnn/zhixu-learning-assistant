"""Offline, integrity-checked data archives. Does not import app secrets or call APIs."""
import argparse
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import stat
import sys
import tempfile
import uuid
import zipfile

from data_lock import LOCK_NAME, acquire_data_lock

FORMAT = 'zhixu-data-backup-v1'
EXCLUDED_ROOT = {LOCK_NAME, '.startup.lock', 'server.pid', 'server.log', '.env'}
MAX_MANIFEST = 32 * 1024 * 1024
MAX_FILES = 100000
MAX_BYTES = 100 * 1024 ** 3


def _inside(path, parent):
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


def _linked(path):
    info = path.lstat()
    return path.is_symlink() or bool(getattr(info, 'st_file_attributes', 0) & 0x400)


def _snapshot(data):
    result = {}
    for directory, dirs, files in os.walk(data, followlinks=False):
        for name in dirs:
            if _linked(Path(directory) / name):
                raise ValueError('Linked data directories are not supported. Keep a physical local model in data/models before backup.')
        for name in files:
            path = Path(directory) / name
            relative = path.relative_to(data).as_posix()
            if '/' not in relative and (name in EXCLUDED_ROOT or name.startswith('.env.')):
                continue
            if _linked(path) or not path.is_file():
                raise ValueError('Linked or non-regular data files are not supported.')
            info = path.stat()
            result[relative] = (info.st_size, info.st_mtime_ns, info.st_ino)
    if len(result) > MAX_FILES:
        raise ValueError('Too many files in data directory.')
    return result


def _exclusive_reader(path):
    """Windows sharing mode zero also rejects old services without the app lock."""
    if os.name != 'nt':
        return path.open('rb')
    import ctypes
    from ctypes import wintypes
    import msvcrt
    create = ctypes.WinDLL('kernel32', use_last_error=True).CreateFileW
    create.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                       wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    create.restype = wintypes.HANDLE
    handle = create(str(path), 0x80000000, 0, None, 3, 0x80, None)
    if handle == wintypes.HANDLE(-1).value:
        raise RuntimeError('A data file is busy or unreadable (' + path.name + '). Stop the application before backup.')
    try:
        descriptor = msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except Exception:
        ctypes.WinDLL('kernel32').CloseHandle(wintypes.HANDLE(handle))
        raise
    return os.fdopen(descriptor, 'rb')


def _check_sqlite(path, foreign_keys=True):
    uri = path.resolve().as_uri() + '?mode=ro'
    connection = sqlite3.connect(uri, uri=True)
    try:
        if connection.execute('PRAGMA integrity_check').fetchall() != [('ok',)]:
            raise ValueError('SQLite integrity check failed.')
        if foreign_keys and connection.execute('PRAGMA foreign_key_check').fetchall():
            raise ValueError('SQLite foreign-key check failed.')
    finally:
        connection.close()


def create_backup(data, destination):
    data = Path(data).resolve(strict=True)
    destination = Path(destination).absolute()
    if not data.is_dir() or not (data / 'learning.db').is_file():
        raise ValueError('Select the existing application data directory containing learning.db.')
    if _inside(destination.resolve(), data):
        raise ValueError('Backup archive must be outside the data directory.')
    if destination.exists():
        raise ValueError('Backup archive already exists; choose a new filename.')
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_name(destination.name + '.partial-' + uuid.uuid4().hex)
    try:
        with acquire_data_lock(data), ExitStack() as held:
            snapshot = _snapshot(data)
            # Holding every source handle prevents existing files changing while archived.
            readers = {name: held.enter_context(_exclusive_reader(data / name)) for name in sorted(snapshot)}
            records = []
            with zipfile.ZipFile(temporary, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=3, allowZip64=True) as archive:
                for name, reader in readers.items():
                    digest = hashlib.sha256(); size = 0
                    with archive.open('data/' + name, 'w', force_zip64=True) as target:
                        while True:
                            block = reader.read(1024 * 1024)
                            if not block: break
                            target.write(block); digest.update(block); size += len(block)
                    if size != snapshot[name][0]:
                        raise RuntimeError('Data changed during backup. Stop all services and retry.')
                    records.append({'path': name, 'size': size, 'sha256': digest.hexdigest()})
                if _snapshot(data) != snapshot:
                    raise RuntimeError('Data directory changed during backup. Stop all services and retry.')
                manifest = {'format': FORMAT, 'created_at': datetime.now(timezone.utc).isoformat(),
                            'source_data': str(data), 'excludes': sorted(EXCLUDED_ROOT), 'files': records,
                            'contains_api_configuration': False}
                archive.writestr('manifest.json', json.dumps(manifest, ensure_ascii=False, indent=2).encode('utf-8'))
            # Validate from the closed archive before publishing it. SQLite validates after restore.
            inspect_backup(temporary)
            # Publish atomically without replacing an existing archive. Same-directory
            # hard link avoids exposing a half-copied final ZIP after a power/disk error.
            os.link(temporary, destination)
        return {'archive': str(destination), 'files': len(records), 'bytes': sum(x['size'] for x in records),
                'sha256': _digest_file(destination)}
    except Exception:
        # Only our randomly named partial archive is removed; no source data is deleted.
        raise
    finally:
        temporary.unlink(missing_ok=True)


def _digest_file(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _safe_name(name):
    if not isinstance(name, str): raise ValueError('Invalid archive path.')
    path = PurePosixPath(name)
    if not name or '\\' in name or name.startswith('/') or any(
            part in ('', '.', '..') or ':' in part or part.rstrip(' .') != part or
            re.match(r'^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\.|$)', part, re.I) or
            any(ord(char) < 32 or char in '<>"|?*' for char in part) for part in name.split('/')):
        raise ValueError('Unsafe archive path.')
    if path.as_posix() != name:
        raise ValueError('Noncanonical archive path.')
    return path


def _read_manifest(archive):
    infos = archive.infolist()
    if len(infos) > MAX_FILES + 1:
        raise ValueError('Archive has too many entries.')
    names = [info.filename for info in infos]
    if len(names) != len(set(name.casefold() for name in names)):
        raise ValueError('Archive contains duplicate or case-colliding paths.')
    for info in infos:
        _safe_name(info.filename)
        mode = info.external_attr >> 16
        if info.is_dir() or stat.S_ISLNK(mode) or info.flag_bits & 1:
            raise ValueError('Archive must contain only unencrypted regular files.')
    if 'manifest.json' not in names or archive.getinfo('manifest.json').file_size > MAX_MANIFEST:
        raise ValueError('Missing or oversized backup manifest.')
    manifest = json.loads(archive.read('manifest.json'))
    if not isinstance(manifest, dict) or manifest.get('format') != FORMAT or not isinstance(manifest.get('files'), list):
        raise ValueError('Unsupported backup format.')
    if not isinstance(manifest.get('source_data'), str) or not manifest['source_data']:
        raise ValueError('Backup lacks its source data directory.')
    records = manifest['files']; required = {'manifest.json'}; total = 0; seen = set()
    for record in records:
        if not isinstance(record, dict): raise ValueError('Invalid manifest entry.')
        name = record.get('path'); _safe_name(name)
        if name.casefold() in seen: raise ValueError('Manifest contains duplicate paths.')
        seen.add(name.casefold())
        if type(record.get('size')) is not int or record['size'] < 0 or not isinstance(record.get('sha256'), str) or not re.fullmatch(r'[0-9a-f]{64}', record['sha256']):
            raise ValueError('Invalid file size or hash in manifest.')
        if name in EXCLUDED_ROOT or name.startswith('.env.'):
            raise ValueError('Runtime configuration or control files are not permitted in a backup.')
        stored = 'data/' + name; required.add(stored)
        if stored not in names or archive.getinfo(stored).file_size != record['size']:
            raise ValueError('Archive file does not match its manifest.')
        total += record['size']
    if required != set(names) or 'learning.db' not in seen or total > MAX_BYTES:
        raise ValueError('Unexpected files, missing database, or oversized archive.')
    return manifest


def inspect_backup(path):
    with zipfile.ZipFile(path) as archive:
        manifest = _read_manifest(archive)
        for record in manifest['files']:
            digest = hashlib.sha256()
            with archive.open('data/' + record['path']) as source:
                for block in iter(lambda: source.read(1024 * 1024), b''): digest.update(block)
            if digest.hexdigest() != record['sha256']:
                raise ValueError('Backup file hash mismatch.')
    return manifest


def _interrupted_upload(connection, tables, identifier, relative):
    """Only the final unlink can precede a durable deletion step by one commit."""
    if 'material_deletions' not in tables or not re.fullmatch('[a-f0-9]{32}',str(identifier)):
        return False
    if (len(relative.parts)!=2 or relative.stem!=identifier or
            relative.suffix.lower() not in ('.pdf','.pptx','.docx','.md','.txt','.png','.jpg','.jpeg')):
        return False
    job=connection.execute("""SELECT m.operation,m.pending FROM material_deletions m
                            JOIN documents d ON d.id=m.document_id
                            WHERE m.document_id=? AND d.status IN ('deleting','delete_failed')""",
                           (identifier,)).fetchone()
    return bool(job and re.fullmatch('[a-f0-9]{32}',str(job[0])) and json.loads(job[1])==['upload'])


def _relocate_documents(database, source_data, destination):
    # Original files are the only current persistent absolute paths used for reparse/delete.
    # OCR job manifests use file basenames and are preserved byte-for-byte.
    connection = sqlite3.connect(database)
    changed = 0
    try:
        tables = {row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if 'documents' not in tables: raise ValueError('Backup database lacks documents table.')
        source = os.path.normcase(os.path.normpath(source_data))
        columns = {r[1] for r in connection.execute('PRAGMA table_info(documents)')}
        query = 'SELECT id,path FROM documents'
        if 'status' in columns:
            query += " WHERE NOT (status='deleted' AND path='')"
        for identifier, original in connection.execute(query).fetchall():
            normalized = os.path.normcase(os.path.normpath(original))
            prefix = source + os.sep
            if not normalized.startswith(prefix):
                raise ValueError('Document source lies outside the backed-up data directory; restore was not published.')
            relative = Path(os.path.relpath(original, source_data))
            _safe_name(relative.as_posix())
            if not relative.parts or relative.parts[0] != 'uploads':
                raise ValueError('Document source is not in uploads; restore was not published.')
            # Verify within the extracted staging tree before persisting final destination.
            staged=database.parent / relative
            if not staged.is_file():
                if (staged.exists() or 'status' not in columns or
                        not _interrupted_upload(connection,tables,identifier,relative)):
                    raise ValueError('Backup is missing an uploaded original file.')
                # The original is gone. Retain the operation and retry only
                # against the restored library, never against the source path.
                connection.execute("UPDATE documents SET status='delete_failed',stage=? WHERE id=?",
                                   ('删除中断，请核对后继续清理',identifier))
            connection.execute('UPDATE documents SET path=? WHERE id=?', (str(destination / relative), identifier))
            changed += 1
        connection.commit()
        # Consolidate any archived WAL into a standalone consistent SQLite database.
        connection.execute('PRAGMA wal_checkpoint(TRUNCATE)')
    finally:
        connection.close()
    return changed


def restore_backup(archive_path, destination):
    archive_path = Path(archive_path).resolve(strict=True)
    destination = Path(destination).absolute()
    if destination.exists():
        raise ValueError('Restore destination already exists. Choose a new, unused directory; existing data is never overwritten.')
    # Verify everything before creating any output directory. Never extractall().
    manifest = inspect_backup(archive_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=destination.name + '.restore-incomplete-', dir=destination.parent))
    published = False
    try:
        with zipfile.ZipFile(archive_path) as archive:
            # Re-read under this handle; every copied file is also re-hashed to reject replacement.
            if _read_manifest(archive) != manifest: raise ValueError('Archive changed while restoring.')
            for record in manifest['files']:
                target = stage / record['path']; target.parent.mkdir(parents=True, exist_ok=True)
                digest = hashlib.sha256()
                with archive.open('data/' + record['path']) as source, target.open('xb') as output:
                    while True:
                        block = source.read(1024 * 1024)
                        if not block: break
                        output.write(block); digest.update(block)
                if digest.hexdigest() != record['sha256']: raise ValueError('Backup changed while extracting.')
        database = stage / 'learning.db'
        _check_sqlite(database)
        relocated = _relocate_documents(database, manifest['source_data'], destination)
        _check_sqlite(database)
        # The Chroma database is also checked; vector retrieval is validated by the acceptance script.
        for vector_database in (stage / 'vectors').rglob('*.sqlite3') if (stage / 'vectors').exists() else []:
            # Chroma's own schema may retain historical foreign-key references to
            # a renamed collection table. Do not reinterpret third-party migrations.
            _check_sqlite(vector_database, foreign_keys=False)
        (stage / 'restore-info.json').write_text(json.dumps({'format': FORMAT, 'archive_sha256': _digest_file(archive_path),
            'restored_at': datetime.now(timezone.utc).isoformat(), 'documents_relocated': relocated,
            'api_key_restored': False}, indent=2), encoding='utf-8')
        # Windows rename refuses an existing destination; os.rename also never removes source data.
        if destination.exists(): raise ValueError('Restore destination was created by another process.')
        stage.rename(destination); published = True
        return {'data': str(destination), 'files': len(manifest['files']), 'documents_relocated': relocated,
                'api_key_restored': False}
    finally:
        # Failed extraction is retained with an unmistakable name for inspection, never activated.
        if not published:
            try: (stage / 'RESTORE-INCOMPLETE.txt').write_text('Restore failed. This directory is not ready for use. Original data was not changed.', encoding='utf-8')
            except OSError: pass


def main(argv=None):
    parser = argparse.ArgumentParser(description='Offline local data backup and restore; never includes .env/API configuration.')
    sub = parser.add_subparsers(dest='command', required=True)
    backup = sub.add_parser('backup'); backup.add_argument('--data'); backup.add_argument('--output', required=True)
    verify = sub.add_parser('verify'); verify.add_argument('--archive', required=True)
    restore = sub.add_parser('restore'); restore.add_argument('--archive', required=True); restore.add_argument('--destination', required=True)
    args = parser.parse_args(argv)
    try:
        if args.command == 'backup':
            if args.data: data = Path(args.data)
            else:
                from config import DATA
                data = DATA
            result = create_backup(data, args.output)
        elif args.command == 'verify':
            manifest = inspect_backup(args.archive)
            result = {'verified': True, 'files': len(manifest['files'])}
        else: result = restore_backup(args.archive, args.destination)
        print(json.dumps(result, ensure_ascii=True)); return 0
    except (OSError, ValueError, RuntimeError, zipfile.BadZipFile, sqlite3.Error) as error:
        print('Backup/restore failed: ' + str(error), file=sys.stderr); return 1


if __name__ == '__main__':
    raise SystemExit(main())
