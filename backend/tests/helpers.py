"""Gives each test a throwaway workspace so tests never touch your real data."""
import tempfile
from pathlib import Path

from jobbot.core import config, db


def temp_db():
    tmp = Path(tempfile.mkdtemp())
    config.create_workspace(tmp)
    config.set_workspace(tmp)
    return db.connect()
