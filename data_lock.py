"""Process-lifetime data-directory lock shared by the server and offline tools."""
import os
import threading
from pathlib import Path

LOCK_NAME = '.zhixu-data.lock'
_service_locks = {}
_guard = threading.Lock()


class DataBusyError(RuntimeError):
    pass


class DataLock:
    def __init__(self, data):
        self.path = Path(data).resolve() / LOCK_NAME
        self.file = None
        if not self.path.parent.is_dir():
            raise ValueError('Data directory does not exist.')
        if self.path.is_symlink():
            raise ValueError('Data lock must not be a symbolic link.')
        file = self.path.open('a+b')
        try:
            if self.path.stat().st_size == 0:
                file.write(b'0'); file.flush()
            file.seek(0)
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            file.close()
            raise DataBusyError('Data is in use. Stop every service using this data directory before backup or restore.') from None
        self.file = file

    def close(self):
        if self.file is not None:
            self.file.seek(0)
            try:
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(self.file.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.file.fileno(), fcntl.LOCK_UN)
            finally:
                self.file.close(); self.file = None

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def acquire_data_lock(data, purpose='backup'):
    return DataLock(data)


def acquire_service_lock(data):
    """Keep one OS lock alive until process exit, including repeated app factories."""
    key = os.path.normcase(str(Path(data).resolve()))
    with _guard:
        if key not in _service_locks:
            _service_locks[key] = acquire_data_lock(data, 'service')
        return _service_locks[key]
