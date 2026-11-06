"""问答接口的护栏：限流与并发上限。

为什么需要：`/chat` 对内网匿名开放，而一次问答就是一次付费的模型调用。
一个写错的循环、一台中了招的机器、一个好奇的同事连点几十下，都能把账单
刷起来。这里不防高手，只把「随手就能造成的损失」拦住。

限流按来源 IP 算，窗口是滑动的一分钟；并发上限挡的是同时打到模型的请求数，
超出的请求排队等一小会儿，等不到就回 503，而不是把机器拖死。
"""

import threading
import time
from collections import deque
from dataclasses import dataclass
from typing import Callable


@dataclass(frozen=True)
class ChatLimits:
    # 单 IP 每分钟最多几次问答。一个人正常提问远到不了这个数。
    per_minute: int = 20
    # 同时有多少个请求能占用模型。CPU 推理一次要几秒，再多只是互相拖慢。
    max_concurrent: int = 4
    # 排队等槽位的秒数，超时就回「人太多了」，别让前端一直挂着。
    wait_seconds: float = 30.0


class RateLimiter:
    def __init__(
        self,
        per_minute: int,
        window: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 4096,
    ):
        self.per_minute = per_minute
        self.window = window
        self._clock = clock
        self._max_keys = max_keys
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self._clock()
        with self._lock:
            hits = self._hits.get(key)
            if hits is None:
                if len(self._hits) >= self._max_keys:
                    # 来源太多时清一遍过期的，别让字典无限长。
                    self._prune(now, force=True)
                hits = self._hits[key] = deque()
            while hits and now - hits[0] >= self.window:
                hits.popleft()
            if len(hits) >= self.per_minute:
                return False
            hits.append(now)
            return True

    def _prune(self, now: float, force: bool = False) -> None:
        stale = [
            key
            for key, hits in self._hits.items()
            if not hits or now - hits[-1] >= self.window
        ]
        for key in stale:
            del self._hits[key]
        if force and len(self._hits) >= self._max_keys:
            self._hits.clear()


class ConcurrencyGuard:
    """计数信号量：拿不到槽位就等，等不到就拒。"""

    def __init__(self, limit: int):
        self.limit = limit
        self._semaphore = threading.BoundedSemaphore(limit)

    def acquire(self, timeout: float) -> bool:
        return self._semaphore.acquire(timeout=timeout)

    def release(self) -> None:
        self._semaphore.release()
