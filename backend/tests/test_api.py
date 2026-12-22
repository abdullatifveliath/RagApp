import json
from pathlib import Path

from app.db import SessionLocal
from app.models import Document
from app.services.ingestion import ingest_document, process_document, resume_unfinished


def upload(client, name="notes.md", body=b"Paris is the capital of France."):
    return client.post("/api/documents", files={"file": (name, body, "text/markdown")})


def ingest_all(fakes):
    """Run queued jobs synchronously, like the worker would."""
    with SessionLocal() as db:
        for _func, (doc_id,) in fakes["queue"].jobs:
            process_document(db, db.get(Document, doc_id), fakes["embedder"], fakes["store"])


def parse_sse(text):
    events = []
    for block in text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((lines["event"], json.loads(lines["data"])))
    return events


def test_health(client):
    assert client.get("/api/health").json() == {"status": "ok"}


def test_upload_queues_job(client, fakes):
    res = upload(client)
    assert res.status_code == 202
    doc = res.json()
    assert doc["status"] == "queued"
    assert fakes["queue"].jobs == [(ingest_document, (doc["id"],))]


def test_rejects_unsupported_type(client):
    res = client.post(
        "/api/documents", files={"file": ("x.exe", b"MZ", "application/octet-stream")}
    )
    assert res.status_code == 400


def test_ingestion_marks_ready(client, fakes):
    doc_id = upload(client).json()["id"]
    ingest_all(fakes)
    doc = client.get(f"/api/documents/{doc_id}").json()
    assert doc["status"] == "ready"
    assert doc["num_chunks"] == 1


def test_ingestion_failure_is_recorded(client, fakes):
    doc_id = upload(client, body=b"   ").json()["id"]
    ingest_all(fakes)
    doc = client.get(f"/api/documents/{doc_id}").json()
    assert doc["status"] == "failed"
    assert "No text" in doc["error"]


def test_chat_streams_answer_with_sources(client, fakes):
    upload(client)
    ingest_all(fakes)

    res = client.post("/api/chat", json={"question": "What is the capital of France?"})
    assert res.status_code == 200
    events = parse_sse(res.text)
    kinds = [e for e, _ in events]
    assert kinds[0] == "meta" and kinds[1] == "sources" and kinds[-1] == "done"

    sources = events[1][1]
    assert sources[0]["filename"] == "notes.md"
    answer = "".join(d["text"] for e, d in events if e == "token")
    assert answer == "The answer is 42 [1]."

    conv_id = events[0][1]["conversation_id"]
    messages = client.get(f"/api/conversations/{conv_id}/messages").json()
    assert [m["role"] for m in messages] == ["user", "assistant"]
    assert messages[1]["sources"][0]["index"] == 1


def test_follow_up_sends_history(client, fakes):
    upload(client)
    ingest_all(fakes)
    first = parse_sse(client.post("/api/chat", json={"question": "Capital?"}).text)
    conv_id = first[0][1]["conversation_id"]

    client.post("/api/chat", json={"question": "Why?", "conversation_id": conv_id})
    history = fakes["llm"].calls[-1]["history"]
    assert [m["role"] for m in history] == ["user", "assistant"]


def test_delete_document_removes_vectors(client, fakes):
    doc_id = upload(client).json()["id"]
    ingest_all(fakes)
    assert fakes["store"].rows
    assert client.delete(f"/api/documents/{doc_id}").status_code == 204
    assert fakes["store"].rows == []
    assert client.get(f"/api/documents/{doc_id}").status_code == 404


# --- Accounts ---------------------------------------------------------------------------


def test_register_login_logout(client):
    creds = {"email": "Carol@Example.com", "password": "s3cret-pass"}
    assert client.post("/api/auth/register", json=creds).status_code == 201

    res = client.post("/api/auth/login", json={**creds, "email": "carol@example.com"})
    assert res.status_code == 200
    headers = {"Authorization": f"Bearer {res.json()['token']}"}
    assert client.get("/api/auth/me", headers=headers).json()["email"] == "carol@example.com"

    assert client.post("/api/auth/logout", headers=headers).status_code == 204
    assert client.get("/api/auth/me", headers=headers).status_code == 401


def test_register_rejects_duplicate_email_and_short_password(client):
    dup = {"email": "alice@example.com", "password": "long-enough"}
    assert client.post("/api/auth/register", json=dup).status_code == 409
    short = {"email": "dave@example.com", "password": "short"}
    assert client.post("/api/auth/register", json=short).status_code == 422


def test_login_rejects_wrong_password(client):
    bad = {"email": "alice@example.com", "password": "wrong password"}
    res = client.post("/api/auth/login", json=bad)
    assert res.status_code == 401
    assert res.json()["detail"] == "Incorrect email or password"


def test_requires_login(client):
    anon = {"Authorization": ""}
    assert client.get("/api/documents", headers=anon).status_code == 401
    assert client.get("/api/conversations", headers=anon).status_code == 401
    assert client.post("/api/chat", json={"question": "hi"}, headers=anon).status_code == 401
    bogus = {"Authorization": "Bearer not-a-real-token"}
    assert client.get("/api/documents", headers=bogus).status_code == 401


# --- Privacy between users --------------------------------------------------------------


def test_chats_are_private(client, fakes, bob):
    upload(client)
    ingest_all(fakes)
    events = parse_sse(client.post("/api/chat", json={"question": "Capital?"}).text)
    conv_id = events[0][1]["conversation_id"]

    assert client.get("/api/conversations", headers=bob).json() == []
    url = f"/api/conversations/{conv_id}/messages"
    assert client.get(url, headers=bob).status_code == 404
    follow_up = {"question": "Why?", "conversation_id": conv_id}
    assert client.post("/api/chat", json=follow_up, headers=bob).status_code == 404
    assert client.delete(f"/api/conversations/{conv_id}", headers=bob).status_code == 404
    # Alice still has it, untouched.
    assert len(client.get(url).json()) == 2


