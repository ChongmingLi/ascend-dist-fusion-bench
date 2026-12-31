# DEPENDENCY_DESIGN — 依赖约束与代码复用边界

> 配套：`PROJECT_DESIGN.md`、`SCENARIO_DESIGN.md`、`IMPLEMENTATION_PLAN.md`。
> 证据基线与标注约定见 `PROJECT_DESIGN.md` 抬头。
> **本文只覆盖第一阶段需要的依赖。融合场景专属依赖本轮不分析。**

---

## 1. 依赖约束总览

| 依赖 | 结论 | 用途 |
| --- | --- | --- |
| **asc-comm** | **允许** | AIV / AICPU_TS / CCU 数据面；自带 `tools/asccomm_api_bench` |
| **shmem** | **允许** | UDMA / SDMA / MTE / RDMA / SIMT device API；perftest 与 benchmark |
| **hccl_api_test** | **禁止** | 个人维护的代码仓，不得作为基础依赖 |
| CANN / 驱动 | 必须（服务器预装） | 底座 |
| MPICH | 按需 | 仅集合通信路径需要；shmem 的 P2P 路径不用 MPI |

【事实】`asc-comm` 与 `shmem` 是**并列**的两个设备侧通信库，彼此无依赖；`CANN` 是两者共同底座。

**本阶段不引入**：`ops-tensor`、Catlass 等融合场景专属依赖（融合基座本轮不选，见 `SCENARIO_DESIGN.md` §5）。

---

## 2. 上游代码复用边界（**本项目的核心约束**）

### 2.1 判定标准

> **如果把上游可执行程序整个换掉，本项目的计时、编排、结果格式是否还成立？**
>
> - 成立 → 本项目有自主核心，合规。
> - 不成立 → 只是 wrapper，不合规。

### 2.2 允许的复用方式

| 允许 | 理由 |
| --- | --- |
| 复用上游的**设备侧 kernel / 通信原语实现** | 通信方式本身的实现就是**被测对象** |
| 复用上游的**构建系统**（cmake 目标、编译选项） | 减少重复劳动，不影响测量口径 |
| 复用上游的**正确性校验逻辑**（逐字节 pattern / golden 比较） | 校验算法可复用，但**判定与记录由本项目做** |
| 把上游可执行程序作为**被测二进制**调用 | 这是测量的对象，不是测量的框架 |

### 2.3 必须自主实现（不可由依赖提供）

| # | 必须自主 | 为什么 |
| --- | --- | --- |
| 1 | **计时边界**（何时打点、窗口内含什么、哪些动作排除在外） | 上游各自的口径互不可比；口径是本项目的结论基础 |
| 2 | **任务编排**（跑什么、跑几次、什么顺序、门控、超时、重试） | 上游只管自己那一个测试 |
| 3 | **参数注入**（规模、轮数、warmup 的统一来源） | 【事实】上游样例的档位与轮数常量各自硬编码，无法直接拼成统一矩阵 |
| 4 | **结果采集与统一 schema** | 【事实】上游 CSV 列名/单位异构；直接采用就无法横向比较 |
| 5 | **原始样本落盘** | 聚合值必须可复算 |
| 6 | **首次 / 稳态分离** | 上游普遍只报稳态 |
| 7 | **正确性判定与记录** | 可以复用上游校验算法，但「通过/不通过」的判定与落盘由本项目负责 |
| 8 | **不支持场景的显式记录** | `unsupported` / `unavailable` + `reason` |
| 9 | **依赖管理与 provenance** | commit / sha256 / CANN 版本 |

### 2.4 禁止的复用方式

| 禁止 | 说明 |
| --- | --- |
| **把上游测试程序的输出 CSV 直接当作本项目结果** | 口径、列名、统计规则都不受本项目控制 |
| **只写一个 wrapper 转发参数、解析上游输出，就宣称完成该通信方式的 Benchmark** | 违反 §2.1 判定标准 |
| **依赖上游的统计口径作为本项目口径** | 内点过滤、分位数、带宽公式必须由本项目定义并可从原始样本复算 |
| **把上游完整测试套件包装成本项目的全部实现** | 任务书约束 |
| **引入 `hccl_api_test`** | 见 §5 |
| **修改上游仓库** | 保持只读；补丁只打在私有副本，且必须「精确匹配 + 计数断言」 |

---

## 3. asc-comm 使用方式

【事实】`ASCCOMM_VERSION = 9.3.0`（`asc-comm/version.cmake:11`），commit `f192bd81`。

| 用途 | 位置 | 说明 |
| --- | --- | --- |
| AIV P2P（URMA / UB_MEM / RoCE / work queue） | `examples/aicore/asccomm/01-12`、`examples/aicore/asccomm_work_queue/01-04` | 设备侧实现与 host 样例 |
| AIV AIN | `examples/aicore/ain/01_basic_ring` | AIN 语义 |
| AICPU_TS | `examples/aicpu_ts/aicpu_ts_direct/{allgather,allreduce,alltoall,alltoallv,reduce_scatter,sdma_perftest,udma_perftest}` | 含 AICPU 侧 UDMA / SDMA perftest |
| CCU 直调 | `examples/ccu/ccu_direct/01-14` | CCU `<<<>>>` 直调路径 |
| 集合通信 bench 工具 | `tools/asccomm_api_bench/` | 见下 |

