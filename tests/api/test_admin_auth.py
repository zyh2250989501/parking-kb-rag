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


def build_client(tmp_path, password="s3cret"):
    store = ChunkStore(tmp_path / "kb.sqlite")
    store.upsert_documents([meta(doc_id="d1", title="收费办法")])
    store.upsert_chunks([chunk("c1", "d1", "按小时收费。")])
    service = ChatService(FakeRetriever(), FakeGenerator(), store)
    admin = AdminService(
        store,
        corpus_dir=tmp_path / "corpus",
        data_dir=tmp_path / "data",
        reindex=lambda: {"documents": 1, "chunks": 1, "failures": []},
    )
    app = create_app(service, admin, auth=AdminAuth("admin", password))
    return TestClient(app)


def credentials(user="admin", password="s3cret"):
    token = base64.b64encode(f"{user}:{password}".encode()).decode()
    return {"Authorization": f"Basic {token}"}


def write_headers(user="admin", password="s3cret"):
    return {**credentials(user, password), "X-Admin-Request": "1"}


def test_admin_page_redirects_to_login(tmp_path):
    """页面走跳转不走 401：401 的 JSON 被手机浏览器当纯文本显示就是乱码。"""
    response = build_client(tmp_path).get("/admin", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/admin/login"


def test_admin_status_requires_credentials(tmp_path):
    assert build_client(tmp_path).get("/admin/status").status_code == 401


def test_wrong_password_is_rejected(tmp_path):
    client = build_client(tmp_path)
    response = client.get("/admin/status", headers=credentials(password="wrong"))

    assert response.status_code == 401


def test_valid_credentials_open_admin(tmp_path):
    client = build_client(tmp_path)

    assert client.get("/admin", headers=credentials()).status_code == 200
    assert client.get("/admin/status", headers=credentials()).status_code == 200


def test_public_pages_stay_open(tmp_path):
    client = build_client(tmp_path)

    for path in ("/", "/catalog", "/documents", "/health"):
        assert client.get(path).status_code == 200, path


def test_write_needs_admin_request_header(tmp_path):
    """跨站伪造拿不到自定义头：缺它就该拒。"""
    client = build_client(tmp_path)

    response = client.post("/admin/reindex", headers=credentials())

    assert response.status_code == 403


def test_upload_needs_admin_request_header(tmp_path):
    client = build_client(tmp_path)

    response = client.put(
        "/admin/documents/a.pdf", content=b"%PDF-1.4", headers=credentials()
    )

    assert response.status_code == 403


def test_write_with_header_succeeds(tmp_path):
    client = build_client(tmp_path)

    response = client.post("/admin/reindex", headers=write_headers())

    assert response.status_code == 200


def test_unset_password_closes_admin(tmp_path):
    """没配口令时管理功能是关的，不是开的。"""
    client = build_client(tmp_path, password="")

    assert client.get("/admin/status", headers=credentials(password="")).status_code == 503
    assert client.post("/admin/reindex", headers=write_headers(password="")).status_code == 503
