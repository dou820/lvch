# -*- coding: utf-8 -*-
"""监听封装：把 wechatauto 的 Listener 回调标准化成 event dict 交给管线处理。

event 字段：
    username     会话 username（wxid 或 xxx@chatroom）
    chat_name    会话显示名（昵称/备注/群名）
    is_group     是否群聊
    is_self      是否自己发的消息
    sender_id    原始 sender_id（2 = 自己）
    sender_name  说话人昵称（群成员 / 私聊好友；自己为"我"）
    msg_type     消息类型中文名（"文本"/"图片"/"语音"...）
    content      消息文本
    create_time  时间戳（秒）
"""
from __future__ import annotations

import logging
import os
import threading
from typing import Callable, Dict, List, Optional

from wechatauto.db import Listener, WeChatDB

log = logging.getLogger("wxbot.listener")


class WeChatListener:
    def __init__(self, cfg: dict, on_event: Callable[[dict], None], data_dir: str):
        self._cfg = cfg
        self._on_event = on_event
        self._watermark_file = os.path.join(data_dir, "listener_watermark.json")
        self.db: Optional[WeChatDB] = None
        self._listener: Optional[Listener] = None
        self.self_nick: str = cfg.get("my_nick") or ""
        self.self_wxid: str = ""
        self._name_cache: Dict[str, str] = {}
        self._name_lock = threading.Lock()

    # ------------------------------------------------------------- 生命周期
    def start(self) -> None:
        """连接本地数据库并开始监听。抛异常表示环境不可用（由 main 捕获展示）。"""
        log.info("正在连接微信本地数据库（需微信 PC 端已登录）...")
        self.db = WeChatDB()
        self.self_wxid = self.db.wxid
        info = self.db.get_self_info()
        self.self_nick = self._cfg.get("my_nick") or info.get("nick_name") or self.self_wxid
        log.info("已连接：wxid=%s，昵称=%s", self.self_wxid, self.self_nick)

        lst = Listener(self.db, interval=1.0, watermark_file=self._watermark_file)
        watch: List[str] = list(self._cfg["watch"])
        if "*" in watch:
            lst.add_all(self._dispatch, discover=True)
            log.info("全局监听已开启（含运行中新增的会话）")
        else:
            for name in watch:
                username = self._resolve(name)
                lst.add_listener(username, self._dispatch)
                log.info("监听：%s → %s", name, username)
        self._listener = lst
        lst.start()
        log.info("监听已启动，等待新消息...")

    def stop(self) -> None:
        if self._listener:
            self._listener.stop()
            log.info("监听已停止")

    # ------------------------------------------------------------- 辅助
    def _resolve(self, name: str) -> str:
        """把用户配置的显示名解析成会话 username；解析失败原样返回并告警。"""
        name = (name or "").strip()
        username = self.db.username_by_nickname(name)
        if username:
            return username
        hits = self.db.search_contact(name)
        if hits:
            return hits[0]["username"]
        log.warning("「%s」没有解析到对应的联系人/群，将按原始值监听", name)
        return name

    def display_name(self, username: str) -> str:
        """会话 username → 显示名（供发送定位聊天窗口用），带缓存。"""
        with self._name_lock:
            if username in self._name_cache:
                return self._name_cache[username]
        try:
            name = self.db.get_nickname(username) or username
        except Exception:
            name = username
        with self._name_lock:
            self._name_cache[username] = name
        return name

    def _sender_name(self, msg: dict) -> str:
        if msg.get("sender_id") == 2 or msg.get("sender_username") == self.self_wxid:
            return "我"
        su = msg.get("sender_username") or ""
        if su:
            try:
                return self.display_name(su)
            except Exception:
                pass
        sid = msg.get("sender_id")
        return f"用户{sid}" if sid is not None else "未知"

    # ------------------------------------------------------------- 回调
    def _dispatch(self, msg: dict, lst: Listener) -> None:
        """wechatauto 回调入口：标准化成 event 再交给管线，异常不许外泄。"""
        try:
            username = msg.get("username") or ""
            event = {
                "username": username,
                "chat_name": self.display_name(username),
                "is_group": username.endswith("@chatroom"),
                "is_self": msg.get("sender_id") == 2
                           or msg.get("sender_username") == self.self_wxid,
                "sender_id": msg.get("sender_id"),
                "sender_name": self._sender_name(msg),
                "msg_type": msg.get("type") or "",
                "content": msg.get("content") or "",
                "create_time": msg.get("create_time") or 0,
            }
            self._on_event(event)
        except Exception:
            log.exception("处理消息时出错：%r", msg)
