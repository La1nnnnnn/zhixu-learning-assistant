"""Local preview only. The window owns the only writable end of stdin."""
import socket
import sys
import threading
from werkzeug.serving import ThreadedWSGIServer, WSGIRequestHandler


class Handler(WSGIRequestHandler):
    # Bound the wait on speculative connections when the WebView closes.
    timeout = 10


class LocalServer(ThreadedWSGIServer):
    allow_reuse_address = False
    daemon_threads = False

    def server_bind(self):
        self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def serve_window(web, port):
    worker = web.extensions['worker']
    from backend.services import assessment_service, report_service

    def start_job(function, task_id):
        threading.Thread(target=function, args=(task_id,), daemon=False).start()

    # Let Python finish these jobs even when the request that started them has returned.
    assessment_service.launch = report_service.launch = start_job
    with LocalServer('127.0.0.1', port, web, handler=Handler) as server:
        listener = threading.Thread(target=server.serve_forever, args=(0.15,))
        listener.start()
        try:
            print('READY', flush=True)
            sys.stdin.buffer.read(1)  # EOF on normal close or unexpected window process exit
        finally:
            worker.stop.set()
            server.shutdown()
            listener.join()
    # server_close waits for in-flight requests. Finish the current OCR/index
    # write and any quiz/report threads they started before releasing the lock.
    worker.thread.join()
