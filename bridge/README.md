# QQ 演示桥（NapCat / OneBot v11）

把 QQ 消息接到本地情绪引擎，并把角色台词发回 QQ。只使用 Python 标准库。

```text
QQ  <->  NapCatQQ  <->  bridge/qq_bridge.py  <->  dashboard/server.py
              :3000            :9021                     :9020
```

- 群聊：走多角色场景 `POST /api/scene/turn`，默认 **只有被 @ 时** 才回应。
- 私聊：走单角色 `POST /api/event`。
- 群 ID 映射为 `world_id = qqgroup_<群号>`，角色之间的有向关系会持久化。
- 消息按 `message_id` 去重；所有引擎调用串行执行，避免并发抢锁。

## 一、NapCat 网络配置

在 NapCat WebUI（`http://127.0.0.1:6099`）的「网络配置」中确认两项：

| 类型 | 配置 |
| --- | --- |
| HTTP 服务端 | `127.0.0.1:3000`，启用，记下 Token |
| HTTP 客户端 | `http://127.0.0.1:9021/onebot`，启用，同一个 Token |

HTTP 服务端用于 bridge 调用 `send_group_msg` / `send_private_msg`；
HTTP 客户端用于 NapCat 把 QQ 事件推给 bridge。两者缺一不可。

NapCat 的 HTTP 客户端使用 HMAC-SHA1 鉴权：
`x-signature: sha1=HMAC-SHA1(key=token, msg=body)`，
`qq_bridge.py` 已按这个规则校验，并兼容 chunked 请求体。

## 二、启动

先启动情绪引擎：

```bat
cd C:\Users\Administrator\Desktop\emotion-engine
uv run python dashboard\server.py --char furina --port 9020
```

再启动 bridge（Token 换成 NapCat 里配置的那个）：

```bat
cd C:\Users\Administrator\Desktop\emotion-engine
set ONEBOT_TOKEN=你的Token
uv run python bridge\qq_bridge.py
```

PowerShell：

```powershell
cd C:\Users\Administrator\Desktop\emotion-engine
$env:ONEBOT_TOKEN="你的Token"
uv run python bridge\qq_bridge.py
```

看到下面两行即启动成功：

```text
QQ bridge listening on http://127.0.0.1:9021/onebot
engine=... onebot=... dry_run=False trigger=at actors=furina,kokomi,columbina
```

## 三、测试

1. 私聊机器人 QQ，发一句话；机器人用当前角色（`--char`）回应。
2. 在群里 `@机器人 今天有点累`；场景中的三个角色依次回应。
3. 打开 `http://127.0.0.1:9020/scene` 可以同时观察三个角色的情绪和关系变化。

调试时不想真的发到 QQ，可以加 `QQ_DRY_RUN=1`，bridge 只打印要发送的内容。

## 四、可选：启用 LLM 台词

不设置 Key 时使用本地模板，完全离线、确定性可复现。
设置 Key 后，群聊的三个角色会分别调用 LLM，只替换台词，情绪计算仍由引擎完成：

```bat
set DEEPSEEK_API_KEY=sk-...
uv run python bridge\qq_bridge.py
```

也可以只在 `http://127.0.0.1:9020/scene` 的 LLM 面板里填 Key。私聊在
bridge 没有 `DEEPSEEK_API_KEY` 时会自动复用这份 `/scene` 配置，所以一份 Key
可以同时覆盖私聊和群聊。Key 会由引擎保存到本地
（`%LOCALAPPDATA%\emotion-engine\llm_config.json`，Windows DPAPI 加密），
重启引擎后自动恢复，不需要重新填写；bridge 的 `DEEPSEEK_API_KEY` 仍然可用，
并且优先于本地保存的 Key。

可调：

