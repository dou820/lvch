# -*- coding: utf-8 -*-
"""管线模拟测试：合成事件直接喂给 ReplyPipeline（dry_run=True），
覆盖 过滤/规则/群@/冷却/记忆/超长截断 各分支，不依赖真实微信消息。

运行：python tests/test_pipeline_sim.py
"""
import gc
import logging
import os
import shutil
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from assistant.config import load_config
from assistant.pipeline import ReplyPipeline

TMP = os.path.join(BASE, "tests", "tmp_data")


class FakeListener:
    """duck-type WeChatListener，只提供管线用到的属性。"""
    self_nick = "小吕"

    _names = {"filehelper": "文件传输助手",
              "111@chatroom": "测试群",
              "wxid_friend": "王小明"}

    def display_name(self, username):
        return self._names.get(username, username)


def make_events():
    self_msg = {"username": "filehelper", "chat_name": "文件传输助手",
                "is_group": False, "is_self": True, "sender_id": 2,
                "sender_name": "我", "msg_type": "文本", "content": "在吗",
                "create_time": 0}
    voice = dict(self_msg, is_self=False, sender_id=10, sender_name="王小明",
                 msg_type="语音", content="[语音]")
    private_rule = {"username": "wxid_friend", "chat_name": "王小明",
                    "is_group": False, "is_self": False, "sender_id": 10,
                    "sender_name": "王小明", "msg_type": "文本",
                    "content": "在吗？帮我个忙", "create_time": 0}
    private_unmatched = dict(private_rule, content="今天天气不错")
    group_no_at = {"username": "111@chatroom", "chat_name": "测试群",
                   "is_group": True, "is_self": False, "sender_id": 10,
                   "sender_name": "张三", "msg_type": "文本",
                   "content": "大家中午吃什么", "create_time": 0}
    group_at = dict(group_no_at, content="@小吕 在吗")
    group_at_u2005 = dict(group_no_at, content="@小吕\u2005在吗")
    return {"self": self_msg, "voice": voice,
            "private_rule": private_rule, "private_unmatched": private_unmatched,
            "group_no_at": group_no_at, "group_at": group_at,
            "group_at_u2005": group_at_u2005}


def mem_count(memory, role=None):
    conn = memory._conn()
    try:
        if role:
            return conn.execute("SELECT COUNT(*) c FROM messages WHERE role=?",
                                (role,)).fetchone()["c"]
        return conn.execute("SELECT COUNT(*) c FROM messages").fetchone()["c"]
    finally:
        conn.close()


class LogCapture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


