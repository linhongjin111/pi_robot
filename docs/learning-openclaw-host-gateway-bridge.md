# OpenClaw 网关桥接这一版到底解决了什么

## 这次解决的核心问题

在树莓派这套项目里，`openclaw_bridge_node` 不是直接调 HTTP，而是通过 WebSocket 接本地 `OpenClaw Gateway`。

这一步真正难的不是“连上端口”，而是下面这 4 件事同时成立：

- 网关要求设备级鉴权，不能只带普通 token
- 宿主机已经有一个 `openclaw gateway` 服务在跑，容器网关再起就会抢 `18789`
- Gateway 的事件流不是“一问一答一个 runId”这么简单
- `robot-control` 这类技能最终需要落成 `reply_text + actions`，而不是一坨自然语言

所以这次不是单纯修一个 bug，而是把“OpenClaw 在树莓派上的可用接入方式”真正跑通了。

## 设备鉴权为什么是必须的

一开始 Python 客户端只做了普通 `connect`，结果网关直接拒绝，日志里出现的是：

- `device-required`

说明当前版本的 Gateway 要求客户端提供设备身份，而不仅仅是会话 token。

这次补的是一套 Ed25519 设备身份流程：

1. 本地生成或加载设备私钥 / 公钥
2. 用公钥原始字节的 `sha256` 生成 `device_id`
3. 收到 `connect.challenge` 的 `nonce`
4. 按 OpenClaw v3 载荷格式拼接签名字符串
5. 用私钥签名，把 `device.id/publicKey/signature/signedAt/nonce` 一起发回去

这样 Python 客户端才算真正成为一个“被网关承认的设备”。

## 为什么不能同时开宿主机网关和容器网关

这台树莓派上已经装好了宿主机版 `openclaw gateway`，并且 systemd 用户服务已经常驻：

- 监听地址：`127.0.0.1:18789`

如果这时 `docker compose up` 再把容器化网关拉起来，因为也用了 `host network`，它会直接撞同一个端口。

结果就是：

- 容器网关不停重启
- 日志持续报 `another gateway instance is already listening on ws://127.0.0.1:18789`
- 配置文件还会被反复覆盖

所以当前机器的正确工程策略是：

- 默认复用宿主机网关
- compose 里的 `openclaw_gateway` 只保留成可选 profile

## 为什么 skill 软链接看起来在，实际上没生效

之前把项目里的技能目录做成了一个软链接：

```text
~/.openclaw/skills/robot-control -> /home/linalk/pi-voice-terminal/skills/robot-control
```

但 `openclaw skills list` 明确提示：

- `Skipping skill path that resolves outside its configured root.`

也就是说，OpenClaw 会拒绝“跳出技能根目录”的软链接。

所以这次改成了一个显式同步脚本：

- `scripts/sync_openclaw_skill.sh`

它会把项目里的 `skills/robot-control` 复制到：

- `~/.openclaw/skills/robot-control`

这样宿主机网关才能真的把这个技能加载进去。

## Gateway 的事件模型为什么不能按一个 runId 硬匹配

很多人第一次写这类桥接时，会假设：

- `chat.send` 返回一个 `runId`
- 后面的事件都带同一个 `runId`

但这次实测不是这样。

真实情况更接近：

1. `chat.send` 返回一个顶层 `runId`
2. 后面会出现 `chat final`
3. 真正有用的 assistant 输出，可能出现在 `agent:main:<session>` 这个子 session
4. 这个子 session 还可能带另一个 `runId`

所以客户端这次改成了：

- 既接受原始 `session_key`
- 也接受 `*:session_key` 这种 agent 子 session
- 不再死盯一个 `runId`
- 只要同一条 session 链路上有内容，就继续收流

这才符合 OpenClaw 当前真实运行时行为。

## 为什么 assistant 文本还要再做一层 JSON 解析

这个项目的本地执行器不应该直接理解大模型自由文本，它只应该认结构化动作：

```json
{
  "reply_text": "好的，已帮你打开绿色LED。",
  "actions": [
    {
      "name": "set_led",
      "arguments": {
        "on": true,
        "color": "green"
      }
    }
  ]
}
```

但 OpenClaw 在这条技能链路里，不一定真的发出你想要的 `tool_events`。

它更常见的做法是：

- 先读取 `robot-control/SKILL.md`
- 再让 assistant 直接输出一段 JSON

所以桥接层这次补了两种兼容：

- 能从 WebSocket assistant 流里拼回完整文本
- 如果文本里包含 JSON 合约，就进一步解析出 `reply_text + actions`

这一步非常关键，因为它把“看起来像能回答”变成了“本地执行器真的能执行”。

## 为什么要处理 assistant 流式分片重叠

Gateway 发出来的 assistant 内容不是一次性完整文本，而是分片流。

实测里这些分片有时不是单 token，而是带重叠前缀的增量文本。  
如果你直接把每段字符串无脑拼接，就会得到这种脏结果：

- `根据根据 robot-control根据 robot-control 技能...`

所以这次桥接里做了“最长前后缀重叠合并”。

这背后的基础知识点是：

- 流式输出不一定是“纯追加”
- 有些 SDK/网关返回的是“局部扩展片段”
- 这种时候要按 overlap 合并，而不是简单 `current + next`

## 这次机器上已经验证到什么程度

这次不是只做了单元测试，还做了宿主机真实网关联调：

- 设备鉴权通过
- 普通文本回复可以从真实网关拿到
- `robot-control` 技能已被宿主机网关识别为 `ready`
- “打开绿色LED” 这类指令已经能拿到：
  - `reply_text`
  - `actions=[{"name":"set_led","arguments":{"on":true,"color":"green"}}]`

也就是说，语音链路里最关键的“文本进 OpenClaw，结构化动作出 OpenClaw”已经打通。

## 面试时怎么讲

你可以这样说：

“我在树莓派上接 OpenClaw Gateway 时，没有把它当成普通聊天接口，而是按设备接入协议去做。首先补了 Ed25519 设备身份和 challenge 签名，解决 gateway 的 device-required 鉴权；然后根据实际抓到的 WS 事件，把桥接从‘单 runId 一问一答’改成了能兼容 agent 子 session 的流式事件收集；最后为了让本地 GPIO 执行器真正可控，我让 skill 输出收敛到 `reply_text + actions` 的 JSON 合约，并在桥接层做了解析和去重。这样整个系统从 OpenClaw 到本地执行器之间就是结构化闭环，而不是让大模型直接碰硬件。” 
