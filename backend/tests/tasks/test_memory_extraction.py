"""画像抽取纯函数测试：LLM 输出解析 + 相似度去重（不发真实请求）。"""

from app.jobs.tasks.memory_extraction import (
    ExtractedFact,
    is_duplicate,
    parse_extracted_facts,
)


def test_parse_valid_json_array() -> None:
    raw = '[{"fact_type": "preference", "content": "用户不喜欢吃香菜"}]'
    assert parse_extracted_facts(raw) == [
        ExtractedFact(fact_type="preference", content="用户不喜欢吃香菜")
    ]


def test_parse_json_wrapped_in_noise() -> None:
    raw = (
        '好的，抽取结果如下：\n'
        '[{"fact_type": "address", "content": "用户希望被叫做阿明"}]\n以上。'
    )
    assert parse_extracted_facts(raw) == [
        ExtractedFact(fact_type="address", content="用户希望被叫做阿明")
    ]


def test_parse_drops_invalid_entries() -> None:
    raw = (
        '[{"fact_type": "hobby", "content": "非法类型"},'
        '{"fact_type": "event", "content": ""},'
        '{"fact_type": "event", "content": "用户下周有考试"},'
        '"不是对象",'
        '{"fact_type": "relationship", "content": "用户有一只橘猫"}]'
    )
    facts = parse_extracted_facts(raw)
    assert facts == [
        ExtractedFact(fact_type="event", content="用户下周有考试"),
        ExtractedFact(fact_type="relationship", content="用户有一只橘猫"),
    ]


def test_parse_empty_and_garbage() -> None:
    assert parse_extracted_facts("[]") == []
    assert parse_extracted_facts("没有任何事实") == []
    assert parse_extracted_facts("[{broken json") == []


def test_is_duplicate_similarity() -> None:
    assert is_duplicate("用户养了一只橘猫叫芝麻", "用户养了一只橘猫叫芝麻")
    assert is_duplicate("用户养了一只橘猫叫芝麻", "用户养了一只橘猫，名字叫芝麻")
    assert not is_duplicate("用户养了一只橘猫叫芝麻", "用户下周要参加考试")


def test_is_duplicate_different_length_scale() -> None:
    # 内容长度差异过大时 SequenceMatcher 比率自然下降
    assert not is_duplicate("用户喜欢猫", "用户在杭州一家互联网公司做后端开发，经常加班到深夜")
