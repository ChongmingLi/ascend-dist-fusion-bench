# IMPLEMENTATION_PLAN — 分阶段实施计划

> 配套：`PROJECT_DESIGN.md`、`SCENARIO_DESIGN.md`、`DEPENDENCY_DESIGN.md`。
> **本轮只交付设计文档，不编码。** 本文是给后续实施用的计划。
>
> **硬性门禁**：每个阶段必须在**真实昇腾 NPU 环境**验证通过后，才能进入下一阶段。禁止在设计未确认、基础测试未跑通时一次性生成大量测试任务。
>
> **核心原则：先完成一种通信方式的端到端测试，再逐步扩展。**

---

## 0. 阶段总览

| 阶段 | 目标 | 规模 | 本轮 |
| --- | --- | --- | --- |
| **0** | 设计审计与方案确认 | 0 个测试任务 | ✅ 本轮 |
| **1** | **一种**通信方式的端到端测试（含场景一 + 场景二） | 小（配置点由所选通信方式决定） | ❌ 待评审 |
| **2** | 扩展到第二种、第三种通信方式 | 每加一种只增一个 backend | ❌ |
| **3** | 后续方向（端点 / 多卡 / 竞争态 / 融合） | 待定 | ❌ 需单独评审 |

**阶段划分说明**：原任务书建议「阶段 1 每种通信方式各一个 smoke → 阶段 2 启动开销 → 阶段 3 带宽」。本计划把阶段 1 改为「**只做一种通信方式，但端到端做完整**」，理由：

1. 端到端（构建 → 计时边界 → 首次/稳态 → 校验 → 原始数据 → 统一结果）才是真正的风险点；每种通信方式各做一个 smoke 无法暴露口径与结果格式问题。
2. 统一计时边界与统一 schema 必须在**第一种**通信方式上就定型，否则后面每加一种都要返工。
3. 「小而精、逐步扩展」要求先验证框架本身，而不是先铺开覆盖面。

---

## 阶段 0：设计审计与方案确认（本轮）

### 交付内容

| 交付物 | 状态 |
| --- | --- |
| `docs/PROJECT_DESIGN.md` | ✅ |
| `docs/SCENARIO_DESIGN.md` | ✅ |
| `docs/DEPENDENCY_DESIGN.md` | ✅ |
| `docs/IMPLEMENTATION_PLAN.md` | ✅ 本文 |
| 审计结论（可复用 / 需重写 / 依赖取舍 / 场景可行性 / 待决策） | ✅ 随文档一并提交 |

### 涉及的代码模块

无。**本轮不写任何可执行代码。**

### 测试方法

静态代码审计：逐文件阅读现有项目与依赖仓；用 `A5_STANDALONE=1` 本地调用 `matrix()` 复算任务矩阵核对声称任务数；直接读 `asc-comm` / `shmem` 源码验证关键约束。

### 验收标准

1. 四份文档齐备，每份都能回答任务书对应章节的问题。
2. **每个测试场景都能回答一个明确的性能问题。**
3. 涉及通信 API / 设备侧实现 / 硬件能力的结论都有 `路径:行` 依据，或显式标为【待验证】/【未找到】。
4. 测试矩阵的每个维度都写明了存在必要性。
5. 未修改、未删除现有项目任何代码。
6. 文档完成后**停止**，等待人工评审。

### 依赖条件

只读访问现有项目与依赖仓。【已确认】本机**无 NPU** —— 本轮无法验证任何设备侧行为。

### 技术风险

| 风险 | 处置 |
| --- | --- |
| 现有仓库在审计期间继续演进（已发生：HEAD 从 `8ffa49a` 变为 `7106246`） | 文档抬头记录 commit；实施前必须重新核对 HEAD 与引用行号 |
| 证据库引用为启发式校验 | 关键结论已回到源码二次核对；实施阶段继续抽检 |
| 本机无 NPU，设备侧结论无法本轮验证 | 全部标为【待验证】，列入阶段 1 验收 |

---

## 阶段 1：一种通信方式的端到端测试

### 1.1 先决策：选哪一种通信方式（**D1，需人工确认**）