### 3.1 `tools/asccomm_api_bench` 的使用边界

【事实】它是 asc-comm 自带的 MC2 性能测试工具（`tools/asccomm_api_bench/README.md:1-72`）：入口 `run_alg_bench.sh`，支持 `aicpu_ts` / `ccu_sched` 两个引擎与 5–6 个算子，`-mode hccl` / `-mode all` 生成 HCCL 对照，结果在 `build_out/runs/<时间戳>_<场景>/report/`。

**使用边界**：

1. **只作为被测对象**，不作为框架（§2.4）。
2. **必须锁 commit** —— 该工具演进快（`git log -- tools/asccomm_api_bench` 共 17 次提交）。
3. **必须显式关闭人为延迟** —— 【事实】`custom_op_aicpu/op_kernel/hccl_api_test_measurement.h.in` 定义 `HCCL_API_TEST_COMMIT_DELAY_NOPS = 5000000`，`comm_only` 下会在 Commit 前空转 500 万 cycle，此时 Event 时间不可当时延。
4. **依赖正式 MC2 SDK** —— 【事实】`ASCCOMM_BUILD_MC2` 默认 OFF 且 `src/cc/` 无源码（`asc-comm/CMakeLists.txt:31`）；工具需要 `MC2_BENCH_SDK_ROOT` 指向已安装的正式 MC2 SDK，并要求 `MC2_BENCH_CXX11_ABI` 与之匹配（`tools/asccomm_api_bench/CMakeLists.txt:25-29`）。
5. **命名说明** —— asc-comm 内部存在 `hccl_api_test_measurement.h` / `HCCL_API_TEST_AUTO_COMMIT` 等命名，是**命名沿袭**，文件就在 asc-comm 自己仓库里，**不构成对 `hccl_api_test` 仓库的依赖**。

---

## 4. shmem 使用方式

【事实】commit `c6a1fff9`。**版本号自相矛盾**：`version.info` 写 `8.5.0.alpha001`，`VERSION` 文件写 `1.10.0` —— 只能以 commit 为准。

| 用途 | 位置 | 说明 |
| --- | --- | --- |
| device API | `include/device/{gm2gm,ub2gm}/engine/*` | UDMA / SDMA / MTE / RDMA / RMA / SIMT |
| perftest（9 个） | `examples/shmem_perftest/{udma,mte,sdma,rdma,rdma_atomic,ascendc,simt_rma,simt_rma_ub2gm,simt_udma}_perftest` | **仅作口径参考与交叉校验**，不作为主测量 |
| benchmark | `examples/benchmark/` | 含引擎适配层与 `p2p` / `broadcast` / `incast` / `alltoall` / `atomic` 五类 case |
| 构建 | `scripts/build.sh -examples -soc_type Ascend950`；`examples/benchmark/build.sh --soc-type Ascend950 --case <case> --engine <mte\|sdma\|udma\|rdma> --build-dir <dir>` | — |

### 4.1 perftest 不作为主测量的理由

【事实】`Distribution/cross-repo/06-gaps-and-risks.md`：

| 问题 | 编号 |
| --- | --- |
| 无 busbw | G2 |
| 无 ops/s | G3 |
| 无方差 / 分位数（只给均值与长尾判据） | G6 |
| cycle→us 多处硬编码（A2=50、950=1000） | R2 |
| 打点含 `pipe_barrier`，污染小包 | R3 |
| prof 缓冲仅 64 block | R4 |
| `lat` 三套口径不可横比（plain / qp / defer / submit） | `01-capability-matrix.md` §5 |

**用途**：① 口径定义的参考；② 交叉校验（同一配置下与本项目测量对照，偏差超阈值时触发排查）。

### 4.2 端点术语映射

见 `SCENARIO_DESIGN.md` §4：上游只接受 `HBM` / `UB`，本项目统一用 `GM` / `UB`，适配层做映射。

---

## 5. hccl_api_test 排除策略

### 5.1 排除方式

- **不 vendor、不 submodule、不运行时调用、不作为构建依赖。**
- 仅作为**历史参考资料**，用于了解测试方法。
- 现有项目的历史数据（`Distribution/A5-calibration-*-20261231/`）**保留为对照基线**，但在新项目报告里必须标注「来自已排除依赖的历史数据」。

### 5.2 现有项目的依赖点与替代映射（**必须全部替换**）

【事实】现有项目的 `direct` / `aicpu` / `aclnn` / `hccl` 四个 family 全部依赖它：

