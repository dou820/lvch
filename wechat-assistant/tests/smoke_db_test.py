# -*- coding: utf-8 -*-
"""数据库读取链路冒烟测试：解密本地库 -> 账号信息 -> 会话列表 -> 消息读取。"""
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from wechatauto.db import WeChatDB

print("类型映射:", [WeChatDB._msg_type_name(t) for t in (1, 3, 34, 43, 47, 49)])
db = WeChatDB()
print("解密成功，wxid:", db.wxid)
info = db.get_self_info()
print("自己昵称:", info.get("nick_name"))

sessions = db.get_sessions(limit=8)
print(f"会话 {len(sessions)} 个（前 8）：")
for s in sessions:
    print("  ", s["username"], "| 摘要:", (s.get("summary") or "")[:20])

msgs = db.get_messages("filehelper", limit=3)
print("文件传输助手最近消息：")
for m in msgs:
    print("  ", m["type"], "| sender_id:", m["sender_id"], "|", str(m["content"])[:30])
