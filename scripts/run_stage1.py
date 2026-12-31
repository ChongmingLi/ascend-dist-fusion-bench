"""阶段 1 入口：按配置里的 backend 跑全部任务，落盘记录与报告。

用法（需在 NPU 主机上）：

    python3 scripts/run_stage1.py --config configs/<name>.json --results results/<run>
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

import backends  # noqa: E402
from benchmark import collect, config as config_mod, orchestrate, report  # noqa: E402


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", required=True)
    parser.add_argument("--results", required=True)
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--render-only", action="store_true",
                        help="不重跑，只用已有 records.jsonl 重新生成报告")
    args = parser.parse_args(argv)

    config = config_mod.load(args.config)
    options = dict(config.get("backend_options") or {})
    if "binary" in options:
        binary = Path(options["binary"])
        # 配置里的二进制路径相对工程根目录，保证配置可移植
        options["binary"] = str(binary if binary.is_absolute() else (ROOT / binary))
        if not Path(options["binary"]).is_file():
            parser.error(f"backend binary not found: {options['binary']}")
    if args.render_only:
        records_path = Path(args.results) / "records.jsonl"
        if not records_path.is_file():
            parser.error(f"no records to render: {records_path}")
        records = [json.loads(line) for line in
                   records_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        print(f"render-only: {len(records)} record(s)")
    else:
        try:
            backend = backends.build(config["backend"], options)
        except (KeyError, TypeError) as exc:
            parser.error(f"cannot build backend {config['backend']!r}: {exc}")
        records = orchestrate.run_all(config, backend, args.results,
                                      timeout_s=args.timeout)
    collect.write_all(args.results, records)
    path = report.write(config, records, args.results)
    print(f"report: {path}")

    passed = [r for r in records if r["status"] == "pass"]
    print(f"pass {len(passed)}/{len(records)}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
