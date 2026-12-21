"""Teste local opcional com perfil efêmero. Não usa contas administrativas reais."""
import asyncio
import json
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import pyotp
import uvicorn

from .__main__ import certificate
from .auth import Auth
from .catalog import Catalog
from .discovery import Discovery
from .reports import Reports
from .server import BASE, create_app


def main():
    with tempfile.TemporaryDirectory() as tmp, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        cert, key = certificate(Path(tmp))
        password = secrets.token_hex(24)
        seed = pyotp.random_base32()
        otp = pyotp.TOTP(seed)
        auth = Auth(Path(tmp), clock=lambda: time.time() - 30)
        auth.provision("kayan", password, seed, otp.at(int(time.time()) - 30))
        auth.clock = time.time
        radar = sys.argv[1:] == ["--radar"]
        app = create_app(auth, reports=Reports(Path(tmp)) if radar else None,
                         discovery=Discovery(Catalog(Path(tmp)/"catalog") if radar else Catalog()), port=port)
        server = uvicorn.Server(uvicorn.Config(app, proxy_headers=False, access_log=False,
                                ssl_certfile=str(cert), ssl_keyfile=str(key), log_level="error"))
        def serve():
            # A thread de demonstração usa apenas sockets locais.
            with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
                runner.run(server.serve(sockets=[sock]))
        thread = threading.Thread(target=serve, daemon=True)
        thread.start()
        try:
            for _ in range(100):
                if server.started:
                    break
                time.sleep(.05)
            if not server.started:
                raise RuntimeError("Servidor de teste indisponível")
            if time.time() % 30 > 18:
                time.sleep(31 - time.time() % 30)
            result = subprocess.run(["node", "check-browser.mjs", *(["--radar"] if radar else [])], cwd=BASE / "web",
                                    input=json.dumps([password, otp.now(), port, sys.argv[1:] == ["--demo-images"]]),
                                    text=True, timeout=100)
            return result.returncode
        finally:
            server.should_exit = True
            thread.join(4)


if __name__ == "__main__":
    sys.exit(main())
