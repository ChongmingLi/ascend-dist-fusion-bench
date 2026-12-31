#!/usr/bin/env bash
# 构建 asc-comm 的 AIV URMA 样例（09_asccomm_urma_normal_api_perf）。
#
# 用法：
#   bash scripts/build_urma.sh <asc-comm 仓库根> <工作目录> [并行数]
#
# 为什么需要拼装私有树（已实测，非推测）：
#   1. CANN 9.2.0 **不提供** `asccomm/asccomm.h`
#      （$ASCEND_HOME_PATH/asc/include/comm_api/aicore 下只有 ain 与 hcomm）。
#   2. `include/aicore/asccomm/asccomm.h:32` 用**相对路径**包含
#      `../../../../impl/comm_api/aicore/asccomm/impl/asccomm_impl_def.h`，
#      期望的是**安装后布局**；而仓库里 impl 头在 `src/aicore/asccomm/impl/`，
#      CANN 的 `asc/impl/comm_api/aicore` 下也只有 ain 与 hcomm。
#   3. impl 树内部是纯相对包含（`../common/`、`platform_v220/`、`platform_v310/`），
#      因此可以在私有树里拼出 `asccomm.h` 期望的布局而不必完整构建 asc-comm。
#
# 拼装后的布局（`<root>` = <工作目录>/urma/asccomm_tree）：
#   <root>/include/comm_api/aicore/{asccomm,asccomm_work_queue,ain}
#   <root>/impl/comm_api/aicore/asccomm/{common,impl}
# 编译时把 `<root>/include/comm_api/aicore` 加入 include 路径。
#
# 补丁采用「精确匹配 + 计数断言」，任何一处对不上立即失败。
set -euo pipefail

REPO="${1:?usage: build_urma.sh <asc-comm-root> <work-dir> [jobs]}"
WORK="${2:?usage: build_urma.sh <asc-comm-root> <work-dir> [jobs]}"
JOBS="${3:-4}"

SAMPLE_SRC="$REPO/examples/aicore/asccomm/09_asccomm_urma_normal_api_perf"
UTILS_SRC="$REPO/examples/aicore/utils"
INC_SRC="$REPO/include/aicore"
IMPL_SRC="$REPO/src/aicore/asccomm/impl"
COMMON_SRC="$REPO/src/aicore/asccomm/common"
for p in "$SAMPLE_SRC/CMakeLists.txt" "$UTILS_SRC" "$INC_SRC/asccomm/asccomm.h" \
         "$IMPL_SRC/asccomm_impl_def.h" "$COMMON_SRC/asccomm_base.h"; do
    [[ -e "$p" ]] || { echo "missing: $p" >&2; exit 2; }
done
if [[ -z "${ASCEND_HOME_PATH:-}" ]]; then
    echo "ASCEND_HOME_PATH is not set; source the CANN environment first" >&2
    exit 2
fi

# 工作目录必须是绝对路径：补丁会把它写进 CMakeLists 的 include 列表，
# 而编译时的工作目录是 build 目录，相对路径会解析错位置。
mkdir -p "$WORK"
WORK="$(cd "$WORK" && pwd)"

TREE="$WORK/urma"
rm -rf "$TREE"
mkdir -p "$TREE/examples/aicore/asccomm"
cp -a "$SAMPLE_SRC" "$TREE/examples/aicore/asccomm/"
cp -a "$UTILS_SRC" "$TREE/examples/aicore/utils"
SAMPLE="$TREE/examples/aicore/asccomm/09_asccomm_urma_normal_api_perf"

# 拼装 asccomm.h 期望的安装布局
ROOT="$TREE/asccomm_tree"
mkdir -p "$ROOT/include/comm_api/aicore" "$ROOT/impl/comm_api/aicore/asccomm"
cp -a "$INC_SRC/." "$ROOT/include/comm_api/aicore/"
cp -a "$IMPL_SRC" "$ROOT/impl/comm_api/aicore/asccomm/impl"
cp -a "$COMMON_SRC" "$ROOT/impl/comm_api/aicore/asccomm/common"
AICORE_INC="$ROOT/include/comm_api/aicore"

# 精确匹配 + 计数断言补丁：只在 target_include_directories 里加一行
python3 - "$SAMPLE/CMakeLists.txt" "$AICORE_INC" <<'PY'
import sys
from pathlib import Path

path, aicore = Path(sys.argv[1]), sys.argv[2]
text = path.read_text(encoding="utf-8")
anchor = "    ${CMAKE_CURRENT_SOURCE_DIR}/../..\n"
if text.count(anchor) != 1:
    raise SystemExit(f"expected exactly 1 anchor in {path}, got {text.count(anchor)}")
text = text.replace(anchor, anchor + f"    {aicore}\n")
path.write_text(text, encoding="utf-8")
print(f"patched {path}: + include {aicore}")
PY

BUILD="$TREE/build"
echo "CANN       : $ASCEND_HOME_PATH"
echo "bisheng    : $(command -v bisheng || echo MISSING)"
echo "aicore inc : $AICORE_INC"
cmake -S "$SAMPLE" -B "$BUILD" -DCMAKE_ASC_ARCHITECTURES=dav-3510
cmake --build "$BUILD" --parallel "$JOBS"

BIN="$BUILD/urma_normal_api_perf"
[[ -x "$BIN" ]] || { echo "build produced no executable: $BIN" >&2; exit 1; }
echo "OK: $BIN"
sha256sum "$BIN"
