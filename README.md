# ascend-dist-fusion-bench

Ascend Distributed Compute-Communication Fusion Benchmark。

设计文档在 [`docs/`](docs/)：先读 `PROJECT_DESIGN.md`，再读 `SCENARIO_DESIGN.md`。

## 当前状态

**阶段 1（进行中）**：Benchmark 核心骨架已落地，**尚未接入任何通信实现**。

已落地（不依赖 NPU，本地可验证）：

| 模块 | 内容 |
| --- | --- |
| `benchmark/stats.py` | `median_5x_min5_v1` 内点规则、nearest-rank 分位、algbw 公式（口径对齐 asc-comm，不自行发明） |
| `benchmark/schema.py` | 统一结果记录的必填字段校验 + **原始样本可复算校验** |
| `benchmark/config.py` | JSON 配置加载与校验（不硬编码规模与设备） |
| `benchmark/runner.py` | 独立进程执行 + 进程组级超时 + 证据落盘 |
| `benchmark/collect.py` | `records.jsonl` / `status.csv` / `results.csv` 分层落盘 |
| `backends/base.py` | 通信实现契约（最小集，无插件/注册表） |
| `scripts/validate_results.py` | 独立校验器：schema + 复算 |
| `tests/` | 40 个离线单测 |

## 本地检查（无需 NPU）

```bash
python -m unittest discover -s tests
python scripts/validate_results.py results/<run_id>/records.jsonl
```

只依赖 Python ≥3.10 标准库。

## 阻塞项

| # | 阻塞 | 说明 |
| --- | --- | --- |
| 1 | **D1 未决策** | 第一阶段选哪一种通信方式（`docs/IMPLEMENTATION_PLAN.md` §1.1）：shmem UDMA P2P 或 asc-comm AIV UB_MEM |
| 2 | **无 NPU 环境** | 阶段门禁要求真实昇腾 NPU 验证通过；本机无法验证任何设备侧行为 |

`backends/` 目前只有契约，`configs/example.json` 只是形状示例（`backend` 字段为 `TBD-D1`），**不可运行**。

## 目录

```
docs/        设计文档
benchmark/   Benchmark 核心：执行、计时、结果采集
backends/    通信实现：每种通信方式一个目录
configs/     测试参数配置
results/     测试结果与原始数据（不入库）
scripts/     构建、运行、校验辅助脚本
tests/       离线单测
```

## 约束

- 允许依赖 `asc-comm` 与 `shmem`；**禁止依赖 `hccl_api_test`**。
- 核心调度 / 计时 / 结果采集必须自主；上游代码复用边界见 `docs/DEPENDENCY_DESIGN.md` §2。
- 计时边界明确、正确性校验、原始数据保存、统一结果格式、依赖版本锁定、不支持场景必须记录原因 —— 六条为硬性规范。
