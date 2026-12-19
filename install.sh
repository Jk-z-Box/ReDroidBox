#!/bin/bash
set -Eeuo pipefail
umask 077
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
version=v1.3.0
[[ $EUID == 0 ]] || { echo '请在 Debian 13 上以 root 运行'; exit 1; }
. /etc/os-release
[[ $ID == debian && $VERSION_ID == 13 && $(uname -m) == x86_64 && -d /run/systemd/system ]] || { echo '需要 Debian 13 amd64 和 systemd'; exit 1; }
src=$(dirname "$(readlink -f "${BASH_SOURCE[0]}" || echo /dev/null)")
if [[ ! -f "$src/lib/main.py" || ! -f "$src/VERSION" || ! -f "${BASH_SOURCE[0]}" ]]; then
    tmp=$(mktemp -d)
    trap 'rm -r -- "$tmp"' EXIT
    repo=Jk-z-Box/ReDroidBox
    expected=be872b1becfc19f67e480d7c9ab7477ebda49cb9e9ce6ded5800f0eeba3bbcbd
    fetch() {
        curl -fLsS --retry 2 --retry-all-errors --connect-timeout 15 --max-time 120 --proto '=https' --proto-redir '=https' "$1" -o "$tmp/release.tgz"
    }
    fetch "https://codeload.github.com/$repo/tar.gz/refs/tags/$version" ||
        fetch "https://api.github.com/repos/$repo/tarball/$version"
    tar -xzf "$tmp/release.tgz" --strip-components=1 -C "$tmp"
    # Exclude only this bootstrap file to avoid a circular checksum.
    actual=$(grep -v '  install[.]sh$' "$tmp/SHA256SUMS" | sha256sum | cut -d ' ' -f1)
    [[ $actual == "$expected" ]] || { echo '发布清单与安装器不匹配'; exit 1; }
    src=$tmp
fi
cd "$src"
test "v$(cat VERSION)" = "$version"
sha256sum -c --quiet SHA256SUMS
if [[ ${1:-} == --adopt ]];then
    shift
    python3 -I lib/main.py _adopt "$@"
    exit 0
fi
if [[ -f /etc/redroidbox/adopted.json ]];then
    echo '已接管独立部署，请使用 rbox 管理，或使用 rbox update 更新管理菜单。'
    exit 0
fi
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
