# -*- coding: utf-8 -*-
"""AI 客户端：直连任意 OpenAI 兼容 /chat/completions 接口。"""
from __future__ import annotations

import logging
from typing import List

import requests

log = logging.getLogger("wxbot.ai")

RETRY_TIMES = 1          # 网络失败重试次数
TIMEOUT_SECONDS = 60     # 单次请求超时
FALLBACK_REPLY = "（我这边有点忙，稍后回复你～）"   # AI 不可用时的兜底话术


class AIClient:
    def __init__(self, ai_cfg: dict, my_nick: str = ""):
        self._base_url = str(ai_cfg["base_url"]).strip()
        self._api_key = str(ai_cfg["api_key"]).strip()
        self._model = str(ai_cfg["model"]).strip()
        self._temperature = float(ai_cfg.get("temperature", 0.8))
        self._system_prompt = str(ai_cfg.get("system_prompt", "")).replace(
            "{my_nick}", my_nick or "我")

    @property
    def _endpoint(self) -> str:
        url = self._base_url.rstrip("/")
        if url.endswith("/chat/completions"):
            return url
        return url + "/chat/completions"

    def chat(self, history: List[dict], user_text: str) -> str:
        """带历史上下文请求 AI，返回回复文本；失败返回兜底话术。"""
        messages = []
        if self._system_prompt:
            messages.append({"role": "system", "content": self._system_prompt})
        messages.extend(history)
        messages.append({"role": "user", "content": user_text})

        payload = {
            "model": self._model,
            "messages": messages,
            "temperature": self._temperature,
            "stream": False,
        }
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
        }
        last_err = None
        for attempt in range(RETRY_TIMES + 1):
            try:
                resp = requests.post(self._endpoint, json=payload, headers=headers,
                                     timeout=TIMEOUT_SECONDS)
                resp.raise_for_status()
                data = resp.json()
                text = (data["choices"][0]["message"].get("content") or "").strip()
                if text:
                    return text
                last_err = RuntimeError("AI 返回了空回复")
            except Exception as exc:  # noqa: BLE001 —— 记录后重试
                last_err = exc
                log.warning("AI 请求失败（第 %d 次）：%r", attempt + 1, exc)
        log.error("AI 请求最终失败，使用兜底回复：%r", last_err)
        return FALLBACK_REPLY

    def ping(self) -> str:
        """连通性自检（--check 用），返回模型一句话回复。"""
        return self.chat([], "请只回复两个字：收到")
