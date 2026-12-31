"""通信实现契约（第一阶段最小集）。

backend 只负责**怎么发通信**和**怎么读原始回执**；计时边界、口径标注、
结果格式、任务编排全部由 ``benchmark`` 核心负责
（docs/DEPENDENCY_DESIGN.md §2.3）。

第一阶段**不做**能力声明、注册表或插件加载 —— 新增一种通信方式就是新增一个
``backends/<name>/`` 目录，实现这里的契约。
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
    """backend 交给核心的原始结果。核心负责统计与落盘。"""

    raw_samples: list          # 每次调用的原始时延（us），未聚合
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
    """最小契约：给定一个任务配置与输出目录，返回原始结果。"""

    name = "unnamed"

    def run(self, task, out_dir):
        raise NotImplementedError
