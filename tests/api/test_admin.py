import threading

from fastapi.testclient import TestClient

from parking_kb.api.admin import AdminService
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


def build_app(tmp_path, reindex=None):
    store = ChunkStore(tmp_path / "kb.sqlite")
    store.upsert_documents([meta(doc_id="d1", title="收费办法")])
    store.upsert_chunks([chunk("c1", "d1", "按小时收费。")])
    service = ChatService(FakeRetriever(), FakeGenerator(), store)
    admin = AdminService(
        store,
        corpus_dir=tmp_path / "corpus",
        data_dir=tmp_path / "data",
        reindex=reindex,
    )
    return create_app(service, admin), admin, store


def test_document_detail_returns_meta_and_chunks(tmp_path):
    client = TestClient(build_app(tmp_path)[0])
    body = client.get("/documents/d1").json()
    assert body["document"]["title"] == "收费办法"
    assert body["chunks"][0]["text"] == "按小时收费。"
    assert body["chunks"][0]["section_path"] == "第一章 总则"


def test_document_detail_unknown_id_is_404(tmp_path):
    client = TestClient(build_app(tmp_path)[0])
    assert client.get("/documents/nope").status_code == 404


def test_admin_status_reports_counts_and_readiness(tmp_path):
    client = TestClient(build_app(tmp_path)[0])
    body = client.get("/admin/status").json()
    assert body["documents"] == 1
    assert body["chunks"] == 1
    assert body["ready"] is True


def test_upload_saves_file_into_corpus(tmp_path):
    client = TestClient(build_app(tmp_path)[0])
    response = client.put(
        "/admin/documents/policy.pdf", content=b"%PDF-1.4 test"
    )
    assert response.status_code == 200
    assert response.json()["saved"] == "policy.pdf"
    assert (tmp_path / "corpus" / "policy.pdf").read_bytes() == b"%PDF-1.4 test"


def test_upload_rejects_unknown_extension(tmp_path):
    client = TestClient(build_app(tmp_path)[0])
    assert client.put("/admin/documents/run.exe", content=b"x").status_code == 400


def test_upload_rejects_format_ingest_cannot_parse(tmp_path):
    # Markdown 存得进语料目录，但解析器读不了，重建时只会多出一条失败记录。
    client = TestClient(build_app(tmp_path)[0])
    assert client.put("/admin/documents/notes.md", content=b"# x").status_code == 400


def test_upload_does_not_overwrite_existing_file(tmp_path):
    client = TestClient(build_app(tmp_path)[0])
    assert client.put("/admin/documents/policy.pdf", content=b"a").status_code == 200
    assert client.put("/admin/documents/policy.pdf", content=b"b").status_code == 409


def test_upload_never_escapes_corpus_dir(tmp_path):
    _, admin, _ = build_app(tmp_path)
    result = admin.save_upload("../../evil.pdf", b"x")
    assert result["saved"] == "evil.pdf"
    assert (tmp_path / "corpus" / "evil.pdf").exists()
    assert not (tmp_path / "evil.pdf").exists()


def test_reindex_returns_report(tmp_path):
    calls = []

    def reindex():
        calls.append(1)
        return {"documents": 2, "chunks": 40, "failures": []}

    client = TestClient(build_app(tmp_path, reindex)[0])
    body = client.post("/admin/reindex").json()
    assert body["documents"] == 2
    assert body["chunks"] == 40
    assert body["failures"] == []
    assert body["duration_ms"] >= 0
    assert calls == [1]


def test_reindex_rejects_when_already_running(tmp_path):
    started = threading.Event()
    release = threading.Event()

    def slow_reindex():
        started.set()
        release.wait(timeout=5)
        return {"documents": 1, "chunks": 1, "failures": []}

    app, admin, _ = build_app(tmp_path, slow_reindex)
    client = TestClient(app)
    worker = threading.Thread(target=admin.run_reindex)
    worker.start()
    started.wait(timeout=5)

    assert client.post("/admin/reindex").status_code == 409

    release.set()
    worker.join(timeout=5)


def test_reindex_without_callable_is_503(tmp_path):
    client = TestClient(build_app(tmp_path)[0])
    assert client.post("/admin/reindex").status_code == 503


def test_catalog_and_admin_pages_are_served(tmp_path):
    client = TestClient(build_app(tmp_path)[0])
    catalog = client.get("/catalog")
    assert catalog.status_code == 200
    assert "文档目录" in catalog.text
    admin = client.get("/admin")
    assert admin.status_code == 200
    assert "重建索引" in admin.text


def test_corpus_files_ignores_support_files(tmp_path):
    corpus = tmp_path / "corpus"
    corpus.mkdir()
    (corpus / "jieba_userdict.txt").write_text("停车 5 n\n", encoding="utf-8")
    (corpus / "policy.pdf").write_bytes(b"x")
    _, admin, _ = build_app(tmp_path)
    assert admin.status()["corpus_files"] == 1


def test_reindex_reports_empty_corpus_as_400(tmp_path):
    def reindex():
        raise ValueError("语料目录里没有可入库的文档")

    client = TestClient(build_app(tmp_path, reindex)[0])
    response = client.post("/admin/reindex")
    assert response.status_code == 400
    assert "没有可入库" in response.json()["detail"]
