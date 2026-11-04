# -*- coding: utf-8 -*-
"""微信自动回复助手入口。

用法：
    python main.py              # 正式运行（监听并自动回复）
    python main.py --dry-run    # 试运行：真实监听、真实生成回复，但不实际发送
    python main.py --check      # 环境自检（依赖/微信/数据库/AI 连通性）
    python main.py --rules-test # 规则引擎自测
"""
from __future__ import annotations

import argparse
import logging
import logging.handlers
import os
import struct
import sys
import time
import unicodedata

from colorama import init, Fore, Style

init()  # Windows 传统控制台把 ANSI 转义转为终端颜色调用；管道/重定向时自动透传

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "config.yaml")
DATA_DIR = os.path.join(BASE_DIR, "data")
LOG_DIR = os.path.join(DATA_DIR, "logs")


def _setup_console_utf8() -> None:
    """Windows 控制台中文输出保障。"""
    try:
        os.system("chcp 65001 >nul 2>&1")
    except Exception:
        pass
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except AttributeError:
            pass


def setup_logging(verbose: bool = False) -> None:
    os.makedirs(LOG_DIR, exist_ok=True)
    root = logging.getLogger("wxbot")
    root.setLevel(logging.DEBUG if verbose else logging.INFO)
    # 基础库会给 root logger 挂 handler；关掉传播避免每条日志被输出两遍
    root.propagate = False
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s: %(message)s",
                            datefmt="%m-%d %H:%M:%S")

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    root.addHandler(console)

    file_handler = logging.handlers.RotatingFileHandler(
        os.path.join(LOG_DIR, "assistant.log"),
        maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8")
    file_handler.setFormatter(fmt)
    root.addHandler(file_handler)


# --------------------------------------------------------------- --rules-test
def run_rules_test() -> int:
    from assistant.rules import self_test
    self_test()
    return 0


# --------------------------------------------------------------- --check
def _display_width(text: str) -> int:
    """按终端显示宽度计宽：全角/宽字符（中文、全角标点等）算 2 列，其余算 1 列。

    ✓/✗/○ 属 East Asian Ambiguous，按窄字符（1 列）计——与 Windows 终端默认
    渲染一致；即便字体按全角渲染，各行因结构相同只会整体平移，不影响对齐。
    """
    return sum(2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
               for ch in text)


def _pad(text: str, width: int) -> str:
    """按显示宽度给 text 右侧补空格到指定列宽（表格对齐用）。"""
    return text + " " * max(0, width - _display_width(text))


def _truncate(text: str, width: int) -> str:
    """按显示宽度截断文本，超出部分以 … 结尾（汇总表详情列保持紧凑）。"""
    if _display_width(text) <= width:
        return text
    out, used = "", 0
    for ch in text:
        used += 2 if unicodedata.east_asian_width(ch) in ("W", "F") else 1
        if used > width - 1:  # 预留 1 列给省略号
            break
        out += ch
    return out + "…"


# --check 检查项清单（分组, 名称）：名称列宽据此统一计算，保证三列对齐；
# 新增/改名检查项时同步此清单与 run_check 内对应步骤即可
_CHECK_ITEMS = (
    ("环境", "Python 版本"),
    ("依赖", "依赖导入"),
    ("微信", "微信进程"),
    ("数据库与监听", "微信本地数据库"),
    ("数据库与监听", "监听对象解析"),
    ("AI", "AI 接口连通性"),
)
_NAME_COL = max(_display_width(name) for _, name in _CHECK_ITEMS)  # 名称列宽
_DETAIL_COL = 38  # 汇总表详情列宽（整表总宽 60，与分隔线对齐）


def _check_step(name: str, fn, results: list) -> bool:
    """执行一项自检：打印三列对齐行（状态 | 项目 | 详情）并登记结果。

    fn 为无参检查函数：通过返回详情字符串（可为空），失败抛异常（函数体不变）。
    results 登记 (名称, 状态符号, 详情)，供结尾汇总表统一渲染。
    """
    try:
        detail = fn()
        detail = str(detail) if detail else ""
        results.append((name, "✓", detail))
        print(f"  {Fore.GREEN}✓{Style.RESET_ALL}  {_pad(name, _NAME_COL)}  {detail}")
        return True
    except Exception as exc:  # noqa: BLE001
        detail = str(exc)
        results.append((name, "✗", detail))
        print(f"  {Fore.RED}✗{Style.RESET_ALL}  {_pad(name, _NAME_COL)}  {detail}")
        return False


def _check_group(title: str) -> None:
    """打印 --check 分组标题（青色，两侧横线）。"""
    print(f"\n{Fore.CYAN}{Style.BRIGHT}── {title} ──{Style.RESET_ALL}")


def _print_summary_table(results: list) -> None:
    """结尾汇总表：紧凑三列列出全部检查项（✓ 通过 / ✗ 失败 / ○ 跳过）。

    详情列按 _DETAIL_COL 截断、换行压平——完整信息在上方分组区已展示，
    汇总表只做一眼总览。
    """
    name_w = max(_display_width(name) for name, _, _ in results)
    rule = "─" * 4 + "┼" + "─" * (name_w + 1) + "┼" + "─" * (_DETAIL_COL + 1)
    print("\n" + "-" * 60)
    print(f"{Fore.CYAN}{Style.BRIGHT}汇总表{Style.RESET_ALL}（✓ 通过 · ✗ 失败 · ○ 跳过）")
    print("-" * 60)
    print(f"{_pad('状态', 4)}│ {_pad('检查项', name_w)}│ 详情")
    print(rule)
    for name, mark, detail in results:
        flat = " ".join(str(detail).split())  # 压平可能的多行异常信息
        if mark == "✓":
            cell = f" {Fore.GREEN}✓{Style.RESET_ALL}  "
        elif mark == "✗":
            cell = f" {Fore.RED}✗{Style.RESET_ALL}  "
        else:
            cell = f" {Style.DIM}○{Style.RESET_ALL}  "
        if mark == "○":  # 跳过行详情同分组区一样用暗色
            flat = f"{Style.DIM}{flat}{Style.RESET_ALL}"
        print(f"{cell}│ {_pad(name, name_w)}│ {_truncate(flat, _DETAIL_COL)}")
    print(rule)


def run_check(cfg: dict) -> int:
    """环境自检：五组三列检查项 + 结尾汇总表；返回码 0 全过 / 1 有失败（§2.1）。"""
    print("=" * 60)
    print("微信助手环境自检")
    print("=" * 60)
    # 检查结果登记 (名称, 状态符号 ✓/✗/○, 详情)：结尾汇总表据此渲染
    results: list = []
    ok = True

    def py_version() -> str:
        if sys.version_info < (3, 9):
            raise RuntimeError(f"Python {sys.version_info[:3]} 过旧，需 ≥3.9")
        bits = struct.calcsize("P") * 8
        if bits != 64:
            raise RuntimeError(f"Python 是 {bits} 位，微信库需要 64 位解释器")
        return f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}（64 位）"

    _check_group("环境")
    ok &= _check_step("Python 版本", py_version, results)

    def deps() -> str:
        import requests, yaml  # noqa: F401
        import wechatauto  # noqa: F401
        from wechatauto.db import Listener  # noqa: F401
        from wechatauto.guia import quick_send  # noqa: F401
        return "wechatauto / yaml / requests 均可导入"

    _check_group("依赖")
    ok &= _check_step("依赖导入", deps, results)

    def wechat_process() -> str:
        import psutil
        for p in psutil.process_iter(["name"]):
            if (p.info.get("name") or "").lower() in ("weixin.exe", "wechat.exe"):
                return "微信 PC 端进程在运行"
        raise RuntimeError("未找到微信进程：请先登录微信 PC 客户端")

    _check_group("微信")
    ok &= _check_step("微信进程", wechat_process, results)

    db = {}

    def db_access() -> str:
        from wechatauto.db import WeChatDB
        d = WeChatDB()
        db["db"] = d
        info = d.get_self_info()
        nick = info.get("nick_name") or d.wxid
        db["nick"] = nick
        return f"本地库解密成功，本人昵称「{nick}」（wxid={d.wxid}）"

    _check_group("数据库与监听")
    ok &= _check_step("微信本地数据库", db_access, results)

    def watch_resolve() -> str:
        d = db["db"]
        parts = []
        for name in cfg["watch"]:
            if name == "*":
                parts.append("*（全局监听）")
                continue
            username = d.username_by_nickname(name)
            if not username:
                hits = d.search_contact(name)
                username = hits[0]["username"] if hits else ""
            parts.append(f"{name} → {username or '未找到（将按原文监听）'}")
        return "；".join(parts)

    ok &= _check_step("监听对象解析", watch_resolve, results)

    _check_group("AI")
    if cfg["ai"]["enabled"]:
        def ai_ping() -> str:
            from assistant.ai import AIClient
            reply = AIClient(cfg["ai"], db.get("nick")).ping()
            return f"模型回复：{reply[:40]}"

        ok &= _check_step("AI 接口连通性", ai_ping, results)
    else:
        skip = "未启用（config.yaml 里 ai.enabled=false），跳过检测"
        print(f"  {Style.DIM}○  {_pad('AI 接口连通性', _NAME_COL)}  {skip}{Style.RESET_ALL}")
        results.append(("AI 接口连通性", "○", skip))

    # ---- 结尾汇总表 + 一行总结（融合原单行汇总；AI 未启用（○）不计入总数）----
    _print_summary_table(results)
    passed = sum(1 for _, mark, _ in results if mark == "✓")
    total = sum(1 for _, mark, _ in results if mark != "○")
    skipped = len(results) - total
    note = "（AI 未启用不计入）" if skipped else ""
    if ok:
        print(f"{Fore.GREEN}{Style.BRIGHT}🟢 通过 {passed}/{total}{note}"
              f" · 可以运行：python main.py --dry-run{Style.RESET_ALL}")
    else:
        print(f"{Fore.RED}{Style.BRIGHT}🔴 通过 {passed}/{total}{note}"
              f" · 存在未通过项，请按上面的说明修复后重试。{Style.RESET_ALL}")
    print("提醒：运行期间请保持微信 PC 端登录、电脑不休眠。")
    return 0 if ok else 1


