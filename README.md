# ascend-dist-fusion-bench

Ascend Distributed Compute-Communication Fusion Benchmark。

设计文档在 [`docs/`](docs/)：先读 `PROJECT_DESIGN.md`，再读 `SCENARIO_DESIGN.md`。

## 当前状态

**阶段 1：asc-comm AIV UB_MEM 端到端**（`backend = aiv_ubmem`）。

| 模块 | 内容 |
| --- | --- |
| `benchmark/stats.py` | `median_5x_min5_v1` 内点规则、nearest-rank 分位、algbw（口径对齐 asc-comm，不自行发明） |
| `benchmark/schema.py` | 统一结果记录必填字段校验 + **原始样本可复算校验** |
| `benchmark/config.py` | JSON 配置加载与校验（不硬编码规模与设备） |
| `benchmark/runner.py` | 独立进程 + 进程组级超时 + 证据落盘 |
| `benchmark/gate.py` | npu-smi 健康/占用/UB 拓扑门控 + **候选卡对选择与换对重试** |
| `benchmark/orchestrate.py` | 重复、门控、样本聚合、记录生成 |
| `benchmark/report.py` | 结果表 + 未通过清单 + **程序推导的数据质量清单** |
| `benchmark/collect.py` | `records.jsonl` / `status.csv` / `results.csv` 分层落盘 |
| `backends/ubmem/` | UB_MEM 适配：命令构造 + 原生回执解析 + 正确性判定 |
| `scripts/validate_results.py` | 独立校验器：schema + 复算 |
| `tests/` | 78 个离线单测（解析器夹具取自远程真实运行输出） |

## 本地检查（无需 NPU）

```bash
python -m unittest discover -s tests
```

只依赖 Python ≥3.10 标准库。

## 在 NPU 主机上运行阶段 1

```bash
# 1) 构建 UB_MEM 样例（容器默认 CANN 9.2.0，无需 source）
bash scripts/build_ubmem.sh ~/asc-comm-examples/aicore .work/ubmem/build

# 2) 跑阶段 1
python3 scripts/run_stage1.py \
    --config configs/stage1_ubmem.json \
    --binary .work/ubmem/build/ubmem_perf \
    --results results/stage1-ubmem

# 3) 独立校验（schema + 原始样本可复算）
python3 scripts/validate_results.py results/stage1-ubmem/records.jsonl
```

## 已验证事实（2026-12-31，远程 CANN 9.2.0）

- `11_asccomm_ubmem_perf` 在 **CANN 9.2.0** 上构建成功并端到端跑通（README 标注「>= CANN 9.3.0」为文档表述，样例无版本门禁）
- 1 MiB / `block_dim=1` / `bw` / `rounds=40`：read 36.0296 GB/s、write 22.2867 GB/s，两 rank `validation: PASS`
- 拓扑：NPU 0–3 一组两两 UB；NPU 4–6 另一组两两 UB；跨组 SYS
- 卡对 (2,3) 上 `aclrtSetDevice` 报 `507033 = ACL_ERROR_RT_DEV_SETUP_ERROR`，换 (4,6) 即通过 —— 门控必须支持换卡对重试

## 已知限制

- **S1_first（资源就绪后首次调用）不可测**：样例预热轮数固定为 `min(100, rounds)`，无法设为 0。配置里保留该任务以验证「不支持必须显式记录原因」。
- **`T_submit` 不可测**：`--metric lat/bw` 都等待写回完成，只有 `T_complete`。
- 端点组合、竞争态、多卡扩展、真实通算融合场景均属后续阶段。

## 目录

```
docs/        设计文档
benchmark/   Benchmark 核心：执行、计时、门控、结果采集、报告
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
