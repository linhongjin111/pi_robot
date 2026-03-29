# Pi Voice Terminal 架构设计与优化方案

## 1. 文档目标

这份文档定义 `pi-voice-terminal` 的目标架构，用来指导后续重构、扩展外设、接入更多 LLM provider，以及在树莓派和 ESP32 等不同硬件形态之间复用能力。

这份方案的核心结论只有一句话：

- 不走“OpenClaw 驱动一切”
- 不走“ROS2 节点化一切”
- 采用“本地实时控制核 + LLM Router + Tool Hub + Board/Adapter + 可选远程协议层”

## 2. 设计目标

- 目标设备：`Raspberry Pi 4 + Raspberry Pi OS 64-bit`
- 目标形态：稳定、可扩展、可观测的端侧语音交互终端
- 目标体验：控制类动作优先低延迟，普通问答可流式返回，复杂任务可接入远程 agent
- 部署方式：`Docker Compose + ROS2`
- 云端依赖：可插拔 `LLM provider`
- 安全约束：LLM 只能调用受控工具，不能直接访问 GPIO、shell、串口、摄像头等底层资源
- 演进目标：未来可以平滑接入 `ESP32`、`USB` 外设、`I2C` 传感器、摄像头、远程服务设备

## 3. 总体设计思路

当前项目已经具备这些基础：

- `Audio Frontend` 相关能力已经出现，见 `audio_frontend.py`、`live_asr.py`
- `state_machine.py` 已经开始承担会话状态管理
- `mcp.py`、`skills.py` 已经具备工具层雏形
- `voice_terminal_node` 仍然是一个偏胖的统一编排节点

问题不在于这些能力不存在，而在于它们仍然有较多逻辑耦合在一个热路径里：

- 音频采集、状态机、LLM 调用、工具映射、外设执行、TTS 播放混在一起
- 远程协议细节容易渗透到主业务流程
- 接新外设时，容易直接改 `voice_terminal_node`
- 当前功能能跑，但不适合长期扩展

因此目标架构要做的是：

- 把实时热路径和复杂远程编排拆开
- 把“模型决策”和“硬件执行”拆开
- 把“协议适配”和“业务状态机”拆开
- 把“通用能力”与“板级实现”拆开
- 用统一 `Capability Registry` 生成 `function tools` 和 `MCP tools`

这套思路与 `xiaozhi-esp32` 的设计是一致的，只是落地形态不同：

- `Application` 对应这里的 `Session Orchestrator`
- `Protocol` 对应这里的 `Protocol Connectors`
- `McpServer` 对应这里的 `Tool Hub`
- `Board` 对应这里的 `Board Profiles`
- `AudioService` 对应这里的 `Audio Frontend`

## 4. 目标架构分层

```text
Mic / Speaker / Camera / Sensors
    |
    v
Audio Frontend
    |
    v
Session Orchestrator
    |-------------------------------> Local Intent Fast Path
    |                                         |
    |                                         v
    |                                   Tool Hub
    |                                         |
    |                                         v
    |                               Board Profiles + Device Adapters
    |
    +-------------------------------> LLM Router
                                              |
                                              v
                                     Protocol Connectors
                                              |
                                              v
                                   provider / OpenClaw / MCP / MQTT
                                              |
                                              v
                                           Tool Hub
                                              |
                                              v
                               Board Profiles + Device Adapters

Cross-Cutting:
- ROS2 Event Bus
- Metrics / Logging / Tracing
- Timeout / Retry / Circuit Breaker / Fallback
- Permission / Validation / Audit
```

## 5. 每层职责

### 5.1 Audio Frontend

职责：

- 负责 `wake word / VAD / barge-in / audio capture / playback coordination`
- 维护音频输入输出的实时性
- 负责本地端点检测、前置降噪、回声抑制协同
- 负责流式 ASR 输入和流式 TTS 播放的时序控制

边界：

- 不负责 LLM 路由
- 不负责工具执行
- 不负责 GPIO、I2C 等硬件控制逻辑

输入：

- 麦克风 PCM
- 播放状态
- 会话控制信号，如 `interrupt`、`start capture`