# --------------------------------------------------------------- 启动横幅
def _print_banner(cfg: dict, dry_run: bool) -> None:
    """启动横幅：模式、监听对象、安全参数摘要（仅 stdout 展示，不写日志）。

    监听对象的 username 解析发生在 listener.start() 内部（设计 §5.3），
    横幅在 start() 之前打印，此处展示配置值；解析结果由监听模块以
    INFO 日志逐条输出（"监听：显示名 → username"）。
    """
    line = "─" * 56
    mode = ("试运行 dry-run（真实监听与生成回复，但不实际发送）" if dry_run
            else "正式运行（回复将实际发送）")
    if "*" in cfg["watch"]:
        watch_text = "*（全局监听，含运行中新增的会话）"
    else:
        watch_text = "、".join(cfg["watch"])
    safety = cfg["safety"]
    prefix = safety["reply_prefix"] if safety["reply_prefix"] else "（空，不加前缀）"
    print(line)
    print(f"微信自动回复助手 · {mode}")
    print(f"监听对象：{watch_text}")
    print(f"安全参数：回复前缀「{prefix}」 · 冷却 {safety['cooldown_seconds']} 秒"
          f" · 截断 {safety['max_reply_length']} 字符")
    print(line)
    # wechatauto 导入时会把 sys.stdout 换成非行缓冲的 TextIOWrapper，
    # 横幅必须立即冲刷，避免滞留缓冲、与后续日志行乱序或被截断丢失
    sys.stdout.flush()


