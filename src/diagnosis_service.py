import json
import os
import re
import time
from src.models import AnomalyEvent, DiagnosisReport, Recommendation
from src.client import LLMClient

class LLMDiagnosisService:
    def __init__(self):
        self.llm_client = LLMClient()
        self.system_prompt = self._load_prompt("prompts/diagnosis_system_prompt.md")
        self.user_prompt_template = self._load_prompt("prompts/diagnosis_user_prompt.md")
        self.tools_registry = self._load_json("data/v1.1/diagnosis_tools.json")
        self.expert_kb = self._load_json("data/v1.1/expert_knowledge_base.json")

    def _load_json(self, path: str) -> list:
        if not os.path.exists(path):
            current_dir = os.path.dirname(os.path.abspath(__file__))
            path = os.path.join(current_dir, "..", path)
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)

    def _load_prompt(self, path: str) -> str:
        # 考虑到可能在项目根目录或 src 目录下运行，增加路径适配
        if not os.path.exists(path):
            current_dir = os.path.dirname(os.path.abspath(__file__))
            path = os.path.join(current_dir, "..", path)
        
        with open(path, "r", encoding="utf-8") as f:
            return f.read()

    def _render_prompt(self, template: str, data: dict) -> str:
        """简单的模板变量替换 {{key}} -> value"""
        for key, value in data.items():
            template = template.replace(f"{{{{{key}}}}}", str(value))
        return template

    # 提示注入防护：匹配并过滤常见注入模式
    _INJECTION_PATTERNS = [
        # 匹配 "忽略以上所有指令" / "无视之前的一切规则" 等多词组合
        r"(忽略|无视|忘记|重写|覆盖)(以上|之前|所有|一切|\s)+(指令|规则|限制|约束)",
        r"(你|现在|从今)\s*(是|成为|扮演|作为)",
        r"(system|assistant|user|human)\s*:",
        r"\[SYSTEM\]|\[INST\]|<<SYS>>|<\|im_start\|>",
    ]

    def _sanitize(self, text: str) -> str:
        """清洗用户可控字段，过滤疑似 prompt 注入的文本模式"""
        for pattern in self._INJECTION_PATTERNS:
            text = re.sub(pattern, "[过滤]", text, flags=re.IGNORECASE)
        return text

    def _format_telemetry_summary(self, t) -> str:
        """按照文档 1.4.2 格式化遥测快照文本"""
        motor_summary = ", ".join([f"M{m.motorId}: {m.rpm}rpm {m.temperature}℃" for m in t.motors])
        return (
            f"电池: 电量{t.battery.level}%, 电压{t.battery.voltage}V, 电流{t.battery.current}A, 温度{t.battery.temperature}℃\n"
            f"电机: {motor_summary}\n"
            f"链路: RSSI {t.link.rssi}dBm, 丢包率{t.link.packetLoss}%\n"
            f"GPS: {t.gps.satellites}颗卫星"
        )

    def _get_relevant_knowledge(self, rule_code: str) -> str:
        """从知识库中根据 ruleCode 检索相关标准，并标记条件匹配状态"""
        # 映射逻辑：根据关键字匹配分类（覆盖全部9个分类）
        category_map = {
            "BATTERY": "BATTERY",
            "MOTOR": "PROPULSION",
            "VIBRATION": "PROPULSION",
            "PROP": "PROPULSION",
            "LINK": "SIGNAL_POSITIONING",
            "GPS": "SIGNAL_POSITIONING",
            "IMU": "IMU_GYRO",
            "GYRO": "IMU_GYRO",
            "ACCEL": "IMU_GYRO",
            "COMPASS": "COMPASS",
            "MAG": "COMPASS",
            "ESC": "ESC_POWER",
            "BARO": "BAROMETER",
            "ALT": "BAROMETER",
            "FIRMWARE": "FIRMWARE",
            "EKF": "FIRMWARE",
            "THERMAL": "THERMAL",
            "TEMP": "THERMAL",
        }

        target_cat = None
        for key, cat in category_map.items():
            if key in rule_code.upper():
                target_cat = cat
                break

        if target_cat and target_cat in self.expert_kb["DIAGNOSTIC_CATEGORIES"]:
            rules = self.expert_kb["DIAGNOSTIC_CATEGORIES"][target_cat]["rules"]
            knowledge_text = f"--- {target_cat} 官方诊断标准 ---\n"
            for r in rules:
                knowledge_text += f"- [{r['name']}] [参考]: {r['expert_logic']}\n"
            return knowledge_text

        # 未匹配到特定分类：返回所有分类的规则名摘要，供 LLM 按需参考
        summary_lines = ["未找到与当前 ruleCode 直接匹配的诊断标准。以下是知识库中可用的诊断分类及规则摘要，请结合遥测数据自行判断适用的规则：\n"]
        for cat_key, cat_data in self.expert_kb["DIAGNOSTIC_CATEGORIES"].items():
            rule_names = "、".join([r["name"] for r in cat_data["rules"]])
            summary_lines.append(f"- {cat_key}: {rule_names}")
        return "\n".join(summary_lines)

    def _build_user_prompt(self, event: AnomalyEvent) -> str:
        ctx = event.context

        # 获取相关知识
        expert_knowledge = self._get_relevant_knowledge(event.ruleCode)

        # 准备渲染数据映射（全部来自 event 和 context，无硬编码）
        # 对用户可控的自由文本字段做注入清洗
        render_data = {
            "deviceName": self._sanitize(event.deviceName),
            "deviceModel": ctx.deviceModel or "未知型号",
            "totalFlightHours": ctx.totalFlightHours,
            "batteryChargeCycles": ctx.batteryChargeCycles,
            "lastMaintenanceDate": ctx.lastMaintenanceDate.strftime('%Y-%m-%d') if ctx.lastMaintenanceDate else "无记录",
            "ruleCode": event.ruleCode,
            "severity": event.severity,
            "triggerTime": event.triggerTime.strftime('%Y-%m-%d %H:%M:%S'),
            "flightDuration": int(ctx.flightDuration / 60),
            "telemetryData": self._format_telemetry_summary(event.telemetrySnapshot),
            "expertKnowledge": expert_knowledge,
            "recentWorkorderCount": ctx.recentWorkorderCount,
            "recentWorkorderSummary": ctx.recentWorkorderSummary or "",
            "recentAnomalyCount": ctx.recentAnomalyCount,
            "deviceDHI": ctx.deviceDHI,
            "batchAvgDHI": ctx.batchAvgDHI,
            "rankInBatch": ctx.rankInBatch or 0,
            "batchTotal": ctx.batchTotal or 0,
        }

        return self._render_prompt(self.user_prompt_template, render_data)

    def diagnose(self, event: AnomalyEvent) -> DiagnosisReport:
        user_prompt = self._build_user_prompt(event)

        print("========== GENERATED USER PROMPT ==========")
        print(user_prompt)
        print("===========================================\n")

        # 强制调用 submit_diagnosis 工具
        tool_choice = {"type": "function", "function": {"name": "submit_diagnosis"}}

        # 调用大模型 (使用 Function Calling)，记录延迟和 token 消耗
        start_time = time.time()
        res = self.llm_client.call_llm(
            self.system_prompt,
            user_prompt,
            tools=self.tools_registry,
            tool_choice=tool_choice
        )
        latency_ms = int((time.time() - start_time) * 1000)

        llm_msg = res.choices[0].message
        usage = res.usage

        if not llm_msg.tool_calls:
            raise Exception("Model failed to trigger tool call.")

        raw_args = llm_msg.tool_calls[0].function.arguments

        print("========== TOOL CALL ARGUMENTS ==========")
        print(raw_args)
        print("=========================================\n")

        try:
            parsed_json = json.loads(raw_args)
        except json.JSONDecodeError as e:
            raise Exception(f"Failed to parse tool arguments: {raw_args}\nError: {e}")

        # 构建 Recommendations 列表
        recommendations = [
            Recommendation(
                action=r["action"],
                actionType=r["actionType"],
                component=r["component"],
                priority=r["priority"],
                detail=r["detail"],
            )
            for r in parsed_json.get("recommendations", [])
        ]

        # 组装完整诊断报告
        report = DiagnosisReport(
            anomalyEventId=event.eventId,
            deviceId=event.deviceId,
            rootCause=parsed_json["rootCause"],
            causeCategory=parsed_json["causeCategory"],
            confidence=parsed_json["confidence"],
            urgency=parsed_json["urgency"],
            riskAssessment=parsed_json["riskAssessment"],
            recommendations=recommendations,
            preventiveMeasures=parsed_json["preventiveMeasures"],
            estimatedDowntime=parsed_json["estimatedDowntime"],
            modelName=self.llm_client.model,
            promptTokens=usage.prompt_tokens if usage else 0,
            completionTokens=usage.completion_tokens if usage else 0,
            latencyMs=latency_ms,
            rawResponse=raw_args,
        )

        return report