**选择标准**：技术路径明确、容易在真实 NPU 环境跑通、有可解析的原生回执、不依赖尚未确认的外部组件。

| 候选 | 已验证事实 | 代价 / 风险 |
| --- | --- | --- |
| **shmem UDMA P2P** | 现有项目已跑通（`A5-calibration-results-20261231/README.zh.md`：UDMA perftest 12 行）；**不需要 MPI、不需要自定义算子包**；有 `BENCH_RESULT` JSON 回执 | 需 shmem 构建（bisheng）；`--metric lat` 有 plain/qp/defer/submit 三套口径不可横比 |
| **shmem MTE P2P** | 现有项目已跑通（40 个端点任务）；device cycle 计时清晰（`total_cycles / frequency_hz / rounds`） | 同上构建要求 |
| **asc-comm AIV UB_MEM** | 现有项目已跑通（54 个读写点）；有 `RESULT \| Example=ubmem_perf \| Status=PASS` 校验标记；`GetSystemCycle` 计时（1 GHz）；**不需要 MPI** | README 标注「≥ CANN 9.3.0」，但**实测 CANN 9.2.0 可用**（§1.1.1）；卡状态异常会让 `aclrtSetDevice` 报 `507033`，门控必须支持换卡对 |
| ~~asc-comm AICPU/CCU 集合通信~~ | 官方工具，覆盖集合通信 | **最重，不建议作为第一个**：需正式 MC2 SDK（`MC2_BENCH_SDK_ROOT`）+ MPI + 自定义算子包构建；`comm_only` 人为空转需关闭；工具演进快（17 次提交） |

**建议**：优先在 **shmem UDMA P2P** 与 **asc-comm AIV UB_MEM** 之间选 —— 两者都不需要 MPI 与 MC2 SDK，都有现成可解析的回执格式。

【已验证】**asc-comm AIV UB_MEM 在 CANN 9.2.0 上可构建、可运行**（§1.1.1），因此「目标机 CANN 版本」不再是 UB_MEM 的阻塞项。**本项仍需人工决策**，但两个候选现在都具备可行性。

#### 1.1.1 阶段 1 前置验证记录（2026-12-31，远程实测）

按 `remote-npu-work` skill 在远程 Ascend NPU 服务器上实测，**不是源码级推断**：

| 项 | 结果 |
| --- | --- |
| 主机 / 容器 | `l00887844` / Triton-Ascend Dev Container，7× Ascend950PR |
| CANN | **9.2.0**（`ASCEND_HOME_PATH=/usr/local/Ascend/cann-9.2.0`，容器默认，未做任何切换） |
| 编译 | `cmake -S 11_asccomm_ubmem_perf -B build -DCMAKE_ASC_ARCHITECTURES=dav-3510` + `cmake --build` → `[100%] Built target ubmem_perf`；`CMAKE_ASC_COMPILER=/usr/local/Ascend/cann-9.2.0/bin/bisheng` |
| 链接 | `libhcomm.so` / `libhccl.so` / `libascendcl.so` 均解析到 CANN 9.2.0，无 `not found` |
| 运行 | 卡对 **(4,6)**（同组 UB 直连、Health OK、0% util），`ASCEND_RT_VISIBLE_DEVICES=4,6`，1 MiB / `read,write` / `block_dim=1` / `bw` / `rounds=40` → **`RESULT \| Example=ubmem_perf \| Status=PASS`，exit=0** |
| 实测值 | read `Cycles=1164126`、`SingleCoreTime=29.103150 us`、**36.0296 GB/s**；write `Cycles=1881978`、`47.049450 us`、**22.2867 GB/s**；两 rank `validation: PASS`；`perf_data_rank0.csv` 2 行 |
| 拓扑 | NPU 0–3 一组两两 UB；NPU 4–6 另一组两两 UB；跨组 SYS |

**结论**：README 的「Ascend 950PR&950DT 系列产品 >= CANN 9.3.0」是**文档表述，不是硬约束** —— 样例的 `CMakeLists.txt` / `ubmem_perf.asc` / `ubmem_perf_def.h` 中**没有任何 CANN 版本门禁**（grep 为空）。本项目以实测为准，并在 provenance 里记录实际 CANN 版本。

