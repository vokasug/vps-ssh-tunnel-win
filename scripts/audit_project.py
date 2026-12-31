from __future__ import annotations

import argparse
import io
import ipaddress
import os
import re
import sys
import types
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCLUDED_DIRS = {
    ".venv",
    ".git",
    "build",
    "dist",
    "__pycache__",
    ".pytest_cache",
    ".audit",
    "node_modules",
}
EXCLUDED_SUFFIXES = {".pyc", ".pyo"}
SECRET_PATTERNS = {
    "private key": re.compile(rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----"),
    "GitHub token": re.compile(
        rb"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,})\b"
    ),
    "OpenAI-style key": re.compile(rb"\bsk-[A-Za-z0-9_-]{24,}\b"),
    "Telegram bot token": re.compile(rb"\b\d{8,10}:[A-Za-z0-9_-]{30,}\b"),
    "AWS access key": re.compile(rb"\bAKIA[0-9A-Z]{16}\b"),
    "Slack token": re.compile(rb"\bxox[baprs]-[A-Za-z0-9-]{10,}\b"),
}
CREDENTIAL_ASSIGNMENT = re.compile(
    r"(?i)\b(?:password|passwd|secret|token|api[_-]?key)\b\s*[:=]\s*['\"][^'\"\s]{8,}['\"]"
)
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
IPV4_RE = re.compile(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])")
WINDOWS_USER_PATH = re.compile(r"(?i)\b[A-Z]:[\\/]+Users[\\/]+([^\\/\s\"'<>]+)")
UNIX_USER_PATH = re.compile(r"/(?:Users|home)/[^/\s\"']+/")
ALLOWED_FILE_NAMES = {
    "settings.json",
    "vps-ssh-tunnel.log",
    "id_rsa",
    "id_ed25519",
    "known_hosts",
    "authorized_keys",
    ".env",
}
ALLOWED_EMAIL_DOMAINS = ("example.com", "example.net", "example.org")


def _iter_source_files() -> list[Path]:
    files: list[Path] = []
    for path in sorted(ROOT.rglob("*")):
        if not path.is_file():
            continue
        if any(part in EXCLUDED_DIRS or part.endswith(".egg-info") for part in path.parts):
            continue
        if path.suffix in EXCLUDED_SUFFIXES:
            continue
        files.append(path)
    return files


def _is_allowed_email(email: str) -> bool:
    domain = email.rsplit("@", 1)[-1].lower()
    return (
        domain == "example"
        or domain.endswith(".example")
        or any(domain == allowed or domain.endswith("." + allowed) for allowed in ALLOWED_EMAIL_DOMAINS)
    )


def _is_allowed_ipv4(value: str) -> bool:
    try:
        address = ipaddress.IPv4Address(value)
    except ValueError:
        return True
    if address.is_loopback or address.is_unspecified:
        return True
    documentation = (
        ipaddress.IPv4Network("192.0.2.0/24"),
        ipaddress.IPv4Network("198.51.100.0/24"),
        ipaddress.IPv4Network("203.0.113.0/24"),
    )
    return any(address in network for network in documentation)


def _line_number(data: bytes, offset: int) -> int:
    return data.count(b"\n", 0, offset) + 1


def _scan_file(path: Path, *, binary: bool = False) -> list[str]:
    findings: list[str] = []
    relative = path.relative_to(ROOT)
    data = path.read_bytes()
    lowered_name = path.name.casefold()
    if lowered_name in ALLOWED_FILE_NAMES and not binary:
        findings.append(f"{relative}: файл с потенциально приватными данными в проекте")
    for label, pattern in SECRET_PATTERNS.items():
        match = pattern.search(data)
        if match:
            findings.append(
                f"{relative}:{_line_number(data, match.start())}: найдено совпадение — {label}"
            )
    if binary:
        return findings
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return findings
    for match in CREDENTIAL_ASSIGNMENT.finditer(text):
        findings.append(
            f"{relative}:{_line_number(data, match.start())}: похоже на присваивание секрета"
        )
    for match in EMAIL_RE.finditer(text):
        if not _is_allowed_email(match.group(0)):
            findings.append(
                f"{relative}:{_line_number(data, match.start())}: email вне зарезервированных доменов"
            )
    for match in IPV4_RE.finditer(text):
        if not _is_allowed_ipv4(match.group(0)):
            findings.append(
                f"{relative}:{_line_number(data, match.start())}: IPv4 вне документационных диапазонов"
            )
    for match in WINDOWS_USER_PATH.finditer(text):
        if match.group(1).casefold() not in {"public", "default"}:
            findings.append(
                f"{relative}:{_line_number(data, match.start())}: абсолютный путь профиля Windows"
            )
    for match in UNIX_USER_PATH.finditer(text):
        findings.append(
            f"{relative}:{_line_number(data, match.start())}: абсолютный путь домашнего каталога"
        )
    return findings


