from types import SimpleNamespace

import pytest

from parking_kb.generate.client import (
    CachedProvider,
    OpenAICompatibleProvider,
    RetryingProvider,
)


class _RateLimited(Exception):
    status_code = 429


class _FlakyProvider:
    def __init__(self, fail_times: int):
        self.fail_times = fail_times
        self.calls = 0

    def complete(self, messages, temperature=0.0):
        self.calls += 1
        if self.calls <= self.fail_times:
            raise _RateLimited("429 rate limit")
        return "ok"


def test_retrying_provider_waits_out_rate_limit():
    """长跑评估里一次 TPM 限流不该让几十分钟的结果作废。"""
    slept: list[float] = []
    provider = RetryingProvider(
        _FlakyProvider(fail_times=2), sleep=slept.append, base_delay=10.0
    )

    assert provider.complete([{"role": "user", "content": "x"}]) == "ok"
    assert slept == [10.0, 20.0]


def test_retrying_provider_gives_up_after_attempts():
    slept: list[float] = []
    provider = RetryingProvider(
        _FlakyProvider(fail_times=99), attempts=3, sleep=slept.append, base_delay=1.0
    )

    with pytest.raises(_RateLimited):
        provider.complete([{"role": "user", "content": "x"}])
    assert len(slept) == 2


def test_retrying_provider_does_not_swallow_other_errors():
    class _Boom:
        def complete(self, messages, temperature=0.0):
            raise ValueError("bad json")

    with pytest.raises(ValueError):
        RetryingProvider(_Boom(), sleep=lambda seconds: None).complete([])


class _RecordingCompletions:
    def __init__(self):
        self.calls: list[dict] = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        message = SimpleNamespace(content="ok")
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _provider(max_tokens=None):
    provider = OpenAICompatibleProvider(
        "http://localhost", "key", "deepseek-chat", max_tokens=max_tokens
    )
    completions = _RecordingCompletions()
    provider._client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    return provider, completions


def test_provider_caps_output_tokens():
    """单次回答的长度就是单次账单的上限，不设它等于不设防。"""
    provider, completions = _provider(max_tokens=800)

    provider.complete([{"role": "user", "content": "x"}])

    assert completions.calls[0]["max_tokens"] == 800


def test_provider_leaves_max_tokens_unset_by_default():
    provider, completions = _provider()

    provider.complete([{"role": "user", "content": "x"}])

    assert "max_tokens" not in completions.calls[0]


class _StreamingProvider:
    model = "fake-model"

    def __init__(self, pieces: list[str]):
        self.pieces = pieces
        self.stream_calls = 0

    def stream(self, messages, temperature=0.0):
        self.stream_calls += 1
        yield from self.pieces


def test_cached_provider_stream_writes_cache(tmp_path):
    inner = _StreamingProvider(["按小时", "收费[1]"])
    provider = CachedProvider(inner, tmp_path)
    messages = [{"role": "user", "content": "怎么收费"}]

    assert "".join(provider.stream(messages)) == "按小时收费[1]"

    again = "".join(provider.stream(messages))
    assert again == "按小时收费[1]"
    assert inner.stream_calls == 1, "第二次应命中缓存，不再调用模型"


def test_cached_provider_stream_falls_back_when_inner_cannot_stream(tmp_path):
    class _CompleteOnly:
        def complete(self, messages, temperature=0.0):
            return "整段答案"

    provider = CachedProvider(_CompleteOnly(), tmp_path)

    assert "".join(provider.stream([{"role": "user", "content": "x"}])) == "整段答案"
