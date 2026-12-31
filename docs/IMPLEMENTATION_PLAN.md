# IMPLEMENTATION_PLAN — 分阶段实施计划

> 配套：`PROJECT_DESIGN.md`、`SCENARIO_DESIGN.md`、`DEPENDENCY_DESIGN.md`、[`API_AUDIT.md`](API_AUDIT.md)。
> **本轮只交付设计文档与阶段 1 实现，不做阶段 2 的设计。**
>
> **硬性门禁**：每个阶段必须在**真实昇腾 NPU 环境**验证通过后，才能进入下一阶段。禁止在设计未确认、基础测试未跑通时一次性生成大量测试任务。
>
> **核心原则：四种通信方式（AIV / AICPU / CCU / UDMA）全部纳入阶段 1，按依赖轻重分批；不为未来功能提前设计复杂框架。**

---

## 0. 阶段总览

| 阶段 | 目标 | 规模 | 状态 |
| --- | --- | --- | --- |
| **0** | 设计审计与方案确认（含四种通信方式 API 审计） | 0 个测试任务 | ✅ 完成 |
| **1** | **AIV / AICPU / CCU / UDMA 四种通信方式**的端到端测试（场景一 + 场景二） | 每种方式少量代表性配置点 | 🔄 进行中 |
| **2** | 后续方向（端点 / 多卡 / 竞争态 / 融合） | 待定 | ❌ 需单独评审 |

**不允许因为某一种方式暂时存在技术障碍就把它从阶段 1 目标中删除** —— 无法实测的能力必须记录具体原因与待解决问题（见 §1.1 与 `API_AUDIT.md` §3.3）。

---

## 阶段 0：设计审计与方案确认

### 交付内容

| 交付物 | 状态 |
| --- | --- |
| `docs/PROJECT_DESIGN.md` | ✅ |
| `docs/SCENARIO_DESIGN.md` | ✅ |
| `docs/DEPENDENCY_DESIGN.md` | ✅ |
| `docs/API_AUDIT.md`（四种通信方式 API / 调用流程 / 提交与同步机制 / 测试可行性） | ✅ |
| `docs/IMPLEMENTATION_PLAN.md` | ✅ 本文 |
| 审计结论（可复用 / 需重写 / 依赖取舍 / 场景可行性 / 待决策） | ✅ 随文档一并提交 |

### 测试方法

静态代码审计：逐文件阅读现有项目与依赖仓；用 `A5_STANDALONE=1` 本地调用 `matrix()` 复算任务矩阵核对声称任务数；直接读 `asc-comm` / `shmem` 源码验证关键约束；对 CCU 的 14 个样例全量检索计时原语（命中数全为 0）。

### 验收标准

1. 文档齐备，每份都能回答任务书对应章节的问题。
2. **每个测试场景都能回答一个明确的性能问题。**
3. 涉及通信 API / 设备侧实现 / 硬件能力的结论都有 `路径:行` 依据，或显式标为【待验证】/【未找到】。
4. 测试矩阵的每个维度都写明了存在必要性。
5. 未修改、未删除现有项目任何代码。

### 依赖条件

只读访问现有项目与依赖仓。【已确认】本机**无 NPU** —— 本轮无法验证任何设备侧行为。

### 技术风险

| 风险 | 处置 |
| --- | --- |
| 现有仓库在审计期间继续演进（已发生：HEAD 从 `8ffa49a` 变为 `7106246`） | 文档抬头记录 commit；实施前必须重新核对 HEAD 与引用行号 |
| 证据库引用为启发式校验 | 关键结论已回到源码二次核对；实施阶段继续抽检 |
| 本机无 NPU，设备侧结论无法本轮验证 | 全部标为【待验证】，列入阶段 1 验收 |

---

## 阶段 1：四种通信方式的端到端测试

### 1.1 分批实施顺序（四种方式全部在阶段 1 内）

