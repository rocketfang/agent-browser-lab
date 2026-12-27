#!/bin/bash
set -eu
cd "$(dirname "$0")"
root="$PWD"
mkdir -p raw scratch
cpu="$(python3 -B -c 'import os;print(min(os.sched_getaffinity(0)))')"
exec taskset -c "$cpu" bwrap --unshare-user --unshare-net --unshare-pid --as-pid-1 --die-with-parent \
    --ro-bind / / --proc /proc --dev /dev --size 20971520 --tmpfs /dev/shm \
    --size 25165824 --tmpfs /tmp --bind "$root/raw" "$root/raw" \
    --size 100663296 --tmpfs "$root/scratch" --chdir "$root" python3 -B "$@"
