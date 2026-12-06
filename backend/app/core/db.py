from __future__ import annotations

from collections.abc import Generator

from sqlalchemy import create_engine, event, select, text
from sqlalchemy.orm import Session, sessionmaker

from . import config
from .orm import AppSetting, Base, User


engine = None
SessionLocal = None


def _is_sqlite() -> bool:
    return config.database_url().startswith("sqlite")


def _sqlite_connect_args() -> dict:
    if not _is_sqlite():
        return {}
    return {"check_same_thread": False, "timeout": 30}


def _configure_sqlite(dbapi_connection, _connection_record) -> None:
    cursor = dbapi_connection.cursor()
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA busy_timeout=30000")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.close()


def init_db() -> None:
    global engine, SessionLocal
    config.data_dir().mkdir(parents=True, exist_ok=True)
    config.files_dir().mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        config.database_url(),
        future=True,
        connect_args=_sqlite_connect_args(),
    )
    if _is_sqlite():
        event.listen(engine, "connect", _configure_sqlite)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)
    Base.metadata.create_all(engine)
    _ensure_columns(engine)
    with SessionLocal() as session:
        _seed(session)
        from .blob_migration import run_once

        run_once(session)
        from .upload_quota import initialize_legacy_usage

        initialize_legacy_usage(session)


