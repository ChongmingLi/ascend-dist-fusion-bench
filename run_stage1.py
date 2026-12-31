"""阶段 1 入口：跑配置里的全部任务，落盘记录与报告。

用法（需在 NPU 主机上）：

    python3 scripts/run_stage1.py \
        --config configs/stage1_ubmem.json \
        --binary .work/ubmem/build/ubmem_perf \
        --results results/stage1-ubmem
"""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backends.ubmem import UbmemBackend  # noqa: E402
from benchmark import collect, config as config_mod, orchestrate, report  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--binary", required=True)
    parser.add_argument("--results", required=True)
    parser.add_argument("--timeout", type=int, default=180)
    args = parser.parse_args(argv)

    config = config_mod.load(args.config)
    if config["backend"] != "aiv_ubmem":
        parser.error(f"stage 1 only supports backend aiv_ubmem, got {config['backend']!r}")

    # run_native 会把 cwd 设成输出目录，因此被测二进制必须是绝对路径
    binary = Path(args.binary).resolve()
    if not binary.is_file():
        parser.error(f"binary not found: {binary}")
    backend = UbmemBackend(str(binary), config["backend_commit"])
    records = orchestrate.run_all(config, backend, args.results, timeout_s=args.timeout)
    collect.write_all(args.results, records)
    path = report.write(config, records, args.results)
    print(f"report: {path}")

    passed = [r for r in records if r["status"] == "pass"]
    print(f"pass {len(passed)}/{len(records)}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
