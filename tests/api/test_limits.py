from fastapi.testclient import TestClient

from parking_kb.api.admin import AdminService
from parking_kb.api.auth import AdminAuth
from parking_kb.api.limits import ChatLimits, ConcurrencyGuard, RateLimiter
from parking_kb.api.main import MAX_QUESTION_CHARS, ChatService, create_app
from parking_kb.index.store import ChunkStore
from parking_kb.types import AnswerResult
from tests.factories import chunk, meta


class FakeRetriever:
    def retrieve(self, query, config=None):
        return []


class FakeGenerator:
    def generate(self, question, candidates):
        return AnswerResult(answer="按小时收费[1]。", citations=[], abstained=False)


def build(tmp_path, **limits):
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
    app = create_app(
        service, admin, auth=AdminAuth("admin", "s3cret"), limits=ChatLimits(**limits)
    )
    return TestClient(app), app


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now


def test_rate_limiter_counts_within_window():
    limiter = RateLimiter(per_minute=3, clock=FakeClock())

    assert [limiter.allow("1.1.1.1") for _ in range(4)] == [True, True, True, False]


def test_rate_limiter_window_slides():
    clock = FakeClock()
    limiter = RateLimiter(per_minute=1, window=60.0, clock=clock)
    assert limiter.allow("1.1.1.1")

    clock.now = 59.0
    assert not limiter.allow("1.1.1.1")

    clock.now = 61.0
    assert limiter.allow("1.1.1.1")


def test_rate_limiter_keys_are_independent():
    limiter = RateLimiter(per_minute=1, clock=FakeClock())
    limiter.allow("1.1.1.1")

    assert limiter.allow("2.2.2.2")


def test_rate_limiter_prunes_expired_keys():
    """来源多了不能把字典撑爆：过期的键在新建时清掉。"""
    clock = FakeClock()
    limiter = RateLimiter(per_minute=5, window=60.0, clock=clock, max_keys=2)
    limiter.allow("a")
    limiter.allow("b")

    clock.now = 61.0
    limiter.allow("c")

    assert len(limiter._hits) <= 2


def test_concurrency_guard_refuses_when_full():
    guard = ConcurrencyGuard(1)
    assert guard.acquire(timeout=0)

    assert not guard.acquire(timeout=0.01)

    guard.release()
    assert guard.acquire(timeout=0)


def test_chat_returns_429_when_too_frequent(tmp_path):
    client, _ = build(tmp_path, per_minute=2)

    codes = [
        client.post("/chat", json={"question": "怎么收费"}).status_code
        for _ in range(3)
    ]

    assert codes == [200, 200, 429]


def test_overflow_returns_429_too(tmp_path):
    client, _ = build(tmp_path, per_minute=1)

    client.post("/chat", json={"question": "怎么收费"})
    response = client.post("/chat/stream", json={"question": "怎么收费"})

    assert response.status_code == 429


def test_chat_returns_503_when_slots_are_taken(tmp_path):
    client, app = build(tmp_path, max_concurrent=1, wait_seconds=0.01)
    assert app.state.chat_slots.acquire(0)

    response = client.post("/chat", json={"question": "怎么收费"})

    assert response.status_code == 503
    app.state.chat_slots.release()


def test_slot_is_released_after_request(tmp_path):
    """一次正常问答之后槽位必须还回去，否则容量的坑会一直变小。"""
    client, app = build(tmp_path, max_concurrent=1)

    assert client.post("/chat", json={"question": "怎么收费"}).status_code == 200
    assert app.state.chat_slots.acquire(0)
    app.state.chat_slots.release()


def test_overlong_question_is_rejected(tmp_path):
    client, _ = build(tmp_path)

    response = client.post("/chat", json={"question": "问" * (MAX_QUESTION_CHARS + 1)})

    assert response.status_code == 422
