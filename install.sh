#!/bin/bash
set -Eeuo pipefail
umask 077
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
version=v1.0.0
[[ $EUID == 0 ]] || { echo '请在 Debian 13 上以 root 运行'; exit 1; }
. /etc/os-release
[[ $ID == debian && $VERSION_ID == 13 && $(uname -m) == x86_64 && -d /run/systemd/system ]] || { echo '需要 Debian 13 amd64 和 systemd'; exit 1; }
src=$(dirname "$(readlink -f "${BASH_SOURCE[0]}" || echo /dev/null)")
if [[ ! -f "$src/lib/main.py" || ! -f "$src/VERSION" || ! -f "${BASH_SOURCE[0]}" ]]; then
    tmp=$(mktemp -d)
    trap 'rm -r -- "$tmp"' EXIT
    curl -fLsS --retry 3 --proto '=https' --proto-redir '=https' "https://codeload.github.com/Jk-z-Box/ReDroidBox/tar.gz/refs/tags/$version" -o "$tmp/release.tgz"
    tar -xzf "$tmp/release.tgz" --strip-components=1 -C "$tmp"
    src=$tmp
fi
cd "$src"
test "v$(cat VERSION)" = "$version"
sha256sum -c --quiet SHA256SUMS
if [[ -f /etc/redroidbox/settings.json && ${1:-} != --repair ]];then
    echo '已有安装，请使用 rbox 进行管理或 rbox repair 修复。'
    exit 0
fi
if [[ -e /opt/redroid/compose.yaml || -e /etc/systemd/system/verysync.service ]]; then
    echo '检测到已有独立部署，停止以保护其配置。请在独立 Debian 主机安装。'; exit 1
fi
if ! command -v python3 >/dev/null || ! command -v ip >/dev/null; then
    apt-get update
    apt-get install -y python3 iproute2
fi
python3 -I lib/bootstrap.py "$@"
