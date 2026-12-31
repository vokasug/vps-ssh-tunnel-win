from __future__ import annotations

import asyncio
import http.server
import os
import socket
import subprocess
import threading
from pathlib import Path

try:
    import asyncssh
except ImportError:
    asyncssh = None


def free_tcp_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _restrict_private_key_permissions(path: Path) -> None:
    if os.name != "nt":
        os.chmod(path, 0o600)
        return
    script = (
        "$ErrorActionPreference='Stop'; "
        "$keyPath=[Environment]::GetEnvironmentVariable('VPS_TEST_KEY_PATH'); "
        "$user=[System.Security.Principal.WindowsIdentity]::GetCurrent().User; "
        "$acl=New-Object System.Security.AccessControl.FileSecurity; "
        "$acl.SetOwner($user); "
        "$acl.SetAccessRuleProtection($true,$false); "
        "$rule=New-Object System.Security.AccessControl.FileSystemAccessRule("
        "$user,[System.Security.AccessControl.FileSystemRights]::FullControl,"
        "[System.Security.AccessControl.AccessControlType]::Allow); "
        "$acl.AddAccessRule($rule); "
        "[System.IO.File]::SetAccessControl($keyPath,$acl)"
    )
    env = os.environ.copy()
    env["VPS_TEST_KEY_PATH"] = str(path)
    subprocess.run(
        [
            "powershell.exe",
            "-NoLogo",
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            script,
        ],
        check=True,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=0x08000000,
    )


class _HttpHandler(http.server.BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        body = b"tunnel integration check ok\n"
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:
        return


class LocalHttpTarget:
    def __init__(self) -> None:
        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), _HttpHandler)
        self.port = int(self.server.server_address[1])
        self.thread = threading.Thread(
            target=self.server.serve_forever, name="vps-test-http", daemon=True
        )

    def start(self) -> "LocalHttpTarget":
        self.thread.start()
        return self

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/health"

    def stop(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)


class LocalSshServer:
    def __init__(self, directory: Path, *, allow_all_destinations: bool = False) -> None:
        if asyncssh is None:
            raise RuntimeError("asyncssh is required for the integration test")
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.allow_all_destinations = allow_all_destinations
        self.port = free_tcp_port()
        self.host_key = asyncssh.generate_private_key("ssh-ed25519")
        self.client_key = asyncssh.generate_private_key("ssh-ed25519")
        self.private_key_path = self.directory / "client_ed25519"
        self.known_hosts_path = self.directory / "known_hosts"
        self.config_path = self.directory / "ssh_config"
        self.private_key_path.write_bytes(self.client_key.export_private_key("openssh"))
        _restrict_private_key_permissions(self.private_key_path)
        public_line = self.host_key.export_public_key("openssh").decode("ascii").strip()
        self.known_hosts_path.write_text(
            f"[127.0.0.1]:{self.port} {public_line}\n", encoding="ascii"
        )
        self.config_path.write_text(
            "Host tunnel-test\n"
            "  HostName 127.0.0.1\n"
            "  User tunnel\n"
            f"  IdentityFile {self.private_key_path}\n"
            "  IdentitiesOnly yes\n"
            "  StrictHostKeyChecking yes\n"
            f"  UserKnownHostsFile {self.known_hosts_path}\n"
            "  GlobalKnownHostsFile NUL\n"
            "  BatchMode yes\n",
            encoding="utf-8",
        )
        self._ready = threading.Event()
        self._error: BaseException | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._stop_event: asyncio.Event | None = None
        self._thread = threading.Thread(
            target=self._run, name="vps-test-ssh-server", daemon=True
        )

    def start(self) -> "LocalSshServer":
        self._thread.start()
        if not self._ready.wait(timeout=10):
            raise RuntimeError("local SSH server did not start")
        if self._error is not None:
            raise self._error
        return self

    def stop(self) -> None:
        if self._loop is not None and self._stop_event is not None:
            self._loop.call_soon_threadsafe(self._stop_event.set)
        self._thread.join(timeout=5)

    def _run(self) -> None:
        try:
            asyncio.run(self._main())
        except BaseException as error:
            self._error = error
            self._ready.set()

    async def _main(self) -> None:
        self._loop = asyncio.get_running_loop()
        self._stop_event = asyncio.Event()
        allowed_key = self.client_key.convert_to_public()
        allow_all = self.allow_all_destinations

        class TestSshServer(asyncssh.SSHServer):
            def begin_auth(self, username: str) -> bool:
                return True

            def public_key_auth_supported(self) -> bool:
                return True

            def password_auth_supported(self) -> bool:
                return False

            def validate_public_key(self, username: str, key) -> bool:
                return username == "tunnel" and key == allowed_key

            def connection_requested(
                self, dest_host: str, dest_port: int, orig_host: str, orig_port: int
            ) -> bool:
                if allow_all:
                    return 1 <= dest_port <= 65535
                return dest_host in ("127.0.0.1", "localhost") and 1 <= dest_port <= 65535

        server = await asyncssh.create_server(
            TestSshServer,
            "127.0.0.1",
            self.port,
            server_host_keys=[self.host_key],
            reuse_address=True,
        )
        self._ready.set()
        await self._stop_event.wait()
        server.close()
        await server.wait_closed()
