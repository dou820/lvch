# -*- coding: utf-8 -*-
"""AI mock 单测：本地起 OpenAI 兼容 mock 服务（http.server + 随机端口），
验证 AIClient 的 成功回复 / 空回复重试 / 连接失败兜底 / endpoint 拼接。

覆盖用例（对应详细设计 §7，卡 T-0902）：
  AI-01   200 + content="收到" → chat() 原样返回"收到"，仅 1 次请求
  AI-02   200 + content=""     → 重试共 2 次请求（mock 计数验证）后返回 FALLBACK_REPLY
  AI-03   无服务监听的端口      → 连接拒绝，2 次尝试（WARNING 日志计数）后返回 FALLBACK_REPLY
  EP-01~03 endpoint 三种输入形态（§7.1：不带路径自动拼 / 已含原样 / 尾斜杠 rstrip）

运行：python tests/test_ai_mock.py
"""
import json
import logging
import os
import socket
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, BASE)
sys.stdout.reconfigure(encoding="utf-8", errors="replace")

# mock 全部指向 127.0.0.1，强制绕过系统代理，避免环境变量里的 HTTP_PROXY 干扰
os.environ["NO_PROXY"] = "127.0.0.1,localhost"
os.environ["no_proxy"] = "127.0.0.1,localhost"

from assistant.ai import AIClient, FALLBACK_REPLY, RETRY_TIMES


class LogCapture(logging.Handler):
    """捕获 wxbot 日志（AI-03 无 mock 可计数，借失败 WARNING 条数验证尝试次数）。"""
    def __init__(self):
        super().__init__()
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


class MockHandler(BaseHTTPRequestHandler):
    """OpenAI 兼容 mock：任意路径的 POST 都回 {"choices":[{"message":{"content": ...}}]}。
    server.mock_content 为可编程回复内容；server.mock_calls 记录 请求计数/路径/请求体/鉴权头。"""

    def do_POST(self):
        srv = self.server
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8"))
        except Exception:
            body = None
        srv.mock_calls["count"] += 1
        srv.mock_calls["paths"].append(self.path)
        srv.mock_calls["bodies"].append(body)
        srv.mock_calls["auths"].append(self.headers.get("Authorization", ""))
        payload = json.dumps(
            {"choices": [{"message": {"content": srv.mock_content}}]},
            ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, fmt, *args):  # 静默默认访问日志，保持测试输出干净
        pass


def start_mock(content=""):
    """在 127.0.0.1 随机可用端口起一个 mock 服务（独立实例），返回 (server, port)。"""
    server = ThreadingHTTPServer(("127.0.0.1", 0), MockHandler)
    server.daemon_threads = True
    server.mock_content = content
    server.mock_calls = {"count": 0, "paths": [], "bodies": [], "auths": []}
    threading.Thread(target=server.serve_forever, daemon=True,
                     name=f"mock-ai-{server.server_address[1]}").start()
    return server, server.server_address[1]


def stop_mock(server):
    """测试结束关闭服务（shutdown + server_close）。"""
    server.shutdown()
    server.server_close()


def make_client(base_url, system_prompt="你是一个测试助手。"):
    return AIClient({"base_url": base_url, "api_key": "test-key",
                     "model": "mock-model", "system_prompt": system_prompt})


