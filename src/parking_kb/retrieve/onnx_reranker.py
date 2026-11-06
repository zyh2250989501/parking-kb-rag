"""GPU 上的重排：ONNX Runtime + CUDA。

与 BgeReranker 同接口（`score(query, texts)`），可直接替换进 HybridRetriever。
CPU 上 ONNX 没有收益，所以这条路径只在有 CUDA 时才有意义（ADR-018）。
"""

from pathlib import Path

import numpy as np


class OnnxReranker:
    def __init__(self, session, tokenizer, max_length: int = 512):
        self.session = session
        self.tokenizer = tokenizer
        self.max_length = max_length

    @classmethod
    def load(
        cls,
        model_path: Path,
        tokenizer_dir: Path | None = None,
        max_length: int = 512,
        prefer_gpu: bool = True,
    ) -> "OnnxReranker":
        import onnxruntime as ort
        from transformers import AutoTokenizer

        # pip 装的 cuDNN / cuBLAS 不在 PATH 里，ORT 1.21+ 需要显式预加载。
        if prefer_gpu and hasattr(ort, "preload_dlls"):
            ort.preload_dlls()

        wanted = ("CUDAExecutionProvider", "CPUExecutionProvider")
        providers = [p for p in wanted if p in ort.get_available_providers()]
        if prefer_gpu and "CUDAExecutionProvider" not in providers:
            raise RuntimeError("CUDAExecutionProvider 不可用")

        session = ort.InferenceSession(str(model_path), providers=providers)
        tokenizer = AutoTokenizer.from_pretrained(
            str(tokenizer_dir or Path(model_path).parent), local_files_only=True
        )
        return cls(session, tokenizer, max_length)

    def score(self, query: str, texts: list[str]) -> list[float]:
        if not texts:
            return []
        encoded = self.tokenizer(
            [query] * len(texts),
            list(texts),
            truncation="only_second",
            max_length=self.max_length,
            padding=True,
            return_tensors="np",
        )
        inputs = {
            "input_ids": encoded["input_ids"].astype(np.int64),
            "attention_mask": encoded["attention_mask"].astype(np.int64),
        }
        logits = self.session.run(None, inputs)[0]
        return [float(value) for value in logits.reshape(-1)]
