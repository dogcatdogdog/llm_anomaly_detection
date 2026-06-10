import sys
import os
import json
from datetime import datetime

# 确保 src 模块可以被导入
sys.path.append(os.path.join(os.path.dirname(__file__), '..'))

from src.models import (
    AnomalyEvent, AnomalyContext, TelemetrySnapshot,
    BatterySnapshot, MotorSnapshot, GimbalSnapshot,
    LinkSnapshot, GPSSnapshot, EnvironmentSnapshot,
    DiagnosisReport
)
from src.diagnosis_service import LLMDiagnosisService

def run_test():
    # 构造模拟的 电池低电量异常 (参考文档 4.1 示例)
    event = AnomalyEvent(
        deviceId="DJI-003",
        deviceName="东部巡检机-003",
        ruleId="rule-1001",
        ruleCode="BATTERY_LOW",
        severity="WARNING",
        anomalyType="电池低电量告警",
        triggerTime=datetime.now(),
        telemetrySnapshot=TelemetrySnapshot(
            battery=BatterySnapshot(level=18.0, voltage=14.2, current=5.1, temperature=42.5, cycles=303),
            motors=[
                MotorSnapshot(motorId=1, current=2.1, rpm=5400, temperature=40.0, vibration=0.1),
                MotorSnapshot(motorId=2, current=2.2, rpm=5420, temperature=41.0, vibration=0.1)
            ],
            gimbal=GimbalSnapshot(pitch=-15.0, roll=0.0, yaw=45.0, vibration=0.02),
            link=LinkSnapshot(rssi=-65.0, snr=20.0, packetLoss=0.1, latency=45.0),
            gps=GPSSnapshot(satellites=18, hdop=0.8, altitude=120.0, speed=8.5),
            environment=EnvironmentSnapshot(temperature=28.0, humidity=60.0, windSpeed=3.2),
            timestamp=datetime.now()
        ),
        context=AnomalyContext(
            currentMissionId="M-20260518-01",
            flightDuration=1200, # 20分钟
            totalFlightHours=312.0,
            batteryChargeCycles=303,
            recentWorkorderCount=3,
            recentAnomalyCount=5,
            deviceDHI=58.0,
            batchAvgDHI=82.0,
            # 设备档案增强字段
            deviceModel="DJI-Mavic3E",
            lastMaintenanceDate=datetime(2026, 4, 15),
            recentWorkorderSummary="包含2个电池异常更换记录",
            rankInBatch=5,
            batchTotal=12,
        ),
        needLLMDiagnosis=True,
        autoCreateWorkorder=True,
        workorderPriority="HIGH"
    )

    service = LLMDiagnosisService()

    try:
        print("--- 正在调用 LLMDiagnosisService ---")

        # 捕获输出并写入文件
        from io import StringIO

        old_stdout = sys.stdout
        result_io = StringIO()
        sys.stdout = result_io

        try:
            report = service.diagnose(event)
            print("========== DIAGNOSIS REPORT ==========")
            print(json.dumps(report.model_dump(), indent=2, ensure_ascii=False, default=str))
            print("======================================")
        finally:
            sys.stdout = old_stdout

        output_content = result_io.getvalue()
        print(output_content) # 同时在控制台打印

        # 写入文件
        os.makedirs("out", exist_ok=True)
        with open("out/test_result_crispe.txt", "w", encoding="utf-8") as f:
            f.write(output_content)

        print(f"\n[PASS] 测试成功通过: 结果已保存至 out/test_result_crispe.txt")

        # 验证关键可观测字段是否被填充
        assert isinstance(report, DiagnosisReport), "返回值应为 DiagnosisReport 实例"
        assert report.anomalyEventId == event.eventId, "anomalyEventId 应与入参事件一致"
        assert report.deviceId == event.deviceId, "deviceId 应与入参设备一致"
        assert report.modelName is not None and len(report.modelName) > 0, "modelName 不应为空"
        assert report.promptTokens > 0, f"promptTokens 应 > 0，实际: {report.promptTokens}"
        assert report.completionTokens > 0, f"completionTokens 应 > 0，实际: {report.completionTokens}"
        assert report.latencyMs > 0, f"latencyMs 应 > 0，实际: {report.latencyMs}"
        assert report.rawResponse is not None and len(report.rawResponse) > 0, "rawResponse 不应为空"
        assert report.createTime is not None, "createTime 不应为空"
        print(f"[PASS] 可观测性字段验证通过: model={report.modelName}, promptTokens={report.promptTokens}, completionTokens={report.completionTokens}, latencyMs={report.latencyMs}")

    except Exception as e:
        print(f"\n[FAIL] 测试失败: {e}")

if __name__ == "__main__":
    run_test()
