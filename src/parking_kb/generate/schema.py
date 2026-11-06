from pathlib import Path
from typing import Iterator

from parking_kb.generate.client import LLMProvider
from parking_kb.generate.prompt import build_context, parse_answer_json
from parking_kb.generate.stream import AnswerExtractor
from parking_kb.types import AnswerResult, Candidate

DEFAULT_PROMPT = Path("prompts/answer_v2.md")


class AnswerGenerator:
    def __init__(
        self, provider: LLMProvider, prompt_path: Path = DEFAULT_PROMPT
    ):
        self.provider = provider
        self.prompt = Path(prompt_path).read_text(encoding="utf-8")

    def _messages(
        self, question: str, chunks: list[Candidate]
    ) -> list[dict[str, str]]:
        return [
            {"role": "system", "content": self.prompt},
            {
                "role": "user",
                "content": f"## 上下文\n{build_context(chunks)}\n\n## 问题\n{question}",
            },
        ]

    def generate_stream(
        self, question: str, chunks: list[Candidate]
    ) -> Iterator[tuple[str, object]]:
        """逐段产出 ("token", 文本)，最后一条是 ("result", AnswerResult)。

        流式路径不做解析失败后的重试：半个答案已经推给前端了，重试会让用户
        看到两段拼接的内容。解析失败直接按拒答处理。
        """
        messages = self._messages(question, chunks)
        if not hasattr(self.provider, "stream"):
            yield "result", self.generate(question, chunks)
            return

        extractor = AnswerExtractor()
        pieces: list[str] = []
        for piece in self.provider.stream(messages, temperature=0.0):
            pieces.append(piece)
            visible = extractor.feed(piece)
            if visible:
                yield "token", visible

        raw = "".join(pieces)
        try:
            result = parse_answer_json(raw, chunks)
        except ValueError:
            result = AnswerResult(
                answer=raw, citations=[], abstained=True, missing=["模型输出无法解析"]
            )
        yield "result", result

    def generate(
        self, question: str, chunks: list[Candidate]
    ) -> AnswerResult:
        messages = self._messages(question, chunks)
        raw = self.provider.complete(messages, temperature=0.0)
        try:
            return parse_answer_json(raw, chunks)
        except ValueError:
            retry = self.provider.complete(messages, temperature=0.0)
            try:
                return parse_answer_json(retry, chunks)
            except ValueError:
                return AnswerResult(
                    answer=retry,
                    citations=[],
                    abstained=True,
                    missing=["模型输出无法解析"],
                )