| 现有 family | 现有依赖点 | 替代方向 |
| --- | --- | --- |
| `direct` | `vendor/hccl_api_test/mc2_ccu_direct_bench/` | `asc-comm/examples/ccu/ccu_direct/01-10` |
| `aicpu` | `vendor/hccl_api_test/custom_op_aicpu/` | `asc-comm/tools/asccomm_api_bench/custom_op_aicpu/` |
| `aclnn` | `vendor/hccl_api_test/custom_op_ccu/` | `asc-comm/tools/asccomm_api_bench/custom_op_ccu/` |
| `hccl` | SDK 的 `tools/hccl_test`（**来自 CANN**）+ **`hccl_api_test/scripts/run_mpi_rank_isolated.sh`** | `asccomm_api_bench -mode hccl` / `-mode all`；rank 隔离脚本**自主实现** |

【注意】`hccl` family 的 rank 隔离脚本来自 hccl_api_test（`ascend-comm-benchmark/bench/p0.py:88-100`、`standalone/suite.py:165` 都用 `source/scripts/run_mpi_rank_isolated.sh`），所以**它同样必须被替换**。

### 5.3 可参考但不可依赖

| 内容 | 参考价值 |
| --- | --- |
| `run_benchmark_*.sh` 的启动分段方法（api 头 / 展开 / 尾 / kernel） | 高 —— 目前唯一能看到分段开销的路径 |
| `scripts/analyze_hccl_api_profiling.py` 的档位对齐规则 | 中 —— `bench/sweep.py:1-11` 已按同规则重新实现 |
| `p0_rank.h` 的逐 rank 采样思路 | 高 —— 但「往被测源码打补丁」本身应避免（见 §6.2） |
| 历史实测数据 | 高 —— 作为对照基线，必须标注来源 |

---

## 6. 自主实现清单

### 6.1 必须自主

见 §2.3 的 9 项。此外：

| 模块 | 内容 |
| --- | --- |
| Benchmark 核心 | 测试执行、计时、结果采集 |
| Config | 测试参数（规模、轮数、warmup、设备、门控） |
| Results | 原始样本 + 汇总 + 报告 |
| rank 隔离与设备映射 | 替代 `hccl_api_test/scripts/run_mpi_rank_isolated.sh` |

### 6.2 一个必须改变的做法：不要往被测源码打补丁

【事实】现有项目通过 `remote/p0_stage.py:13-40` 的 `instrument()` 往 `hccl_api_test` 的 `.cc` 里注入逐 rank 采样代码与 `p0_rank.h`。

**新项目应避免**，理由：

1. 打补丁要求「精确匹配 + 计数断言」，上游一次改动就全部失效；
2. 补丁会改变被测二进制的 SHA-256，使「同一配置的历史数据」不可比；
3. 逐 rank 采样应通过**外部手段**获得：设备打点 + 每 rank 独立日志 + 统一解析。

---

## 7. 版本锁定

| 依赖 | 锁定方式 | 当前值 | 备注 |
| --- | --- | --- | --- |
| asc-comm | **commit + 版本号双锁** | `f192bd81c128247ef3a5476aa9ce21c57884058f` / `ASCCOMM_VERSION 9.3.0` | `asccomm_api_bench` 演进快，必须锁 commit |
| shmem | **commit 锁**（不用版本号） | `c6a1fff90385e044347ff921ec9db1a27c731d27` | 版本号自相矛盾 |
| CANN | 记录 `ASCEND_HOME_PATH` + 版本字符串 | 现有实测混用 9.2.0 与 9.3.0~weekly | **优先统一到同一 SDK**；无法统一时不得给跨后端排名 |
| MPICH | 版本 + sha256 | 4.1.3 | 仅集合通信路径需要 |

**provenance 强制字段**：`backend_commit`、`binary_sha256`、`cann_version`、`driver_version`、`device_model`。

**构建隔离要求**（沿用现有项目做法）：多个自定义算子包**必须装到各自私有前缀**，因为 vendor 包同名（`ascend-comm-benchmark/standalone/backend.sh:62-63` 注释）。

---

## 8. 待决策

| # | 决策项 | 影响 | 现状 |
| --- | --- | --- | --- |
| D1 | **第一阶段选哪一种通信方式** | 决定阶段 1 的全部工作 | 候选与代价见 `IMPLEMENTATION_PLAN.md` 阶段 1 |
| D2 | **CANN 版本策略**：统一一套还是接受混用 | 跨后端对比是否可排名 | 现有 `direct` 用 9.3.0~weekly，其余 9.2.0 |
| D3 | **目标硬件**：950PR vs 950DT、2 卡是否够 | 决定规模与端点可达性 | 现有数据 4 卡、8 卡 43 项全缺 |
| D4 | **正式 MC2 SDK 是否可用** | 若不可用，`asccomm_api_bench` 不可用 | 需在目标机确认 `MC2_BENCH_SDK_ROOT` 与 `MC2_BENCH_CXX11_ABI` |
| D5 | **`asccomm_api_bench` 锁多久 / 如何同步** | 锁 commit 后无法享受修复 | 17 次提交 |
| D6 | **控制面在外部 HCOMM** | barrier / signal 资源开销无法核对 | 需接受为已知盲区并写进报告 |
| D7 | **硬件规格缺失** | 各协议单消息上限、拓扑理论带宽无官方值 | 只能实测 |
| D8 | **是否保留 hccl_api_test 历史数据作对照** | 影响报告可读性 | 建议保留但强制标注来源 |