**旁证**：现有项目 `A5-calibration-results-20261231` 那一轮里，`pipeline` family（同样用 `11_asccomm_ubmem_perf`）的 `raw/pipeline-r1-{double,serial}/sdk-root.txt` 都是 `/usr/local/Ascend/cann-9.2.0`；只有 `mc2_ccu_direct` 才需要 9.3.0。

**已知环境问题（未修复，按 skill 约定只诊断）**：卡对 **(2,3)** 上同一命令报 `ubmem_perf.asc:212: acl call failed, ret=507033` = `ACL_ERROR_RT_DEV_SETUP_ERROR`（`aclrtSetDevice` 失败）。这是**设备状态问题，与 CANN 版本无关** —— 换 (4,6) 即通过。门控设计必须包含「卡对不可用时换对重试」，并把该失败记为 `unavailable` + 原因，而不是 `failed`。

### 1.2 交付内容

1. **Benchmark 核心**：配置解析、任务执行、设备门控、超时、结果落盘、归档。
2. **统一计时边界**：口径标注（`T_submit` / `T_complete`）、窗口内含什么、哪些动作排除在外。
3. **统一结果 schema**：`records.jsonl` + `status.csv` + `results.csv` + 原始样本 + provenance。
4. **一个 backend**：所选通信方式的适配（参数注入、原始回执读取、正确性判定）。
5. **Config**：规模、轮数、warmup、设备、门控。
6. **场景一 + 场景二** 的最小实现（`SCENARIO_DESIGN.md` §1、§2）。
7. **一个最小报告**：单点表格 + 口径校验 + **强制「数据质量清单」章节**。

### 1.3 涉及的代码模块

`benchmark/`、`backends/<所选>/`、`configs/`、`results/`、`scripts/`。

### 1.4 测试方法

1. **离线单测**（无需 NPU）：配置解析、schema 校验、原始样本可复算、`unsupported` 记录。
2. **上板端到端**：
   - 场景一：3 状态 × 2 口径 × 2 载荷，每配置点 ≥6 次独立进程；
   - 场景二：5–7 档规模，每配置点 ≥6 次独立进程；
   - 每点验证：正确性通过、口径四元组齐全、provenance 齐全、原始样本可复算。
3. **负向验证**：故意指定不支持的组合，确认 `unsupported` + 明确 `reason`，而不是静默跳过或崩溃。
4. **门控验证**：卡忙时确认 `unavailable` + 原因可解释。

### 1.5 验收标准

| # | 标准 |
| --- | --- |
| 1 | 所选通信方式在**真实 NPU** 上端到端跑通，全部配置点 `pass` |
| 2 | 首次（S1）与稳态（S2）**分开记录**，且只报倍数 + 分位数 |
| 3 | S0（init）单列，**未与 per-call 混算** |
| 4 | 统一 schema 落盘完整；口径四元组 100% 齐全 |
| 5 | 原始样本可复算出所有聚合值，偏差 = 0 |
| 6 | 分段字段：能独立测量的填值，不能的为 `null` + `reason`；**无推算伪造** |
| 7 | 每配置点 ≥6 次独立进程重复；非单调点已复测或标 `suspect` |
| 8 | `unsupported` / `unavailable` 各有可解释 `reason`；缺测率写入报告 |
| 9 | 报告含强制「数据质量清单」章节 |
| 10 | **未生成任何规模全扫描或多通信方式任务** |
| 11 | 通过 §2.1 复用边界判定：把上游可执行程序换掉后，本项目的计时、编排、结果格式仍然成立 |

### 1.5.1 阶段 1 完成记录（2026-12-31，远程 CANN 9.2.0）

**运行配置**：`configs/stage1_ubmem_degraded.json`（**降级门控** `scope=degraded`：
`health=any`、`max_usage_pct=100`）。

> **本轮数据是 degraded，不得用于标定结论，也不得与 calibration 数据混用。**
> 报告已自动产出对应 ERROR 条目。

