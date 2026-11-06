import numpy as np

from parking_kb.retrieve.onnx_reranker import OnnxReranker


class FakeTokenizer:
    def __init__(self):
        self.calls = []

    def __call__(self, queries, texts, **kwargs):
        self.calls.append({"queries": queries, "texts": texts, **kwargs})
        return {
            "input_ids": np.zeros((len(texts), 4), dtype=np.int32),
            "attention_mask": np.ones((len(texts), 4), dtype=np.int32),
        }


class FakeSession:
    def __init__(self, values):
        self.values = values
        self.inputs = None

    def run(self, outputs, inputs):
        self.inputs = inputs
        return [np.array(self.values, dtype=np.float32).reshape(-1, 1)]


def test_score_returns_one_value_per_text():
    reranker = OnnxReranker(FakeSession([1.5, 2.5]), FakeTokenizer())
    assert reranker.score("问题", ["甲", "乙"]) == [1.5, 2.5]


def test_score_truncates_second_sequence_at_configured_length():
    tokenizer = FakeTokenizer()
    OnnxReranker(FakeSession([1.0]), tokenizer, max_length=256).score("问题", ["甲"])
    assert tokenizer.calls[0]["truncation"] == "only_second"
    assert tokenizer.calls[0]["max_length"] == 256


def test_score_passes_int64_inputs():
    session = FakeSession([1.0])
    OnnxReranker(session, FakeTokenizer()).score("问题", ["甲"])
    assert session.inputs["input_ids"].dtype == np.int64
    assert session.inputs["attention_mask"].dtype == np.int64


def test_score_empty_texts_returns_empty():
    assert OnnxReranker(FakeSession([]), FakeTokenizer()).score("问题", []) == []
