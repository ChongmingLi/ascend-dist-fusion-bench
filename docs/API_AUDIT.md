# API_AUDIT — 四种通信方式的 API、调用流程与测试可行性审计

> 阶段一必须覆盖 **AIV / AICPU / CCU / UDMA**。本文是实施前的审计，**全部基于代码与远程实测，不是 README 推测**。
> 标注约定见 `PROJECT_DESIGN.md` 抬头。
> 审计日期：2026-12-31；远程环境：`l00887844@192.168.45.37`，Triton-Ascend Dev Container，**CANN 9.2.0**（`/usr/local/Ascend/cann-9.2.0`），7× Ascend950PR。

---

## 0. 结论摘要

| 通信方式 | 载体 | T_submit | T_complete | S0 | S1 | 可行性 |
| --- | --- | :-: | :-: | :-: | :-: | --- |
| **AIV** UB_MEM | `asc-comm/examples/aicore/asccomm/11_asccomm_ubmem_perf` | ✗ | ✓ | ✓ | ✗ | **已跑通** |
| **AIV** URMA | `asc-comm/examples/aicore/asccomm/09_asccomm_urma_normal_api_perf` | ✓ | ✓ | ✓ | ✗ | 需搬运头文件后构建 |
| **AICPU** | `asc-comm/examples/aicpu_ts/aicpu_ts_direct/*` | ✓ | ✓ | ✓ | ✗ | **依赖最重，见 §3.3** |
| **CCU** | `asc-comm/examples/ccu/ccu_direct/*` | ✗ | ✓ | ✓ | ✗ | **样例无计时，见 §4.2** |
| **UDMA** | `shmem/examples/shmem_perftest/udma_perftest` | ✓ | ✓ | ✗ | ✗ | **已跑通** |

**关键共性**：四种方式**都能分离「提交」与「完成」**（AIV UB_MEM 与 CCU direct 除外），这正是启动开销问题的核心。**四种方式都无法测 S1（资源就绪后首次调用）** —— 预热轮数都是编译期/固定常量，不可配为 0。

---

## 1. AIV

### 1.1 AIV UB_MEM（已跑通）

【事实】`asc-comm/examples/aicore/asccomm/11_asccomm_ubmem_perf/`

| 项 | 内容 | 依据 |
| --- | --- | --- |
| 通信机制 | HCCL Resource API 建 `COMM_PROTOCOL_UB_MEM` 通道 + AIV `DataCopy`（MTE 搬运） | `README.md:5` |
| 进程模型 | **单进程内 fork rank 0/1**，分别用 Device 0/1；跨机模式才需多进程 | `README.md:7` |
| 计时 | `GetSystemCycle()` 记录 `rounds` 轮总 `Cycles`，**不含预热、Host 下发与校验**；取所有 block 最大值；950 系统计数器 1 GHz | `README.md`「性能统计方法」 |
| 口径 | `--metric lat` = 每轮等写回完成后做全流水同步；`--metric bw` = 每轮等写回完成后直接下一轮。**两者都等写回** → 只有 `T_complete` | 同上 |
| 预热 | 固定 `min(100, rounds)`，**不可配** → S1 不可测 | 同上 |
| 校验 | 逐字节 pattern；两卡都通过才输出性能数据 | 同上 |
| 输出 | `PERF_DATA \| Rank=.. \| API=.. \| ...` + `RESULT \| Example=ubmem_perf \| Status=PASS` + `perf_data_rank0.csv`（**带表头**） | 实测 |
| 依赖 | `find_package(ASC)` + CANN 的 `hcomm` / `hccl` / `ascendcl`；**不需要 MPI、不需要自定义算子包** | `CMakeLists.txt` |
| CANN 版本 | README 标注「>= CANN 9.3.0」，但**样例无任何版本门禁**（grep 为空），**实测 CANN 9.2.0 构建并跑通** | 实测 + `DEPENDENCY_DESIGN.md` |

**实测（2026-12-31，降级门控）**：1 MiB / `block_dim=1` / `bw` / `rounds=40` → read 36.0296 GB/s、write 22.2867 GB/s；32 B~64 MiB 六档全通过。详见 `IMPLEMENTATION_PLAN.md` §1.5.1。

### 1.2 AIV URMA（需搬运头文件后构建）

【事实】`asc-comm/examples/aicore/asccomm/09_asccomm_urma_normal_api_perf/`