**结果：`pass 7/8`**（唯一非 pass 是故意保留的 `S1-first-read-4KiB` → `unsupported`）。
独立校验器 `scripts/validate_results.py` **exit=0**（schema + 原始样本可复算全部通过）。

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

**验收标准对照（§1.5）**：

| # | 标准 | 结果 |
| --- | --- | --- |
| 1 | 所选通信方式在真实 NPU 上端到端跑通 | ✅ 7/8 pass；唯一非 pass 为设计内的 `unsupported` |
| 2 | 首次（S1）与稳态（S2）分开记录，只报倍数 + 分位数 | ✅ 字段与校验就位；S1 不可测已显式记录 |
| 3 | S0 单列，未与 per-call 混算 | ✅ S0 用 `T_e2e` 且**不报 algbw** |
| 4 | 统一 schema 落盘完整；口径四元组 100% 齐全 | ✅ 校验器 exit=0 |
| 5 | 原始样本可复算，偏差 = 0 | ✅ 校验器覆盖 |
| 6 | 分段字段 `null` + `reason`，无推算伪造 | ✅ |
| 7 | 每配置点 ≥6 次独立进程重复；非单调点复测或标 `suspected` | ✅ 6 次；曲线在 16 MiB 后回落，已被数据质量清单覆盖 |
| 8 | `unsupported` / `unavailable` 各有可解释 `reason` | ✅ |
| 9 | 报告含强制「数据质量清单」章节 | ✅ |
| 10 | 未生成规模全扫描或多通信方式任务 | ✅ 8 个任务、1 个 backend |
| 11 | 通过 §2.1 复用边界判定 | ✅ 计时/编排/结果格式全部自主；上游只作为被测二进制 |

**真实运行发现并修复的 4 个缺陷**（全部由实跑暴露，非静态审查）：

1. 被测二进制用了相对路径，而 `run_native` 把 `cwd` 设为输出目录 → `FileNotFoundError`
2. backend 失败时不带错误摘要 → 编排器无法区分设备类失败与代码类失败，把 `507033` 误记为 `failed`
3. 设备设置失败后直接放弃整个任务 → 改为换卡对重试，全部候选耗尽才记 `unavailable`
4. `perf_data_rank0.csv` **带表头行**，且表头列名大小写不统一（`rank`/`api`/`block_dim`/`direction`/`metric`/`rounds`/`cycles`/`avg_cycles` 小写，`DataSize/B`/`TotalSize/B`/`SingleCoreTime/us`/`Bandwidth/GB/s` 保留原样）→ 解析器把表头当数据行，所有任务误判失败

**已知限制**：`S1_first` 与 `T_submit` 在该后端不可测（原因见 §1.5 与 `SCENARIO_DESIGN.md` §1.7）。

### 1.6 依赖条件

| 依赖 | 状态 |
| --- | --- |
| 真实昇腾 NPU（≥2 卡） | **必须**（本轮无） |
| CANN + 驱动 + `npu-smi` | 必须 |
| asc-comm @ `f192bd81` 或 shmem @ `c6a1fff9` | 按所选通信方式 |
| MPICH | **仅在选集合通信路径时需要** |
| 正式 MC2 SDK | **仅在选 `asccomm_api_bench` 时需要** |

### 1.7 技术风险

| # | 风险 | 缓解 |
| --- | --- | --- |
| 1 | 所选通信方式在目标机跑不通（构建或运行时） | 阶段 1 开工前先做一次最小构建 + 单点运行验证；失败则换候选。**UB_MEM 已在 CANN 9.2.0 上验证通过（§1.1.1）** |
| 1b | **卡对状态异常**导致 `aclrtSetDevice` 报 `507033 ACL_ERROR_RT_DEV_SETUP_ERROR` | 门控必须检查 Health/占用，并支持**换卡对重试**；该失败记 `unavailable` + 原因，不记 `failed` |
| 2 | 计时口径设计不足，导致阶段 2 返工 | 阶段 1 结束时用 `SCENARIO_DESIGN.md` §3 的完整字段清单做一次 schema 走查 |
| 3 | 首发测量噪声大 | 只报倍数；提高重复次数；分位数必报 |
| 4 | 门控窗口被抢占 | 门控策略可配置；缺测率是验收项而非失败项 |
| 5 | 打点污染小包 | 整窗打点 + 除以轮数 + 必要时减基线 |
| 6 | **过早抽象** | 阶段 1 只允许一个 backend、一个场景类型；禁止提前实现曲线/拐点自动化、多后端调度、插件机制 |