| 批次 | 通信方式 | 载体 | 依赖 | 状态 |
| --- | --- | --- | --- | --- |
| **1** | **AIV** UB_MEM | `11_asccomm_ubmem_perf` | CANN `hcomm`/`hccl`/`ascendcl`；不需要 MPI、不需要自定义算子包 | ✅ **已跑通**（§1.5.1） |
| **1** | **UDMA** | `shmem/examples/shmem_perftest/udma_perftest` | 远程 shmem 已构建；补 `LD_LIBRARY_PATH` | ✅ **已跑通**（§1.5.2） |
| **2** | **AIV** URMA | `09_asccomm_urma_normal_api_perf` | 需 `asccomm/asccomm.h`（`asc-comm/include/aicore/`，8 个头）+ `examples/aicore/utils`（9 个头，已随 UB_MEM 搬运） | 待做 |
| **3** | **CCU** | `ccu_direct/01_allgather` 私有副本 + 自加计时 | 样例**无任何计时**（14 个样例计时命中数全为 0）；必须 `HCCL_OP_EXPANSION_MODE=CCU_SCHED` | 待做 |
| **4** | **AICPU** | `aicpu_ts_direct/udma_perftest` | 需 HCOMM 源码 + 自定义算子包 + **关闭 AICPU 算子验签（环境修改，需用户授权）** | 待做；未授权前只做构建验证 |

**为什么不走 `asccomm_api_bench` 做 CCU/AICPU 集合通信**：它需要正式 MC2 SDK（`MC2_BENCH_SDK_ROOT`）+ MPI + 自定义算子包，且工具演进快（17 次提交）。CCU 改走「`ccu_direct` 私有副本 + 自加计时」，依赖面显著收窄且计时边界完全自主。

**AICPU 的硬阻塞（记录，不删除该方式）**：关闭 AICPU 算子验签需要 `npu-smi set -t custom-op-secverify-enable/-mode`，属**环境修改**；按 `remote-npu-work` skill 约定，未经用户明确同意不得执行。详见 `API_AUDIT.md` §3.3。

### 1.2 各方式可测的状态与口径

按 `API_AUDIT.md` §5，如实记录，**不支持的组合标 `unsupported` + 原因，不得用别的状态顶替**：

| 通信方式 | T_submit | T_complete | S0 | S1 | 语义 |
| --- | :-: | :-: | :-: | :-: | --- |
| AIV UB_MEM | ✗ | ✓ | ✓ | ✗ | 单向 read/write |
| AIV URMA | ✓ | ✓ | ✓ | ✗ | **双流对称**（p2p） |
| AICPU | ✓ | ✓ | ✓ | ✗ | 远端读写 / 集合通信 |
| CCU | ✗ | ✓ | ✓ | ✗ | 集合通信 |
| UDMA | ✓ | ✓ | ✗ | ✗ | 单向 put/get 等 |

**四种方式的 S1 都不可测** —— 预热轮数都是固定常量（UB_MEM/URMA `min(100, rounds)`、UDMA `PERFTEST_WARMUP_ITERS=100`），不可配为 0。这是阶段一的**共同结论**。

### 1.3 交付内容

1. **Benchmark 核心**：配置解析、任务执行、设备门控、超时、结果落盘、归档。
2. **统一计时边界**：口径标注（`T_submit` / `T_complete` / `T_e2e`）、窗口内含什么、哪些动作排除在外。
3. **统一结果 schema**：`records.jsonl` + `status.csv` + `results.csv` + 原始样本 + provenance。
4. **四个 backend**：每个只负责命令构造 + 原生回执解析 + 正确性判定，**核心零改动**。
5. **Config**：规模、轮数、warmup、设备、门控、backend 选项。
6. **场景一 + 场景二** 的最小实现。
7. **最小报告**：结果表 + 未通过清单 + **程序推导的数据质量清单**。

### 1.4 涉及的代码模块

`benchmark/`、`backends/{ubmem,urma,ccu,aicpu,udma}/`、`configs/`、`results/`、`scripts/`。

### 1.5 验收标准