# --------------------------------------------------------------- 运行
def run(cfg: dict, dry_run: bool) -> int:
    from assistant.listener import WeChatListener
    from assistant.pipeline import ReplyPipeline

    log = logging.getLogger("wxbot")
    # 闭包引用 pipeline：回调只在 start() 后触发，届时 pipeline 已就绪
    listener = WeChatListener(cfg, on_event=lambda e: pipeline.handle(e),
                              data_dir=DATA_DIR)
    pipeline = ReplyPipeline(cfg, listener, DATA_DIR, dry_run=dry_run)

    _print_banner(cfg, dry_run)
    if dry_run:
        log.info("=== 试运行模式：消息真实处理但不发送 ===")
    listener.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        log.info("收到 Ctrl+C，正在退出...")
    finally:
        listener.stop()
    return 0


def main() -> int:
    _setup_console_utf8()
    parser = argparse.ArgumentParser(description="微信个人号自动回复助手")
    parser.add_argument("--check", action="store_true", help="环境自检")
    parser.add_argument("--dry-run", action="store_true",
                        help="试运行：不实际发送，只打印将回复的内容")
    parser.add_argument("--rules-test", action="store_true", help="规则引擎自测")
    parser.add_argument("-v", "--verbose", action="store_true", help="调试日志")
    args = parser.parse_args()

    setup_logging(verbose=args.verbose)

    if args.rules_test:
        return run_rules_test()

    from assistant.config import load_config
    try:
        cfg = load_config(CONFIG_PATH)
    except Exception as exc:  # ConfigError / yaml 错误
        print(f"[配置错误] {exc}", file=sys.stderr)
        return 2

    if args.check:
        return run_check(cfg)
    return run(cfg, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