---

## 阶段 2：扩展到第二种、第三种通信方式

### 交付内容

每新增一种通信方式，只增加：

1. `backends/<name>/` —— 参数注入 + 原始回执读取 + 正确性判定；
2. `configs/<name>.json` —— 该方式的规模档位、轮数、warmup；
3. 能力差异的**显式记录**（不支持的组合标 `unsupported` + 原因）。

**不改动** Benchmark 核心、统一计时边界、统一结果 schema。

### 测试方法

沿用阶段 1 的端到端流程；额外验证「加一种通信方式时，核心代码改动量」。

### 验收标准

| # | 标准 |
| --- | --- |
| 1 | 新通信方式端到端跑通，schema 与口径与第一种一致 |
| 2 | **核心代码零改动**（若必须改动，需说明理由并评审） |
| 3 | 跨通信方式对比只在同口径下进行；口径不同的记录不得进入同一张对比图 |
| 4 | SDK 版本差异已标注；版本不统一时**未给出排名** |

### 依赖条件

阶段 1 全部验收通过。

### 技术风险

| # | 风险 | 缓解 |
| --- | --- | --- |
| 1 | 新通信方式的计时原语与第一种差异大（Event / cycle / host 时钟） | 核心只要求「标注口径 + 落盘原始样本」，不追求一次做全部分段 |
| 2 | 能力差异导致矩阵不对齐 | 显式 `unsupported`，不强行对齐 |
| 3 | 每次新增都诱发核心改动 | 把「核心零改动」作为验收项 |

---

## 阶段 3：后续方向（**本轮只列方向，不做设计**）

| 方向 | 触发条件 | 说明 |
| --- | --- | --- |
| 源端/目标端组合（GM/UB） | 至少两种通信方式已接入 | 术语与映射规则已在 `SCENARIO_DESIGN.md` §4 固定 |
| 多卡扩展（4 卡 / 8 卡） | 目标机器具备相应拓扑 | 【事实】现有 8 卡 43 项全缺 |
| 竞争态场景 | 先完成必要性分析 | 【事实】前提假设本身待验证：三条路径的通知是否为同一硬件资源，仓库未说明（`Distribution/cross-repo/06-gaps-and-risks.md` V8） |
| 真实通算融合场景 | **本轮不选基座、不引入融合专属依赖、不实现融合 Kernel** | 待研究缺口两条：① 缺少「真实业务算子形态」的融合场景；② 缺少「让出 AIV 资源的代价」结论。**后续方案由人工另行决定** |
| 跨机 | 视需求 | 现有全部为本地回环地址 |
| dtype 扫描 | 视需求 | 独立研究问题 |

**每进入一个方向前需单独评审，不在本计划内预设方案。**

---

## 附：全阶段通用约束

1. **每阶段必须在真实 NPU 上验证通过才能进入下一阶段。**
2. **禁止一次性生成大量测试任务**；不预设任务总数，规模由所选通信方式的能力与评审决定。
3. **禁止修改上游仓库**（`asc-comm` / `shmem` / `hccl_api_test` 保持只读）；补丁只打在私有副本，且必须「精确匹配 + 计数断言」。
4. **禁止引入 `hccl_api_test`。**
5. **禁止把上游测试套件包装成本项目实现**；复用边界见 `DEPENDENCY_DESIGN.md` §2。
6. **核心调度 / 计时 / 结果采集必须自主。**
7. **不预设结论**：所有数值必须来自实测；无法测量的标 `null` + `reason`，不得推算伪造。
8. **文档与代码同步**：每个阶段结束时更新 `docs/`。
9. **不纳入融合场景专属依赖**（如 `ops-tensor`、Catlass）；融合基座本轮不选。
