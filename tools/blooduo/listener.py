"""Opt-in Unix socket bridge for one existing automation session."""

import json
import os
import signal
import socketserver
import tempfile
import threading
from pathlib import Path

from client import Client, sessions
from protocol import serve


class Handler(socketserver.StreamRequestHandler):
    timeout = 30

    def handle(self):
        try:
            serve(self.server.session, False, self.rfile, self.wfile)
        except (ConnectionError, TimeoutError):
            pass


class Bridge(socketserver.ThreadingUnixStreamServer):
    daemon_threads = True
    request_queue_size = 8

    def __init__(self, path, session):
        self.session = session
        self.slots = threading.BoundedSemaphore(8)
        super().__init__(path, Handler)

    def process_request(self, request, address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.slots.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.slots.release()


def listen(session):
    session = Client(session).id
    # Keep the pathname below Darwin's sockaddr_un limit even with a long HOME.
    with tempfile.TemporaryDirectory(prefix="blooduo-", dir="/tmp") as directory:
        path = str(Path(directory) / "game.sock")
        with Bridge(path, session) as server:
            os.chmod(path, 0o600)
            server.timeout = 0.5
            stopping = threading.Event()
            for sig in (signal.SIGINT, signal.SIGTERM):
                signal.signal(sig, lambda *_: stopping.set())
            print(json.dumps({"v": 1, "session": session, "socket": path}), flush=True)
            while not stopping.is_set() and any(
                s["session"] == session for s in sessions()
            ):
                server.handle_request()
