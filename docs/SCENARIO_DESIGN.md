# SCENARIO_DESIGN — 第一阶段两类场景

> 配套：`PROJECT_DESIGN.md`（定位与架构）、`DEPENDENCY_DESIGN.md`（依赖与复用边界）、`IMPLEMENTATION_PLAN.md`（分阶段计划）。
> 证据基线与标注约定见 `PROJECT_DESIGN.md` 抬头。
> **本文所有「输出指标」是测量目标，不是预期数值。不预设任何通信方式更优。**
> **第一阶段只做两类场景；不预设测试任务总数。**

---

## 0. 设计约束（从现有项目的实测教训转写）

【事实】现有项目在 2026-12-30/31 的上板暴露了 11 条数据质量问题（`Distribution/A5-calibration-report-20261231/report.md:461-473`）。下列六条是**前置**到设计里的硬约束：

| # | 教训 | 约束 |
| --- | --- | --- |
| 1 | 4 卡 ≤512 B 段严重非单调（AllGather：16 B 104.4 µs、32 B **241.8 µs**、64 B 31.7 µs） | **第一阶段只用 2 卡**；小包结论不做跨卡外推 |
| 2 | `first`/`hot` 批次 p95/p50 ≈ 9.4×（4 KiB：p50=32.0 µs、p95=301.8 µs） | 首次/稳态**只报倍数**；必须给分位数，不只均值 |
| 3 | CCU Direct 2 卡 startup 曲线非单调，每档仅 3 次 | 独立重复次数 **≥6**；曲线必须做单调性检查 |
| 4 | UDMA 16 KiB 点比 32 KiB 慢 2.8× | 局部非单调点自动标 `suspect` 并触发复测 |
| 5 | `direct` 用 CANN 9.3.0~weekly，其余 9.2.0 | SDK 版本是**结果字段**；版本不统一时不得给跨后端排名 |
| 6 | 587 项中 454 项首轮 `unavailable`；快照只说明采样时刻 | 缺测必须显式记录（`unavailable` + 原因）；报告必须声明「残余争用无法排除」 |

---

## 1. 场景一：通信启动开销

### 1.1 测试目标

量化某种通信方式的**固定开销**，回答：

1. **稳态**单次调用开销是多少？
2. **首次调用**与稳态差多少倍？
3. 小数据量下时延是多少？

### 1.2 测试原理

`T(payload) = T_fixed + payload / BW`。当 `payload → 0`（取对齐允许的最小值）时，`T(payload) → T_fixed`。因此**用最小载荷锚点直接测截距**，不用大载荷外推（外推会把带宽模型误差放大到截距上）。

「首次」在不同层次上指的不是同一件事，必须分层：

| 状态 | 定义 | 计时窗口内包含什么 | 用途 |
| --- | --- | --- | --- |
| **S0 进程冷** | 全新进程，从初始化开始 | init + 建链 + 资源创建 + 首次调用 + 完成 | **init 成本**，单列，不与 per-call 混算 |
| **S1 资源冷** | 资源已就绪，但首次调用该 kernel | 首次调用的额外成本 | **资源级首发开销** |
| **S2 稳态** | warmup N 次之后 | 纯 per-call 开销 | 稳态调用开销 |

【事实】分层是必要的：现有实测显示首发与热态差距可达 **28.5–129.6×**（AICPU_TS 1 MiB 四卡 AllReduce 首发 20.34 ms vs 热态 97.30 µs；CCU Direct 为 67.28 / 39.65 µs，即 0.69–4.37×）。混为一谈会直接得出错误结论（`A5-calibration-report-20261231/report.md:442`）。

### 1.3 测试方法

**计时口径（强制二选一并落盘）**：

| 口径 | 定义 |
| --- | --- |
| `T_submit` | 只含提交动作（组 WQE/SQE、写门铃、批量 flush），**不含完成等待** |
| `T_complete` | 提交 + 完成确认（quiet / drain / 轮询 CQE） |

