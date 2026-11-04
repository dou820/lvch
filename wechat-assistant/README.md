# 微信自动回复助手（wechat-assistant）

挂在**个人微信 PC 客户端**上的自动回复机器人：监听指定联系人/群聊的新消息，
关键词规则优先命中直接回复，未命中的交给大模型（任意 OpenAI 兼容接口）生成拟人回复。
群聊里默认被 @ 才回复，带限速、试运行、环境自检与完整日志。

> 完整需求说明见 [docs/需求文档.md](docs/需求文档.md)。

---

## ⚠️ 使用前必读

- 本项目属于**非官方**的微信自动化，通过解密微信本地数据库收消息、UIA 模拟键鼠发消息。
  正常使用风险较低，但**理论上存在账号被限制的可能**——建议先用小号验证，再决定是否挂主号。
- 运行条件：**Windows 10/11（64 位）+ 微信 PC 4.1.12 及以上且保持登录 + 电脑不休眠**。
- 收发的消息会记录在本项目 `data/` 目录，AI 模式下消息文本会发送给你配置的大模型服务商。

## 安装

1. 安装 64 位 Python ≥ 3.9（实测 3.13 可用）；
2. 双击 `install.bat`（或手动执行下面两步）：

```bat
pip install uiautomation pywin32 pyperclip Pillow psutil colorama cryptography imageio-ffmpeg zstandard PyYAML requests
pip install wechatauto-replica --no-deps
```

> 为什么分两步？wechatauto-replica 声明的依赖 `winsdk` 在 Python 3.12/3.13 没有预编译包、
> 源码构建会失败；它只服务于本项目用不到的 OCR 发送路径，跳过即可。

## 配置

编辑 `config.yaml`，至少确认这些：

```yaml
watch:                # 要自动回复谁（微信里显示的昵称/备注/群名）
  - "文件传输助手"      # 先用文件传输助手测试，跑通后再加真实联系人

ai:
  enabled: true
  base_url: "https://open.bigmodel.cn/api/paas/v4"   # 你的 OpenAI 兼容接口地址
  api_key:  "sk-..."                                 # 你的 API Key
  model:    "glm-4-flash"                            # 你的模型名

rules:                # 关键词规则（正则，忽略大小写），命中优先于 AI
  - match: "在吗|在么"
    reply: "在的，请问有什么事？"
```

常用配置速查（全部见 config.yaml 注释）：

| 配置 | 作用 |
|---|---|
| `watch: ["*"]` | 监听所有会话（含新建的），慎用 |
| `group_need_at` | 群聊是否被 @ 才回复（默认 true） |
| `group_reply_at` | 群聊回复时自动 @ 提问者（默认 true） |
| `safety.reply_prefix` | 回复前缀 `[自动回复] `，置空关闭 |
| `safety.cooldown_seconds` | 同一会话回复最小间隔（默认 3 秒） |

## 运行

```bat
python main.py --check       REM ① 环境自检（推荐先跑，5 项检查全绿再继续）
python main.py --dry-run     REM ② 试运行：真实监听+生成回复，但不发送
python main.py               REM ③ 正式运行，Ctrl+C 停止
python main.py --rules-test  REM 规则引擎自测
```

**建议的首次流程**：`--check` 通过后，先用 `--dry-run` 挂着，用另一台手机给
"文件传输助手"发几条消息，看控制台打印的"将回复的内容"是否符合预期；
调整好规则/AI 人设后，去掉 `--dry-run` 正式运行。

## 日志与数据

| 路径 | 内容 |
|---|---|
| `data/logs/assistant.log` | 运行日志（滚动 2MB×3） |
| `data/memory.db` | 每个会话的对话记忆（AI 上下文来源） |
| `data/listener_watermark.json` | 监听水位，重启不重推旧消息 |

完全重置：停止程序后删除整个 `data/` 目录。

## 常见问题

- **`--check` 提示"未找到微信进程"**：先登录微信 PC 客户端（4.1.12+）。
- **AI 报 401/404**：检查 `api_key`、`base_url`（程序会自动拼 `/chat/completions`，
  地址里不要再多写一级路径）和 `model` 名称。
- **微信升级后突然失效**：基础库与微信版本强相关，运行 `--check` 看数据库是否还能解密；
  不能则等待基础库更新或换用备选库。
- **群聊里不回复**：确认群消息里 @ 的昵称和程序识别到的"本人昵称"一致（`--check` 会打印），
  必要时在 config.yaml 手动指定 `my_nick`。