| # | 标准 |
| --- | --- |
| 1 | **四种通信方式**在真实 NPU 上端到端跑通，或留下可复核的阻塞记录（含具体原因与待解决问题） |
| 2 | 首次（S1）与稳态（S2）分开记录；S1 不可测时标 `unsupported` + 原因 |
| 3 | S0 单列，未与 per-call 混算；S0 与 `T_submit` **不报 algbw** |
| 4 | 统一 schema 落盘完整；口径四元组 100% 齐全 |
| 5 | 原始样本可复算出所有聚合值，偏差 = 0 |
| 6 | 分段字段：能独立测量的填值，不能的为 `null` + `reason`；**无推算伪造** |
| 7 | 每配置点 ≥6 次独立进程重复；非单调点已复测或标 `suspect` |
| 8 | `unsupported` / `unavailable` 各有可解释 `reason`；缺测率写入报告 |
| 9 | 报告含强制「数据质量清单」章节 |
| 10 | 未生成规模全扫描；四种方式各自只用少量代表性规模 |
| 11 | 通过 `DEPENDENCY_DESIGN.md` §2.1 复用边界判定：把上游可执行程序换掉后，本项目的计时、编排、结果格式仍然成立 |
| 12 | **横比合法性**：只有同 `timing_scope` 且完成语义相同的记录才能进同一张图；AIV URMA 的双流对称口径不得与 UDMA 单向 `put` 直接比带宽 |

### 1.6 依赖条件

| 依赖 | 状态 |
| --- | --- |
| 真实昇腾 NPU（≥2 卡，组内 UB 互联） | 必须 |
| CANN + 驱动 + `npu-smi` | 必须 |
| asc-comm @ `f192bd81`（含 `include/aicore` 与 `examples/aicore`） | AIV URMA / CCU / AICPU 需要 |
| shmem @ `c6a1fff9`（远程已构建） | UDMA 需要 |
| HCOMM 源码 | **AICPU 需要**（`${HCOMM_SOURCE_DIR}/include`） |
| 关闭 AICPU 算子验签 | **AICPU 需要，且属环境修改，需用户授权** |
| MPICH | **本阶段不需要**（四种载体都不用 MPI） |

### 1.7 技术风险

| # | 风险 | 缓解 |
| --- | --- | --- |
| 1 | 某种方式在目标机跑不通（构建或运行时） | 分批推进；失败记录原因，不删除该方式；先做最小构建 + 单点运行验证 |
| 2 | **AICPU 需关闭验签**（环境修改） | 只诊断并提出方案，等用户授权；未授权前只做构建验证 |
| 3 | **CCU 样例无计时**，需自加 | 私有副本 + 「精确匹配 + 计数断言」补丁；补丁点已定位（`main.asc:266` 的 `<<<>>>`、`:336` 的 `aclrtSynchronizeStream`） |
| 4 | 卡对状态异常导致 `aclrtSetDevice` 报 `507033` | 门控检查 Health/占用并**换卡对重试**；记 `unavailable` + 原因，不记 `failed` |
| 5 | 门控窗口被抢占 | 门控策略可配置；缺测率是验收项而非失败项；必要时用 `scope=degraded` 并在报告里标 ERROR |
| 6 | 打点污染小包 | 整窗打点 + 除以轮数 + 必要时减基线 |
| 7 | **过早抽象** | backend 选择只用字典；不实现插件发现、能力矩阵、通用展开器 |

---

## 1.5.1 AIV UB_MEM 完成记录（2026-12-31，远程 CANN 9.2.0）

**运行配置**：`configs/stage1_ubmem_degraded.json`（**降级门控** `scope=degraded`：`health=any`、`max_usage_pct=100`）。

> **该批数据是 degraded，不得用于标定结论，也不得与 calibration 数据混用。** 报告已自动产出对应 ERROR 条目。

**结果：`pass 7/8`**（唯一非 pass 是故意保留的 `S1-first-read-4KiB` → `unsupported`）。
独立校验器 `scripts/validate_results.py` **exit=0**。