输出：

- `wake event`
- `partial/final ASR text`
- `endpoint event`
- `playback state`

设计原则：

- `Audio Frontend` 必须保持轻和稳，优先追求确定性
- 对实时性有要求的逻辑尽量本地完成，不依赖远程 agent

### 5.2 Session Orchestrator

职责：

- 作为整套系统的主状态机和会话编排核心
- 管理 `IDLE / LISTENING / THINKING / EXECUTING / SPEAKING / INTERRUPTED` 等状态
- 管理会话生命周期、超时、follow-up、打断恢复
- 根据请求类型决定走快路径、常规 LLM 路径还是复杂远程路径

边界：

- 不直接调用具体 provider SDK
- 不直接访问 GPIO 或串口
- 不嵌入协议细节

输入：

- `wake event`
- `partial/final ASR`
- 工具执行结果
- 播放结束事件
- provider/agent 返回结果

输出：

- 路由决策
- 会话状态变化
- 对 `LLM Router` 或 `Tool Hub` 的调用请求

设计原则：

- 任何失败都必须回到可恢复状态
- 任何远程调用都不能阻塞主循环
- 所有长耗时任务都必须有超时、取消和降级路径

### 5.3 Local Intent Fast Path

职责：

- 处理高频、确定性、低风险、低延迟的本地指令
- 例如：开灯、关灯、调音量、查询本机状态、简单舵机动作
- 作为网络异常和 LLM 超时情况下的兜底控制通道

适合放进快路径的能力：

- 有明确关键词或简短意图
- 参数空间小
- 输出确定
- 不需要复杂推理

不适合放进快路径的能力：

- 多轮复杂规划
- 大量上下文理解
- 跨设备协同推理
- 需要外部知识或联网搜索

设计原则：

- 快路径不是另一个 mini LLM
- 快路径应该尽量规则化、表驱动、可测试
- 快路径命中后直接进入 `Tool Hub`，不再经过重型 agent

### 5.4 LLM Router

职责：

- 统一管理不同 `provider` 的调用
- 统一处理 `function calling / tool calling`
- 负责 `timeout / retry / circuit breaker / fallback / provider selection`
- 将自然语言请求转换成受控能力调用请求

典型能力：

- `OpenAI-compatible HTTP` provider
- 远程 `agent` provider
- 可选 `OpenClaw` 交互通道
- 后续可接本地小模型或混合推理策略

边界：

- 不直接执行硬件动作
- 不负责设备协议实现
- 不负责板级差异

设计原则：

- `LLM Router` 只做决策，不做硬件
- 路由层必须屏蔽 provider 差异
- 所有 provider 结果最终都收敛到统一动作结构

### 5.5 Protocol Connectors

职责：

- 抽象远程协议和连接管理
- 封装 `HTTP / WebSocket / MQTT / Serial RPC / MCP transport`
- 管理握手、鉴权、会话复用、流式收包、错误转换

为什么要独立一层：

- 避免 `Session Orchestrator` 被 `OpenClaw`、`WebSocket`、`MQTT` 等协议细节污染
- 避免更换 provider 或 agent 协议时影响主业务状态机

当前和未来可以支持的连接器：

- `OpenAI-compatible HTTP Connector`
- `OpenClaw WebSocket Connector`
- `MCP Connector`
- `MQTT Connector`
- `Serial / USB RPC Connector`

设计原则：

- 协议层只关心“怎么连、怎么发、怎么收”
- 协议层不关心“这个请求最终要不要开灯”

### 5.6 Tool Hub + Capability Registry

职责：

- 作为系统唯一的能力注册中心
- 同时导出 `function tools` 和 `MCP tools`
- 对工具进行参数校验、权限控制、超时控制、幂等控制、审计记录
- 根据能力定义把请求调度到具体 `Board Profile` 或 `Device Adapter`

这是整套设计里最重要的一层，因为它定义了统一能力模型。

推荐能力定义至少包含这些字段：

- `name`
- `description`
- `input_schema`
- `execution_mode`
- `timeout_ms`
- `idempotent`
- `permission_scope`
- `adapter`
- `board_constraints`