| 项 | 内容 | 依据 |
| --- | --- | --- |
| 接口 | `write`（`write_nbi`）、`read`（`read_nbi`）、`notify`（`write_with_notify_nbi`） | `README.md:45-49` |
| **口径分离** | `lat` = **纯提交路径时延，末尾不含 drain**（`final` 方式的末尾 commit 也在段外）→ **`T_submit`**；`bw` = 末尾一次 drain 等收尾完成才停表 → **`T_complete`** | `README.md:51-54, 61-63` |
| **提交策略** | `commit=inline`（每次发起即敲 doorbell）/ `final`（`commit=false` 只写 SQE，段末统一一次 commit）→ **可直接量化「批量提交摊薄门铃」的收益** | `README.md:56-59` |
| 拓扑 | `--perf_type p2p`（**两卡对称收发，双流并发口径**）/ `ring`（单向环） | `README.md:9-18, 123` |
| 进程模型 | 单进程 fork 全部 rank，**不需要 MPI** | `README.md:146` |
| 执行节奏 | 逐档串行：重铺初值 → barrier → launch → sync → barrier → 校验（**校验在计时外**） | `README.md:91-102` |
| 预热 | 固定 `min(100, rounds)` → S1 不可测 | `README.md:61` |
| 计时 | `GetSystemCycle`；`AvgCycles = Cycles/Rounds`；`SingleCoreTime = AvgCycles/1000`；`Bandwidth = DataSize/SingleCoreTime/1000` | `README.md:69-71` |
| 内存 | 各档共用 2 GB 注册内存，按绝对偏移划分 source/write/read/notify/flag | `README.md:73-89` |
| 依赖 | `find_package(ASC)` + CANN `asc/include/comm_api/aicore`、`comm_api`、`pkg_inc`、`include`、`include/hcomm`；**另需 `asccomm/asccomm.h`** | `CMakeLists.txt` + 源码 `#include` |
| **`asccomm.h` 位置** | `asc-comm/include/aicore/asccomm/asccomm.h`（39 KB）；`include/aicore/` 共 8 个头 | 仓库 |
| utils 依赖 | `utils/{check,hccl_comm_init,process_manager,rank_sync,arg_parser,perf_result,perf_topology}.h` —— 全部在 `examples/aicore/utils/`（9 个头，已随 UB_MEM 搬运） | 源码 `#include` |

> **注意**：`p2p` 是**双流并发**口径（两卡互相收发），与 UDMA 的单向 `put`、UB_MEM 的单向 `read`/`write` **语义不同**，横向比较时必须标注。

---

## 2. UDMA（已跑通）

【事实】`shmem/examples/shmem_perftest/udma_perftest/`

| 项 | 内容 | 依据 |
| --- | --- | --- |
| 接口 | `put` / `bi_put` / `get` / `bi_get` / `put_signal` / `put_value` / `put_reduce`（`aclshmemx_udma_*_nbi`） | `README.md`「测试目的」 |
| **口径分离** | `--metric bw`：`prof_start → loop(*_nbi) → quiet → prof_end`，**窗口含 quiet** → `T_complete`；`--metric lat`：**接口下发时延，不含完成等待** → `T_submit` | `README.md`「Metric 口径说明」 |
| **四形态** | `--metric lat` + `-t put` 一次遍历 `plain` / `qp` / `defer` / `submit` 四种接口形态（quiet 不计时） | `README.md`「时延路径的接口遍历」 |
| 进程模型 | **每个 PE 一个进程**（`--pe-id`），用 `--ipport tcp://...` bootstrap，**不需要 MPI** | `README.md` + `remote/run_udma_sweep.sh` |
| 预热 | 固定 `PERFTEST_WARMUP_ITERS = 100`，**不可配** → S1 不可测 | `shmem/examples/utils/perftest_common_types.h:15` |
| CSV | 仅 `SHMEM_CYCLE_PROF_PE` 指定的 PE 写 `output/udma_<metric>_<op>_<dtype>[_qpN]_<pe>.csv` | `README.md` |
| 限制 | 仅 Ascend 950PR/950DT；**只测 HBM（DEVICE_SIDE），不支持 D2H / HOST_SIDE DRAM** | `README.md`「DRAM / D2H 内存约束」 |
| 远程状态 | `~/shmem/build/bin/udma_perftest` **已构建**（`c6a1fff9`）；需 `LD_LIBRARY_PATH` 含 `~/shmem/build/lib`（否则 `libshmem.so` not found） | 实测 |

**实测（2026-12-31）**：64 B / `put` / `lat` / `batch=100` / `loop=40`：

```
[LAT][plain]  PE0: 0.413 us
[LAT][qp]     PE0: 0.410 us
[LAT][defer]  PE0: 0.010 us
[LAT][submit] PE0: 0.384 us
```

`defer` 比 `plain` 快约 **41×**，与历史报告 R7（`report.md:438`）方向一致。

> **未测 S0**：perftest 没有「仅初始化」的测量模式。S0（进程端到端墙钟）由**核心**用 `run_native` 的墙钟单独测，不走本后端。

---

## 3. AICPU

### 3.1 可用资产

