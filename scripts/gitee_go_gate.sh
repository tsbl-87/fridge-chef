#!/usr/bin/env bash
# Gitee Go 托管质量门禁：旧版 build@python 云主机（Python 3.9）只负责引导，
# 实际用 Node 24 + Python 3.12 跑与本地 CI 同款检查（无 PG/Redis 服务，故 Python
# 覆盖率门槛按此环境单独设为 92/86；GitHub Actions 含服务仍是 93/87）。
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

export PYTHONIOENCODING=utf-8
export PIP_DISABLE_PIP_VERSION_CHECK=1
export PIP_INDEX_URL="${PIP_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"
export UV_INDEX_URL="${UV_INDEX_URL:-https://pypi.tuna.tsinghua.edu.cn/simple}"
export UV_PYTHON_INSTALL_MIRROR="${UV_PYTHON_INSTALL_MIRROR:-https://mirror.nju.edu.cn/github-release/astral-sh/python-build-standalone/}"
export npm_config_registry="${npm_config_registry:-https://registry.npmmirror.com}"

download() {
  # 云主机有 curl 时优先 curl；本地容器/精简镜像无 curl 时用 Python urllib 兜底。
  if command -v curl >/dev/null 2>&1; then
    curl -fsSL --retry 3 --retry-delay 2 "$1" -o "$2"
  else
    python3 -c 'import sys, urllib.request; urllib.request.urlretrieve(sys.argv[1], sys.argv[2])' "$1" "$2"
  fi
}

echo "=== 0. Gitee Go hosted gate: build machine ==="
uname -a || true
python3 --version || true
echo "workspace=$(pwd) branch=${GITEE_REF_NAME:-unknown} sha=${GITEE_COMMIT_SHA:-unknown}"

echo "=== 1. Bootstrap Node 24 (npmmirror, official fallback) ==="
NODE_VERSION="${NODE_VERSION:-v24.22.1}"
case "$(uname -m)" in
  x86_64|amd64) NODE_ARCH=x64 ;;
  aarch64|arm64) NODE_ARCH=arm64 ;;
  *) echo "unsupported arch $(uname -m)" >&2; exit 1 ;;
esac
NODE_DIST="node-${NODE_VERSION}-linux-${NODE_ARCH}"
NODE_HOME="$HOME/.local/${NODE_DIST}"
mkdir -p "$HOME/.local"
if [ ! -x "$NODE_HOME/bin/node" ]; then
  download "https://npmmirror.com/mirrors/node/${NODE_VERSION}/${NODE_DIST}.tar.gz" /tmp/fridgechef-node.tar.gz \
    || download "https://nodejs.org/dist/${NODE_VERSION}/${NODE_DIST}.tar.gz" /tmp/fridgechef-node.tar.gz
  tar -xzf /tmp/fridgechef-node.tar.gz -C "$HOME/.local"
fi
export PATH="$NODE_HOME/bin:$HOME/.local/bin:$PATH"
node --version
npm --version

echo "=== 2. Bootstrap uv + Python 3.12 ==="
if ! command -v uv >/dev/null 2>&1; then
  python3 -m pip install --user --upgrade pip || true
  python3 -m pip install --user uv
fi
uv --version
uv python install 3.12
uv venv --python 3.12 .venv-ci
# shellcheck disable=SC1091
source .venv-ci/bin/activate
python --version
uv pip install --python .venv-ci/bin/python -r requirements.lock -r requirements-e2e.txt

echo "=== 3. JS lint / syntax / unit tests with coverage ==="
npm ci --ignore-scripts --no-audit --no-fund
npm run lint:js
for file in app/static/*.js; do node --check "$file"; done
npm run test:js:coverage

echo "=== 4. Python static / type / secret checks ==="
python -m ruff check app tests evaluation scripts
python -m mypy
python scripts/secrets_check.py --out /tmp/fridgechef-secrets-scan.json

echo "=== 5. Python tests with branch coverage (hosted no-service profile) ==="
python -m coverage erase
python -m coverage run --branch --source=app -m pytest -q --ignore=tests/test_local_speech.py
python -m coverage report --fail-under=85
python scripts/check_coverage.py --min-statements "${GITEE_MIN_STATEMENTS:-92}" --min-branches "${GITEE_MIN_BRANCHES:-86}"

echo "=== GITEE GO HOSTED GATE PASSED ==="
