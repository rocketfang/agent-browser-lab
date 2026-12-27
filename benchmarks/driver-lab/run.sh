#!/usr/bin/env bash
# Run the local board and the two clients on one CPU with no external network.
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p out
cpu=$(python3 -c 'import os; print(min(os.sched_getaffinity(0)))')
: "${CXX:=g++}"
if command -v pkg-config >/dev/null && pkg-config --exists json-c; then
    read -ra json_libs <<<"$(pkg-config --libs json-c)"
else
    json_libs=(-l:libjson-c.so.5)
fi
"$CXX" -O2 -Wall -Wextra -std=c++17 client.cpp "${json_libs[@]}" -o out/client
exec taskset -c "$cpu" bwrap --unshare-user --unshare-net --unshare-pid \
  --as-pid-1 --die-with-parent --ro-bind / / --proc /proc --dev /dev \
  --size 67108864 --tmpfs /dev/shm --size 201326592 --tmpfs /tmp \
  --chdir "$PWD" python3 -B benchmark.py run "$@"
