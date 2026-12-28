# 游戏接口 v1 · NPC 情绪

适合桌面游戏里的对话、任务、交易和离线重逢。每次传入一个事件和上一次的状态，返回十通道数值、动作倾向、表情参数和下一次要用的快照。服务只在本机计算，无需模型训练、数据库、联网或 API 密钥。

## 用 Godot 4 试跑

1. Windows x64 包先完整解压并双击 `Start-Emotion.cmd`，保留控制台窗口。源码版可在项目根目录执行 `python game_server.py`，要求 Python 3.10 或更高。
2. 在 Godot 项目管理器导入 `examples/godot_http/project.godot` 并按 F5。点击送礼、背叛和休息，观察信任和愤怒变化。重置会丢弃演示角色的快照。
3. 正式接入时用游戏自己的 HTTPRequest 节点。示例中的 `main.gd` 只负责请求和界面，可按需参考，不需要安装插件。用 Ctrl+C 关闭测试服务。

Windows 发布时保留整个 `runtime` 目录和其中的 `_internal`。游戏或启动器需要在首次请求前启动 `runtime/EmotionGame.exe`，等健康检查通过再发事件。退出时只关闭本次启动的进程。手动启动或游戏内自动启动任选一种，避免重复占用端口。通过 `--port 8766` 可以切换服务端口，调用方也要同步修改。

## 本机 HTTP 接口

- 健康检查用 `GET http://127.0.0.1:8765/health`，正常时返回 `{"ok":true,"version":1}`。
- 交互用 `POST http://127.0.0.1:8765/v1/step`，请求头为 `Content-Type: application/json`，UTF-8 请求体上限为 64 KiB。
- 成功时直接返回 JSON 对象，HTTP 状态码为 200。出错时返回非 200 和 `{"error":"..."}`。遇到超时或错误应保留旧快照，重试同一请求。旧存档无效时需明确提示玩家。

首次请求示例

```json
{
  "event": "gift",
  "elapsed_seconds": 60,
  "personality": {"extraversion": 0.15, "neuroticism": 0.75}
}
```

下一次请求需将上次响应的 `snapshot` **字符串原样**放回请求。不要解析后再拼接，游戏引擎处理 JSON 数字时可能损失精度。

```gdscript
var payload := {"event": "betrayal", "elapsed_seconds": 60, "snapshot": last_snapshot}
var err := $HTTPRequest.request("http://127.0.0.1:8765/v1/step",
    ["Content-Type: application/json"], HTTPClient.METHOD_POST, JSON.stringify(payload))
```

完整回调和错误处理见 `examples/godot_http/main.gd`。同一个 NPC 应串行结算，用该 NPC 的 ID 在游戏内保存快照。收到成功响应后再覆盖它。不同 NPC 各自保存一份，读取旧快照就能恢复旧剧情或分叉。服务重启不影响已经存入游戏存档的快照。

## 直接导入 Python

将 `emotion_game-v1.zip` 解压，把整个 `emotion_game` 文件夹复制到 Python 项目中。直接导入不需要运行服务。在引擎源码根目录开发时，用 `from game_api import step` 代替下方首行。

```python
from emotion_game import step

npc = step({"event": "gift", "trust": 0.35, "elapsed_seconds": 60})
save_slot = npc["snapshot"]
hurt = step({"event": "betrayal", "snapshot": save_slot, "elapsed_seconds": 20})
print(hurt["dominant"], hurt["action"], hurt["raw"]["trust"])
rested = step({"event": "idle", "snapshot": hurt["snapshot"], "elapsed_seconds": 3600})
restored = step({"event": "state", "snapshot": save_slot})
assert restored == npc
```

函数使用与 HTTP 相同的字典，输入错误抛出 `ValueError`。独立包也可用 `python -m emotion_game` 启动 HTTP 服务。

## 输入约定

每次只选 `event`、`text`、`appraisal` 之一。首先推荐用明确的游戏事件，方便平衡和回放。