【事实】三套口径互不可横比（`Distribution/cross-repo/01-capability-matrix.md` §7 C4）。**同一张图里不得混口径。**

**计时边界**：

- 计时窗口必须把「资源创建 / 输入准备 / 校验 / 进程间同步」排除在外；
- 若该通信方式支持「放行门（gate）」，gate 等待必须排在起点打点**之前**；
- 【事实】可参考 `asc-comm/tools/asccomm_api_bench/src/legacy/runtime.cc:920-947` 的 gate + start/end Event 结构。

**分段测量（仅在可独立测量时报告）**：

| 段 | 测量方式 | 可用性 |
| --- | --- | --- |
| Host 提交段 | Host 单调时钟包住 API 调用 | 【事实】有先例：`asc-comm/tools/asccomm_api_bench/src/native_device.cc:298-308` |
| Device 执行段 | `GetSystemCycle()` 差值 | 【事实】有先例：`asc-comm/tools/asccomm_api_bench/custom_op_ccu/op_kernel/all_reduce_ccu_bench.cpp:51-64` |
| 配对相减段 | `framework = event − wait` | 【事实】`asc-comm/tools/asccomm_api_bench/src/legacy/runtime.cc:1082-1098` |

**硬性禁止**：

- 只有 Event 没有 Wait 时，**不得**拆出 framework 段（不得用推算伪造分段）。
- 某段无法独立测量时，必须写 `null` + `reason`。
- 【事实】AICPU 的 `asccomm_api_bench` 默认 `comm_only` 会在 Commit 前**人为空转 5,000,000 cycle**（`asc-comm/tools/asccomm_api_bench/custom_op_aicpu/op_kernel/hccl_api_test_measurement.h.in`），此时 Event 时间**不可**当纯通信时延，必须显式关闭。

### 1.4 测试维度与必要性

| 维度 | 第一阶段取值 | 为什么必须 |
| --- | --- | --- |
| 通信方式 | **4 种：AIV / AICPU / CCU / UDMA** | 任务书要求全部纳入；不允许因障碍删除 |
| 资源状态 | S0 / S1 / S2 | 必须区分首次与稳态；实测差距可达 129.6× |
| 计时口径 | `T_submit` / `T_complete` | 口径不同不可横比 |
| 载荷 | 2 档：对齐允许的最小值 + 4 KiB | 启动开销是截距，2 点足以验证「与载荷无关」 |
| 卡数 | 2 卡 | 见 §0 约束 1 |
| 独立重复 | **≥6**（独立进程） | 见 §0 约束 3 |

**被砍掉的维度及理由**：不扫 dtype（独立问题）；不扫 QP / batch / 核数（是吞吐旋钮，不是启动开销旋钮，且只在个别通信方式存在）；不扫端点（端点影响带宽路径，留后续）。

### 1.5 最小测试矩阵

**不预设任务总数**。每种通信方式的配置点构成为：

```
1 通信方式 × 可测状态 × 可测口径 × 2 载荷 × 2 卡
```

每配置点 ≥6 次独立进程重复。

**各方式可测的状态/口径不同，必须按 `API_AUDIT.md` §5 的矩阵如实记录**：

| 通信方式 | T_submit | T_complete | S0 | S1 |
| --- | :-: | :-: | :-: | :-: |
| AIV UB_MEM | ✗ | ✓ | ✓ | ✗ |
| AIV URMA | ✓ | ✓ | ✓ | ✗ |
| AICPU | ✓ | ✓ | ✓ | ✗ |
| CCU | ✗ | ✓ | ✓ | ✗ |
| UDMA | ✓ | ✓ | ✗ | ✗ |

**不支持的组合一律标 `unsupported` + 具体原因，不得用别的状态顶替，也不得静默跳过。**
四种方式的 S1 都不可测（预热轮数都是固定常量，不可配为 0）—— 这是阶段一的**共同结论**，不是缺陷。