推荐统一能力结构示例：

```json
{
  "name": "set_led",
  "description": "Set RGB LED state",
  "input_schema": {
    "type": "object",
    "properties": {
      "on": { "type": "boolean" },
      "color": { "type": "string", "enum": ["red", "green", "blue"] }
    },
    "required": ["on"]
  },
  "execution_mode": "local_sync",
  "timeout_ms": 800,
  "idempotent": true,
  "permission_scope": "device.actuator.basic",
  "adapter": "gpio",
  "board_constraints": ["rpi4_voice_hat", "esp32_companion"]
}
```

设计原则：

- `Capability Registry` 必须是单一事实来源
- `function tools` 和 `MCP tools` 不能各自维护一套 schema
- 所有工具执行都必须先经过 `Tool Hub`

### 5.7 Board Profiles + Device Adapters

这部分要分成两层理解。

`Board Profile` 负责：

- 描述板子和接线方案
- 说明某个能力在这块板子上应该落到哪个 adapter
- 提供板级初始化、资源映射、设备发现

`Device Adapter` 负责：

- 真正与底层硬件或外部设备通信
- 实现 GPIO、I2C、串口、USB、摄像头、HTTP 设备等访问逻辑

推荐 adapters：

- `gpio adapter`
- `i2c adapter`
- `serial adapter`
- `usb adapter`
- `http adapter`
- `camera adapter`
- 后续可扩展 `bluetooth adapter`、`zigbee adapter`

为什么要拆 `Board Profile`：

- 同一个 `set_led`，在不同板子上的实现可能完全不同
- 同一个摄像头能力，树莓派可能走本地 CSI，ESP32 可能走远程抓图接口
- 如果没有 `Board Profile`，上层会被大量硬件分支污染

设计原则：

- 上层永远调用“能力”
- 下层再决定“这块板子怎么实现这个能力”

## 6. ROS2 在这套架构里的位置

`ROS2` 继续保留，但角色要收敛。

适合由 ROS2 承担的职责：

- 事件总线
- 生命周期管理
- 跨节点观测与调试
- 指标采集与状态广播
- 兼容旧节点和调试工具

不适合让 ROS2 承担的职责：

- 每个外设都拆成单独节点
- 把所有工具调用都变成多跳 topic 链路
- 让 provider 协议细节污染 ROS2 业务消息

结论：

- `Pi` 端继续使用 ROS2，作为系统控制面和观测面
- 但默认热路径尽量减少无意义的 ROS hop
- `ESP32` 端不需要上 ROS2，保持轻量 `Application + Protocol + McpServer + Board` 模式即可

## 7. 三条运行路径

### 7.1 快路径

适用于：

- 高频控制类动作
- 明确本地指令
- 网络异常时的兜底能力

链路：

```text
Wake / VAD
 -> ASR partial/final
 -> Session Orchestrator
 -> Local Intent Fast Path
 -> Tool Hub
 -> Board Profile
 -> Device Adapter
 -> TTS / short confirmation
```

特点：

- 低延迟
- 不依赖远程 agent
- 适合做家电型交互

### 7.2 常规路径

适用于：

- 日常问答
- 普通工具调用
- 单轮或轻量多轮任务

链路：

```text
Wake / VAD
 -> ASR
 -> Session Orchestrator
 -> LLM Router
 -> function calling
 -> Tool Hub
 -> Board Profile / Device Adapter
 -> stream TTS
```

特点：

- 是默认主路径
- 优先用 provider 原生 `function calling`
- 比走远程 agent 更轻

### 7.3 慢路径

适用于：

- 多步规划
- 跨设备复杂任务
- 远程 agent 协作
- 调试或统一 MCP 集成

链路：

```text
Session Orchestrator
 -> LLM Router
 -> Protocol Connector
 -> OpenClaw / MCP / MQTT / remote agent
 -> Tool Hub
 -> Board Profile / Device Adapter
```

特点：

- 能力最强
- 延迟最高
- 不应作为默认控制热路径

## 8. 高可用与可靠性设计

