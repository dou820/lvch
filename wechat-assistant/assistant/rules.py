# -*- coding: utf-8 -*-
"""规则引擎：关键词/正则匹配、群聊 @ 检测与剥离。全部纯函数，便于自测。"""
from __future__ import annotations

import re
import time
from typing import List, Optional, Pattern, Tuple

# @ 后跟常见连接符的边界：昵称后跟汉字/字母/数字/@ 视为更长昵称的一部分，
# 避免「小吕」误匹配「@小吕同学」。微信 @ 文本里昵称后的空格常是 U+2005。
_MENTION_TAIL = r"(?![\w\u4e00-\u9fff@])"


def compile_rules(rules_cfg: list) -> List[Tuple[Pattern, str]]:
    """把 config 里的规则编译成 (正则, 回复文本) 列表。匹配不区分大小写。"""
    compiled = []
    for r in rules_cfg or []:
        try:
            pat = re.compile(str(r["match"]), re.IGNORECASE | re.DOTALL)
        except re.error as exc:
            raise ValueError(f"规则正则编译失败：{r['match']!r}（{exc}）") from exc
        compiled.append((pat, str(r["reply"])))
    return compiled


def match_rules(compiled: List[Tuple[Pattern, str]], text: str) -> Optional[str]:
    """按顺序匹配规则，命中返回回复文本，否则 None。"""
    if not text:
        return None
    for pat, reply in compiled:
        if pat.search(text):
            return reply
    return None


def is_mentioned(content: str, my_nick: str) -> bool:
    """消息里是否 @ 了我（content 含 @我的昵称，且昵称不是更长昵称的前缀误伤）。"""
    if not content or not my_nick:
        return False
    return re.search(r"@" + re.escape(my_nick) + _MENTION_TAIL, content) is not None


def strip_mention(content: str, my_nick: str) -> str:
    """去掉消息里 @我的昵称（连同其后的空格/U+2005），返回剩余正文。"""
    if not content or not my_nick:
        return content or ""
    cleaned = re.sub(r"@" + re.escape(my_nick) + r"[\s\u2005]*", "", content)
    return cleaned.strip()


def apply_placeholders(reply: str, sender: str = "") -> str:
    """把回复模板里的 {sender} {time} 换成实际值（用 replace 实现，避免花括号歧义）。"""
    return (reply or "").replace("{sender}", sender or "").replace(
        "{time}", time.strftime("%H:%M"))


def self_test() -> None:
    """内置自测：python main.py --rules-test 时运行，断言失败抛 AssertionError。"""
    compiled = compile_rules([
        {"match": "在吗|在么", "reply": "在的"},
        {"match": "^(你好|hi)", "reply": "你好呀，{sender}"},
    ])

    # 命中（match_rules 返回模板原文，{sender} 由管线阶段替换）
    assert match_rules(compiled, "在吗？") == "在的"
    assert match_rules(compiled, "在么") == "在的"
    assert match_rules(compiled, "你好，请问") == "你好呀，{sender}"
    assert match_rules(compiled, "Hi there") == "你好呀，{sender}"   # 不区分大小写
    # 不命中
    assert match_rules(compiled, "帮我查一下") is None
    assert match_rules(compiled, "") is None
    # 占位符
    assert apply_placeholders("你好呀，{sender}", "小王") == "你好呀，小王"
    replaced = apply_placeholders("现在 {time}，{sender}", "张三")
    assert "{time}" not in replaced and "{sender}" not in replaced
    assert "张三" in replaced and time.strftime("%H:%M") in replaced

    # @ 检测
    assert is_mentioned("@小吕 明天几点开会", "小吕")
    assert is_mentioned("@小吕\u2005在吗", "小吕")            # U+2005 空格
    assert is_mentioned("大家好@小吕", "小吕")                # 不在开头
    assert not is_mentioned("@小吕同学 明天见", "小吕")       # 更长昵称不误伤
    assert not is_mentioned("明天几点开会", "小吕")
    assert not is_mentioned("@小吕 明天见", "")               # 昵称为空
    # @ 剥离
    assert strip_mention("@小吕 明天几点开会", "小吕") == "明天几点开会"
    assert strip_mention("@小吕\u2005在吗", "小吕") == "在吗"
    assert strip_mention("@小吕@小吕 在吗", "小吕") == "在吗"
    assert strip_mention("普通消息", "小吕") == "普通消息"

    print("rules 自测通过 ✓")
