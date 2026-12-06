import io
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from unittest.mock import patch

import pytest
from docx import Document as Word
from fastapi.testclient import TestClient

from app.api.routers import documents
from app.api.web import create_app
from app.core import db as database, storage


@pytest.fixture
def accounts(monkeypatch, tmp_path):
    monkeypatch.setenv("SZZZ_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(database, "engine", None)
    monkeypatch.setattr(database, "SessionLocal", None)
    app = create_app()
    alice, bob = TestClient(app), TestClient(app)
    for name, client in (("alice", alice), ("bob", bob)):
        response = client.post("/api/auth/register", json={
            "email": name + "@example.test", "username": name, "password": "local-test-12345",
        })
        assert response.status_code == 200
    return alice, bob


def upload(client, name):
    file = Word()
    file.add_paragraph("业务号码 13800138000 需要复核")
    stream = io.BytesIO()
    file.save(stream)
    return client.post("/api/documents/upload", files={"file": (name, stream.getvalue())}).json()


def stage(client, doc, token, previous="", **extra):
    workspace = {"id": doc["id"], "sourceText": doc["sourceText"], **extra}
    return client.put("/api/documents/" + doc["id"] + "/pending-save", json={
        "token": token, "previous_token": previous, "workspace": workspace,
    })


def test_staging_is_owned_conditional_and_commit_is_atomic(accounts):
    alice, bob = accounts
    doc = upload(alice, "复核.docx")
    url = "/api/documents/" + doc["id"]
    pending = "/api/documents/pending-saves"
    assert stage(bob, doc, "foreign").status_code == 404
    assert stage(alice, doc, "first").status_code == 200
    assert stage(alice, doc, "first").status_code == 200
    assert stage(alice, doc, "first", name="不同").status_code == 409
    assert stage(alice, doc, "stale", "unexpected").status_code == 409
    assert not bob.get(pending).json()["items"]
    assert alice.get(pending).headers["cache-control"] == "no-store"
    assert bob.put(url, json={"pending_token": "first"}).status_code == 404
    assert bob.delete(url + "/pending-save", params={"token": "first"}).status_code == 404
    assert alice.delete(url + "/pending-save", params={"token": "stale"}).status_code == 409
    assert alice.put(url, json={"workspace": {"name": "older"}}).status_code == 409
    assert alice.put(url, json={"account_id": "wrong-user", "pending_token": "first"}).status_code == 403
    assert stage(alice, doc, "second", "first", name="确认.docx").status_code == 200
    assert alice.put(url, json={"pending_token": "first"}).status_code == 409
    for endpoint in ("archive", "export-names"):
        for include in ("redacted", "both", "restored"):
            assert alice.get("/api/documents/" + endpoint, params={"ids": doc["id"], "include": include}).status_code == 409
    # A file storage failure rolls back the workspace and leaves the recovery entry readable.
    import errno
    assert stage(alice, doc, "third", "second", sourceFile={"redactedBase64": "YWJj"}).status_code == 200
    with patch.object(storage, "write_path", side_effect=OSError(errno.ENOSPC, "full")):
        response = alice.put(url, json={"pending_token": "third"})
    assert response.status_code == 507, response.text
    assert alice.get(pending).json()["items"][0]["token"] == "third"
    assert alice.put(url, json={"pending_token": "third"}).status_code == 200
    assert alice.put(url, json={"pending_token": "third"}).status_code == 200  # lost acknowledgement
    assert not alice.get(pending).json()["items"]
    assert stage(alice, doc, "new").status_code == 200
    assert alice.delete(url).status_code == 200
    assert not alice.get(pending).json()["items"]


@pytest.mark.parametrize("single", [False, True])
def test_staging_mid_download_blocks_old_word(accounts, single):
    alice, _ = accounts
    doc = upload(alice, "表格复核.docx")
    assert alice.post("/api/redact-docx", json={
        "document_id": doc["id"], "entity_types": ["PHONE"], "enable_raner": False,
    }).status_code == 200
    member_ready, release = Event(), Event()
    original = documents._redacted_file

    def pause_after_render(row, user):
        result = original(row, user)
        member_ready.set()
        assert release.wait(15)
        return result

    params = {"include": "redacted", "ids": doc["id"], "single": str(single).lower()}
    with patch.object(documents, "_redacted_file", pause_after_render), ThreadPoolExecutor(1) as pool:
        pending = pool.submit(alice.get, "/api/documents/archive", params=params)
        try:
            assert member_ready.wait(15)
            assert stage(alice, doc, "review").status_code == 200
        finally:
            release.set()
        result = pending.result(timeout=15)
    assert result.status_code == 409, result.text[:120]
    assert "attachment" not in result.headers.get("content-disposition", "")


def test_parallel_stagers_only_one_wins(accounts):
    alice, _ = accounts
    doc = upload(alice, "并发.docx")
    with ThreadPoolExecutor(8) as pool:
        statuses = list(pool.map(lambda n: stage(alice, doc, str(n)).status_code, range(16)))
    assert statuses.count(200) == 1
    assert statuses.count(409) == 15


def test_guest_draft_follows_documents_to_existing_account(accounts):
    alice, bob = accounts
    guest = TestClient(alice.app)
    identity = guest.post("/api/auth/guest")
    assert identity.status_code == 200
    guest_id = identity.json()["id"]
    doc = upload(guest, "试用复核.docx")
    assert stage(guest, doc, "guest-edit").status_code == 200
    login = guest.post("/api/auth/login", json={"username": "alice", "password": "local-test-12345"})
    assert login.status_code == 200
    assert login.json()["merged_documents"] == 1
    assert not bob.get("/api/documents/pending-saves").json()["items"]
    details = alice.get("/api/documents/pending-saves").json()
    assert details["merged_guest_ids"] == [guest_id]
    assert not bob.get("/api/documents/pending-saves").json()["merged_guest_ids"]
    row, = details["items"]
    assert row["token"] == "guest-edit"
    assert alice.put("/api/documents/" + doc["id"], json={"pending_token": "guest-edit"}).status_code == 200


def test_two_tabs_same_version_distinct_review_is_preserved_after_first_commit(accounts):
    alice, _ = accounts
    doc = upload(alice, "复核冲突.docx")
    doc_id = doc["id"]
    url = "/api/documents/" + doc_id
    text = doc["sourceText"]

    def manual(phrase, replacement, kind):
        start = text.index(phrase)
        return {"review_revision": 1, "items": [
            {"id": "manual-" + kind, "original_text": phrase, "redacted_text": replacement, "entity_type": kind,
             "source": "manual", "confidence": 1, "start": start, "end": start + len(phrase)},
        ]}

    first = manual("13800138000", "{{电话_0001}}", "PHONE")
    second = manual("需要复核", "{{机构_0001}}", "ORGANIZATION")
    assert stage(alice, doc, "first", redactionMap=first).status_code == 200
    assert alice.put(url, json={"pending_token": "first"}).status_code == 200
    assert not alice.get("/api/documents/pending-saves").json()["items"]
    assert stage(alice, doc, "second", redactionMap=second).status_code == 200
    clashing = alice.put(url, json={"pending_token": "second"})
    assert clashing.status_code == 409, clashing.text[:250]
    assert [item["original_text"] for item in alice.get(url).json()["redactionMap"]["items"]] == ["13800138000"]
    assert alice.get("/api/documents/pending-saves").json()["items"][0]["workspace"]["redactionMap"] == second
    assert alice.get("/api/documents/archive", params={"ids": doc_id, "include": "redacted"}).status_code == 409
