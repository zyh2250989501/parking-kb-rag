import base64

from fastapi.testclient import TestClient

from parking_kb.api.admin import AdminService
from parking_kb.api.auth import AdminAuth
from parking_kb.api.main import ChatService, create_app
from parking_kb.index.store import ChunkStore
from parking_kb.types import AnswerResult
from tests.factories import chunk, meta


class FakeRetriever:
    def retrieve(self, query, config=None):
        return []


class FakeGenerator:
    def generate(self, question, candidates):
        return AnswerResult(answer="", citations=[], abstained=True)


def build(tmp_path, remove=None):
    store = ChunkStore(tmp_path / "kb.sqlite")
    store.upsert_documents(
        [
            meta(doc_id="d1", title="收费办法", source_path="收费办法.pdf"),
            meta(doc_id="d2", title="运维手册", status="失效", source_path="运维手册.pdf"),
        ]
    )
    store.upsert_chunks(
        [chunk("c1", "d1"), chunk("c2", "d1"), chunk("c3", "d2")]
    )
    (tmp_path / "corpus").mkdir()
    (tmp_path / "corpus" / "收费办法.pdf").write_bytes(b"%PDF-1.4")
    (tmp_path / "corpus" / "运维手册.pdf").write_bytes(b"%PDF-1.4")

    service = ChatService(FakeRetriever(), FakeGenerator(), store)
    admin = AdminService(
        store,
        corpus_dir=tmp_path / "corpus",
        data_dir=tmp_path / "data",
        remove=remove,
    )
    app = create_app(service, admin, auth=AdminAuth("admin", "s3cret"))
    token = base64.b64encode(b"admin:s3cret").decode()
    headers = {"Authorization": f"Basic {token}", "X-Admin-Request": "1"}
    return TestClient(app), admin, store, headers


def test_list_reports_filename_and_chunk_count(tmp_path):
    client, _, _, headers = build(tmp_path)

    body = client.get("/admin/documents", headers=headers).json()

    assert body["total"] == 2
    first = next(item for item in body["documents"] if item["doc_id"] == "d1")
    assert first["filename"] == "收费办法.pdf"
    assert first["chunks"] == 2
    assert first["exists"] is True


def test_list_marks_missing_file(tmp_path):
    client, _, _, headers = build(tmp_path)
    (tmp_path / "corpus" / "运维手册.pdf").unlink()

    body = client.get("/admin/documents", headers=headers).json()

    item = next(entry for entry in body["documents"] if entry["doc_id"] == "d2")
    assert item["exists"] is False


def test_delete_calls_remove_with_doc_id(tmp_path):
    calls = []

    def remove(filename, doc_id):
        calls.append((filename, doc_id))
        return {"chunks": 2}

    client, _, _, headers = build(tmp_path, remove=remove)

    response = client.delete("/admin/documents/收费办法.pdf", headers=headers)

    assert response.status_code == 200
    assert calls == [("收费办法.pdf", "d1")]
    assert response.json()["chunks"] == 2


def test_delete_unknown_file_is_404(tmp_path):
    client, _, _, headers = build(tmp_path, remove=lambda name, doc_id: {})

    response = client.delete("/admin/documents/不存在.pdf", headers=headers)

    assert response.status_code == 404


def test_delete_rejects_path_traversal(tmp_path):
    client, _, _, headers = build(tmp_path, remove=lambda name, doc_id: {})

    response = client.delete("/admin/documents/%2E%2E%2Fsecret.txt", headers=headers)

    assert response.status_code == 400


def test_delete_without_remove_callback_is_503(tmp_path):
    client, _, _, headers = build(tmp_path)

    response = client.delete("/admin/documents/收费办法.pdf", headers=headers)

    assert response.status_code == 503


def test_delete_is_blocked_while_reindex_runs(tmp_path):
    """重建正在跑的时候删文档，会让索引和语料对不上。"""
    client, admin, store, headers = build(tmp_path, remove=lambda name, doc_id: {})
    admin._reindex_lock.acquire()
    try:
        response = client.delete("/admin/documents/收费办法.pdf", headers=headers)
    finally:
        admin._reindex_lock.release()

    assert response.status_code == 409