### 8.1 基本原则

- 本地高频能力优先本地处理
- 所有远程依赖都必须可超时、可取消、可降级
- 工具执行必须有白名单和参数校验
- 会话状态必须可恢复
- 长链路必须全程可观测

### 8.2 超时和熔断

建议至少配置这些控制项：

- `ASR timeout`
- `provider timeout`
- `tool timeout`
- `playback interrupt timeout`
- `remote connector reconnect backoff`
- `provider circuit breaker threshold`

建议行为：

- 单次 provider 超时后快速失败，不阻塞主状态机
- 连续 provider 失败后触发熔断，短时间内改走本地兜底
- 某个 adapter 连续异常时，标记设备不可用并返回降级话术

### 8.3 降级策略

建议分三层降级：

- 第一层：远程 LLM 失败，降级到本地快路径能力
- 第二层：TTS 失败，降级到蜂鸣或短语音缓存
- 第三层：某个外设失败，返回解释性确认，但不让整个会话崩掉

### 8.4 幂等和重试

工具应按类型区分是否允许自动重试：

- 查询类工具可重试
- 显式开关类工具可有限重试
- 非幂等动作类工具默认不自动重试

### 8.5 观测性

必须统一记录这些信息：

- `session_id`
- `route_type`
- `provider`
- `tool_name`
- `adapter`
- `board_profile`
- `latency_ms`
- `error_code`
- `fallback_reason`

至少采集这些指标：

- `wake_to_asr_ms`
- `asr_latency_ms`
- `router_latency_ms`
- `tool_latency_ms`
- `tts_first_byte_ms`
- `end_to_end_ms`
- `interrupt_success_rate`
- `provider_error_rate`

## 9. 新功能和新外设的接入方法

### 9.1 新增一个本地外设能力

推荐步骤：

1. 在 `Capability Registry` 中定义能力 schema
2. 选择或新增对应 `Device Adapter`
3. 在 `Board Profile` 中声明这块板子如何实现该能力
4. 在 `Tool Hub` 注册该能力
5. 决定是否导出为 `function tool`、`MCP tool` 或两者都导出
6. 为快路径增加意图规则或让 LLM Router 自动可调
7. 增加单元测试和集成测试

示例：

- 要接一个 `I2C` 温湿度传感器
- 新建 `read_temperature` 能力
- 由 `i2c adapter` 实现实际读数
- 在 `rpi4_voice_hat` board profile 中声明总线地址和初始化参数
- 让 `Tool Hub` 对外导出
- 快路径可支持“现在温度多少”

### 9.2 新增一个远程设备或服务型能力

适用于：

- HTTP 摄像头
- 网络插座
- 远程 ESP32 companion
- 第三方家庭自动化服务

推荐步骤：

1. 先定义能力，不先绑定协议
2. 用 `http adapter` 或 `protocol connector` 实现访问
3. 在 `Board Profile` 或设备清单中声明目标设备实例
4. 在 `Tool Hub` 中统一暴露

原则：

- 上层依然只看 `capability`
- 不让业务层直接写某个 HTTP 接口地址

### 9.3 新增一个模型或 provider

推荐步骤：

1. 在 `LLM Router` 新增 provider adapter
2. 统一转换成标准回复格式和标准工具调用格式
3. 补超时、重试、熔断配置
4. 配置路由策略，如“默认问答走 A，复杂任务走 B”

原则：

- provider 是可替换基础设施，不应影响 `Tool Hub` 和 `Board` 层

### 9.4 新增一种协议

适用于：

- `OpenClaw WS`
- `MQTT`
- `USB serial RPC`
- 远程 `MCP`

推荐步骤：

1. 在 `Protocol Connectors` 新增一个 connector
2. 统一映射到标准消息模型
3. 把错误、超时、鉴权统一转成框架内错误语义
4. 保证 `Session Orchestrator` 不需要知道协议细节

## 10. 推荐目录演进

结合当前仓库，建议逐步演进到类似结构：

