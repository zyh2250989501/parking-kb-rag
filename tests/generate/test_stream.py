from parking_kb.generate.stream import AnswerExtractor


def feed_all(extractor: AnswerExtractor, text: str, size: int = 1) -> str:
    visible = []
    for index in range(0, len(text), size):
        visible.append(extractor.feed(text[index : index + size]))
    return "".join(visible)


def test_extracts_answer_text_from_partial_json():
    """模型输出的是 JSON，直接吐给用户会看到 {"answer":，所以边收边解字段值。"""
    extractor = AnswerExtractor()

    assert extractor.feed('{"answer": "你好') == "你好"


def test_accumulates_text_split_across_chunks():
    extractor = AnswerExtractor()

    visible = feed_all(extractor, '{"answer": "按小时收费[1]"')

    assert visible == "按小时收费[1]"


def test_skips_fields_before_answer():
    extractor = AnswerExtractor()

    visible = feed_all(extractor, '{"abstained": false, "answer": "先拒答再说"}')

    assert visible == "先拒答再说"


def test_decodes_escape_sequences():
    extractor = AnswerExtractor()

    visible = feed_all(extractor, '{"answer": "第一行\\n第二行\\"引用\\""}')

    assert visible == '第一行\n第二行"引用"'


def test_decodes_unicode_escape():
    extractor = AnswerExtractor()

    visible = feed_all(extractor, '{"answer": "\\u4f60\\u597d"}')

    assert visible == "你好"


def test_stops_at_closing_quote():
    extractor = AnswerExtractor()

    visible = feed_all(extractor, '{"answer": "答案", "citations": [1]}')

    assert visible == "答案"


def test_returns_nothing_when_answer_field_absent():
    extractor = AnswerExtractor()

    visible = feed_all(extractor, '{"citations": [1], "abstained": true}')

    assert visible == ""


def test_handles_code_fence_prefix():
    extractor = AnswerExtractor()

    visible = feed_all(extractor, '```json\n{"answer": "围栏里的答案"}\n```')

    assert visible == "围栏里的答案"
