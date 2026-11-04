# -*- coding: utf-8 -*-
"""回复管线：过滤 → 群 @ 处理 → 规则 → AI → 发送，含冷却与日志。

同一会话的消息由 Listener 的会话工作线程串行投递，跨会话并行；
冷却表与发送互不共享状态，仅需对冷却时间戳加锁。
"""
from __future__ import annotations

import logging
import os
import threading
import time
from typing import Dict, Optional

from wechatauto.guia import quick_send

from .ai import AIClient
from .listener import WeChatListener
from .memory import Memory
from .rules import (apply_placeholders, compile_rules, is_mentioned,
                    match_rules, strip_mention)

log = logging.getLogger("wxbot.pipeline")


class ReplyPipeline:
    def __init__(self, cfg: dict, listener: WeChatListener, data_dir: str,
                 dry_run: bool = False):
        self._cfg = cfg
        self._listener = listener
        self._dry_run = dry_run
        self._rules = compile_rules(cfg.get("rules") or [])
        self._memory = Memory(_db_path(data_dir))
        self._ai: Optional[AIClient] = (
            AIClient(cfg["ai"], listener.self_nick) if cfg["ai"]["enabled"] else None
        )
        self._cooldown: Dict[str, float] = {}
        self._cd_lock = threading.Lock()

    # ------------------------------------------------------------- 入口
    def handle(self, event: dict) -> None:
        try:
            self._handle(event)
        except Exception:
            log.exception("管线处理异常：%r", event)

    def _handle(self, event: dict) -> None:
        if event["is_self"]:
            return
        if event["msg_type"] != "文本":
            log.info("[%s] 收到非文本消息（%s），跳过", event["chat_name"],
                     event["msg_type"] or "未知类型")
            return

        chat = event["username"]
        sender = event["sender_name"]
        content = event["content"]

        # 群聊：默认被 @ 才回复；无论开关如何都先剥掉 @我的 部分
        if event["is_group"]:
            if self._cfg["group_need_at"] and not is_mentioned(content, self._listener.self_nick):
                log.debug("[%s] 群消息未被 @，跳过：%s", event["chat_name"], content[:30])
                return
            content = strip_mention(content, self._listener.self_nick)
        if not content:
            log.info("[%s] 剥离 @ 后无正文，跳过", event["chat_name"])
            return

        if not self._cooldown_ok(chat):
            log.info("[%s] 冷却期内，跳过回复：%s", event["chat_name"], content[:30])
            return

        # 群消息喂给 AI 时带上说话人，AI 才知道谁在问
        ai_text = f"{sender}：{content}" if event["is_group"] else content
        self._memory.add(chat, "user", content=content, sender=sender, ai_text=ai_text)

        # 1) 规则优先
        reply_tpl = match_rules(self._rules, content)
        if reply_tpl:
            reply = apply_placeholders(reply_tpl, sender)
            source = "规则"
        # 2) AI 兜底
        elif self._ai:
            reply = self._ai.chat(
                self._memory.history(chat, self._cfg["ai"]["max_history"]), ai_text)
            source = "AI"
        # 3) 都没有：只记录不回复
        else:
            log.info("[%s] %s：未命中规则且 AI 未启用，不回复",
                     event["chat_name"], sender)
            return

        log.info("[%s] %s：%s → [%s回复] %s",
                 event["chat_name"], sender, content[:40], source, reply[:60])
        ok = self._send(event, reply)
        if ok:
            self._memory.add(chat, "assistant", content=reply)

    # ------------------------------------------------------------- 发送
    def _send(self, event: dict, reply: str) -> bool:
        out = reply
        if (event["is_group"] and self._cfg["group_reply_at"]
                and f"@{event['sender_name']}" not in out):
            out = f"@{event['sender_name']} {out}"
        prefix = self._cfg["safety"]["reply_prefix"]
        out = (prefix + out) if prefix else out
        limit = int(self._cfg["safety"]["max_reply_length"] or 0)
        if limit and len(out) > limit:
            out = out[:limit] + "…"

        if self._dry_run:
            log.info("【dry-run】不实际发送。将回复 %s：%s",
                     event["chat_name"], out)
            return True

        target = self._listener.display_name(event["username"])
        last_err = None
        for attempt in (1, 2):
            try:
                resp = quick_send(out, target, verify=True)
                if resp.is_success:
                    log.info("已发送到 %s（第 %d 次尝试）", target, attempt)
                    return True
                last_err = resp.get("message") or "未知原因"
            except Exception as exc:  # noqa: BLE001
                last_err = repr(exc)
            log.warning("发送到 %s 失败（第 %d 次）：%s", target, attempt, last_err)
            if attempt == 1:
                time.sleep(2)
        log.error("发送最终失败，放弃：%s | 原因：%s", target, last_err)
        return False

    # ------------------------------------------------------------- 冷却
    def _cooldown_ok(self, chat: str) -> bool:
        interval = float(self._cfg["safety"]["cooldown_seconds"] or 0)
        now = time.time()
        with self._cd_lock:
            last = self._cooldown.get(chat, 0)
            if now - last < interval:
                return False
            self._cooldown[chat] = now
        return True


def _db_path(data_dir: str) -> str:
    return os.path.join(data_dir, "memory.db")
