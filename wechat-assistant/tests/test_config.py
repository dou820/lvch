# -*- coding: utf-8 -*-
"""配置校验测试：load_config 的校验分支（CFG-01~04）、深合并（MERGE-01）
与成功路径（OK-01），对应详细设计 §3，卡 T-0903。

覆盖用例：
  CFG-01   watch 为空列表               → ConfigError，信息含 "watch"
  CFG-02   rules 某条缺 match / 缺 reply → ConfigError，信息含 "第 N 条"
  CFG-03   ai.enabled=true 缺必填项     → ConfigError，信息含缺失项名与 "enabled"
  CFG-04   YAML 语法错误                → ConfigError，信息含 "格式错误"
  MERGE-01 只写 watch + safety.reply_prefix → 其余键取 DEFAULTS
           （深合并：dict 逐层、标量覆盖、不污染 DEFAULTS 本身）
  OK-01    完整合法配置加载成功，rules 长度/类型正确

临时 yaml 写在系统 temp 目录（项目目录之外），try/finally 清理。
运行：python tests/test_config.py
"""
import os
import shutil
import sys
import tempfile

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from assistant.config import DEFAULTS, ConfigError, load_config

TMP_DIR = None  # main() 里用 tempfile.mkdtemp 创建（系统 temp 下）


def write_yaml(filename, text):
    """把用例 yaml 写进系统临时目录，返回文件路径。"""
    path = os.path.join(TMP_DIR, filename)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path


def expect_config_error(label, path, *keywords):
    """load_config 应抛 ConfigError，且 str(exc) 含全部 keywords；返回错误信息。"""
    try:
        load_config(path)
    except ConfigError as exc:
        msg = str(exc)
        for kw in keywords:
            assert kw in msg, f"{label}：错误信息应含 {kw!r}，实际：{msg!r}"
        return msg
    raise AssertionError(f"{label}：应抛 ConfigError，实际正常返回（未校验出问题）")


