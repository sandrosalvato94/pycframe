#!/usr/bin/env bash
# Run every check of the project inside WSL, from the repository on Windows:
#
#     wsl -e bash scripts/check.sh
#
# The checks run on a copy in the Linux file system, with a virtual environment of
# their own: Python for Windows is never started, and the repository is only read.

set -euo pipefail

if [ "$(uname -s)" != Linux ]; then
    echo "this script runs inside WSL: wsl -e bash scripts/check.sh" >&2
    exit 1
fi

source_dir=$(cd "$(dirname "$0")/.." && pwd)
work="$HOME/pycframe/work"
venv="$HOME/pycframe/venv"

for tool in python3.13 rsync gcc; do
    if ! command -v "$tool" > /dev/null; then
        echo "$tool is missing in WSL" >&2
        exit 1
    fi
done

echo "== copy"
mkdir -p "$work"
# What the tools produce is neither copied nor deleted from the copy.
rsync --recursive --times --delete \
    --exclude=/.git/ --exclude=/.venv/ --exclude=/build/ --exclude=/.coverage \
    --exclude=__pycache__/ --exclude=.pytest_cache/ --exclude=.ruff_cache/ \
    --exclude='*.egg-info/' \
    "$source_dir/" "$work/"
# Ruff would check the modules left here by the last installation.
rm -rf "$work/build"

# The environment is updated only when the development dependencies change.
if ! cmp --silent "$work/requirements-dev.txt" "$venv/requirements-dev.txt"; then
    echo "== environment"
    python3.13 -m venv "$venv"
    "$venv/bin/python" -m pip install --quiet --requirement "$work/requirements-dev.txt"
    cp "$work/requirements-dev.txt" "$venv/requirements-dev.txt"
fi

cd "$work"
exec "$venv/bin/python" scripts/check.py