def main():
    shutil.rmtree(TMP, ignore_errors=True)
    os.makedirs(TMP, exist_ok=True)
    cfg = load_config(os.path.join(BASE, "config.yaml"))
    cfg["ai"]["enabled"] = False          # 模拟环境不接真实 AI
    cfg["safety"]["reply_prefix"] = "[自动回复] "
    ev = make_events()

    capture = LogCapture()
    logging.getLogger("wxbot").addHandler(capture)
    logging.getLogger("wxbot").setLevel(logging.INFO)

    # 冷却设 0，逐案验证各分支
    cfg["safety"]["cooldown_seconds"] = 0
    p = ReplyPipeline(cfg, FakeListener(), TMP, dry_run=True)

    # 1) 自己发的消息：忽略
    p.handle(ev["self"])
    assert mem_count(p._memory) == 0, "自己的消息不应入库"

    # 2) 非文本：跳过
    p.handle(ev["voice"])
    assert mem_count(p._memory) == 0, "非文本不应入库"

    # 3) 私聊规则命中：入库 user+assistant，dry-run 打印将回复
    p.handle(ev["private_rule"])
    assert mem_count(p._memory, "user") == 1
    assert mem_count(p._memory, "assistant") == 1
    assert any("[自动回复] 在的" in l for l in capture.lines), capture.lines

    # 4) 私聊未命中且 AI 关闭：只记 user
    p.handle(ev["private_unmatched"])
    assert mem_count(p._memory, "user") == 2
    assert mem_count(p._memory, "assistant") == 1, "未命中且无AI不应有回复"
    assert any("不回复" in l for l in capture.lines)

    # 5) 群聊未 @：完全跳过
    p.handle(ev["group_no_at"])
    assert mem_count(p._memory, "user") == 2, "群聊未@不应入库"

    # 6) 群聊被 @（普通空格与 U+2005）：入库且回复带 @提问者
    p.handle(ev["group_at"])
    assert mem_count(p._memory, "user") == 3
    assert mem_count(p._memory, "assistant") == 2
    assert any("[自动回复] @张三 在的" in l for l in capture.lines), capture.lines
    p.handle(ev["group_at_u2005"])
    assert mem_count(p._memory, "assistant") == 3, "U+2005 @ 也应触发回复"

    # 7) 冷却：60 秒内第二条消息被跳过（独立记忆库，不受前面用例干扰）
    tmp2 = os.path.join(BASE, "tests", "tmp_data2")
    shutil.rmtree(tmp2, ignore_errors=True)
    cfg["safety"]["cooldown_seconds"] = 60
    p2 = ReplyPipeline(cfg, FakeListener(), tmp2, dry_run=True)
    p2.handle(ev["private_rule"])
    first = mem_count(p2._memory, "assistant")
    assert first == 1, first
    p2.handle(dict(ev["private_rule"], content="在吗在吗"))
    assert mem_count(p2._memory, "assistant") == first, "冷却期内不应再回复"

    # 8) 记忆上下文：history 返回时间正序的 OpenAI 格式
    h = p._memory.history("wxid_friend", 10)
    roles = [m["role"] for m in h]
    assert roles == ["user", "assistant", "user"], roles

    # ---- P-10 超长截断（详细设计 §6.3 组装矩阵：prefix → 群@ → 整体截断）----
    # 新开 pipeline（冷却 0 避免冷却干扰）+ 独立 tmp_data3，不污染前面用例的 memory 计数
    tmp3 = os.path.join(BASE, "tests", "tmp_data3")
    shutil.rmtree(tmp3, ignore_errors=True)
    cfg["safety"]["cooldown_seconds"] = 0
    cfg["group_reply_at"] = True
    long_reply = "这是一条特别长的回复内容用来验证超长截断逻辑是否生效"
    cfg["rules"].append({"match": "超长截断测试", "reply": long_reply})
    prefix = cfg["safety"]["reply_prefix"]
    limit = 20
    cfg["safety"]["max_reply_length"] = limit
    p3 = ReplyPipeline(cfg, FakeListener(), tmp3, dry_run=True)
    mark = len(capture.lines)

    def dryrun_out(chat_name):
        """取 P-10 段落里最后一条 dry-run『将回复』行中冒号后的出站文本。"""
        hits = [l for l in capture.lines[mark:] if f"将回复 {chat_name}：" in l]
        assert hits, capture.lines[mark:]
        return hits[-1].split("：", 1)[1]

    # P-10a 私聊截断：prefix+reply 远超 limit → 出站文本截到 limit 位并以 … 结尾
    full = prefix + long_reply
    assert len(full) > limit, f"用例前提：组装后应超 {limit} 字符，实际 {len(full)}"
    p3.handle(dict(ev["private_rule"], content="超长截断测试"))
    out = dryrun_out("王小明")
    assert out.endswith("…"), f"截断后应以省略号结尾：{out}"
    assert len(out) == limit + 1, \
        f"应为 limit+1={limit + 1} 字符（… 占 1 位），实际 {len(out)}：{out}"
    assert out == full[:limit] + "…", f"应从尾部整体截断且前缀保留在头部：{out}"
    h10 = p3._memory.history("wxid_friend", 10)
    assert h10[-1]["content"] == long_reply, h10[-1]  # 截断只作用于出站，记忆存原 reply（§6.5）

    # P-10b 群聊截断保留 @：组装顺序 prefix → "@张三 " → reply，超限从尾部截，
    # 前缀与 @ 完整保留、正文被截
    g_full = prefix + "@张三 " + long_reply
    assert len(g_full) > limit, f"用例前提：群聊组装后应超 {limit} 字符，实际 {len(g_full)}"
    p3.handle(dict(ev["group_at"], content="@小吕 超长截断测试"))
    out_g = dryrun_out("测试群")
    assert out_g.startswith(prefix + "@张三 "), f"前缀与 @ 不应被截掉：{out_g}"
    assert out_g.endswith("…"), f"截断后应以省略号结尾：{out_g}"
    assert len(out_g) == limit + 1, \
        f"应为 limit+1={limit + 1} 字符，实际 {len(out_g)}：{out_g}"
    assert out_g == g_full[:limit] + "…", f"截断应作用于 prefix+@+reply 整体：{out_g}"

    # P-10c 边界：max_reply_length=0（配置里 falsy）→ `if limit and …` 短路，不截断
    cfg["safety"]["max_reply_length"] = 0
    p4 = ReplyPipeline(cfg, FakeListener(), tmp3, dry_run=True)
    p4.handle(dict(ev["private_rule"], content="超长截断测试"))
    out0 = dryrun_out("王小明")
    assert len(full) > limit, "前提：文本仍超此前 limit，证明 0 是关闭截断而非放宽阈值"
    assert out0 == full, f"limit=0 应原样出站、无截断无省略号：{out0}"

    # sqlite 连接会卷入循环引用（refcount 不释放文件句柄），del+gc 后才能删库文件
    del p3, p4
    gc.collect()
    shutil.rmtree(tmp3, ignore_errors=True)
    shutil.rmtree(TMP, ignore_errors=True)
    shutil.rmtree(tmp2, ignore_errors=True)
    print("管线模拟测试通过 ✓（P-01~10）")


if __name__ == "__main__":
    main()
