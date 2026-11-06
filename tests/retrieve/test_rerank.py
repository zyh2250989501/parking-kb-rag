from parking_kb.retrieve.rerank import rerank
from tests.factories import cand


class FakeReranker:
    def score(self, query, texts):
        return [10.0 if "收费标准" in text else 0.0 for text in texts]


def test_rerank_reorders_and_truncates():
    cands = [cand("c1", text="设备维护"), cand("c2", text="停车收费标准")]
    got = rerank(cands, "收费", FakeReranker(), top_k=1)
    assert [c.chunk.chunk_id for c in got] == ["c2"]


def test_rerank_empty_input():
    assert rerank([], "q", FakeReranker(), top_k=8) == []


def test_rerank_scores_search_text_when_present():
    """重排要看建索引用的那份文本，否则中文问句比英文原文，跨语言差距原地保留。"""

    class ChineseAwareReranker:
        def score(self, query, texts):
            return [10.0 if "用户管理" in text else 0.0 for text in texts]

    cands = [
        cand("c1", text="停车卡管理"),
        cand("c2", text="You can add vehicle owner.", search_text="用户管理 添加账号"),
    ]
    got = rerank(cands, "用户管理", ChineseAwareReranker(), top_k=1)
    assert [c.chunk.chunk_id for c in got] == ["c2"]


def test_bge_reranker_passes_max_length_to_cross_encoder(monkeypatch):
    """截断长度必须真的传到模型构造器，否则默认值会悄悄生效。"""
    import sentence_transformers

    captured = {}

    class FakeCrossEncoder:
        def __init__(self, model_name, device=None, max_length=None):
            captured.update(model_name=model_name, device=device, max_length=max_length)

        def predict(self, pairs):
            return [0.0 for _ in pairs]

    monkeypatch.setattr(sentence_transformers, "CrossEncoder", FakeCrossEncoder)

    from parking_kb.retrieve.rerank import BgeReranker

    BgeReranker("BAAI/bge-reranker-v2-m3", device="cpu").score("q", ["正文"])
    assert captured["max_length"] == 512

    BgeReranker("BAAI/bge-reranker-v2-m3", device="cpu", max_length=256).score("q", ["正文"])
    assert captured["max_length"] == 256


def test_rerank_writes_model_scores_onto_candidates():
    got = rerank(
        [cand("c1", text="设备维护", score=99.0), cand("c2", text="停车收费标准")],
        "收费",
        FakeReranker(),
        top_k=2,
    )
    assert [c.score for c in got] == [10.0, 0.0]
