"""Session token storage. The file holds OAuth tokens: 0600, never printed."""

from __future__ import annotations

import os
from pathlib import Path


class NotSignedIn(Exception):
    pass


def home() -> Path:
    return Path(os.environ.get("WEALTHSIMPLE_CLI_HOME") or Path.home() / ".config" / "wealthsimple-cli")


def session_path() -> Path:
    return home() / "session.json"


def save(session_json: str, *_ignored) -> None:
    d = home()
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    tmp = d / "session.json.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        os.write(fd, session_json.encode("utf-8"))
    finally:
        os.close(fd)
    os.replace(tmp, session_path())


def load() -> str:
    p = session_path()
    if not p.exists():
        raise NotSignedIn("Not signed in. A person must run `wealthsimple-cli auth login` in a terminal.")
    if p.stat().st_mode & 0o077:
        os.chmod(p, 0o600)
    return p.read_text(encoding="utf-8")


def delete() -> bool:
    p = session_path()
    if p.exists():
        p.unlink()
        return True
    return False
