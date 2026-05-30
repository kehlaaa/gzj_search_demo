#!/usr/bin/env bash
# Push gzj_search_demo to https://github.com/kehlaaa/gzj_search_demo
# GitHub 已不支持账号密码，请使用 Personal Access Token (PAT)。
#
# 1. 在 https://github.com/settings/tokens 创建 Classic PAT，勾选 repo 权限
# 2. 在 https://github.com/new 创建空仓库 kehlaaa/gzj_search_demo（不要勾选 README）
# 3. 执行:
#    export GITHUB_TOKEN=ghp_xxxxxxxx
#    bash scripts/push_to_github.sh

set -euo pipefail

REPO="${GITHUB_REPO:-kehlaaa/gzj_search_demo}"
TOKEN="${GITHUB_TOKEN:?Set GITHUB_TOKEN to a GitHub Personal Access Token}"

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  echo "Not a git repository: $ROOT" >&2
  exit 1
fi

git branch -M main 2>/dev/null || true

if ! git remote get-url origin >/dev/null 2>&1; then
  git remote add origin "https://github.com/${REPO}.git"
else
  git remote set-url origin "https://github.com/${REPO}.git"
fi

# Create repo if missing (requires token with repo scope)
HTTP_CODE=$(curl -s -o /tmp/gh_create_repo.json -w "%{http_code}" \
  -H "Authorization: Bearer ${TOKEN}" \
  -H "Accept: application/vnd.github+json" \
  -d "{\"name\":\"gzj_search_demo\",\"private\":false,\"description\":\"Patent formula figure search demo\"}" \
  "https://api.github.com/user/repos")

if [[ "$HTTP_CODE" != "201" && "$HTTP_CODE" != "422" ]]; then
  echo "Failed to create repo (HTTP ${HTTP_CODE}):" >&2
  cat /tmp/gh_create_repo.json >&2
  exit 1
fi

git -c credential.helper= push "https://${TOKEN}@github.com/${REPO}.git" main
echo "Done: https://github.com/${REPO}"
