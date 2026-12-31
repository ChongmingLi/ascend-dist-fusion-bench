"""独立校验器：检查 records.jsonl 的 schema 与「原始样本可复算」。

用法：
    python scripts/validate_results.py results/<run_id>/records.jsonl

退出码 0 = 全部合规；1 = 存在问题。
"""

from __future__ import annotations

import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from benchmark.schema import recompute_problems  # noqa: E402


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if len(argv) != 1:
        print(__doc__)
        return 2
    path = Path(argv[0])
    if not path.is_file():
        print(f"not a file: {path}")
        return 2

    total = 0
    failed = 0
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip():
            continue
        total += 1
        record = json.loads(line)
        problems = recompute_problems(record)
        if problems:
            failed += 1
            print(f"{path}:{number} {record.get('task_id', '<no task_id>')}:")
            for problem in problems:
                print(f"  - {problem}")
    print(f"checked {total} record(s), {failed} with problems")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
