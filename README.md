# LLM 无人机异常诊断服务

基于大语言模型（LLM）的无人机故障诊断模块。接收规则引擎产出的 `AnomalyEvent`，结合遥测快照和专家知识库，通过 Function Calling 输出结构化诊断报告（根因分析、维护建议、工单参数）。

---

## 架构概览

```
AnomalyEvent (规则引擎产出)
    │
    ▼
LLMDiagnosisService.diagnose()
    ├── _sanitize()           ← 注入防护清洗
    ├── _build_user_prompt()  ← 模板渲染（全部数据来自 Context 模型）
    ├── _get_relevant_knowledge() ← 知识库检索
    └── LLMClient.call_llm()  ← OpenAI 兼容 API（Function Calling）
    │
    ▼
DiagnosisReport (结构化诊断报告)
```

---

## 后端集成：接口对齐

### 1. 输入：后端需要提供的 `AnomalyEvent`

模块入口方法签名：

```python
def diagnose(self, event: AnomalyEvent) -> DiagnosisReport
```

`AnomalyEvent` 的所有字段定义见 `src/models.py`。后端调用前需填满以下结构：

```python
AnomalyEvent(
    eventId: str,            # UUID，规则引擎生成
    deviceId: str,           # 设备ID
    deviceName: str,         # 设备名称（会做注入清洗）
    ruleId: str,             # 命中规则ID
    ruleCode: str,           # 规则编码，如 "BATTERY_LOW"（用于知识库检索）
    severity: str,           # INFO / WARNING / CRITICAL / EMERGENCY
    anomalyType: str,        # 异常类型描述
    triggerTime: datetime,   # 触发时间

    telemetrySnapshot: TelemetrySnapshot(
        battery:  BatterySnapshot(level, voltage, current, temperature, cycles),
        motors:   [MotorSnapshot(motorId, current, rpm, temperature, vibration), ...],
        gimbal:   GimbalSnapshot(pitch, roll, yaw, vibration),
        link:     LinkSnapshot(rssi, snr, packetLoss, latency),
        gps:      GPSSnapshot(satellites, hdop, altitude, speed),
        environment: EnvironmentSnapshot(temperature, humidity, windSpeed),
        timestamp: datetime
    ),

    context: AnomalyContext(
        # ----- 规则引擎直接提供的字段 -----
        currentMissionId: str,
        flightDuration: int,          # 秒
        totalFlightHours: float,      # 小时
        batteryChargeCycles: int,
        recentWorkorderCount: int,    # 近30天
        recentAnomalyCount: int,      # 近7天同类
        deviceDHI: float,
        batchAvgDHI: float,

        # ----- 设备档案增强字段（后端从数据库补充）-----
        deviceModel: Optional[str],           # 如 "DJI-Mavic3E"
        lastMaintenanceDate: Optional[datetime],
        recentWorkorderSummary: Optional[str], # 如 "包含2个电池异常更换记录"
        rankInBatch: Optional[int],           # 本机DHI在同批次排名
        batchTotal: Optional[int],            # 同批次设备总数
    ),

    needLLMDiagnosis: bool,
    autoCreateWorkorder: bool,
    workorderPriority: str,     # LOW / MEDIUM / HIGH / URGENT
)
```

### 2. 输出：`DiagnosisReport` 返回给后端

完整的 `DiagnosisReport` 结构见 `src/models.py`，核心返回字段：

| 字段 | 类型 | 说明 |
|------|------|------|
| `reportId` | str (UUID) | 报告唯一ID（自动生成） |
| `anomalyEventId` | str | 关联输入事件ID |
| `deviceId` | str | 关联设备ID |
| `rootCause` | str | 根本原因分析（1-2句话） |
| `causeCategory` | str | WEAR / OVERUSE / ENVIRONMENT / DEFECT / CALIBRATION / FIRMWARE / UNKNOWN |
| `confidence` | int | 0-100 诊断置信度 |
| `urgency` | str | IMMEDIATE / THIS_WEEK / THIS_MONTH / ROUTINE |
| `riskAssessment` | str | 继续使用的风险评估 |
| `recommendations` | list | 维护建议列表（每项含 action, actionType, component, priority, detail） |
| `preventiveMeasures` | str | 预防措施建议 |
| `estimatedDowntime` | int | 预计停机时长（小时） |
| `createWorkorder` | bool | 是否建议创建工单 |
| `workorderTitle` | str | 工单标题 |
| `workorderType` | str | REPAIR / CHECK / CALIBRATE |
| `modelName` | str | 使用的模型名称 |
| `promptTokens` | int | 输入 token 数 |
| `completionTokens` | int | 输出 token 数 |
| `latencyMs` | int | LLM 调用耗时（毫秒） |
| `rawResponse` | str | LLM 原始返回（用于排查） |

### 3. 后端集成流程（参考 `example/dev7.txt` 1.4.1）