def main():
    global TMP_DIR
    TMP_DIR = tempfile.mkdtemp(prefix="wxbot_cfg_test_")
    try:
        # ---- CFG-01 watch 为空列表 → ConfigError 含 "watch" ----
        p = write_yaml("cfg01.yaml", "watch: []\n")
        expect_config_error("CFG-01", p, "watch")

        # ---- CFG-02 缺 match → 第 1 条；缺 reply → 第 2 条 ----
        p = write_yaml("cfg02a.yaml",
                       'watch: ["文件传输助手"]\n'
                       'rules:\n'
                       '  - reply: "只有回复没有 match"\n')
        msg = expect_config_error("CFG-02a", p, "第 1 条")
        assert "match" in msg, f"CFG-02a 错误信息应提到 match：{msg!r}"

        p = write_yaml("cfg02b.yaml",
                       'watch: ["文件传输助手"]\n'
                       'rules:\n'
                       '  - match: "在吗"\n'
                       '    reply: "在的"\n'
                       '  - match: "再见"\n')
        msg = expect_config_error("CFG-02b", p, "第 2 条")
        assert "reply" in msg, f"CFG-02b 错误信息应提到 reply：{msg!r}"

        # ---- CFG-03 enabled=true 但 base_url/api_key/model 全缺 ----
        p = write_yaml("cfg03a.yaml",
                       'watch: ["*"]\n'
                       'ai:\n'
                       '  enabled: true\n')
        expect_config_error("CFG-03a", p, "enabled", "api_key", "base_url", "model")

        # 部分填写：只填 base_url → 报缺 api_key、model
        p = write_yaml("cfg03b.yaml",
                       'watch: ["*"]\n'
                       'ai:\n'
                       '  enabled: true\n'
                       '  base_url: "https://api.example.com/v1"\n')
        expect_config_error("CFG-03b", p, "enabled", "api_key", "model")

        # ---- CFG-04 YAML 语法错误 → ConfigError 含 "格式错误" ----
        p = write_yaml("cfg04.yaml", "watch: [unclosed\n")
        expect_config_error("CFG-04", p, "格式错误")

        # ---- MERGE-01 只写 watch 与 safety.reply_prefix → 其余键取 DEFAULTS ----
        p = write_yaml("merge01.yaml",
                       'watch: ["测试群"]\n'
                       'safety:\n'
                       '  reply_prefix: "[机器人] "\n')
        cfg = load_config(p)
        assert set(cfg.keys()) == set(DEFAULTS.keys()), \
            f"MERGE-01 顶层键应与 DEFAULTS 一致：{sorted(cfg.keys())}"
        # 用户覆盖的两组：标量/列表整体覆盖
        assert cfg["watch"] == ["测试群"], cfg["watch"]
        assert cfg["safety"]["reply_prefix"] == "[机器人] ", cfg["safety"]
        # 深合并：safety 同级其余键保留默认值（不是 dict 整体替换）
        assert cfg["safety"]["cooldown_seconds"] == 3, cfg["safety"]
        assert cfg["safety"]["max_reply_length"] == 500, cfg["safety"]
        # 其余 DEFAULTS 键全部存在且值正确
        assert cfg["group_need_at"] is True, cfg
        assert cfg["group_reply_at"] is True, cfg
        assert cfg["my_nick"] == "", cfg
        assert cfg["rules"] == [], cfg
        assert cfg["ai"]["enabled"] is False, cfg["ai"]
        assert cfg["ai"]["base_url"] == "", cfg["ai"]
        assert cfg["ai"]["api_key"] == "", cfg["ai"]
        assert cfg["ai"]["model"] == "", cfg["ai"]
        assert cfg["ai"]["system_prompt"] == "你是一个友好的微信自动回复助手。", cfg["ai"]
        assert cfg["ai"]["max_history"] == 10, cfg["ai"]
        assert cfg["ai"]["temperature"] == 0.8, cfg["ai"]
        # 合并不得改写 DEFAULTS 本身
        assert DEFAULTS["watch"] == ["文件传输助手"], "MERGE-01 不应污染 DEFAULTS"
        assert DEFAULTS["safety"]["reply_prefix"] == "[自动回复] ", \
            "MERGE-01 深合并不应污染 DEFAULTS"

        # ---- OK-01 完整合法配置加载成功 ----
        p = write_yaml("ok01.yaml",
                       'watch: ["文件传输助手", "测试群"]\n'
                       'group_need_at: true\n'
                       'group_reply_at: true\n'
                       'my_nick: "小吕"\n'
                       'rules:\n'
                       '  - match: "在吗"\n'
                       '    reply: "在的"\n'
                       '  - match: "你好"\n'
                       '    reply: "你好呀，{sender}"\n'
                       'ai:\n'
                       '  enabled: false\n'
                       '  base_url: "https://api.example.com/v1"\n'
                       '  api_key: "sk-test"\n'
                       '  model: "gpt-test"\n'
                       '  system_prompt: "测试提示词"\n'
                       '  max_history: 5\n'
                       '  temperature: 0.5\n'
                       'safety:\n'
                       '  reply_prefix: "[自动回复] "\n'
                       '  cooldown_seconds: 30\n'
                       '  max_reply_length: 200\n')
        cfg = load_config(p)
        assert isinstance(cfg, dict), type(cfg)
        assert isinstance(cfg["watch"], list) \
            and cfg["watch"] == ["文件传输助手", "测试群"], cfg["watch"]
        assert isinstance(cfg["rules"], list) and len(cfg["rules"]) == 2, cfg["rules"]
        for r in cfg["rules"]:
            assert isinstance(r, dict) and isinstance(r["match"], str) \
                and isinstance(r["reply"], str), r
        assert cfg["my_nick"] == "小吕", cfg
        assert cfg["group_need_at"] is True and cfg["group_reply_at"] is True, cfg
        ai = cfg["ai"]
        assert ai["enabled"] is False, ai
        assert ai["base_url"] == "https://api.example.com/v1", ai
        assert ai["api_key"] == "sk-test" and ai["model"] == "gpt-test", ai
        assert ai["max_history"] == 5 and isinstance(ai["max_history"], int), ai
        assert ai["temperature"] == 0.5 and isinstance(ai["temperature"], float), ai
        safety = cfg["safety"]
        assert safety["cooldown_seconds"] == 30 \
            and isinstance(safety["cooldown_seconds"], int), safety
        assert safety["max_reply_length"] == 200, safety
        assert safety["reply_prefix"] == "[自动回复] ", safety

        print("配置校验测试通过 ✓（CFG-01~04 + 合并/成功路径）")
    finally:
        shutil.rmtree(TMP_DIR, ignore_errors=True)


if __name__ == "__main__":
    main()