def _ensure_columns(db_engine) -> None:
    if not _is_sqlite():
        with db_engine.begin() as conn:
            for stmt in (
                "ALTER TABLE lexicon_entries DROP CONSTRAINT IF EXISTS uq_lexicon_user_original",
                "DROP INDEX IF EXISTS uq_lexicon_user_original",
                "CREATE INDEX IF NOT EXISTS ix_lexicon_user_original ON lexicon_entries (user_id, original_norm)",
            ):
                try:
                    conn.execute(text(stmt))
                except Exception:
                    pass
        return
    with db_engine.begin() as conn:
        cols = {row[1] for row in conn.execute(text("PRAGMA table_info(chat_messages)"))}
        if "attachments_json" not in cols:
            conn.execute(text("ALTER TABLE chat_messages ADD COLUMN attachments_json TEXT DEFAULT ''"))
        user_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(users)"))}
        if "sso_issuer" not in user_cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN sso_issuer VARCHAR(255)"))
        if "sso_subject" not in user_cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN sso_subject VARCHAR(255)"))
        if "email" not in user_cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN email VARCHAR(254)"))
        if "marketing_opt_in" not in user_cols:
            conn.execute(text("ALTER TABLE users ADD COLUMN marketing_opt_in BOOLEAN NOT NULL DEFAULT 0"))
        conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email ON users (email)"))
        conn.execute(
            text(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_user_sso_subject "
                "ON users (sso_issuer, sso_subject)"
            )
        )
        from ..analytics.site_analytics import DETAIL_COLUMNS

        site_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(site_events)"))}
        for column in DETAIL_COLUMNS:
            if site_cols and column not in site_cols:
                conn.execute(text(f"ALTER TABLE site_events ADD COLUMN {column} VARCHAR(400) DEFAULT ''"))
        entity_cols = {row[1] for row in conn.execute(text("PRAGMA table_info(entities)"))}
        if "custom_type_id" not in entity_cols:
            conn.execute(text("ALTER TABLE entities ADD COLUMN custom_type_id VARCHAR(36)"))
        custom_type_cols = {
            row[1] for row in conn.execute(text("PRAGMA table_info(custom_entity_types)"))
        }
        if "category_id" not in custom_type_cols:
            conn.execute(
                text("ALTER TABLE custom_entity_types ADD COLUMN category_id VARCHAR(36)")
            )
        conn.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_custom_entity_types_category_id "
                "ON custom_entity_types (category_id)"
            )
        )
        preference_cols = {
            row[1] for row in conn.execute(text("PRAGMA table_info(user_redaction_preferences)"))
        }
        for name, default in (
            ("enable_raner", "1"),
            ("enable_ocr", "1"),
            ("seal_region_enabled", "1"),
            ("signature_region_enabled", "1"),
            ("qrcode_region_enabled", "1"),
            ("logo_region_enabled", "1"),
        ):
            if name not in preference_cols:
                conn.execute(
                    text(
                        f"ALTER TABLE user_redaction_preferences "
                        f"ADD COLUMN {name} BOOLEAN NOT NULL DEFAULT {default}"
                    )
                )
        blacklist_cols = {
            row[1] for row in conn.execute(text("PRAGMA table_info(blacklist_entries)"))
        }
        if blacklist_cols and "entity_type" not in blacklist_cols:
            conn.execute(
                text("ALTER TABLE blacklist_entries ADD COLUMN entity_type VARCHAR(64) NOT NULL DEFAULT 'PERSON'")
            )
        whitelist_cols = {
            row[1] for row in conn.execute(text("PRAGMA table_info(whitelist_entries)"))
        }
        if whitelist_cols and "entity_type" not in whitelist_cols:
            conn.execute(
                text("ALTER TABLE whitelist_entries ADD COLUMN entity_type VARCHAR(64) NOT NULL DEFAULT 'ORGANIZATION'")
            )
        for tbl_name, default_etype, idx_name in (
            ("whitelist_entries", "ORGANIZATION", "uq_whitelist_user_value_type"),
            ("blacklist_entries", "PERSON", "uq_blacklist_user_value_type"),
        ):
            ddl_row = conn.execute(
                text("SELECT sql FROM sqlite_master WHERE type='table' AND name=:name"),
                {"name": tbl_name},
            ).fetchone()
            ddl_sql = str(ddl_row[0] or "") if ddl_row else ""
            if ddl_sql and idx_name not in ddl_sql and ("uq_whitelist_user_value" in ddl_sql or "uq_blacklist_user_value" in ddl_sql):
                tmp_tbl = f"{tbl_name}__new"
                conn.execute(text(f"DROP TABLE IF EXISTS {tmp_tbl}"))
                conn.execute(
                    text(
                        f"CREATE TABLE {tmp_tbl} ("
                        f"id VARCHAR(36) NOT NULL PRIMARY KEY, "
                        f"user_id VARCHAR(36) NOT NULL REFERENCES users(id), "
                        f"value TEXT NOT NULL, "
                        f"normalized_value VARCHAR(255) NOT NULL, "
                        f"entity_type VARCHAR(64) NOT NULL DEFAULT '{default_etype}', "
                        f"enabled BOOLEAN NOT NULL, "
                        f"note VARCHAR(255) NOT NULL, "
                        f"created_at DATETIME NOT NULL, "
                        f"updated_at DATETIME NOT NULL, "
                        f"CONSTRAINT {idx_name} UNIQUE (user_id, normalized_value, entity_type)"
                        f")"
                    )
                )
                conn.execute(
                    text(
                        f"INSERT OR IGNORE INTO {tmp_tbl} "
                        f"(id, user_id, value, normalized_value, entity_type, enabled, note, created_at, updated_at) "
                        f"SELECT id, user_id, value, normalized_value, COALESCE(NULLIF(entity_type, ''), '{default_etype}'), "
                        f"enabled, note, created_at, updated_at FROM {tbl_name}"
                    )
                )
                conn.execute(text(f"DROP TABLE {tbl_name}"))
                conn.execute(text(f"ALTER TABLE {tmp_tbl} RENAME TO {tbl_name}"))
                conn.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{tbl_name}_user_id ON {tbl_name} (user_id)"))
        lex_ddl_row = conn.execute(
            text("SELECT sql FROM sqlite_master WHERE type='table' AND name='lexicon_entries'")
        ).fetchone()
        lex_ddl = str(lex_ddl_row[0] or "") if lex_ddl_row else ""
        if lex_ddl and "uq_lexicon_user_original" in lex_ddl:
            conn.execute(text("DROP TABLE IF EXISTS lexicon_entries__new"))
            conn.execute(
                text(
                    "CREATE TABLE lexicon_entries__new ("
                    "id VARCHAR(36) NOT NULL PRIMARY KEY, "
                    "user_id VARCHAR(36) NOT NULL REFERENCES users(id), "
                    "entity_type VARCHAR(64) NOT NULL, "
                    "original_text TEXT NOT NULL, "
                    "original_norm VARCHAR(255) NOT NULL, "
                    "redacted_text VARCHAR(255) NOT NULL, "
                    "updated_at DATETIME NOT NULL, "
                    "CONSTRAINT uq_lexicon_user_token UNIQUE (user_id, redacted_text)"
                    ")"
                )
            )
            conn.execute(
                text(
                    "INSERT OR IGNORE INTO lexicon_entries__new "
                    "(id, user_id, entity_type, original_text, original_norm, redacted_text, updated_at) "
                    "SELECT id, user_id, entity_type, original_text, original_norm, redacted_text, updated_at "
                    "FROM lexicon_entries"
                )
            )
            conn.execute(text("DROP TABLE lexicon_entries"))
            conn.execute(text("ALTER TABLE lexicon_entries__new RENAME TO lexicon_entries"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_lexicon_entries_user_id ON lexicon_entries (user_id)"))
        for statement in (
            "DROP INDEX IF EXISTS uq_lexicon_user_original",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_lexicon_user_token ON lexicon_entries (user_id, redacted_text)",
            "CREATE INDEX IF NOT EXISTS ix_lexicon_user_original ON lexicon_entries (user_id, original_norm)",
            "DROP INDEX IF EXISTS uq_blacklist_user_value",
            "DROP INDEX IF EXISTS uq_whitelist_user_value",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_blacklist_user_value_type ON blacklist_entries (user_id, normalized_value, entity_type)",
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_whitelist_user_value_type ON whitelist_entries (user_id, normalized_value, entity_type)",
        ):
            try:
                conn.execute(text(statement))
            except Exception:
                pass


def insert_ignoring_duplicates(session: Session, model, rows: list[dict]) -> None:
    """Insert rows, skipping any that collide with a unique constraint.

    Concurrent requests for the same user read "not there yet" and insert the same value;
    the loser must not fail the whole request.
    """
    if not rows:
        return
    dialect = session.get_bind().dialect.name
    if dialect == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    elif dialect == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    else:
        from sqlalchemy.exc import IntegrityError

        for row in rows:
            try:
                with session.begin_nested():
                    session.add(model(**row))
            except IntegrityError:
                pass
        return
    session.execute(insert(model).on_conflict_do_nothing(), rows)


def get_db() -> Generator[Session, None, None]:
    if SessionLocal is None:
        init_db()
    assert SessionLocal is not None
    session = SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _seed(session: Session) -> None:
    from .auth import hash_password, new_id

    if session.get(AppSetting, "registration_open") is None:
        session.add(
            AppSetting(
                key="registration_open",
                value="0" if config.production_mode() else "1",
            )
        )
    username = config.admin_username()
    existing = session.scalar(select(User).where(User.username == username))
    if existing is None:
        session.add(
            User(
                id=new_id(),
                username=username,
                password_hash=hash_password(config.admin_password()),
                display_name="Administrator" if config.is_global_region() else "管理员",
                role="admin",
            )
        )
        print(f"已创建管理员账号：{username}", flush=True)
    elif config.is_global_region() and existing.display_name == "管理员":
        existing.display_name = "Administrator"
    session.commit()
