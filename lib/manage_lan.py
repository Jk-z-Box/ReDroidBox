"""Operations for the network menu; keep the Android app's TLS identity intact."""

from core import *
import network
import xml.etree.ElementTree as ET

APP = network.APP


def prefs(raw, port):
    if len(raw) > 1024 * 1024 or "<!DOCTYPE" in raw:
        raise ValueError("LocalSend 配置异常")
    try:
        root = ET.fromstring(raw or "<map/>")
    except ET.ParseError as exc:
        raise ValueError("无法读取 LocalSend 配置") from exc
    need(root.tag == "map", "未知的 LocalSend 配置格式")
    field = root.find("./*[@name='flutter.ls_port']")
    if field is None:
        field = ET.SubElement(root, "long", name="flutter.ls_port")
    need(field.tag == "long" and 1024 <= port <= 65535, "LocalSend 端口无效")
    field.set("value", str(port))
    return ET.tostring(root, encoding="unicode", xml_declaration=True)


def configure_app(c):
    pid, _ = network.identify(c)
    folder = "/data/user/0/" + APP
    file = folder + "/shared_prefs/FlutterSharedPreferences.xml"
    raw = android("cat", file, check=False)
    port = c["localsend_port"]
    if raw and prefs(raw, port) == ET.tostring(
        ET.fromstring(raw), encoding="unicode", xml_declaration=True
    ):
        return
    uid = android("stat", "-c", "%u", folder)
    need(uid.isdecimal() and int(uid) >= 10000, "请先安装 LocalSend")
    need(
        not any(
            row.split()[3] == "01" and row.split()[7] == uid
            for name in ("tcp", "tcp6")
            for row in Path("/proc", pid, "net", name).read_text().splitlines()[1:]
        ),
        "LocalSend 有连接，请稍后再改端口",
    )
    android("am", "force-stop", APP)
    raw = android("cat", file, check=False)
    xml = prefs(raw, port)
    run(
        "docker",
        "exec",
        "-i",
        "rbox-android",
        "sh",
        "-ec",
        """
    cd "$1"
    umask 077
    mkdir -p shared_prefs
    chown "$2:$2" shared_prefs
    cd shared_prefs
    file=FlutterSharedPreferences.xml
    temp=$(mktemp .rbox-XXXXXX)
    trap 'rm -f "$temp"' EXIT
    cat > "$temp"
    chown "$2:$2" "$temp"
    if test -f "$file"; then cp -p "$file" "$file.rbox-prev"; fi
    mv "$temp" "$file"
    restorecon "$file"
    """,
        "_",
        folder,
        uid,
        input=xml,
        capture=True,
    )


def state():
    return network.STATE.read_text().strip() if network.STATE.exists() else "bridge (unmanaged)"


def check(c):
    pid, _ = network.identify(c)
    if c["android_ip"]:
        need(
            state() == "macvlan " + c["android_ip"] and network.owned(pid),
            "独立地址未生效，检查 journalctl -u rbox-network",
        )
        need(
            c["android_ip"] + "/" in network.ns(pid, "ip", "-4", "addr", "show", "rdlan"),
            "独立地址缺失",
        )
        network.ns(pid, "nft", "list", "table", "inet", "rbox_lan")
    if c["localsend"]:
        uid = android("stat", "-c", "%u", "/data/user/0/" + APP)
        for name, status in [("tcp", "0A"), ("udp", "07")]:
            lines = Path("/proc", pid, "net", name).read_text().splitlines()[1:]
            need(
                any(
                    r[1] == "00000000:%04X" % c["localsend_port"] and r[3] == status and r[7] == uid
                    for r in map(str.split, lines)
                ),
                name + " 端口未就绪",
            )
        multicast = Path("/proc", pid, "net/igmp").read_text()
        need(
            "A70000E0" in (multicast.partition("rdlan")[2] if c["android_ip"] else multicast),
            "LocalSend 组播未就绪",
        )
        if not c["android_ip"]:
            need(
                "rbox-localsend" in out("iptables", "-w", "4", "-t", "nat", "-S", "PREROUTING"),
                "Bridge 转发未就绪",
            )
    return True


def ready(c):
    def probe():
        try:
            return check(c)
        except ValueError:
            return False

    wait_for(probe, "网络检查超时，请运行 rbox network status", 40)


def report(c):
    print("配置", c["android_ip"] or "Bridge", "当前", state())
    print("LocalSend", c["localsend_port"] if c["localsend"] else "未托管")
    print("管理入口和原 ADB 转发仍使用主机地址", c["ip"])


def change(c, cmd, op, args):
    if op == "status":
        return report(c)
    if op == "test":
        need(active("rbox"), "请先启动 Android")
        network.identify(c)
        check(c)
        print("本机检查通过，请在同一局域网设备确认发现和连接。")
        return
    need(active("rbox"), "请先启动 Android")
    old = read()
    if cmd == "localsend" and op == "port":
        need(c["localsend"], "未托管 LocalSend")
        c["localsend_port"] = int(args[0] if args else ask("LocalSend 端口", c["localsend_port"]))
    elif cmd == "network" and op in ("switch", "rollback"):
        mode = (
            "bridge"
            if op == "rollback"
            else (args[0] if args else ask("bridge 或 macvlan", "macvlan"))
        )
        need(mode in ("bridge", "macvlan"), "请选择 bridge 或 macvlan")
        c["android_ip"] = (
            "" if mode == "bridge" else (args[1] if len(args) > 1 else ask("已预留的独立 IPv4"))
        )
        need(mode == "bridge" or c["android_ip"], "请先在路由器预留独立地址")
    else:
        raise ValueError("未知网络命令")
    validate(c)
    if c["localsend"] and (not old["localsend"] or c["localsend_port"] != old["localsend_port"]):
        available(c["localsend_port"], c["ip"])

    def apply_network(v):
        service("stop", "rbox-network")
        try:
            if cmd == "localsend" and v["localsend"]:
                configure_app(v)
            save(v)
            if v["autostart"] and (v["localsend"] or v["android_ip"]):
                service("enable", "rbox-network")
            else:
                service("disable", "rbox-network")
        finally:
            if v["localsend"] or v["android_ip"]:
                service("start", "rbox-network")

    try:
        apply_network(c)
        ready(c)
    except Exception:
        print("检查未通过，恢复上一次配置。")
        apply_network(old)
        raise
    report(c)
