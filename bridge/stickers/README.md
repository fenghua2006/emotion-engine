# QQ 表情包 / 贴图

bridge 支持在文字回复后附带一张本地图片。默认关闭，避免刷屏。

## 1. 素材放哪里

```text
bridge/stickers/
  furina/
    manifest.json          # 从 manifest.example.json 复制后修改
    happy_01.png
    smug_01.gif
    ...
  kokomi/
    ...
```

- 支持 `png` / `jpg` / `jpeg` / `gif` / `webp` / `bmp`。
- 文件名建议用 ASCII，例如 `happy_01.png`，避免 Windows / QQ 编码问题。
- 图片只在本地读取，不会提交到 git（见 `.gitignore`）。

## 2. manifest 格式

把 `furina/manifest.example.json` 复制为 `furina/manifest.json`，按情绪填文件名：

```json
{
  "default": ["default.png"],
  "joy": ["happy_01.png", "happy_02.gif"],
  "sadness": ["sad_01.png"],
  "anger": ["angry_01.png"],
  "fear": ["nervous_01.png"],
  "love": ["love_01.png"],
  "disgust": ["disgust_01.png"],
  "surprise": ["surprise_01.png"],
  "trust": ["smile_01.png"],
  "longing": ["waiting_01.png"],
  "guilt": ["sorry_01.png"]
}
```

bridge 用引擎返回的 `dominant`（主导情绪）选对应数组，再随机取一张。
当前情绪低于阈值或没有匹配素材时，回退到 `default`；都没有就不发图。

## 3. 开启

```bat
set QQ_STICKERS=1
set QQ_STICKER_RATE=0.35
uv run python bridge\qq_bridge.py
```

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `QQ_STICKERS` | 关闭 | `1` 开启 |
| `QQ_STICKER_DIR` | `bridge/stickers` | 素材根目录 |
| `QQ_STICKER_RATE` | `0.35` | 每条回复附图的概率 |
| `QQ_STICKER_MIN_DOMINANT` | `0.45` | 主导情绪低于该值不发 |

想先看效果可以加 `QQ_DRY_RUN=1`，bridge 只打印要发送的 OneBot 消息段。

## 4. 怎么发送

bridge 使用 OneBot v11 的 `image` 消息段，由 NapCat 上传本地文件：

```json
{
  "type": "image",
  "data": {"file": "file:///D:/.../bridge/stickers/furina/happy_01.png"}
}
```

这是最稳的方式：NapCat 和 bridge 在同一台机器上，直接读本地文件即可。
GIF / 动态 WebP 也按图片发送。

`mface`（QQ 商城表情包）需要 `emoji_package_id` / `emoji_id` / `key`，
这些字段通常只能从收到的 `mface` 事件里拿到，而且不同 NapCat 版本支持
不一致；除非你明确拿到了这些 ID，否则优先用 `image`。

## 5. 素材来源与版权

优先用官方渠道：

- 微信表情商店搜索“原神星稚梦旅表情”“原神表情包”，官方系列包含芙宁娜。
- 抖音搜索“原神表情包”，进入官方表情专辑添加。
- 米游社评论区“派蒙的画作”系列。
- HoYoLAB / 原神官方社媒发布的表情图。

其他整理源（B站专栏、萌娘共享、Pixiv、Lofter、GitHub 表情包仓库等）多为
玩家二次整理或同人作品，使用前确认作者授权；不要把这些图片提交到公开仓库，
也不要用于商业用途。官方素材版权归米哈游所有，个人聊天使用即可，别二次分发。

从微信 / QQ 表情商店下载的表情通常不能直接拿到原始 PNG；如果只是想在
NapCat 里发，最实际的办法是保存图片文件到上面的目录，或用 `mface` 的
package/emoji ID（需要抓收到的表情事件）。
