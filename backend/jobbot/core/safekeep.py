"""Keeps the databases safe: a daily copy of each, and a repair for an overwritten file header.

On 27 Oct 2026 the accounts database lost its first 24 bytes to a network connection's closing message (a closed
connection's file number had been reused for the database). Those bytes are SQLite's fixed header, so they can be
rebuilt exactly: page size from the file size and its page count, which is stored right after them. Anything
worse is restored from the newest daily copy. The damaged file is always kept next to it.
"""
import shutil
import sqlite3
import time
from contextlib import closing
from pathlib import Path

from jobbot.core import config

MAGIC = b"SQLite format 3\x00"
KEEP_DAYS = 7


def databases() -> list[Path]:
    """The accounts database and every account's job database."""
    found = [config.APP_DATA / "accounts.db"]
    if config.USERS_DIR.is_dir():
        found += sorted(config.USERS_DIR.glob("*/data/jobs.db"))
    return [p for p in found if p.is_file()]


def _readable(path: Path) -> bool:
    try:
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True)) as c:
            return c.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    except sqlite3.DatabaseError:
        return False


def _fixed_header(data: bytes, wal: bool) -> bytes | None:
    """The 24 header bytes for this file, or None if its size and page count don't agree."""
    pages = int.from_bytes(data[28:32], "big")
    size = len(data) // pages if pages else 0
    if not pages or size * pages != len(data) or size not in [2 ** n for n in range(9, 17)]:
        return None
    raw = 1 if size == 65536 else size  # SQLite stores 65536 as 1
    version = 2 if wal else 1
    return MAGIC + raw.to_bytes(2, "big") + bytes([version, version, 0, 64, 32, 32])


def _backups(path: Path) -> list[Path]:
    folder = config.APP_DATA / "backups"
    return sorted(folder.glob(f"{_label(path)}-*.db")) if folder.is_dir() else []


def _label(path: Path) -> str:
    return "accounts" if path.name == "accounts.db" else f"jobs-{path.parent.parent.name}"


def repair(path: Path) -> str:
    """Fixes a database whose header was overwritten. Returns what was done ("" when it was fine)."""
    data = path.read_bytes()
    if len(data) < 100 or data[:16] == MAGIC:
        return ""
    kept = path.with_name(f"{path.name}.damaged-{time.strftime('%Y%m%d%H%M%S')}")
    shutil.copy2(path, kept)
    header = _fixed_header(data, wal=path.with_name(path.name + "-wal").exists())
    if header:
        trial = path.with_name(path.name + ".repairing")
        trial.write_bytes(header + data[24:])
        if _readable(trial):
            trial.replace(path)
            return f"{path}: header rebuilt (damaged copy kept as {kept.name})"
        trial.unlink()
    for copy in reversed(_backups(path)):
        if _readable(copy):
            shutil.copy2(copy, path)
            return f"{path}: restored from {copy.name} (damaged copy kept as {kept.name})"
    return f"{path}: damaged and no good copy found; kept as {kept.name}"


def backup(path: Path) -> Path | None:
    """Today's copy of this database (made once a day), keeping the last KEEP_DAYS."""
    folder = config.APP_DATA / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{_label(path)}-{time.strftime('%Y%m%d')}.db"
    if target.exists() or not _readable(path):
        return None  # never replace a good copy with a damaged one
    with closing(sqlite3.connect(path)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)
    for old in _backups(path)[:-KEEP_DAYS]:
        old.unlink()
    return target


def forget(workspace_name: str) -> int:
    """A deleted account's daily copies go with it ("deleted for good" means its backups too). Returns how many."""
    folder = config.APP_DATA / "backups"
    if not folder.is_dir() or not workspace_name:
        return 0
    gone = 0
    for copy in folder.glob(f"jobs-{workspace_name}-*.db"):
        copy.unlink(missing_ok=True)
        gone += 1
    return gone


def forget_deleted_accounts() -> int:
    """Copies of accounts that no longer exist (deleted before this clean-up was added) are removed."""
    folder = config.APP_DATA / "backups"
    if not folder.is_dir() or not config.USERS_DIR.is_dir():
        return 0
    alive = {p.name for p in config.USERS_DIR.iterdir() if p.is_dir()}
    names = {c.name[len("jobs-"):].rsplit("-", 1)[0] for c in folder.glob("jobs-*-*.db")}
    return sum(forget(n) for n in names if n not in alive)


def check_all():
    """Repairs what needs it and makes today's copies. Never raises: it must not stop the app."""
    for path in databases():
        try:
            note = repair(path)
            if note:
                print(f"[safekeep] {note}")
            backup(path)
        except Exception as e:
            print(f"[safekeep] {path}: {type(e).__name__}: {e}")
    try:
        gone = forget_deleted_accounts()
        if gone:
            print(f"[safekeep] removed {gone} daily copies of deleted accounts")
    except Exception as e:
        print(f"[safekeep] clean-up: {type(e).__name__}: {e}")
