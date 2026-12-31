#!/usr/bin/env bash
# Wingie2 统一测试入口：host C++ 单元测试 + Python pytest。
# 覆盖 tests/host/ 纯头单元测试与 tests/dsp/、tests/tools/ Python 测试。
set -euo pipefail
cd "$(dirname "$0")"

status=0

echo "=== Host C++ 单元测试 (tests/host/) ==="
for src in tests/host/*_test.cpp; do
  name=$(basename "$src" .cpp)
  bin="/tmp/wingie2_${name}"
  if g++ -std=c++17 -I. "$src" -o "$bin" 2>/dev/null; then
    if "$bin" > /dev/null 2>&1; then
      echo "  PASS  $name"
    else
      echo "  FAIL  $name (运行失败)"
      status=1
    fi
  else
    echo "  FAIL  $name (编译失败)"
    status=1
  fi
  rm -f "$bin"
done

echo ""
echo "=== Python pytest (tests/) ==="
if python3 -m pytest tests/ -q "$@"; then
  echo "  pytest 全部通过"
else
  echo "  pytest 有失败"
  status=1
fi

echo ""
echo "=== 配置页浏览器测试 (tests/tools/wingie_config_browser_test.sh) ==="
if [ "$#" -gt 0 ]; then
  echo "  SKIP  已传入 pytest 过滤参数，跳过浏览器脚本"
elif command -v agent-browser >/dev/null 2>&1; then
  if bash tests/tools/wingie_config_browser_test.sh; then
    echo "  PASS  wingie_config_browser_test.sh"
  else
    echo "  FAIL  wingie_config_browser_test.sh"
    status=1
  fi
else
  echo "  SKIP  wingie_config_browser_test.sh (未安装 agent-browser)"
fi

echo ""
if [ "$status" -eq 0 ]; then
  echo "全部测试通过。"
else
  echo "存在测试失败。"
fi
exit "$status"