### 1.6 输出指标

| 指标 | 说明 |
| --- | --- |
| `init_cost_ms` | S0 端到端耗时；单列，**不参与** per-call 对比 |
| `first_call_us` | S1 单次调用耗时；必须给 min / median / p95 / p99 |
| `steady_call_us` | S2 单次调用耗时；同上 |
| `submit_us` / `complete_us` | 两个口径分别的耗时 |
| `first_over_steady_ratio` | S1 / S2 的**倍数**（只报倍数，见 §0 约束 2） |
| `startup_segments{host_submit, device_exec, wait}` | 仅在可独立测量时填，否则 `null` + `reason` |

### 1.7 技术限制（必须在报告中声明）

1. 分段能力受通信方式限制：纯 `T_submit` 方式无法给出 Device 执行段。
2. S1 依赖是否支持重建资源；不支持则 `unsupported`。
3. 打点本身有开销，小包会被污染 —— 必须整窗打点 + 除以轮数 + 必要时减基线（`Distribution/cross-repo/06-gaps-and-risks.md` R3）。
4. 首发测量本身噪声大 —— 只报倍数，提高重复次数，分位数必报。

---

## 2. 场景二：基础通信性能

### 2.1 测试目标

在**少量代表性数据规模**下给出时延与带宽表现，回答：小 / 中 / 大数据量下分别是什么形态？是否存在明显拐点？

### 2.2 测试原理

- `algbw = 有效载荷字节 / 时间`；分子定义必须写明（集合通信 AllGather 取输出、其余取输入；P2P 取单笔长度）。
- `busbw = algbw × bus_factor`；**bus_factor 必须查 shmem 唯一表，禁止自行定义**（`Distribution/cross-repo/02-measurement-standard.md` §5、§8 禁止事项 8）。
- **拐点**：时延曲线由「固定开销主导」转为「带宽主导」的转折点。

### 2.3 测试方法

- 沿用 §1.3 的计时边界与口径标注。
- **每点独立进程**，并记录 `process_boundary`。
  【事实】历史基线把多档放在同一 MPI 任务、现有项目改为每点独立作业，这个差异必须记录（`ascend-comm-benchmark/standalone/README.md`）。
- **曲线自动质检**：单调性检查、局部非单调检测（可疑点标 `suspect` 并触发复测）、缺测率统计。
- **缓存效应防护**：需逻辑环 / 滑动窗口 / 预取扰动（`02-measurement-standard.md` §8 禁止事项 3）。

### 2.4 测试维度与必要性

| 维度 | 第一阶段取值 | 为什么保留 / 砍掉 |
| --- | --- | --- |
| 通信方式 | **4 种** | 任务书要求全部纳入 |
| 操作 | **1 个语义明确的操作**（P2P 取单向 Put；集合通信取 AllGather） | 避免同时引入分片对齐与算法选择变量 |
| 载荷 | **5–7 档代表性规模**，覆盖小/中/大三个区间 | 【事实】现有实测拐点在 2–4 MiB、饱和点在 16–128 MiB（`Distribution/conclusions/00-final-results-and-analysis.md` §1），少量锚点已能定位形态；全档位扫描留后续 |
| 卡数 | 2 卡 | 见 §0 约束 1 |
| 独立重复 | **≥6** | 见 §0 约束 3 |

**被砍掉的维度及理由**：
- 不扫多个算子 —— 第一阶段只验证「框架能正确测出曲线」，不是产出算子横向对比。
- 不扫端点 —— 留后续。
- 不扫 QP / 核数 / dtype —— 留后续。
- 不做多卡扩展 —— 留后续。

### 2.5 最小测试矩阵

```
每种通信方式 × 1 个语义明确的操作 × 5–7 档规模 × 2 卡
```