def test_documents_are_private(client, fakes, bob):
    doc_id = upload(client).json()["id"]
    ingest_all(fakes)

    assert client.get("/api/documents", headers=bob).json() == []
    assert client.get(f"/api/documents/{doc_id}", headers=bob).status_code == 404
    assert client.delete(f"/api/documents/{doc_id}", headers=bob).status_code == 404
    assert fakes["store"].rows  # still indexed for Alice


def test_chat_only_searches_own_documents(client, fakes, bob):
    alice_doc = upload(client).json()["id"]
    ingest_all(fakes)

    # Bob has no documents, so nothing of Alice's is retrieved, even if he names her doc.
    for body in ({"question": "Capital?"}, {"question": "Capital?", "document_ids": [alice_doc]}):
        events = parse_sse(client.post("/api/chat", json=body, headers=bob).text)
        assert events[1] == ("sources", [])


# --- Admin ------------------------------------------------------------------------------


def test_admin_account_is_created_at_startup(client, admin):
    me = client.get("/api/auth/me", headers=admin).json()
    assert me["is_admin"] is True
    assert client.get("/api/auth/me").json()["is_admin"] is False  # alice


def test_only_admin_can_manage_users(client, bob):
    assert client.get("/api/admin/users").status_code == 403
    assert client.get("/api/admin/users", headers={"Authorization": ""}).status_code == 401
    bob_id = client.get("/api/auth/me", headers=bob).json()["id"]
    assert client.delete(f"/api/admin/users/{bob_id}").status_code == 403


def test_admin_lists_users_with_counts(client, fakes, admin, bob):
    upload(client)
    ingest_all(fakes)
    client.post("/api/chat", json={"question": "Capital?"})

    users = {u["email"]: u for u in client.get("/api/admin/users", headers=admin).json()}
    assert set(users) == {"alice@example.com", "bob@example.com", "admin@example.com"}
    assert users["alice@example.com"]["num_documents"] == 1
    assert users["alice@example.com"]["num_conversations"] == 1
    assert users["bob@example.com"]["num_documents"] == 0


def test_admin_deletes_user_and_everything_they_own(client, fakes, admin):
    upload(client)
    ingest_all(fakes)
    client.post("/api/chat", json={"question": "Capital?"})
    alice_id = client.get("/api/auth/me").json()["id"]

    assert client.delete(f"/api/admin/users/{alice_id}", headers=admin).status_code == 204
    assert fakes["store"].rows == []  # vectors gone
    assert client.get("/api/auth/me").status_code == 401  # her login no longer works
    emails = [u["email"] for u in client.get("/api/admin/users", headers=admin).json()]
    assert emails == ["admin@example.com"]
    assert client.delete(f"/api/admin/users/{alice_id}", headers=admin).status_code == 404


def test_admin_cannot_delete_self(client, admin):
    admin_id = client.get("/api/auth/me", headers=admin).json()["id"]
    assert client.delete(f"/api/admin/users/{admin_id}", headers=admin).status_code == 400


def test_admin_email_cannot_be_registered_by_someone_else(client):
    res = client.post(
        "/api/auth/register", json={"email": "admin@example.com", "password": "hijack-attempt"}
    )
    assert res.status_code == 409


# --- Login limits -----------------------------------------------------------------------


def test_repeated_wrong_passwords_lock_the_account_temporarily(client):
    wrong = {"email": "alice@example.com", "password": "wrong password"}
    for _ in range(5):
        assert client.post("/api/auth/login", json=wrong).status_code == 401
    # Locked now: even the right password is refused for a while.
    right = {"email": "alice@example.com", "password": "correct horse battery"}
    assert client.post("/api/auth/login", json=right).status_code == 429
    # Other accounts aren't affected.
    other = {"email": "admin@example.com", "password": "admin-test-password"}
    assert client.post("/api/auth/login", json=other).status_code == 200


def test_too_many_signups_from_one_address(client):
    # The client fixture already made one account (alice); the limit is 10 per hour.
    for i in range(9):
        creds = {"email": f"user{i}@example.com", "password": "long-enough"}
        assert client.post("/api/auth/register", json=creds).status_code == 201
    creds = {"email": "one-too-many@example.com", "password": "long-enough"}
    assert client.post("/api/auth/register", json=creds).status_code == 429


# --- Background ingestion ---------------------------------------------------------------


def test_unfinished_documents_are_resumed_at_startup(client, fakes):
    doc_id = upload(client).json()["id"]
    fakes["queue"].jobs.clear()
    resume_unfinished(fakes["queue"])
    assert fakes["queue"].jobs == [(ingest_document, (doc_id,))]


def test_missing_upload_fails_with_a_clear_message(client, fakes):
    doc_id = upload(client).json()["id"]
    with SessionLocal() as db:
        Path(db.get(Document, doc_id).stored_path).unlink()  # as if the server's disk was wiped
    ingest_all(fakes)
    doc = client.get(f"/api/documents/{doc_id}").json()
    assert doc["status"] == "failed"
    assert "Upload it again" in doc["error"]


def test_background_queue_runs_jobs_and_survives_errors():
    from app.queue import BackgroundQueue

    done = []
    q = BackgroundQueue()
    q.enqueue(lambda: 1 / 0)  # logged, not raised
    q.enqueue(done.append, "ok")
    q._pool.shutdown(wait=True)
    assert done == ["ok"]