| 变量 | 默认 |
| --- | --- |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com/v1` |
| `DEEPSEEK_MODEL` | `deepseek-chat` |
| `QQ_SCENE_ACTORS` | `furina,kokomi,columbina` |
| `QQ_REPLY_DELAY` | `0.6` 秒 |
| `QQ_GROUP_TRIGGER` | `at`（可选 `prefix` / `all`） |
| `QQ_GROUP_PREFIX` | `小情绪`（`prefix` 模式使用） |

注意：三个角色就是三次 LLM 调用，延迟和费用都会上升。

## 五、回复拆条与主动提问

默认开启：bridge 会去掉回复末尾的“。”，再按句号和逗号拆成最多 3 条短消息，
每条之间停 `QQ_CHUNK_DELAY` 秒，模拟真人连发。群聊默认不拆，避免三个角色
同时刷屏。

| 变量 | 默认 |
| --- | --- |
| `QQ_SPLIT_REPLY` | 开启；`0` 关闭私聊拆条 |
| `QQ_SPLIT_GROUP` | 关闭；`1` 开启群聊拆条 |
| `QQ_MAX_CHUNKS` | `3` |
| `QQ_CHUNK_DELAY` | `0.45` 秒 |

LLM prompt 侧还有一条：当主导情绪非 neutral 且最强通道 ≥ 0.45 时，角色会
被允许在最后主动问一个具体的好奇问题。阈值在 `expression.py` 的
`LLM_INITIATIVE_INTENSITY`。

## 六、图片 / 表情包识别

默认开启。bridge 会把 OneBot `image` / `mface` 段里的 `url`、`file`
（含 `file://`、`base64://`）读出来，超过 8 MiB 的图片跳过；然后调用
引擎的 `/api/vision`，用视觉模型生成一段中文描述，再以
`[图片：...]` 或 `[表情包：...]` 的形式拼进用户文本。

情绪计算仍然只看文本：描述进入 JEV / `event_appraisal`，再由引擎决定
情绪变化；LLM 只负责把反应说出来。也就是说，识图不会改变 `tick()`，
也不会让图片直接写进记忆或人格。

```text
QQ 图片 / 表情包
  -> bridge 下载并转 data URL
  -> POST /api/vision
  -> DeepSeek 视觉模型
  -> [表情包：画面描述]
  -> 情绪引擎 / LLM 台词
```

| 变量 | 默认 |
| --- | --- |
| `QQ_VISION` | 开启；`0` 关闭识图 |
| `DEEPSEEK_VISION_MODEL` | `deepseek-flash` |
| `QQ_VISION_MAX_BYTES` | `8388608`（8 MiB） |
| `QQ_VISION_MAX_IMAGES` | `2` |
| `QQ_VISION_TIMEOUT` | `45` 秒 |

说明：

- 当前 DeepSeek 图像输入由 `deepseek-flash` 支持；`deepseek-chat` /
  `deepseek-v4-pro` 是纯文本模型，不要拿它们做视觉调用。
- 使用和台词相同的 API Key。Key 来自 bridge 的 `DEEPSEEK_API_KEY`
  或仪表盘保存的本地配置；存储在服务端，不会出现在 bridge 日志或 API
  响应里。
- 识别失败（没 Key、图片过大、格式不支持、视觉接口报错）时自动退回
  `[图片]` / `[表情包]`，聊天不会中断。
- QQ 商城表情（`mface`）有时只有 `summary` 没有图片文件，这时只把
  summary 当作表情描述，不调用视觉模型。
- 识图会产生额外 API 费用，且图片会发给模型服务商；介意的话设
  `QQ_VISION=0`。

## 七、可选：表情包 / 贴图

默认关闭。开启后，bridge 会按引擎返回的主导情绪（`dominant`）在本地素材里
随机选一张，跟文字放在同一条消息里发送。

1. 把图片放进 `bridge/stickers/furina/`（支持 png / jpg / gif / webp）。
2. 把 `manifest.example.json` 复制成 `manifest.json`，填文件名：

```json
{
  "default": ["default.png"],
  "joy": ["happy_01.png"],
  "anger": ["angry_01.png"]
}
```

3. 启动：

```bat
set QQ_STICKERS=1
set QQ_STICKER_RATE=0.35
uv run python bridge\qq_bridge.py
```

| 变量 | 默认 |
| --- | --- |
| `QQ_STICKERS` | 关闭；`1` 开启 |
| `QQ_STICKER_DIR` | `bridge/stickers` |
| `QQ_STICKER_RATE` | `0.35` |
| `QQ_STICKER_MIN_DOMINANT` | `0.45` |

发送用的是 OneBot `image` 消息段，NapCat 直接读取本地文件：

```json
{"type": "image", "data": {"file": "file:///D:/.../furina/happy_01.png"}}
```

`mface`（QQ 商城表情包）需要 `emoji_package_id` / `emoji_id` / `key`，
通常只能从收到的 `mface` 事件里拿，而且不同 NapCat 版本支持不一致；
优先用本地图片 `image`。

