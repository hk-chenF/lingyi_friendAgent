"""上下文组装纯函数测试（§4.2：可单测、可回放）。"""

from app.core.context import MessageRef, build_messages


def test_full_pipeline_order() -> None:
    messages = build_messages(
        system_prompt="你是小星。",
        user_address="阿明",
        profile_facts=["喜欢科幻小说", "住在杭州"],
        summary="用户此前讨论过工作压力。",
        recent_messages=[
            MessageRef(role="user", content="最近好累"),
            MessageRef(role="assistant", content="辛苦了，想聊聊吗？"),
        ],
        user_message="今天想看点轻松的",
    )
    assert [m["role"] for m in messages] == ["system", "user", "assistant", "user"]
    system = messages[0]["content"]
    assert "你是小星。" in system
    assert "阿明" in system
    assert "科幻小说" in system
    assert "工作压力" in system
    assert messages[-1] == {"role": "user", "content": "今天想看点轻松的"}


def test_empty_memory_keeps_system_prompt_verbatim() -> None:
    messages = build_messages(system_prompt="PROMPT", user_message="hi")
    assert messages == [
        {"role": "system", "content": "PROMPT"},
        {"role": "user", "content": "hi"},
    ]


def test_recent_messages_preserve_order() -> None:
    refs = [MessageRef(role="user", content="1"), MessageRef(role="assistant", content="2")]
    messages = build_messages(
        system_prompt="P", recent_messages=refs, user_message="3"
    )
    assert [m["content"] for m in messages[1:]] == ["1", "2", "3"]


def test_episodic_hits_injected_into_system() -> None:
    messages = build_messages(
        system_prompt="P",
        episodic_hits=["用户：上次说想去海边\n伴侣：答应冬天一起看海"],
        user_message="还记得我们的约定吗",
    )
    system = messages[0]["content"]
    assert "过往对话片段" in system
    assert "想去海边" in system


def test_episodic_and_profile_both_present() -> None:
    messages = build_messages(
        system_prompt="P",
        profile_facts=["用户养了猫"],
        episodic_hits=["用户：猫生病了"],
        user_message="它好点了吗",
    )
    system = messages[0]["content"]
    assert "已知画像" in system
    assert "过往对话片段" in system


def test_story_hits_injected_with_dedicated_block() -> None:
    messages = build_messages(
        system_prompt="P",
        story_hits=["2023年10月·你们第一次见面\n学校后街的livehouse，你刚下台……"],
        user_message="还记得我们第一次见面吗",
    )
    system = messages[0]["content"]
    assert "过往经历" in system
    assert "livehouse" in system


def test_story_block_ordered_before_episodic() -> None:
    """故事正典（确定性记忆）排在对话片段之前，权威度更高。"""
    messages = build_messages(
        system_prompt="P",
        story_hits=["故事甲"],
        episodic_hits=["用户：片段乙\n伴侣：好"],
        user_message="hi",
    )
    system = messages[0]["content"]
    assert system.index("故事甲") < system.index("片段乙")
