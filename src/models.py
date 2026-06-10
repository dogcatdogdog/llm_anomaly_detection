from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field
import uuid
from datetime import datetime

# --- 遥测快照子模型 (Section 1.3.2) ---

class BatterySnapshot(BaseModel):
    level: float
    voltage: float
    current: float
    temperature: float
    cycles: int

class MotorSnapshot(BaseModel):
    motorId: int
    current: float
    rpm: float
    temperature: float
    vibration: float

class GimbalSnapshot(BaseModel):
    pitch: float
    roll: float
    yaw: float
    vibration: float

class LinkSnapshot(BaseModel):
    rssi: float
    snr: float
    packetLoss: float
    latency: float

class GPSSnapshot(BaseModel):
    satellites: int
    hdop: float
    altitude: float
    speed: float

class EnvironmentSnapshot(BaseModel):
    temperature: float
    humidity: float
    windSpeed: float

class TelemetrySnapshot(BaseModel):
    battery: BatterySnapshot
    motors: List[MotorSnapshot]
    gimbal: GimbalSnapshot
    link: LinkSnapshot
    gps: GPSSnapshot
    environment: EnvironmentSnapshot
    timestamp: datetime

# --- 上下文信息 (Section 1.3.2) ---

class AnomalyContext(BaseModel):
    currentMissionId: str
    flightDuration: int  # 秒
    totalFlightHours: float # 小时
    batteryChargeCycles: int
    recentWorkorderCount: int
    recentAnomalyCount: int
    deviceDHI: float
    batchAvgDHI: float
    # 设备档案增强字段（由后端在调用诊断前补充）
    deviceModel: Optional[str] = None
    lastMaintenanceDate: Optional[datetime] = None
    recentWorkorderSummary: Optional[str] = None
    rankInBatch: Optional[int] = None
    batchTotal: Optional[int] = None

# --- 异常事件模型 (Section 1.3.2) ---

class AnomalyEvent(BaseModel):
    eventId: str = Field(default_factory=lambda: str(uuid.uuid4()))
    deviceId: str
    deviceName: str
    ruleId: str
    ruleCode: str
    severity: str # INFO/WARNING/CRITICAL/EMERGENCY
    anomalyType: str
    triggerTime: datetime
    telemetrySnapshot: TelemetrySnapshot
    context: AnomalyContext
    # 规则输出配置
    needLLMDiagnosis: bool
    autoCreateWorkorder: bool
    workorderPriority: str # LOW/MEDIUM/HIGH/URGENT

# --- 诊断建议项 (Section 1.4.2) ---

class Recommendation(BaseModel):
    action: str
    actionType: str # CHECK/REPLACE/CALIBRATE/UPDATE/ADJUST
    component: str
    priority: str # HIGH/MEDIUM/LOW
    detail: str

# --- 诊断报告模型 (Section 1.4.3) ---

class DiagnosisReport(BaseModel):
    reportId: str = Field(default_factory=lambda: str(uuid.uuid4()))
    anomalyEventId: str
    deviceId: str
    
    # 大模型输出解析后字段
    rootCause: str
    causeCategory: str # WEAR/OVERUSE/ENVIRONMENT/DEFECT/CALIBRATION/FIRMWARE/UNKNOWN
    confidence: int # 0-100
    urgency: str # IMMEDIATE/THIS_WEEK/THIS_MONTH/ROUTINE
    riskAssessment: str
    recommendations: List[Recommendation]
    preventiveMeasures: str
    estimatedDowntime: int # 小时
    
    # 工单关联
    workorderCreated: bool = False
    workorderId: Optional[str] = None
    
    # 处理状态
    status: str = "PENDING" # PENDING/CONFIRMED/DISMISSED
    confirmedBy: Optional[str] = None
    confirmedTime: Optional[datetime] = None
    
    # 元信息
    modelName: Optional[str] = None
    promptTokens: int = 0
    completionTokens: int = 0
    latencyMs: int = 0
    rawResponse: Optional[str] = None
    createTime: datetime = Field(default_factory=datetime.now)