素材来源：微信表情商店搜“原神星稚梦旅表情”“原神表情包”，抖音搜
“原神表情包”，米游社“派蒙的画作”，以及 HoYoLAB / 官方社媒。B站、萌娘、
Pixiv 等多为玩家整理或同人作品，使用前确认授权；官方素材版权归米哈游，
只做个人聊天使用，不要提交到公开仓库。详见 [`stickers/README.md`](stickers/README.md)。

## 八、可选：私聊主动联系

默认关闭。开启后，bridge 会按固定间隔向引擎询问“现在要不要主动找用户”，
只有调度器判定到点才发一条私聊；群聊不会主动开口。

```bat
set QQ_PROACTIVE=1
set QQ_PROACTIVE_TARGET=你的QQ号
uv run python bridge\qq_bridge.py
```

启动日志会多一行：

```text
proactive=on target=2841642 interval=60s min_silence=600s threshold=0.30
```

| 变量 | 默认 |
| --- | --- |
| `QQ_PROACTIVE` | 关闭；`1` / `true` / `yes` / `on` 开启 |
| `QQ_PROACTIVE_TARGET` | 必填，接收主动消息的 QQ 号（只接受数字） |
| `QQ_PROACTIVE_INTERVAL` | `60` 秒，检查间隔（10–3600） |
| `QQ_PROACTIVE_MIN_SILENCE` | `600` 秒，距上次活动的最小静默 |
| `QQ_PROACTIVE_SILENCE_WINDOW` | `10800` 秒，静默计分的封顶窗口 |
| `QQ_PROACTIVE_THRESHOLD` | `0.30`，主动意愿阈值 |
| `QQ_PROACTIVE_COOLDOWN` | `1800` 秒，两次主动之间至少间隔 |
| `QQ_PROACTIVE_MAX_PER_DAY` | `2` |
| `QQ_PROACTIVE_MAX_UNANSWERED` | `2` |
| `QQ_PROACTIVE_QUIET_START` / `QQ_PROACTIVE_QUIET_END` | `23` / `7` |

行为：

- 用户发来的每条私聊都会通过 `/api/event` 刷新静默计时，并清空“未回复”计数；
- 主动消息发送后会留下 `pending`，用户不回复会持续压低意愿，避免连发；
- 台词由引擎按当前情绪生成（悲伤高时更依赖、思念高时更直接），不额外
  `tick()`，也不写记忆 / 人格 / 关系；LLM 不参与这条短句；
- 定时检查是一个 `{"__proactive": true}` 任务，进入 bridge 现有的单线程
  队列，不会和消息处理并发；
- 未知 / 非数字 `QQ_PROACTIVE_TARGET` 会被拒绝，只走 `send_private`，不会发群。

已知限制：调度状态在引擎进程内，重启后冷却、当日计数、未回复计数归零；
引擎先 `mark_contact`、bridge 再调用 OneBot，如果 QQ 实际发送失败，当天计数
仍会被消耗。v0 接受这个偏差。

## 九、排错

**发了消息没反应**

1. 看 bridge 窗口有没有 `private ... -> ...` 或 `group ... -> ...` 日志。
2. 群聊必须 @ 机器人；或者把 `QQ_GROUP_TRIGGER` 改成 `all`（不推荐）。
3. 检查 NapCat 的 HTTP 客户端是否启用、URL 是否是 `http://127.0.0.1:9021/onebot`。
4. 检查两边的 Token 是否一致；签名不匹配会返回 401，日志里不会出现消息。

**机器人回复了但内容很模板化**

这是本地模板路径的正常表现。设置 `DEEPSEEK_API_KEY` 后，台词由 LLM 生成，
情绪状态和关系变化仍由情绪引擎决定。

**切换群之后场景像重置了**

`/api/scene` 同一时间只维护一个活动场景。bridge 切换 `world_id` 时会重建场景；
角色之间的有向关系保存在 `dashboard/_social_relationships.db`，不会丢。

## 十、已知边界

- 私聊 `/api/event` 使用引擎启动时的 `--user-id`。多个 QQ 用户私聊同一个引擎会共享
  同一份用户记忆。正式多用户演示应做到「一个用户一个引擎实例」，或给 `/api/event`
  增加可选 `user_id` 并同时改造记忆读取路径。
- 群聊场景是单活动的；多个群同时聊天会互相切换场景。
- NapCat 是非官方协议端，有账号风控风险；请使用小号，不要公开暴露 3000/6099 端口。
- 本目录不包含任何 API Key 或 OneBot Token。
