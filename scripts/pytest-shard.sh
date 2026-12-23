#!/usr/bin/env bash
# Runs one shard of the backend suite: scripts/pytest-shard.sh SHARD TOTAL [pytest args]
# Every test file belongs to exactly one shard: files are sorted and dealt out in turn, which also
# spreads the slow files of one app. A new file needs no registration.
set -euo pipefail

shard="${1:?shard number, from 1}"
total="${2:?number of shards}"
shift 2
if ! [[ "$shard" =~ ^[0-9]+$ && "$total" =~ ^[0-9]+$ ]] || ((shard < 1 || shard > total)); then
  echo "pytest-shard: SHARD must be between 1 and TOTAL" >&2
  exit 2
fi

cd "$(dirname "${BASH_SOURCE[0]}")/../backend"

# The directories are `testpaths` and the pattern `python_files` of backend/pyproject.toml.
files=()
while IFS= read -r file; do
  files+=("$file")
done < <(find domain api apps config -name 'test_*.py' -type f | LC_ALL=C sort |
  awk -v shard="$shard" -v total="$total" '(NR - 1) % total == shard - 1')

if ((${#files[@]} == 0)); then
  echo "pytest-shard: shard $shard/$total has no test files" >&2
  exit 1
fi
echo "pytest-shard: shard $shard/$total, ${#files[@]} files"
exec uv run pytest "$@" "${files[@]}"
