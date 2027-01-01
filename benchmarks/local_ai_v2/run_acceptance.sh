#!/bin/bash
# usage: run_acceptance.sh IMPL_DIR TASK   (TASK = t1..t7)
# Runs the hidden acceptance tests against a statically reviewed module, inside sandbox-exec:
# no network, no writes outside a temporary folder, 60 s limit. Prints "TASK passed/total".
set -u
here=$(cd "$(dirname "$0")" && pwd)
py="$here/../../.venv/bin/python"
tmp=$(mktemp -d /private/tmp/m116acc.XXXXXX)
profile="(version 1)(allow default)(deny network*)(deny file-write*)(allow file-write* (subpath \"$tmp\") (literal \"/dev/null\") (literal \"/dev/tty\"))"
out=$(cd "$tmp" && IMPL_DIR="$1" PYTHONDONTWRITEBYTECODE=1 TMPDIR="$tmp" timeout 60 \
      sandbox-exec -p "$profile" "$py" -m pytest -q -p no:cacheprovider --tb=line --rootdir "$here/acceptance" \
      "$here/acceptance/check_$2.py" 2>&1)
summary=$(echo "$out" | tail -1)
p=$(echo "$summary" | grep -oE '[0-9]+ passed' | grep -oE '[0-9]+'); p=${p:-0}
f=$(echo "$summary" | grep -oE '[0-9]+ (failed|error|errors)' | grep -oE '[0-9]+' | paste -sd+ - | bc); f=${f:-0}
echo "$2 $p/$((p + f)) | $summary"
echo "$out" | grep -E '^/.*(Error|assert)' | sed 's|.*/acceptance/||' | head -8
rm -rf "$tmp"
