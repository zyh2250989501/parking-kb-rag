import sqlite3

from parking_kb.index.store import ChunkStore
from tests.factories import chunk, meta


def test_source_path_survives_round_trip(tmp_path):
    store = ChunkStore(tmp_path / "kb.sqlite")
    store.upsert_documents([meta(doc_id="d1", source_path="收费办法.pdf")])

    assert store.get_document("d1").source_path == "收费办法.pdf"


def test_source_path_defaults_to_empty(tmp_path):
    store = ChunkStore(tmp_path / "kb.sqlite")
    store.upsert_documents([meta(doc_id="d1")])

    assert store.get_document("d1").source_path == ""


def test_existing_database_gains_source_path_column(tmp_path):
    """线上库是上一版建的，没有这一列；打开时补上，不能丢数据。"""
    path = tmp_path / "kb.sqlite"
    conn = sqlite3.connect(path)
    conn.execute(
        """
        CREATE TABLE documents (
            doc_id TEXT PRIMARY KEY, title TEXT NOT NULL, doc_type TEXT NOT NULL,
            status TEXT NOT NULL, doc_no TEXT, issuer TEXT, effective_date TEXT,
            version TEXT, source_url TEXT, page_count INTEGER NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        "INSERT INTO documents (doc_id, title, doc_type, status) "
        "VALUES ('old', '旧文档', '标准', '现行')"
    )
    conn.commit()
    conn.close()

    store = ChunkStore(path)

    assert store.get_document("old").title == "旧文档"
    assert store.get_document("old").source_path == ""


def test_delete_document_removes_its_chunks(tmp_path):
    store = ChunkStore(tmp_path / "kb.sqlite")
    store.upsert_documents([meta(doc_id="d1"), meta(doc_id="d2", title="另一份")])
    store.upsert_chunks(
        [chunk("c1", "d1", "被删的"), chunk("c2", "d2", "留下的")]
    )

    store.delete_document("d1")

    assert store.get_document("d1") is None
    assert [item.doc_id for item in store.get_chunks(["c1", "c2"])] == ["d2"]


def test_count_chunks_by_doc(tmp_path):
    store = ChunkStore(tmp_path / "kb.sqlite")
    store.upsert_documents([meta(doc_id="d1"), meta(doc_id="d2")])
    store.upsert_chunks([chunk("c1", "d1"), chunk("c2", "d1"), chunk("c3", "d2")])

    assert store.count_chunks_by_doc() == {"d1": 2, "d2": 1}
