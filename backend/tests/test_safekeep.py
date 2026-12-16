"""A database whose header was overwritten (as happened to accounts.db on the server) is repaired; worse damage is
restored from the daily copy; the damaged file is always kept."""
import sqlite3
import tempfile
from contextlib import closing
import unittest
from pathlib import Path
from unittest import mock

from jobbot.core import config, safekeep

TLS_CLOSE = bytes.fromhex("1703030013") + bytes(range(19))  # what overwrote the server's file: 24 bytes


class SafekeepTest(unittest.TestCase):
    def setUp(self):
        root = Path(tempfile.mkdtemp())
        self.patches = [mock.patch.object(config, "APP_DATA", root / "app"),
                        mock.patch.object(config, "USERS_DIR", root / "users")]
        for p in self.patches:
            p.start()
        config.APP_DATA.mkdir()
        self.db = config.APP_DATA / "accounts.db"
        with closing(sqlite3.connect(self.db)) as c, c:
            c.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, email TEXT)")
            c.executemany("INSERT INTO users (email) VALUES (?)", [(f"u{i}@example.com",) for i in range(300)])
        jobs = config.USERS_DIR / "owner" / "data" / "jobs.db"
        jobs.parent.mkdir(parents=True)
        sqlite3.connect(jobs).execute("CREATE TABLE jobs (job_id TEXT)").connection.close()

    def tearDown(self):
        for p in self.patches:
            p.stop()

    def damage(self, data: bytes, at: int = 0):
        raw = bytearray(self.db.read_bytes())
        raw[at:at + len(data)] = data
        self.db.write_bytes(bytes(raw))

    def count(self):
        with closing(sqlite3.connect(self.db)) as c:
            return c.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    def test_a_deleted_accounts_copies_are_removed(self):
        folder = config.APP_DATA / "backups"
        folder.mkdir()
        for name in ("jobs-owner-20261115.db", "jobs-7-20261114.db", "jobs-7-20261115.db", "jobs-12-20261115.db", "accounts-20261115.db"):
            (folder / name).write_bytes(b"x")
        (config.USERS_DIR / "12").mkdir()                     # account 12 still exists, account 7 was deleted
        self.assertEqual(safekeep.forget_deleted_accounts(), 2)
        self.assertEqual(sorted(p.name for p in folder.iterdir()),
                         ["accounts-20261115.db", "jobs-12-20261115.db", "jobs-owner-20261115.db"])
        self.assertEqual(safekeep.forget("12"), 1)            # deleting an account takes its copies at once
        self.assertFalse((folder / "jobs-12-20261115.db").exists())

    def test_an_overwritten_header_is_rebuilt(self):
        self.damage(TLS_CLOSE)
        with self.assertRaises(sqlite3.DatabaseError):
            self.count()
        self.assertIn("header rebuilt", safekeep.repair(self.db))
        self.assertEqual(self.count(), 300)
        self.assertEqual(len(list(config.APP_DATA.glob("accounts.db.damaged-*"))), 1)
        self.assertEqual(safekeep.repair(self.db), "")                       # healthy now: left alone

    def test_worse_damage_is_restored_from_the_daily_copy(self):
        safekeep.check_all()
        self.assertEqual(sorted(p.name[:-12] for p in (config.APP_DATA / "backups").iterdir()), ["accounts", "jobs-owner"])
        self.damage(TLS_CLOSE)
        self.damage(b"\xff" * 4096, at=4096)                                  # a page lost too
        self.assertIn("restored from accounts-", safekeep.repair(self.db))
        self.assertEqual(self.count(), 300)

    def test_a_damaged_file_never_replaces_a_good_copy(self):
        self.damage(TLS_CLOSE)
        self.assertIsNone(safekeep.backup(self.db))
        self.assertFalse((config.APP_DATA / "backups").exists() and list((config.APP_DATA / "backups").iterdir()))


if __name__ == "__main__":
    unittest.main()
