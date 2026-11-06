import re

_OPEN = re.compile(r'"answer"\s*:\s*"')
_TAIL = 64  # 匹配失败时保留的尾部长度，避免跨 chunk 的关键字被截断
_ESCAPES = {
    '"': '"',
    "\\": "\\",
    "/": "/",
    "b": "\b",
    "f": "\f",
    "n": "\n",
    "r": "\r",
    "t": "\t",
}


class AnswerExtractor:
    """从流式大模型的 JSON 输出里增量解出 answer 字段的文本。

    提示词要求模型返回 {"answer": ..., "citations": [...]}，直接把原始片段
    推给前端会让用户看到 JSON 语法。这里只解 answer 的字符串值，其余字段
    等流结束后由 parse_answer_json 统一解析。
    """

    def __init__(self) -> None:
        self._buffer = ""
        self._state = "seek"
        self._pending = ""

    def feed(self, text: str) -> str:
        if not text or self._state == "done":
            return ""
        if self._state == "seek":
            return self._seek(text)
        return self._consume(text)

    def _seek(self, text: str) -> str:
        self._buffer += text
        match = _OPEN.search(self._buffer)
        if match is None:
            self._buffer = self._buffer[-_TAIL:]
            return ""
        rest = self._buffer[match.end() :]
        self._buffer = ""
        self._state = "in_string"
        return self._consume(rest)

    def _consume(self, text: str) -> str:
        visible: list[str] = []
        for char in text:
            if self._pending:
                self._pending += char
                if len(self._pending) == 2 and self._pending[1] != "u":
                    visible.append(_ESCAPES.get(self._pending[1], self._pending[1]))
                    self._pending = ""
                elif len(self._pending) == 6 and self._pending[1] == "u":
                    try:
                        visible.append(chr(int(self._pending[2:], 16)))
                    except ValueError:
                        visible.append(self._pending)
                    self._pending = ""
                continue
            if char == "\\":
                self._pending = "\\"
                continue
            if char == '"':
                self._state = "done"
                break
            visible.append(char)
        return "".join(visible)
