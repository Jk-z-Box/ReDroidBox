#!/system/bin/sh
set -e
base=/mnt/pass_through/0/emulated
for i in $(seq 1 60); do
    grep -Fq " $base " /proc/self/mounts && break
    sleep 1
done
grep -Fq " $base " /proc/self/mounts
for d in @DIRS@; do
    grep -Fq " /data/media/0/$d " /proc/self/mounts
    grep -Fq " $base/0/$d " /proc/self/mounts || mount --bind "/data/media/0/$d" "$base/0/$d"
    if grep -F " /data/media/0/$d " /proc/self/mounts | grep -q ' ro,'; then
        grep -F " $base/0/$d " /proc/self/mounts | grep -q ' ro,'
    fi
done
setprop sys.debian.shares ready