def dead_port():
    """取一个当前无服务监听的端口（绑定后立即释放）。"""
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def main():
    capture = LogCapture()
    logging.getLogger("wxbot").addHandler(capture)
    logging.getLogger("wxbot").setLevel(logging.INFO)

    # ---- AI-01 成功回复：200 + content="收到" → 原样返回，仅 1 次请求 ----
    server, port = start_mock(content="收到")
    try:
        client = make_client(f"http://127.0.0.1:{port}")
        reply = client.chat([{"role": "user", "content": "上一句"}], "在吗")
        assert reply == "收到", f"AI-01 应原样返回'收到'，实际：{reply!r}"
        calls = server.mock_calls
        assert calls["count"] == 1, f"AI-01 成功时应只请求 1 次，实际 {calls['count']} 次"
        assert calls["auths"][0] == "Bearer test-key", f"AI-01 鉴权头不符：{calls['auths']}"
        body = calls["bodies"][0]
        assert body["model"] == "mock-model", f"AI-01 请求体 model 不符：{body}"
        assert body["messages"][0]["role"] == "system", f"AI-01 请求体应含 system 提示：{body}"
        assert body["messages"][-1] == {"role": "user", "content": "在吗"}, \
            f"AI-01 请求体末条应为本次 user 消息：{body}"
        assert calls["paths"][0] == "/chat/completions", f"AI-01 请求路径不符：{calls['paths']}"
    finally:
        stop_mock(server)

    # ---- AI-02 空回复：200 + content="" → 重试，共 2 次请求 → FALLBACK_REPLY ----
    assert RETRY_TIMES == 1, "设计约定 RETRY_TIMES=1（空回复/失败共尝试 RETRY_TIMES+1 次）"
    server, port = start_mock(content="")
    try:
        capture.lines.clear()
        client = make_client(f"http://127.0.0.1:{port}")
        reply = client.chat([], "在吗")
        assert reply == FALLBACK_REPLY, f"AI-02 空回复应返回兜底话术，实际：{reply!r}"
        assert server.mock_calls["count"] == RETRY_TIMES + 1, \
            f"AI-02 空回复应共请求 {RETRY_TIMES + 1} 次，实际 {server.mock_calls['count']} 次"
        assert any("AI 请求最终失败" in l and "空回复" in l for l in capture.lines), \
            f"AI-02 最终失败应记 ERROR 且原因为空回复：{capture.lines}"
    finally:
        stop_mock(server)

    # ---- AI-03 连接拒绝：端口无服务监听 → 2 次尝试 → FALLBACK_REPLY ----
    port = dead_port()
    capture.lines.clear()
    client = make_client(f"http://127.0.0.1:{port}")
    reply = client.chat([], "在吗")
    assert reply == FALLBACK_REPLY, f"AI-03 连接失败应返回兜底话术，实际：{reply!r}"
    warns = [l for l in capture.lines if "AI 请求失败" in l]
    assert len(warns) == RETRY_TIMES + 1, \
        f"AI-03 应有 {RETRY_TIMES + 1} 次尝试（{RETRY_TIMES + 1} 条 WARNING），实际：{warns}"
    assert any("第 2 次" in l for l in warns), f"AI-03 应重试到第 2 次：{warns}"
    assert any("AI 请求最终失败" in l for l in capture.lines), "AI-03 最终失败应记 ERROR"

    # ---- EP endpoint 拼接：§7.1 三种输入形态 ----
    # 形态1 不带路径 → 自动拼 /chat/completions
    c = make_client("https://api.example.com/v1")
    assert c._endpoint == "https://api.example.com/v1/chat/completions", c._endpoint
    # 形态2 已含 /chat/completions → 原样
    c = make_client("https://api.example.com/v1/chat/completions")
    assert c._endpoint == "https://api.example.com/v1/chat/completions", c._endpoint
    # 形态3 尾斜杠 → rstrip("/") 后拼接
    c = make_client("https://api.example.com/v1/")
    assert c._endpoint == "https://api.example.com/v1/chat/completions", c._endpoint
    # 实际请求路径逐形态复核（每形态独立端口/独立 server，mock 记录真实请求路径）
    for label, tpl, want_path in [
        ("不带路径", "http://127.0.0.1:{p}", "/chat/completions"),
        ("已含路径", "http://127.0.0.1:{p}/v1/chat/completions", "/v1/chat/completions"),
        ("尾斜杠",   "http://127.0.0.1:{p}/v1/", "/v1/chat/completions"),
    ]:
        server, port = start_mock(content="ok")
        try:
            make_client(tpl.format(p=port)).chat([], "ping")
            paths = server.mock_calls["paths"]
            assert paths == [want_path], \
                f"EP 形态[{label}] 实际请求路径应为 {want_path}，实际：{paths}"
        finally:
            stop_mock(server)

    print("AI mock 测试通过 ✓（AI-01~03 + endpoint 用例）")


if __name__ == "__main__":
    main()
