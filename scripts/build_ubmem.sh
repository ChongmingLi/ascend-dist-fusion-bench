#!/usr/bin/env bash
# 构建 asc-comm 的 UB_MEM 样例（11_asccomm_ubmem_perf）。
#
# 用法：
#   bash scripts/build_ubmem.sh <asc-comm examples/aicore 目录> <构建输出目录> [并行数]
#
# 已实测：容器默认 CANN 9.2.0（/usr/local/Ascend/cann-9.2.0）下构建成功。
# 样例 CMakeLists 无 CANN 版本门禁；README 标注「>= CANN 9.3.0」为文档表述。
set -euo pipefail

AICORE_DIR="${1:?usage: build_ubmem.sh <examples/aicore> <build-dir> [jobs]}"
BUILD_DIR="${2:?usage: build_ubmem.sh <examples/aicore> <build-dir> [jobs]}"
JOBS="${3:-4}"

SAMPLE="$AICORE_DIR/asccomm/11_asccomm_ubmem_perf"
if [[ ! -f "$SAMPLE/CMakeLists.txt" ]]; then
    echo "missing sample: $SAMPLE/CMakeLists.txt" >&2
    exit 2
fi
if [[ -z "${ASCEND_HOME_PATH:-}" ]]; then
    echo "ASCEND_HOME_PATH is not set; source the CANN environment first" >&2
    exit 2
fi

echo "CANN      : $ASCEND_HOME_PATH"
echo "bisheng   : $(command -v bisheng || echo MISSING)"
echo "sample    : $SAMPLE"
echo "build dir : $BUILD_DIR"

cmake -S "$SAMPLE" -B "$BUILD_DIR" -DCMAKE_ASC_ARCHITECTURES=dav-3510
cmake --build "$BUILD_DIR" --parallel "$JOBS"

BIN="$BUILD_DIR/ubmem_perf"
if [[ ! -x "$BIN" ]]; then
    echo "build produced no executable: $BIN" >&2
    exit 1
fi
echo "OK: $BIN"
sha256sum "$BIN"
