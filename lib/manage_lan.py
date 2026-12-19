"""Operations for the network menu; keep the Android app's TLS identity intact."""

from core import *
import network
import xml.etree.ElementTree as ET

APP = "org.localsend.localsend_app"
RECEIVER = "com.pravera.flutter_foreground_task.service.RebootReceiver"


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


def app(c, *args, **kwargs):
    if c.get("container") == "redroid13":
        return out("docker", "exec", "redroid13", *args, **kwargs)
    return android(*args, **kwargs)


def configure_app(c):
    pid, _ = network.identify(c)
    if RECEIVER in app(c, "dumpsys", "package", APP):
        app(c, "pm", "disable", "--user", "0", APP + "/" + RECEIVER)
    folder = "/data/user/0/" + APP
    file = folder + "/shared_prefs/FlutterSharedPreferences.xml"
    raw = app(c, "cat", file, check=False)
    port = c["localsend_port"]
    if raw and prefs(raw, port) == ET.tostring(
        ET.fromstring(raw), encoding="unicode", xml_declaration=True
    ):
        return
    uid = app(c, "stat", "-c", "%u", folder)
    need(uid.isdecimal() and int(uid) >= 10000, "请先安装 LocalSend")
    need(
        not any(
            row.split()[3] == "01" and row.split()[7] == uid
            for name in ("tcp", "tcp6")
            for row in Path("/proc", pid, "net", name).read_text().splitlines()[1:]
        ),
        "LocalSend 有连接，请稍后再改端口",
    )
    app(c, "am", "force-stop", APP)
    raw = app(c, "cat", file, check=False)
    xml = prefs(raw, port)
    run(
        "docker",
        "exec",
        "-i",
        c.get("container", "rbox-android"),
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


def current_ip():
    value = state().split()
    return str(ipaddress.IPv4Address(value[1])) if len(value) == 2 and value[0] == "macvlan" else ""


def link_info():
    try:
        return json.loads(lease.INFO.read_text())
    except FileNotFoundError:
        return {}


def check(c, strict=False):
    pid, _ = network.identify(c)
    if c["android_ip"] and not strict and state() == "bridge fallback":
        print("警告：当前回退至 Bridge，正在重试独立网络。")
    elif c["android_ip"]:
        addr = current_ip()
        need(
            addr and c["android_ip"] in ("dhcp", addr) and network.owned(pid),
            "独立地址未生效，检查 journalctl -u rbox-network",
        )
        need(addr + "/" in network.ns(pid, "ip", "-4", "addr", "show", "rdlan"), "独立地址缺失")
        need(
            c["android_mac"].lower() in network.ns(pid, "ip", "link", "show", "rdlan").lower(),
            "MAC 地址不匹配",
        )
        if c["android_ip"] == "dhcp":
            data = link_info()
            need(
                data.get("ip") == addr and data.get("expires", 0) > time.monotonic(),
                "DHCP 租约已过期",
            )
        network.ns(pid, "nft", "list", "table", "inet", "rbox_lan")
    if c["localsend"]:
        need(app(c, "pm", "path", APP, check=False), "请先安装 LocalSend")
        if not app(c, "pidof", APP, check=False):
            print("LocalSend 已安装，等待手动打开")
            return True
        uid = app(c, "stat", "-c", "%u", "/data/user/0/" + APP)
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
            "A70000E0" in (multicast.partition("rdlan")[2] if current_ip() else multicast),
            "LocalSend 组播未就绪",
        )
        if not current_ip():
            need(
                "rbox-localsend" in out("iptables", "-w", "4", "-t", "nat", "-S", "PREROUTING"),
                "Bridge 转发未就绪",
            )
    return True


def ready(c):
    def probe():
        try:
            return check(c, strict=True)
        except ValueError:
            return False

    wait_for(probe, "网络检查超时，请运行 rbox network status", 40)


def report(c):
    print("配置", c["android_ip"] or "Bridge", "当前", state())
    print("固定 MAC", c["android_mac"], "DHCP 主机名", c["android_hostname"])
    data = link_info()
    if data.get("lease") and current_ip():
        print(
            "DHCP 服务器",
            data["server"],
            "网关",
            data["gateway"],
            "DNS",
            data["dns"],
            "剩余秒数",
            max(0, int(data["expires"] - time.monotonic())),
        )
    print("LocalSend 手动启动", c["localsend_port"] if c["localsend"] else "未托管")
    print("管理入口和原 ADB 转发仍使用主机地址", c["ip"])


def change(c, cmd, op, args):
    if op == "status":
        return report(c)
    if op == "test":
        need(active("rbox"), "请先启动 Android")
        network.identify(c)
        check(c, strict=True)
        print("本机检查通过，请在同一局域网设备确认发现和连接。")
        return
    need(active("rbox"), "请先启动 Android")
    if cmd == "network" and op == "renew":
        need(c["android_ip"] == "dhcp" and active("rbox-network"), "请先切换至 DHCP")
        stamp = link_info().get("received", 0)
        service("kill", "--kill-whom=main", "--signal=USR1", "rbox-network")
        wait_for(
            lambda: link_info().get("received", 0) > stamp,
            "续租超时，请查看 rbox network status",
            35,
        )
        return report(c)
    old = read()
    parameters(c, cmd, op, args)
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


def parameters(c, cmd, op, args):
    if cmd == "localsend" and op == "port":
        need(c["localsend"], "未托管 LocalSend")
        c["localsend_port"] = int(args[0] if args else ask("LocalSend 端口", c["localsend_port"]))
    elif cmd == "network" and op in ("switch", "rollback", "dhcp"):
        mode = {"rollback": "bridge", "dhcp": "dhcp"}.get(op)
        if mode is None:
            mode = args[0] if args else ask("bridge / dhcp / macvlan", "dhcp")
        need(mode in ("bridge", "dhcp", "macvlan", "static"), "请选择 bridge、dhcp 或 macvlan")
        if mode in ("static", "macvlan"):
            c["android_ip"] = args[1] if len(args) > 1 else ask("已预留的独立 IPv4")
            need(c["android_ip"] and c["android_ip"] != "dhcp", "请指定静态地址")
        else:
            c["android_ip"] = "dhcp" if mode == "dhcp" else ""
    elif cmd == "network" and op in ("mac", "hostname"):
        key = "android_" + op
        value = args[0] if args else ask("固定 MAC" if op == "mac" else "DHCP 主机名", c[key])
        c[key] = value.lower() if op == "mac" else value
    else:
        raise ValueError("未知网络命令")