| 输入 | 用法 |
| --- | --- |
| `event` | `gift` 送礼、`praise` 称赞、`help` 帮助、`insult` 侮辱、`betrayal` 背叛、`apology` 道歉、`loss` 失去、`mistake` NPC 自己犯错 |
| `event: state` | 只读当前状态或新建 NPC，不推进时间 |
| `event: idle` | 在线空闲，按每 600 游戏秒结算一次。零头保留在快照，到下一个事件或满 600 秒时结算 |
| `event: away` | 离线重逢，调用核心的离线逻辑，包括思念增长。传入 60 秒到 365 天的间隔 |
| `text` | 1 至 2048 字符的对话，走本地 JEV 规则。无信号时只结算经过的时间。复杂反讽可能被误读 |
| `appraisal` | 自定义六维评估。必须提供大于 0 且不超过 1 的 `goal_relevance`。其余字段见下例 |

```json
{
  "appraisal": {
    "goal_relevance": 0.9,
    "goal_conduciveness": -0.7,
    "expectedness": 0.2,
    "coping_potential": 0.4,
    "other_agency": 0.9,
    "social_evaluation": -0.6
  }
}
```

效价 `goal_conduciveness` 和社会评价 `social_evaluation` 范围为 −1 至 1，默认均为 0。预期和应对能力默认 0.5，他人归因默认 0，这三项范围为 0 至 1。

| 可选参数 | 说明 |
| --- | --- |
| `personality` | 仅新建。openness、conscientiousness、extraversion、agreeableness、neuroticism 各为 0 至 1，缺省为 0.5 |
| `trust`、`love` | 仅新建。初始信任为 0 至 1，依恋为 0 至 2。不传时取人格基线 |
| `elapsed_seconds` | 自上次请求以来的游戏秒数，默认 0，在线单次最多 86400。每次只传新增间隔，暂停时无需请求 |
| `intensity` | 互动强度为 0 至 1，默认 1。同时缩放相关度、效价、社会评价。0 只结算时间。正面事件计数等离散规则仍按次触发，输出不会线性缩放 |
| `boundary_violation` | 互动是否越界，布尔值，默认 false。由游戏决定 |
| `snapshot` | 继续已有 NPC 时必传。首次创建时省略这个字段，不传空字符串或 null |

## 用返回值控制游戏

| 字段 | 用途 |
| --- | --- |
| `dominant` | 台词或表情标签。joy、sadness、anger、fear、surprise、longing、guilt 或 neutral |
| `action` | 接近 approach、回避 withdraw 或停留 still。建议作为行为树条件之一 |
| `zone` | 稳定 regulated、高唤醒 hyper、低唤醒 hypo。优先按区间选择特殊反应 |
| `raw`、`felt` | 十通道原始值及感知压缩值。部分通道可能超过 1，显示进度条时自行映射 |
| `expression` | 眉、嘴、眼、脸红、视线、头部倾斜六个参数，已限制在 −1 至 1 |
| `atmosphere`、`tolerance`、`scars` | 氛围为 −1 放松至 +1 紧张，耐受窗和当前伤疤可用于剧情条件 |
| `version`、`snapshot` | v1 版本号和下一次使用的快照 |

建议在互动、回合或场景切换时请求，渲染帧直接使用最近一次响应。一次主动事件对应一次决策，多次提交同一事件并传入更新后的快照会重复触发。

## 适用范围

基础版沿用原引擎，保留人格、十通道、氛围、伤疤、耐受窗和离线结算。各次请求之间不保存旧对话、长期记忆和 Saga 拉力，不生成台词，不调用大模型。事件数值是初始预设，需按游戏节奏试玩调整。

HTTP 服务只监听本机，适合单机桌面游戏。快照由游戏持有，允许读档回退，不能作为多人竞技的可信裁决。Windows 运行包仅针对 x64 桌面，移动端和网页端需要另行部署。

## 从源码验证和构建

```text
python -m unittest test_game_api test_game_server
python scripts/build_game_package.py dist/emotion_game-v1.zip
python -m PyInstaller --onedir --noupx --name EmotionGame game_server.py
```

打包脚本只创建新的 ZIP。最后一条需要单独安装 PyInstaller，在目标平台上执行。将生成的 EmotionGame 目录命名为 runtime，与启动脚本放在同一目录。
