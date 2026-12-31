"""通信实现契约（第一阶段最小集）。

**职责切分**（docs/DEPENDENCY_DESIGN.md §2.3）：

- 核心（``benchmark``）负责：进程执行、超时、墙钟计时、门控、编排、结果落盘。
- backend 只负责：**怎么发通信**（``command``）和**怎么读原始回执**（``parse``）。

第一阶段**不做**能力声明、注册表或插件加载 —— 新增一种通信方式就是新增一个
``backends/<name>/`` 目录并实现这里的契约。
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class TimingMeta:
    """口径四元组。缺任何一项，``benchmark.schema`` 会拒绝该记录。"""

    timing_scope: str          # T_submit / T_complete / T_e2e
    clock_source: str          # 例如 device_sys_cycle / aclrt_event / host_monotonic
    cycles_per_us: float       # 禁止跨 SoC 硬编码，必须实测或从平台读取后落盘
    completion_semantics: str  # 计时窗口内「完成」指什么


@dataclass
class BackendResult:
    """backend 交给核心的原始结果。统计与落盘由核心负责。"""

    raw_samples: list          # 外层样本：每次独立进程运行一个值（us），未聚合
    timing: TimingMeta
    correctness_status: str    # pass / fail / not_applicable
    evidence: dict             # backend_commit / binary_sha256 / cann_version /
                               # driver_version / device_model / evidence_uri
    startup_segments: dict = field(default_factory=dict)
    #: 无法独立测量的段必须填 ``None`` 并在 ``startup_segments_reasons`` 写明原因，
    #: **不得用推算伪造分段**（docs/SCENARIO_DESIGN.md §1.3）。
    startup_segments_reasons: dict = field(default_factory=dict)
    detail: str = ""


class Backend:
    """最小契约。"""

    name = "unnamed"
    #: 该后端能测的计时口径
    supported_scopes = ()
    #: 该后端能测的资源状态（S0_init / S1_first / S2_steady）
    supported_states = ()

    def unsupported_reason(self, task):
        """不支持时返回**明确原因**；支持返回 None。

        不支持的组合必须显式记录，不得静默跳过，也不得用别的状态顶替
        （docs/PROJECT_DESIGN.md §4.3）。
        """
        if task["timing_scope"] not in self.supported_scopes:
            return (f"{self.name} cannot measure {task['timing_scope']}; "
                    f"supported: {', '.join(self.supported_scopes)}")
        if task["resource_state"] not in self.supported_states:
            return (f"{self.name} cannot measure {task['resource_state']}; "
                    f"supported: {', '.join(self.supported_states)}")
        return None

    def command(self, task, pair, port):
        """返回 ``(argv, env)``。``pair`` 是选定的物理卡对。"""
        raise NotImplementedError

    def parse(self, task, out_dir, exit_code, wall_us):
        """读 ``out_dir`` 里的原始回执，返回 ``BackendResult``。"""
        raise NotImplementedError
