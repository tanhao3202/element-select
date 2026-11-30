#!/usr/bin/env bash
# 本地 CI 闸门：与 .github/workflows/ci.yml 使用同一套命令，
# 避免「本地绿、CI 红」的命令漂移。
#
# 用法：
#   bash scripts/ci.sh          # 完整闸门
#   bash scripts/ci.sh --quick  # 跳过 ruff，只跑测试
set -euo pipefail

cd "$(dirname "$0")/.."

# 与 workflow 中固定的版本保持一致，升级时两处一起改
RUFF_VERSION="0.17.6"
QUICK="${1:-}"

echo "==> 1/3 uv sync --frozen"
uv sync --frozen

if [[ "$QUICK" == "--quick" ]]; then
  echo "==> 2/3 ruff check  (skipped by --quick)"
else
  echo "==> 2/3 ruff check (v${RUFF_VERSION})"
  uvx "ruff@${RUFF_VERSION}" check src tests
fi

echo "==> 3/3 pytest (排除 gui / desktop；无 CDP 时 integration 自动 skip)"
mkdir -p reports .cache/pt
# --basetemp 放在项目内：临时目录可随手清理，也不会污染系统 temp
uv run --frozen pytest -q -m "not gui and not desktop and not screen" \
  --basetemp=.cache/pt --junitxml=reports/junit-local.xml

echo "==> CI 闸门全部通过"
