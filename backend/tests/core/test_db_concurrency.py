import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import text


class SqliteWalTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.previous = os.environ.get("SZZZ_DATA_DIR")
        os.environ["SZZZ_DATA_DIR"] = str(Path(self.tmp.name) / "data")
        import app.core.db as db_mod

        db_mod.engine = None
        db_mod.SessionLocal = None
        db_mod.init_db()
        self.db_mod = db_mod

    def tearDown(self):
        if self.previous is None:
            os.environ.pop("SZZZ_DATA_DIR", None)
        else:
            os.environ["SZZZ_DATA_DIR"] = self.previous
        self.tmp.cleanup()

    def test_sqlite_uses_wal_and_busy_timeout(self):
        with self.db_mod.engine.connect() as conn:
            journal = conn.execute(text("PRAGMA journal_mode")).scalar()
            timeout = conn.execute(text("PRAGMA busy_timeout")).scalar()
        self.assertEqual(str(journal).lower(), "wal")
        self.assertGreaterEqual(int(timeout), 30000)
