"""Move base64 file bytes out of documents.workspace_json onto disk, then VACUUM.

The app performs the same migration on first start; this script exists to run it
against a stopped instance and reclaim the freed pages, which VACUUM cannot do
while the database is in use.

    python apps/china/web/backend/scripts/migrate_blobs_to_disk.py --dry-run
    python apps/china/web/backend/scripts/migrate_blobs_to_disk.py
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

# init_db() would otherwise migrate and commit before --dry-run could report.
os.environ["SZZZ_SKIP_BLOB_MIGRATION"] = "1"

from app import db as dbmod  # noqa: E402
from app.core.blob_migration import SETTING_KEY, externalize_stored_blobs  # noqa: E402
from app.core.orm import AppSetting  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--no-vacuum", action="store_true")
    args = parser.parse_args()

    dbmod.init_db()
    session = dbmod.SessionLocal()

    try:
        seen, changed, removed = externalize_stored_blobs(session)
    except RuntimeError as error:
        session.rollback()
        print(f"中止，未写入任何改动：{error}")
        return 1

    print(f"文档 {seen} 篇，其中 {changed} 篇含内联字节，移出 {removed / 1048576:.1f} MB")

    if args.dry_run:
        session.rollback()
        print("dry-run：已回滚，数据库未改动")
        return 0

    if session.get(AppSetting, SETTING_KEY) is None:
        session.add(AppSetting(key=SETTING_KEY, value="1"))
    else:
        session.get(AppSetting, SETTING_KEY).value = "1"
    session.commit()
    session.close()

    if not args.no_vacuum:
        with dbmod.engine.connect() as conn:
            conn.exec_driver_sql("PRAGMA wal_checkpoint(TRUNCATE)")
            conn.exec_driver_sql("VACUUM")
        print("已执行 VACUUM")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
