import hashlib
import importlib.util
import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
import webbrowser
from contextlib import contextmanager
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
from config import ROOT, DATA, MODEL, PORT

url = f'http://127.0.0.1:{PORT}'
instance_id = hashlib.sha256(
    (str(ROOT.resolve()).casefold() + '\n' + str(DATA.resolve()).casefold()).encode()
).hexdigest()[:16]
# A local health request must not go through an HTTP proxy.
local_http = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def health():
    try:
        with local_http.open(url + '/api/health', timeout=1) as response:
            value = json.load(response)
            return value if isinstance(value, dict) else None
    except Exception:
        return None


def require_own_instance(status):
    if status.get('application') != 'zhixu':
        raise SystemExit('Port is used by a different service. Change FLASK_PORT in .env.')
    if status.get('instance_id') != instance_id:
        raise SystemExit(
            'Another Zhixu data directory or an older version is running on this port. '
            'Stop that copy first, then use the daily launch entry. '
            'No data was merged and no existing service was stopped.'
        )


@contextmanager
def startup_lock():
    """Serialize double-clicks so a losing child cannot replace the server PID."""
    with (DATA / '.startup.lock').open('a+b') as handle:
        if handle.tell() == 0:
            handle.write(b'0')
            handle.flush()
        deadline = time.monotonic() + 70
        while True:
            try:
                handle.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except OSError:
                if time.monotonic() >= deadline:
                    raise SystemExit('Another launch is still running. Wait for it to finish and retry.')
                time.sleep(.1)
        try:
            yield
        finally:
            handle.seek(0)
            if os.name == 'nt':
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def open_browser():
    if '--no-browser' not in sys.argv:
        webbrowser.open(url)


def main():
    with startup_lock():
        from prepare_source_offer import prepare
        try:
            prepare(ROOT)
        except (OSError, ValueError, KeyError):
            raise SystemExit('Matching application source is unavailable. Use the complete release; personal data was not changed.')
        status = health()
        if status:
            require_own_instance(status)
            open_browser()
            print('Local service already ready:', url)
            return
        try:
            with socket.create_connection(('127.0.0.1', PORT), timeout=1):
                raise SystemExit('Port is used by a different service. Change FLASK_PORT in .env.')
        except OSError:
            pass
        sys.path.insert(0, str(ROOT / 'runtime'))
        missing = [name for name in ['flask', 'chromadb', 'onnxruntime', 'tokenizers', 'numpy', 'fitz', 'pptx', 'docx']
                   if importlib.util.find_spec(name) is None]
        if missing:
            raise SystemExit('Local dependencies are missing: ' + ', '.join(missing) + '. Run setup.ps1 first.')
        if not all((MODEL / name).is_file() for name in ['onnx/model.onnx', 'tokenizer.json']):
            raise SystemExit('Local embedding model files are missing. Run setup.ps1 first; check EMBEDDING_MODEL and EMBEDDING_MODEL_PATH. No model was downloaded.')
        pid_path = DATA / 'server.pid'

        def clear_pid(process):
            if pid_path.exists() and pid_path.read_text().strip() == str(process.pid):
                pid_path.unlink()

        def stop_own_child(process):
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            clear_pid(process)

        with (DATA / 'server.log').open('a', encoding='utf-8') as log:
            process = subprocess.Popen(
                [sys.executable, str(ROOT / 'server.py')], cwd=ROOT, stdout=log, stderr=log,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
            pid_path.write_text(str(process.pid))
            for _ in range(60):
                if process.poll() is not None:
                    clear_pid(process)
                    raise SystemExit('Server failed. See server.log in the configured data directory; check dependencies and port.')
                status = health()
                if status:
                    try:
                        require_own_instance(status)
                    except SystemExit:
                        stop_own_child(process)
                        raise
                    open_browser()
                    print('Local service ready:', url)
                    return
                time.sleep(1)
            stop_own_child(process)
            raise SystemExit('Server readiness timed out. See server.log in the configured data directory.')


if __name__ == '__main__':
    main()
