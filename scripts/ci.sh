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
# basetemp 必须是**本次新目录**，不能用固定名。原因（两次踩过，表现为"第二次跑就
# 200 个 ERROR，像代码坏了"）：
#   固定 basetemp 已存在时，pytest 会先 rmtree 再重建；这次 rmtree 有两重必败——
#   沙箱的 safe-delete 会拦它，而上一轮残留的浏览器 profile 又常被句柄占着
#   （测试刚结束的几秒内 rm 也会失手）。失败 → 每个依赖 tmp_path 的用例在 setup 阶段报错。
#   换成带时间戳的新目录就永远走不到那条路径；历史目录开头尽力删，删不掉也不影响结果。
mkdir -p reports .cache
rm -rf .cache/pt .cache/pt-* 2>/dev/null || true
BASETEMP=".cache/pt-$(date +%s)"
echo "    basetemp: $BASETEMP"
uv run --frozen pytest -q -m "not gui and not desktop and not screen" \
  --basetemp="$BASETEMP" --junitxml=reports/junit-local.xml

echo "==> CI 闸门全部通过"