def _profile_markers() -> list[bytes]:
    home = Path.home()
    candidates = {str(home), str(home).replace("\\", "\\\\"), str(ROOT)}
    username = os.environ.get("USERNAME") or os.environ.get("USER")
    if username and len(username) >= 3:
        backslash = chr(92)
        candidates.add(str(home.parent / username))
        candidates.add("C:" + backslash + "Users" + backslash + username)
        candidates.add("C:/Users/" + username)
    markers: list[bytes] = []
    for value in candidates:
        if not value:
            continue
        markers.append(value.encode("utf-8"))
        markers.append(value.encode("utf-16-le"))
    return markers


def _scan_binary_for_markers(path: Path, markers: list[bytes]) -> list[str]:
    findings: list[str] = []
    data = path.read_bytes()
    relative = path.relative_to(ROOT)
    for marker in markers:
        if len(marker) >= 10 and marker in data:
            findings.append(
                f"{relative}: бинарный файл содержит абсолютный путь этой машины или профиля"
            )
            break
    for match in SECRET_PATTERNS.items():
        label, pattern = match
        found = pattern.search(data)
        if found:
            findings.append(f"{relative}: бинарный файл содержит совпадение — {label}")
    return findings


def _scan_pyinstaller_binary(path: Path, markers: list[bytes]) -> list[str]:
    try:
        from PyInstaller.archive.readers import CArchiveReader
    except ImportError:
        return _scan_binary_for_markers(path, markers)
    findings: list[str] = []
    relative = path.relative_to(ROOT)
    user_path_pattern = re.compile(
        rb"(?i)[A-Z]:\\+Users\\+([^\\\x00\r\n\"'<>]{1,60})"
    )

    def scan_blob(data: bytes, label: str) -> None:
        for marker in markers:
            if len(marker) >= 10 and marker in data:
                findings.append(
                    f"{relative}:{label}: содержит абсолютный путь этой машины или профиля"
                )
                break
        for label_name, pattern in SECRET_PATTERNS.items():
            if pattern.search(data):
                findings.append(f"{relative}:{label}: найдено совпадение — {label_name}")
        for match in user_path_pattern.finditer(data):
            user = match.group(1).casefold()
            if user not in {b"public", b"default", b"default user"}:
                findings.append(
                    f"{relative}:{label}: встроенный абсолютный путь профиля Windows"
                )
                break

    def scan_code(code: types.CodeType, label: str) -> None:
        if not isinstance(code, types.CodeType):
            return
        scan_blob(code.co_filename.encode("utf-8", errors="replace"), label)
        for constant in code.co_consts:
            if isinstance(constant, types.CodeType):
                scan_code(constant, label)
            elif isinstance(constant, (bytes, bytearray)):
                scan_blob(bytes(constant), label)

    try:
        archive = CArchiveReader(str(path))
        for name, entry in archive.toc.items():
            typ = entry[4]
            if typ == "z":
                embedded = archive.open_embedded_archive(name)
                for module in embedded.toc:
                    try:
                        extracted = embedded.extract(module)
                    except Exception:
                        continue
                    if isinstance(extracted, types.CodeType):
                        scan_code(extracted, f"{name}:{module}")
            else:
                try:
                    extracted = archive.extract(name)
                except Exception:
                    continue
                if isinstance(extracted, types.CodeType):
                    scan_code(extracted, name)
                elif isinstance(extracted, (bytes, bytearray)):
                    payload = bytes(extracted)
                    scan_blob(payload, name)
                    if name.casefold().endswith(".zip"):
                        try:
                            with zipfile.ZipFile(io.BytesIO(payload)) as inner:
                                for info in inner.infolist():
                                    if not info.is_dir():
                                        scan_blob(inner.read(info), f"{name}:{info.filename}")
                        except zipfile.BadZipFile:
                            pass
    except Exception as error:
        findings.append(f"{relative}: не удалось глубоко проверить архив: {error}")
    return findings


def audit(*, include_dist: bool) -> list[str]:
    findings: list[str] = []
    for path in _iter_source_files():
        findings.extend(_scan_file(path))
    dist = ROOT / "dist"
    if dist.is_dir():
        if include_dist:
            markers = _profile_markers()
            for path in sorted(file for file in dist.rglob("*") if file.is_file()):
                if path.suffix.casefold() == ".exe":
                    findings.extend(_scan_pyinstaller_binary(path, markers))
                else:
                    findings.extend(_scan_binary_for_markers(path, markers))
        for path in dist.rglob("*"):
            if not path.is_file() or path.suffix.lower() in {".exe", ".zip", ".txt", ".md"}:
                continue
            findings.append(f"{path.relative_to(ROOT)}: неожиданный файл в dist")
    return findings


def main() -> int:
    parser = argparse.ArgumentParser(description="Publication hygiene audit")
    parser.add_argument("--include-dist", action="store_true")
    args = parser.parse_args()
    findings = audit(include_dist=args.include_dist)
    if findings:
        print("Audit failed:")
        for finding in findings:
            print(f"  - {finding}")
        return 1
    scanned = len(_iter_source_files())
    extra = " и dist" if args.include_dist and (ROOT / "dist").is_dir() else ""
    print(f"Audit passed: {scanned} файлов проекта{extra}, запрещённых данных не найдено")
    return 0


if __name__ == "__main__":
    sys.exit(main())