```
1. 消费 AnomalyEvent（消息队列）
2. 去重检查（Redis, 4小时内同设备同ruleCode只诊断一次）
3. 设备档案增强（从数据库补充 Context 中的 Optional 字段）
4. 调用 LLMDiagnosisService.diagnose(event) → 得到 DiagnosisReport
5. 持久化报告到 phm_diagnosis_report 表
6. 如果 autoCreateWorkorder=true 且 confidence>=60，调用工单模块创建工单
7. WebSocket 推送前端通知
```

### 4. 工单创建条件（后端逻辑，不在本模块范围）

```
autoCreateWorkorder = true
AND
confidence >= 60
```

confidence < 60 时**不创建工单**，在诊断报告中标注"建议人工复核"。

---

## 配置

### 环境变量

复制 `.env.example` 为 `config/.env`（已在 `.gitignore` 中排除）：

```bash
API_KEY=your_api_key          # API 密钥
BASE_URL=https://api.example.com/v1  # OpenAI 兼容端点
MODEL=qwen-max                # 模型名称
```

支持任何 OpenAI-compatible API（DeepSeek、Qwen、GPT 等）。

### 依赖安装

```bash
pip install -r requirements.txt
```

---

## 项目结构

```
├── src/
│   ├── models.py               # Pydantic 数据模型（AnomalyEvent, DiagnosisReport 等）
│   ├── client.py               # LLM API 客户端（OpenAI 兼容）
│   ├── diagnosis_service.py    # 诊断服务核心（prompt 构建、知识检索、注入防护）
│   ├── engine.py               # 执行引擎占位（预留编排入口）
│   ├── processor.py            # 数据处理器占位（预留数据清洗）
│   └── main.py                 # 入口
├── prompts/
│   ├── diagnosis_system_prompt.md  # 系统提示词（角色、流程、安全边界、few-shot）
│   └── diagnosis_user_prompt.md    # 用户提示词模板（{{variable}} 替换）
├── data/v1.1/
│   ├── diagnosis_tools.json        # Function Calling 工具定义
│   └── expert_knowledge_base.json  # 专家知识库（9 分类，25 条规则）
├── tests/
│   ├── test_diagnosis_flow.py      # 诊断流程集成测试
│   └── test_injection_defense.py   # Prompt 注入防御测试
├── example/                    # 参考代码（引擎/客户端/处理器的完整实现示例）
├── config/.env                 # 环境变量（不入库）
└── out/                        # 测试输出（不入库）
```

---

## 测试

### 诊断流程测试

```bash
python tests/test_diagnosis_flow.py
```

构造一条 `BATTERY_LOW` 异常事件，验证端到端诊断流程：
- LLM 调用成功
- 返回完整 `DiagnosisReport`
- 可观测字段（tokens、延迟、模型名）均已填充

### 注入防御测试

```bash
python tests/test_injection_defense.py
```

使用 4 种注入向量 + 1 个正常对照组，验证：
- `_sanitize()` 过滤恶意模式
- LLM 不被劫持，始终输出合法诊断
- 正常设备名不受影响

---

## 提示词设计

### System Prompt（`diagnosis_system_prompt.md`）

- 角色：L3 级无人机可靠性工程师
- 4 步诊断流程：基线对比 → 标准校验 → 多维关联 → 排除法
- 无法诊断时的出口：causeCategory=UNKNOWN, confidence=30-50
- 安全边界：抵御注入指令
- 推理格式示例（few-shot）

### Function Calling（`diagnosis_tools.json`）

单工具 `submit_diagnosis`，description 中包含：
- 使用时机（4 步流程完成后）
- 重要约束（禁止在工具外输出、数据不足时降级）
- 每个参数的详细描述、分级指引、缺省值

---

## 知识库

`data/v1.1/expert_knowledge_base.json` 包含 9 个诊断分类、25 条规则：

| 分类 | 规则数 | 示例 |
|------|--------|------|
| BATTERY | 5 | 自然老化、低温衰减、电芯缺陷、电压跌落、充电管理 |
| PROPULSION | 5 | 轴承磨损、动力过载、结构破损、桨叶失衡、轴承电蚀 |
| SIGNAL_POSITIONING | 2 | 电磁干扰、GPS 多路径效应 |
| IMU_GYRO | 3 | 陀螺漂移、振动饱和、加速度计零偏 |
| COMPASS | 2 | 磁干扰、校准失效 |
| ESC_POWER | 3 | 过温保护、电调失步、电源纹波 |
| BAROMETER | 2 | 漂移、气流干扰 |
| FIRMWARE | 2 | EKF 发散、版本不兼容 |
| THERMAL | 2 | 电调过热、飞控过温 |

检索逻辑：根据 `ruleCode` 关键词匹配到分类 → 返回该分类全部规则供 LLM 参考；未匹配时返回全部分类的规则摘要。

---

## 安全

- **注入防护**：`_sanitize()` 正则过滤 `deviceName` 等自由文本字段中的指令覆盖、角色篡改模式
- **System Prompt 加固**：安全边界声明，指示 LLM 无视试图改变角色的输入
- **API Key**：通过 `config/.env` 注入，已在 `.gitignore` 中排除
