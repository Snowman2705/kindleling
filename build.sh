#!/bin/bash
# Builds a single executable file: dist/kindleling
set -e
cd "$(dirname "$0")"
mkdir -p dist
python3 -m zipapp src -o dist/kindleling -p "/usr/bin/env python3" -c
chmod +x dist/kindleling
echo "Built $(pwd)/dist/kindleling"