```text
ros2_ws/src/pi_voice_terminal/pi_voice_terminal/
├─ core/
│  ├─ audio_frontend.py
│  ├─ session_orchestrator.py
│  ├─ state_machine.py
│  ├─ local_intent.py
│  ├─ llm_router.py
│  ├─ tool_hub.py
│  ├─ capability_registry.py
│  ├─ contracts.py
│  └─ topics.py
├─ protocols/
│  ├─ openai_http.py
│  ├─ openclaw_ws.py
│  ├─ mcp_connector.py
│  └─ mqtt_connector.py
├─ adapters/
│  ├─ gpio_adapter.py
│  ├─ i2c_adapter.py
│  ├─ serial_adapter.py
│  ├─ usb_adapter.py
│  ├─ http_adapter.py
│  └─ camera_adapter.py
├─ boards/
│  ├─ base.py
│  ├─ rpi4_voice_hat.py
│  └─ esp32_companion.py
├─ nodes/
│  ├─ voice_terminal_node.py
│  ├─ metrics_node.py
│  └─ compatibility_nodes...
```

其中：

- `voice_terminal_node` 最终应变成轻量宿主，只负责装配核心组件
- 旧的兼容节点保留用于回退、调试、分阶段迁移

## 11. 分阶段迁移建议

### Phase 1: 拆主控

- 从当前 `voice_terminal_node` 中拆出 `Session Orchestrator`
- 把 provider 调用逻辑抽到 `LLM Router`
- 把本地规则动作抽到 `Local Intent Fast Path`

目标：

- 先解决“一个节点里什么都做”的耦合问题

### Phase 2: 抽能力层

- 引入 `Tool Hub + Capability Registry`
- 将本地动作、MCP 工具、未来 function tools 全部收敛到统一能力定义

目标：

- 先统一能力模型，再做大规模扩展

### Phase 3: 抽硬件层

- 新建 `Board Profiles`
- 将树莓派 GPIO、音量、摄像头等具体落地逻辑迁移到对应 adapter

目标：

- 让“换板子”不再等于“重写业务”

### Phase 4: 接远程设备

- 把 ESP32、网络摄像头、USB 外设通过 adapter 或 connector 纳入统一能力层

目标：

- 实现多设备协同但不污染主状态机

### Phase 5: 接复杂 agent 通道

- 把 `OpenClaw`、远程 `MCP`、复杂 planner 放到慢路径

目标：

- 提升复杂任务能力，但不牺牲主交互热路径

## 12. 重要补充原则

### 12.1 不要让 LLM 直接控制硬件

必须始终坚持：

- LLM 只能提出结构化能力请求
- 最终执行必须经过 `Tool Hub`
- 最终落地必须经过 `Board Profile + Adapter`

### 12.2 不要为“标准化”过度拆节点

错误方向：

- 每个外设一个 ROS2 node
- 每个能力一个协议
- 每种输出一套独立 schema

正确方向：

- 保持热路径短
- 保持能力模型统一
- 在需要隔离的地方再拆进程或拆节点

### 12.3 不要把 OpenClaw 当默认控制面

`OpenClaw` 适合：

- 复杂远程 agent
- 多步规划
- 标准化远程工具协作

`OpenClaw` 不适合做：

- 高频本地设备控制默认热路径
- 网络不稳定环境下的唯一控制通道

### 12.4 单一事实来源非常重要

这些东西都应该有且只有一份定义：

- 能力 schema
- 权限范围
- 超时策略
- board capability mapping
- 错误码语义

## 13. 结论

最终目标架构不是“再加几个节点”，而是明确三层解耦：

- 上层是 `Audio Frontend + Session Orchestrator + Local Intent Fast Path`
- 中层是 `LLM Router + Protocol Connectors + Tool Hub`
- 下层是 `Board Profiles + Device Adapters`

配合 `ROS2` 作为控制面和观测面，这套结构能同时满足：

- 本地控制低延迟
- 云端能力可扩展
- 外设接入标准化
- 多硬件形态复用
- 复杂任务可选接入远程 agent

如果后续严格按这份文档推进，`pi-voice-terminal` 就不会停留在“一个能跑的语音 Demo”，而会变成一套可持续扩展的端侧交互架构。
