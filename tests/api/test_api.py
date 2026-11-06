from fastapi.testclient import TestClient

from parking_kb.api.main import ChatService, create_app
from parking_kb.types import AnswerResult, Candidate, Citation
from tests.factories import chunk, meta


class FakeRetriever:
    def __init__(self, candidates):
        self.candidates = candidates

    def retrieve(self, query, config=None):
        return self.candidates


class FakeGenerator:
    def __init__(self, result):
        self.result = result

    def generate(self, question, candidates):
        return self.result


class FakeStore:
    def __init__(self, documents=None):
        self.documents = documents or []

    def list_documents(self, status=None):
        return self.documents


def answer(abstained=False):
    return AnswerResult(
        answer="按小时收费[1]" if not abstained else "资料中未提及",
        citations=[] if abstained else [
            Citation(1, "c1", "d1", "收费办法", "2026-01-01", "第二章 收费", 3)
        ],
        abstained=abstained,
    )


def fake_service(abstained=False):
    return ChatService(
        FakeRetriever([Candidate(chunk("c1", "d1", "按小时收费。"), 1.0)]),
        FakeGenerator(answer(abstained)),
        FakeStore([meta(doc_id="d1", title="收费办法")]),
    )


def test_health():
    client = TestClient(create_app(fake_service()))
    assert client.get("/health").json() == {"status": "ok"}


def test_chat_returns_answer_and_citations():
    resp = TestClient(create_app(fake_service())).post(
        "/chat", json={"question": "怎么收费"}
    )
    body = resp.json()
    assert body["answer"]
    assert body["citations"][0]["chunk_id"] == "c1"


def test_chat_citation_includes_source_text():
    body = TestClient(create_app(fake_service())).post(
        "/chat", json={"question": "怎么收费"}
    ).json()
    assert body["citations"][0]["text"] == "按小时收费。"
    assert body["latency_ms"] >= 0


def test_empty_question_rejected():
    resp = TestClient(create_app(fake_service())).post(
        "/chat", json={"question": "  "}
    )
    assert resp.status_code == 422


def test_documents_route_lists_documents():
    body = TestClient(create_app(fake_service())).get("/documents").json()
    assert body[0]["doc_id"] == "d1"


def test_abstained_answer_is_preserved():
    body = TestClient(create_app(fake_service(abstained=True))).post(
        "/chat", json={"question": "明年费率"}
    ).json()
    assert body["abstained"] is True
    assert body["citations"] == []


class FakeStreamingGenerator(FakeGenerator):
    def generate_stream(self, question, candidates):
        yield "token", "按小时"
        yield "token", "收费[1]"
        yield "result", self.result


def test_chat_stream_emits_status_tokens_and_done():
    service = ChatService(
        FakeRetriever([Candidate(chunk("c1", "d1", "按小时收费。"), 1.0)]),
        FakeStreamingGenerator(answer()),
        FakeStore(),
    )

    resp = TestClient(create_app(service)).post(
        "/chat/stream", json={"question": "怎么收费"}
    )

    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/event-stream")
    body = resp.text
    assert body.count("event: token") == 2
    assert '"text": "按小时"' in body
    assert body.index("event: status") < body.index("event: token") < body.index("event: done")


def test_chat_stream_done_event_carries_citations_and_latency():
    service = ChatService(
        FakeRetriever([Candidate(chunk("c1", "d1", "按小时收费。"), 1.0)]),
        FakeStreamingGenerator(answer()),
        FakeStore(),
    )

    body = TestClient(create_app(service)).post(
        "/chat/stream", json={"question": "怎么收费"}
    ).text
    done = body.split("event: done", 1)[1]

    assert '"chunk_id": "c1"' in done
    assert '"latency_ms"' in done
    assert '"按小时收费。"' in done


def test_chat_stream_works_with_non_streaming_generator():
    service = ChatService(
        FakeRetriever([Candidate(chunk("c1", "d1", "按小时收费。"), 1.0)]),
        FakeGenerator(answer()),
        FakeStore(),
    )

    body = TestClient(create_app(service)).post(
        "/chat/stream", json={"question": "怎么收费"}
    ).text

    assert body.count("event: token") == 0
    assert '"answer": "按小时收费[1]"' in body.split("event: done", 1)[1]


def test_chat_stream_rejects_blank_question():
    resp = TestClient(create_app(fake_service())).post(
        "/chat/stream", json={"question": "   "}
    )
    assert resp.status_code == 422


def test_index_page_is_served():
    resp = TestClient(create_app(fake_service())).get("/")
    assert resp.status_code == 200
    assert "智慧停车" in resp.text