| task_id | 状态/口径 | 规模 | p50 us | p95 us | algbw GB/s |
| --- | --- | ---: | ---: | ---: | ---: |
| `S0-init-read-4KiB` | S0_init/T_e2e | 4 KiB | 4359385.971 | 4976163.387 | —（非带宽口径） |
| `S1-first-read-4KiB` | S1_first/T_complete | 4 KiB | — | — | unsupported |
| `S2-steady-read-32B` | S2_steady/T_complete | 32 B | 0.710 | 0.787 | 0.043 |
| `S2-steady-read-4KiB` | S2_steady/T_complete | 4 KiB | 0.980 | 1.074 | 4.104 |
| `S2-steady-read-64KiB` | S2_steady/T_complete | 64 KiB | 2.477 | 2.602 | 26.121 |
| `S2-steady-read-1MiB` | S2_steady/T_complete | 1 MiB | 28.972 | 52.798 | 31.595 |
| `S2-steady-read-16MiB` | S2_steady/T_complete | 16 MiB | 448.883 | 612.452 | 35.235 |
| `S2-steady-read-64MiB` | S2_steady/T_complete | 64 MiB | 1981.373 | 2414.592 | 31.851 |

**构建事实**：`CMAKE_ASC_COMPILER=/usr/local/Ascend/cann-9.2.0/bin/bisheng`，`[100%] Built target ubmem_perf`；`ldd` 全部解析到 CANN 9.2.0，无 `not found`。README 标注「>= CANN 9.3.0」是**文档表述**，样例无任何版本门禁（grep 为空）。

**已知环境问题（只诊断，未修复）**：卡对 (2,3) 上 `aclrtSetDevice` 报 `507033 = ACL_ERROR_RT_DEV_SETUP_ERROR`；换 (4,6) 即通过。门控已支持换卡对重试。

## 1.5.2 UDMA 完成记录（2026-12-31，远程 CANN 9.2.0）

**运行配置**：`configs/stage1_udma_degraded.json`（降级门控）。

**首批实测（64 B / `put` / `lat` / `batch=100` / `loop=40`）** —— 拿到 **T_submit 的四形态分解**：

```
[LAT][plain]  PE0: 0.413 us
[LAT][qp]     PE0: 0.410 us
[LAT][defer]  PE0: 0.010 us
[LAT][submit] PE0: 0.384 us
```

`defer` 比 `plain` 快约 **41×**，与历史报告 R7 方向一致。

**运行中发现的两类失败（均已正确分类并换对重试）**：

- `aclrtSetDevice(device_id) failed: 507033` → 设备设置失败
- `aclshmemx_init_attr(ACLSHMEMX_INIT_WITH_DEFAULT, &attributes) failed: -3`（pe0）与 `507033`（pe1）**同时出现** → 分类器从**任一 PE** 识别设备问题并重试，行为正确

## 1.5.3 AIV URMA 完成记录（2026-12-31，远程 CANN 9.2.0）

**构建**：`scripts/build_urma.sh` 在私有树里拼出 `asccomm.h` 期望的安装布局
（`include/comm_api/aicore/` + `impl/comm_api/aicore/asccomm/{impl,common}`），
并用「精确匹配 + 计数断言」给 CMakeLists 加一行 include。
`[100%] Built target urma_normal_api_perf`，sha256 `63ef2fd5…`。

**运行配置**：`configs/stage1_urma_degraded.json`（降级门控 `scope=degraded`）。

**结果：`pass 6/9`**；独立校验器 `scripts/validate_results.py` **9 条记录 0 问题**。

| task_id | 状态/口径 | 规模 | p50 us | p95 us | algbw GB/s |
| --- | --- | ---: | ---: | ---: | ---: |
| `S2-lat-write-64B-inline` | S2/T_submit | 64 B | 0.595 | 1.036 | — |
| `S2-lat-write-64B-final` | S2/T_submit | 64 B | **0.256** | 0.747 | — |
| `S2-lat-write-4096B-inline` | S2/T_submit | 4 KiB | 0.404 | 0.546 | — |
| `S2-lat-write-4096B-final` | S2/T_submit | 4 KiB | **0.181** | 0.364 | — |
| `S2-bw-write-64B-inline` | S2/T_complete | 64 B | 0.665 | 1.039 | 0.085 |
| `S2-bw-write-4096B-inline` | S2/T_complete | 4 KiB | 0.658 | 1.109 | 5.581 |
| `S2-bw-write-1048576B-inline` | S2/T_complete | 1 MiB | — | — | 超时（已给 600 s，待重跑） |
| `S0-init-write-4KiB` | S0/T_e2e | 4 KiB | — | — | 超时（已给 600 s，待重跑） |
| `S1-first-write-4KiB` | S1 | 4 KiB | — | — | unsupported |

