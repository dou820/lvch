# -*- coding: utf-8 -*-
"""对话记忆：SQLite 按会话存消息，供 AI 生成带上下文的回复。

表 messages：
    chat      会话 username（wxid 或 xxx@chatroom）
    role      user / assistant
    sender    群消息里实际说话的人的昵称（私聊为空）
    content   原始消息文本
    ai_text   喂给 AI 的文本（群消息带说话人前缀）
"""
from __future__ import annotations

import os
import sqlite3
import threading
import time
from typing import List


class Memory:
    def __init__(self, db_path: str):
        os.makedirs(os.path.dirname(db_path) or ".", exist_ok=True)
        self._path = db_path
        self._lock = threading.Lock()
        with self._conn() as conn:
            conn.execute(
                """CREATE TABLE IF NOT EXISTS messages (
                       id         INTEGER PRIMARY KEY AUTOINCREMENT,
                       chat       TEXT    NOT NULL,
                       role       TEXT    NOT NULL,
                       sender     TEXT    DEFAULT '',
                       content    TEXT    DEFAULT '',
                       ai_text    TEXT    DEFAULT '',
                       ts         REAL    NOT NULL
                   )"""
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_messages_chat_id ON messages(chat, id)"
            )

    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self._path)
        conn.row_factory = sqlite3.Row
        return conn

    def add(self, chat: str, role: str, content: str = "",
            sender: str = "", ai_text: str = "") -> None:
        """记录一条消息。ai_text 为空时默认用 content。"""
        with self._lock, self._conn() as conn:
            conn.execute(
                "INSERT INTO messages (chat, role, sender, content, ai_text, ts) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (chat, role, sender, content, ai_text or content, time.time()),
            )

    def history(self, chat: str, limit: int = 10) -> List[dict]:
        """取该会话最近 limit 条消息，返回 OpenAI 格式 [{role, content}]（时间正序）。"""
        with self._lock, self._conn() as conn:
            rows = conn.execute(
                "SELECT role, ai_text FROM messages WHERE chat=? "
                "ORDER BY id DESC LIMIT ?",
                (chat, max(0, int(limit))),
            ).fetchall()
        return [{"role": r["role"], "content": r["ai_text"]} for r in reversed(rows)]