【事实】`asc-comm/examples/aicpu_ts/aicpu_ts_direct/`

| 资产 | 内容 |
| --- | --- |
| 集合通信样例 | `allgather` / `allreduce` / `alltoall` / `alltoallv` / `reduce_scatter` |
| perftest | `udma_perftest`（7 个 AICPU C ABI 接口）、`sdma_perftest` |
| 计时工具 | `utils/aicpu_timing.h` |
| 构建入口 | `build.sh`（`--vendor=cust --ops=... --custom_ops_path=...`） |

### 3.2 API 与计时机制

【事实】`examples/aicpu_ts/aicpu_ts_direct/udma_perftest/README.md:7-16` —— 7 个接口：

| 参数值 | AICPU 接口 |
| --- | --- |
| `write` | `asccomm_write_on_thread` |
| `write_reduce` | `asccomm_write_reduce_on_thread` |
| `write_with_notify` | `asccomm_write_with_notify_on_thread` |
| `write_reduce_with_notify` | `asccomm_write_reduce_with_notify_on_thread` |
| `read` | `asccomm_read_on_thread` |
| `read_reduce` | `asccomm_read_reduce_on_thread` |
| `batch_transfer` | `asccomm_batch_transfer_on_thread` |

【事实】Host 入口准备算子参数，**AICPU kernel 执行测试并计时**（`README.md:37`）。

【事实】`utils/aicpu_timing.h`：

- `NowNs()` = `clock_gettime(CLOCK_MONOTONIC_RAW)`（`:22-27`）
- `AsmCntvc` = `mrs cntvct_el0`、`AsmCntfrq` = `mrs cntfrq_el0`（`:29-31`）→ **设备侧计数器**
- `WaitForLocalRtsq()` = 轮询 `DRV_SQCQ_PROP_SQ_HEAD` 直到等于先前取到的 `SQ_TAIL`，带 `CUSTOM_TIMEOUT`（`:33-70`）→ **本地 RTSQ 排空**

→ 有 `--drain` 开关即可分离 **T_submit（drain 关）/ T_complete（drain 开）**。

### 3.3 阻塞项（必须记录，不得因此把 AICPU 移出阶段一）

| # | 阻塞 | 依据 | 性质 |
| --- | --- | --- | --- |
| A1 | **需要 HCOMM 源码树**：`${HCOMM_POD_INCLUDE_DIRS}`、`${HCOMM_SOURCE_DIR}/include` | `udma_perftest/CMakeLists.txt:20-31` | 依赖（可搬运） |
| A2 | **需要编译并安装自定义算子包**：`build.sh --vendor=cust --ops=udma_perftest_aicpu` → `build_out/*.run --install --install-path=<...>` | `README.md:43-60` | 依赖（可做） |
| A3 | **必须关闭 AICPU 算子验签**：`npu-smi set -t custom-op-secverify-enable -i 0 -d 1` + `npu-smi set -t custom-op-secverify-mode -i 0 -d 0`，**需以 root 在物理机执行** | `README.md:69-80` | **环境修改 —— 按 `remote-npu-work` skill 约定，未经用户明确同意不得执行** |
| A4 | 编译带 `-Werror`（CANN 9.2.0 头文件差异可能触发） | `udma_perftest/CMakeLists.txt` | 风险 |
| A5 | CANN 版本：README 标注 9.3.0+（同 UB_MEM，实测可能 9.2.0 可用） | `README.md:41` | 待验证 |
| A6 | 远程**没有 asc-comm 仓库**，也**没有 HCOMM 源码** | 实测 | 需搬运 |

---

## 4. CCU

### 4.1 可用资产

【事实】`asc-comm/examples/ccu/ccu_direct/` 共 14 个样例：

`01_allgather` / `02_allgather_mesh1d_mem2mem` / `03_allgather_nhr1d_mem2mem` / `04_allreduce` / `05_all_to_all` / `06_all_to_allv` / `07_all_to_all_vc` / `08_broadcast` / `09_reduce_scatter` / `10_ccu_transfer` / `11_allgather_add` / `12_add_allgather` / `13_ccu_flow_control` / `14_matmul_allreduce`

### 4.2 关键发现：样例**不做性能测量**

【事实】对 14 个样例全部检索 `GetSystemCycle` / `aclrtEventElapsedTime` / `EventRecord`，**命中数全部为 0**。

`01_allgather` 的实现流程（`README.md:41-49`）第 6 步是「同步 Stream 后将结果拷贝回 Host 侧并打印」—— 只有正确性，没有计时与多轮循环。

**因此 CCU 的启动开销/带宽测量有两条路**：