每配置点 ≥6 次独立进程重复。**不预设总数**；规模档位的具体取值由该通信方式的对齐要求与单消息上限决定，并在 Config 里显式写出。

**语义必须可比才允许横比**（`API_AUDIT.md` §5）：

- AIV URMA 的 `--perf_type p2p` 是**两卡对称收发（双流并发）**，与 UDMA 的单向 `put`、UB_MEM 的单向 `read`/`write` **语义不同**，不可直接比带宽；
- 只有**同 `timing_scope`** 且**完成语义相同**的记录才能进同一张图；
- `T_submit` 与 `T_e2e` **不是带宽口径**，`algbw` 必须为空（schema 强制）。

### 2.6 输出指标

| 指标 | 说明 |
| --- | --- |
| `latency_us{min, median, p95, p99}` | nearest-rank 分位 |
| `algbw_GBps` / `busbw_GBps` | 分子定义与 bus_factor 必须落盘 |
| `knee_point_bytes` | 拐点（提取规则必须写在报告里） |
| `max_size_bytes` + `over_limit_error` | 规模上限与越界报错码（若该通信方式有硬上限） |

### 2.7 技术限制

1. 小包段数据质量风险（§0 约束 1）—— 小包结论只在本卡数下成立。
2. 缓存命中抬高带宽 —— 必须做防护。
3. 残余争用无法排除 —— 报告必须声明。
4. bus_factor / peak 禁止自行定义。

---

## 3. 统一结果格式与统计规则

### 3.1 记录字段（一条记录 = 一个测量点）

| 组 | 字段 |
| --- | --- |
| **标识** | `record_id`、`scenario_id`、`task_id`、`backend_id`、`timestamp` |
| **配置** | `op`、`dtype`、`size_bytes`、`ranks`、`device_ids`、`resource_state`（S0/S1/S2）、`process_boundary` |
| **口径** | `timing_scope`（`T_submit`/`T_complete`/`T_e2e`）、`clock_source`、`cycles_per_us`、`completion_semantics` |
| **统计** | `repeats`、`warmup`、`samples`、`raw_samples[]`、`latency{min_us, p50_us, p95_us, p99_us}`、`latency.inliers{...}` |
| **派生** | `algbw_GBps`、`busbw_GBps`、`bus_factor`、`startup_segments{...}`、`knee_point_bytes` |
| **证据与环境** | `correctness_status`、`status`、`detail`、`exit_code`、`device_model`、`cann_version`、`driver_version`、`backend_commit`、`binary_sha256`、`evidence_uri` |

【事实】与 `Distribution/cross-repo/02-measurement-standard.md` §7 的强制落盘字段对齐，并补齐 `resource_state`、`process_boundary`、`completion_semantics`。

### 3.2 原始数据保存

- 每个测量点一个目录：`<results>/<run_id>/raw/<task_id>/`，内含 `task.json`（完整配置）、原生日志、`raw_samples.jsonl`（逐次原始样本）、`binaries.sha256`、设备快照、`command.txt`。
- 汇总层：`records.jsonl`（一行一条记录）+ `status.csv`（一行一任务，**含未通过项**）+ `results.csv`（仅 pass 项）。
- **未通过的项目不填耗时**（沿用现有项目做法，`Distribution/A5-calibration-results-20261231/README.zh.md`）。

### 3.3 统计规则

| 层次 | 规则 |
| --- | --- |
| 内层（同一进程内的迭代） | 沿用 `median_5x_min5_v1`（样本 ≥5 且中位数 >0 时剔除 > 5×median）。【事实】asc-comm 已有 C++/Python 双实现（`tools/asccomm_api_bench/src/legacy/inlier_statistics.h:30-58`、`scripts/profiling/inlier_statistics.py:16-80`）。**同一项目内只用这一套** |
| 外层（独立进程重复） | 每层独立进程，**不合并内层迭代**；跨进程用 median + 分位 |
| 分位数 | nearest-rank（`ceil(p·n) − 1`） |
| 多 rank | 时延取**最慢 rank**；带宽取各 rank 平均 |
| 长尾 | 单点 > 1.5× 判为长尾，需归因 |
| 首次 / 稳态 | **只报倍数**，不报绝对值 |