**启动开销的关键结果**：`commit=final`（只写 SQE、段末统一一次 commit）比
`commit=inline`（每次发起即敲 doorbell）快约 **2.2–2.3×** —— 64 B 0.595→0.256 us、
4 KiB 0.404→0.181 us。这直接量化了「批量提交摊薄门铃」的收益。

> 该批数据是 **degraded**，不得用于标定结论；报告已自动产出对应 ERROR 条目。
> `p2p` 是**两卡对称收发**口径，与 UDMA 单向 `put` 不可直接比带宽。

**实跑发现并修复的两个报告 bug**：

1. 单调性检查只按 `op` 分组，把 **T_complete 的 64 B** 与 **T_submit 的 4 KiB** 拿来做比较，
   报出无意义的「非单调」告警 —— 跨口径比较是设计明令禁止的（`SCENARIO_DESIGN.md` §3.4）。
   现改为按 `(op, timing_scope)` 分组。
2. 未通过清单的 `detail` 列含 `|` 未转义，破坏 Markdown 表格。

另：validation 行实跑带后缀 `PASS (checked 0MB per region)`，解析器只取第一个 token；
测试夹具已换成真实运行输出。

---

## 阶段 2：后续方向（**本轮只列方向，不做设计**）

| 方向 | 触发条件 | 说明 |
| --- | --- | --- |
| 源端/目标端组合（GM/UB） | 四种方式已接入 | 术语与映射规则已在 `SCENARIO_DESIGN.md` §4 固定 |
| 多卡扩展（4 卡 / 8 卡） | 目标机器具备相应拓扑 | 【事实】现有 8 卡 43 项全缺 |
| 竞争态场景 | 先完成必要性分析 | 【事实】前提假设本身待验证：三条路径的通知是否为同一硬件资源，仓库未说明（`Distribution/cross-repo/06-gaps-and-risks.md` V8） |
| 真实通算融合场景 | **本轮不选基座、不引入融合专属依赖、不实现融合 Kernel** | 待研究缺口两条：① 缺少「真实业务算子形态」的融合场景；② 缺少「让出 AIV 资源的代价」结论。**后续方案由人工另行决定** |
| 跨机 | 视需求 | 现有全部为本地回环地址 |
| dtype 扫描 | 视需求 | 独立研究问题 |

**每进入一个方向前需单独评审，不在本计划内预设方案。**

---

## 附：全阶段通用约束

1. **每阶段必须在真实 NPU 上验证通过才能进入下一阶段。**
2. **禁止一次性生成大量测试任务**；不预设任务总数，规模由各通信方式的能力与评审决定。
3. **禁止修改上游仓库**（`asc-comm` / `shmem` / `hccl_api_test` 保持只读）；补丁只打在私有副本，且必须「精确匹配 + 计数断言」。
4. **禁止引入 `hccl_api_test`。**
5. **禁止把上游测试套件包装成本项目实现**；复用边界见 `DEPENDENCY_DESIGN.md` §2。
6. **核心调度 / 计时 / 结果采集必须自主。**
7. **不预设结论**：所有数值必须来自实测；无法测量的标 `null` + `reason`，不得推算伪造。
8. **文档与代码同步**：每个阶段结束时更新 `docs/`。
9. **不纳入融合场景专属依赖**（如 `ops-tensor`、Catlass）；融合基座本轮不选。
10. **四种通信方式都在阶段 1 范围内**；无法实测的能力记录具体原因与待解决问题，不得删除。
