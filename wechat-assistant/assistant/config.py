# -*- coding: utf-8 -*-
"""配置加载：读 config.yaml，与默认值做深合并，缺关键字段时给出明确报错。"""
from __future__ import annotations

import os
from copy import deepcopy

import yaml

DEFAULTS = {
    "watch": ["文件传输助手"],
    "group_need_at": True,
    "group_reply_at": True,
    "my_nick": "",
    "rules": [],
    "ai": {
        "enabled": False,
        "base_url": "",
        "api_key": "",
        "model": "",
        "system_prompt": "你是一个友好的微信自动回复助手。",
        "max_history": 10,
        "temperature": 0.8,
    },
    "safety": {
        "reply_prefix": "[自动回复] ",
        "cooldown_seconds": 3,
        "max_reply_length": 500,
    },
}


class ConfigError(Exception):
    pass


def _merge(base: dict, override: dict) -> dict:
    out = deepcopy(base)
    for k, v in (override or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


def load_config(path: str) -> dict:
    """读取并校验配置，返回合并默认值后的 dict。"""
    if not os.path.exists(path):
        raise ConfigError(
            f"找不到配置文件 {path}\n"
            f"请在项目根目录创建 config.yaml（可参考 requirements.txt 同目录下的示例）。"
        )
    with open(path, "r", encoding="utf-8") as f:
        try:
            user_cfg = yaml.safe_load(f) or {}
        except yaml.YAMLError as exc:
            raise ConfigError(f"config.yaml 格式错误：{exc}") from exc
    if not isinstance(user_cfg, dict):
        raise ConfigError("config.yaml 顶层必须是键值对（mapping）")
    cfg = _merge(DEFAULTS, user_cfg)

    if not cfg["watch"]:
        raise ConfigError("watch 不能为空：至少填一个联系人/群名，或填 \"*\" 监听全部")
    for i, r in enumerate(cfg["rules"], 1):
        if not isinstance(r, dict) or not r.get("match") or "reply" not in r:
            raise ConfigError(f"第 {i} 条规则需要 match 和 reply 两个字段：{r!r}")

    ai = cfg["ai"]
    if ai["enabled"]:
        missing = [k for k in ("base_url", "api_key", "model") if not str(ai.get(k) or "").strip()]
        if missing:
            raise ConfigError(
                "ai.enabled=true 但缺少配置项：" + "、".join(missing)
                + "（或在 config.yaml 里把 ai.enabled 改为 false）"
            )
    return cfg