**均值 / 中位数 / P95 的用法**：`p50_us` 是横比主口径；`p95_us`/`p99_us` 看尾部风险；mean 仅作对照（`raw_mean_us` 与 `mean_us` 必须分列）；**不得用 min 代表稳态，不得用 p95 代替 p50 做横比**。

> **`p50_us` 与 `inliers.median_us` 不是同一个量，不要混用。**
> `p50_us` 是 **nearest-rank** p50（`index = ceil(0.5·n) − 1`，与 asc-comm `p50_time_us` 同口径）；`inliers.median_us` 是内点规则用的**算术中位数**。偶数样本时两者不同。实现见 `benchmark/stats.py::latency_summary`。

### 3.4 可复现与可横比

1. **provenance 必填**：`backend_commit`、`binary_sha256`、`cann_version`、`driver_version`、`device_model`、`device_ids`。
2. **口径四元组必填**：`timing_scope` / `clock_source` / `cycles_per_us` / `completion_semantics`。
3. **横比合法性由程序判定**：口径、SDK、完成语义、`process_boundary` 不同的记录**禁止进入同一张对比图**。
4. **原始样本可复算**：任何聚合值必须能从 `raw_samples[]` 重算。
5. **缺测显式化**：`unsupported` / `unavailable` / `build_failed` / `not_started` 各带 `reason`；缺测率是报告必填项。

---

## 4. 端点术语（GM / UB）

**本项目统一使用 `GM` 与 `UB`，不使用 `HBM`。**

【事实】上游 shmem 的端点枚举与命令行**只接受 `HBM` / `UB` 两个值**：

- `shmem/examples/benchmark/suite/p2p_types.h:73-74` —— `// HBM and UB identify the memory of each transfer endpoint.` / `enum class p2p_memory_t : uint32_t { HBM, UB };`
- `shmem/examples/benchmark/suite/host/case/p2p/p2p_host.cpp:206-209` —— `{{"HBM", Memory::HBM}, {"UB", Memory::UB}}` 传给 `read_choice<Memory>(args, "source-memory", memory)`

因此：

- **Config 与结果字段一律写 `GM` / `UB`**；
- 适配层负责 **GM → `HBM`** 的映射；
- 结果里同时落盘 `upstream_arg_value`（`HBM`），便于回溯到上游日志；
- 【事实】现有项目已采用同一约定（`ascend-comm-benchmark/CALIBRATION.md:46`：「HBM 表示 GM」）。

端点组合扫描本身属后续阶段（§5），本节只固定术语与映射规则。

---

## 5. 后续待研究（本轮不设计）

以下方向**不在第一阶段**，本轮只记录方向与触发条件，不做方案设计：

| 方向 | 说明 |
| --- | --- |
| 扩展到其他通信方式 | 触发条件：第一阶段端到端跑通并通过评审 |
| 源端/目标端组合（GM/UB） | 触发条件：至少两种通信方式已接入 |
| 多卡扩展（4 卡 / 8 卡） | 触发条件：目标机器具备相应拓扑 |
| 竞争态场景 | 【事实】前提假设本身待验证：三条路径的通知是否为同一硬件资源，仓库未说明（`Distribution/cross-repo/06-gaps-and-risks.md` V8）。**先分析必要性再决定是否做** |
| 真实通算融合场景 | **本阶段不选基座、不引入融合专属依赖、不实现融合 Kernel。** 待研究缺口两条：① 缺少「真实业务算子形态」的融合场景；② 缺少「让出 AIV 资源的代价」结论。**后续方案由人工另行决定。** |
