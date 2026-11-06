from fastapi.testclient import TestClient

from parking_kb.api.admin import AdminService
from parking_kb.api.auth import SESSION_COOKIE, AdminAuth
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


def build_client(tmp_path, password="s3cret", username="admin"):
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
    app = create_app(service, admin, auth=AdminAuth(username, password))
    return TestClient(app)


def login(client, username="admin", password="s3cret"):
    return client.post(
        "/admin/login", json={"username": username, "password": password}
    )


def test_admin_page_redirects_to_login(tmp_path):
    response = build_client(tmp_path).get("/admin", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/admin/login"


def test_login_page_is_served(tmp_path):
    response = build_client(tmp_path).get("/admin/login")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


def test_wrong_password_keeps_you_on_login(tmp_path):
    response = login(build_client(tmp_path), password="wrong")

    assert response.status_code == 401
    assert response.json()["detail"] == "用户名或口令不正确"
    assert SESSION_COOKIE not in response.cookies


def test_login_sets_httponly_session_cookie(tmp_path):
    response = login(build_client(tmp_path))

    assert response.status_code == 200
    cookie = response.headers["set-cookie"].lower()
    assert SESSION_COOKIE in cookie
    assert "httponly" in cookie
    assert "path=/admin" in cookie
    assert "samesite=lax" in cookie


def test_session_cookie_opens_admin(tmp_path):
    client = build_client(tmp_path)
    login(client)

    assert client.get("/admin", follow_redirects=False).status_code == 200
    assert client.get("/admin/status").status_code == 200


def test_forged_cookie_is_rejected(tmp_path):
    client = build_client(tmp_path)
    client.cookies.set(SESSION_COOKIE, "deadbeef", path="/admin")

    response = client.get("/admin", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/admin/login"


def test_logout_clears_session(tmp_path):
    client = build_client(tmp_path)
    login(client)
    assert client.get("/admin", follow_redirects=False).status_code == 200

    client.post("/admin/logout", headers={"X-Admin-Request": "1"})

    assert client.get("/admin", follow_redirects=False).status_code == 303


def test_login_page_skipped_when_already_logged_in(tmp_path):
    client = build_client(tmp_path)
    login(client)

    response = client.get("/admin/login", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/admin"


def test_changing_password_invalidates_issued_sessions(tmp_path):
    old = AdminAuth("admin", "s3cret")
    new = AdminAuth("admin", "another-secret")

    assert not new.verify_session(old.session_token())


def test_non_ascii_password_works(tmp_path):
    """compare_digest 对含中文的 str 会抛 TypeError，必须按字节比。"""
    client = build_client(tmp_path, password="中文口令")

    assert login(client, password="中文口令").status_code == 200
    assert client.get("/admin", follow_redirects=False).status_code == 200


def test_unset_password_refuses_login(tmp_path):
    client = build_client(tmp_path, password="")

    assert login(client, password="").status_code == 503
    assert client.get("/admin", follow_redirects=False).status_code == 303


def test_login_body_is_optional(tmp_path):
    """空请求体不该 500：给个 401 让人回登录页重填。"""
    response = build_client(tmp_path).post("/admin/login", json={})

    assert response.status_code == 401