| 路线 | 做法 | 代价 |
| --- | --- | --- |
| **A（推荐）** | 在 `01_allgather` 的**私有副本**上加计时补丁（`aclrtRecordEvent` + warmup/iterations 循环 + `aclrtEventElapsedTime`），沿用 `fusion/p1_fusion.py` 的「精确匹配 + 计数断言」补丁模式 | 需自主实现计时；补丁点清晰（`main.asc:266` 的 `<<<>>>` 与 `:336` 的 `aclrtSynchronizeStream`） |
| **B** | 用 `asc-comm/tools/asccomm_api_bench -engine ccu_sched`（Event + kernel Wait 双口径，`framework = event − wait` 配对相减） | 需正式 MC2 SDK（`MC2_BENCH_SDK_ROOT`）+ MPI + 自定义算子包；工具演进快（17 次提交） |

### 4.3 CCU 硬约束

| 项 | 内容 | 依据 |
| --- | --- | --- |
| CANN 版本 | 950PR/950DT **>= CANN 9.1.0**（比 UB_MEM 的 9.3.0 声明宽松） | `01_allgather/README.md:11-14` |
| **必须 `HCCL_OP_EXPANSION_MODE=CCU_SCHED`** | 否则 `HcclGetHcclBuffer` 返回空，资源申请阶段失败 | `01_allgather/run.sh:23-26` |
| rank 上限 | 不超过 `CCU_MAX_RANK_SIZE`（当前样例为 16） | `README.md:39` |
| 数据类型 | FP32 | `README.md:36` |
| 直调方式 | `CcuAllGatherMesh1DMem2MemKernel<<<schd, insHandle, stream>>>` | `main.asc:266` |

> **与本项目隔离层的冲突**：本项目的执行器会 unset 继承环境；`HCCL_OP_EXPANSION_MODE` 必须**按后端可配置**，否则 CCU 起不来。

---

## 5. 跨方式可比性矩阵

| 维度 | AIV UB_MEM | AIV URMA | AICPU | CCU | UDMA |
| --- | --- | --- | --- | --- | --- |
| 计时原语 | `GetSystemCycle` | `GetSystemCycle` | `cntvct_el0` + `CLOCK_MONOTONIC_RAW` | `aclrtEvent`（+ kernel `GetSystemCycle` 若走路线 B） | shmem 内置 prof（device cycle） |
| cycles_per_us | 1000 | 1000 | 由 `cntfrq_el0` 读出 | — | 1000 |
| T_submit | ✗ | ✓（`lat`） | ✓（`--drain` 关） | ✗（样例无计时） | ✓（`lat`） |
| T_complete | ✓ | ✓（`bw`） | ✓（`--drain` 开） | ✓（需自加计时） | ✓（`bw`） |
| 语义 | 单向 read/write | **双流对称**（p2p） | 远端读写 / 集合通信 | 集合通信 | 单向 put/get 等 |
| 进程模型 | 单进程 fork | 单进程 fork | Host + AICPU kernel | 单进程 | **每 PE 一进程** |
| 需要 MPI | ✗ | ✗ | ✗ | ✗ | ✗ |
| 需要自定义算子包 | ✗ | ✗ | **✓** | ✗（路线 A） | ✗ |
| S0 可测 | ✓（核心墙钟） | ✓ | ✓ | ✓ | ✗（无仅初始化模式） |
| S1 可测 | ✗ | ✗ | ✗ | ✗ | ✗ |

**横比规则**（docs/SCENARIO_DESIGN.md §3.4）：

1. 只有**同口径**（`timing_scope` 相同）且**完成语义相同**的记录才能进同一张图；
2. AIV URMA 的 `p2p` 是**双流并发**，与 UDMA 单向 `put` 不可直接比带宽；
3. `cycles_per_us` 必须落盘，禁止跨 SoC 硬编码；
4. `T_submit` 与 `T_e2e` **不是带宽口径**，`algbw` 必须为空。

---

## 6. 实施顺序（分批，不因障碍删除任何一种）

| 批次 | 内容 | 依赖 | 状态 |
| --- | --- | --- | --- |
| **1** | AIV UB_MEM | CANN hcomm/hccl | ✅ 已跑通（7/8 pass） |
| **1** | UDMA | 远程 shmem 已构建 | ✅ 已跑通（首任务 pass，四形态分解到手） |
| **2** | AIV URMA | 搬运 `include/aicore`（8 头）+ 复用 `examples/aicore/utils`（9 头），构建 | 待做 |
| **3** | CCU | 路线 A：`01_allgather` 私有副本加计时补丁 | 待做 |
| **4** | AICPU | 搬运 HCOMM 源码 + 自定义算子包 + **关闭验签（需用户授权）** | 待做；A3 未授权前只能做构建验证 |

**任何一种方式若最终无法实测，必须记录具体原因与待解决问题，不得从阶段一目标中删除。**
