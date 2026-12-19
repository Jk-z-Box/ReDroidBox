"""Keep the Docker bridge for Farm. Optionally add a LAN NIC in Android's netns."""

import ipaddress as ip, json, os, re, shutil, signal, subprocess as sp, sys, time
from pathlib import Path

APP = "org.localsend.localsend_app"
OWNER = "rbox-managed-v1"
STATE = Path("/run/rbox-network/state")


def run(*args, data=None, check=True, timeout=12):
    return sp.run(
        [str(x) for x in args],
        input=data,
        capture_output=True,
        check=check,
        text=True,
        timeout=timeout,
    ).stdout.strip()


def identify(c):
    name = c.get("container", "rbox-android")
    pid, net = run(
        "docker",
        "inspect",
        "-f",
        "{{.State.Pid}} {{json .NetworkSettings.Networks}}",
        name,
    ).split(" ", 1)
    if int(pid) < 2 or os.path.samefile(
        "/proc/" + pid + "/ns/net", "/proc/self/ns/net"
    ):
        raise ValueError("Android private namespace required")
    (bridge,) = json.loads(net).values()
    return pid, str(ip.IPv4Address(bridge["IPAddress"]))


def host(c):
    route = json.loads(
        run("ip", "-j", "-4", "route", "get", "1.1.1.1", "from", c["ip"])
    )[0]
    dev = route["dev"]
    group = ip.IPv4Network(c["lan"])
    addr = json.loads(run("ip", "-j", "-4", "addr", "show", "dev", dev))[0]["addr_info"]
    if not any(a["local"] == c["ip"] for a in addr):
        raise ValueError("LAN interface mismatch")
    return dev, route.get("gateway"), group


def firewall(c):
    net = ip.IPv4Network(c["lan"])
    mode = c["adb_mode"]
    # A non-standard host ADB port is accessible only via the host relay.
    rules = [
        'iifname "rdlan" meta nfproto ipv6 drop',
        f'iifname "rdlan" ip saddr != {net} drop',
    ]
    if mode in ("off", "local") or c["adb_port"] != 5555:
        rules.append('iifname "rdlan" tcp dport 5555 drop')
    elif mode == "allow":
        allow = ", ".join(str(ip.IPv4Network(n)) for n in c["allow"])
        rules.append(
            'iifname "rdlan" tcp dport 5555 ip saddr != { ' + allow + " } drop"
        )
    return (
        "table inet rbox_lan {\n chain input {\n type filter hook input priority -30; policy accept;\n"
        + "\n".join(rules)
        + "\n }\n}\n"
    )


def ns(pid, *args, **kw):
    if int(pid) < 2 or os.path.samefile(
        "/proc/" + pid + "/ns/net", "/proc/self/ns/net"
    ):
        raise ValueError("Invalid namespace")
    return run("nsenter", "-t", pid, "-n", "--", *args, **kw)


def owned(pid):
    return OWNER in ns(pid, "ip", "-d", "link", "show", "dev", "rdlan", check=False)


def down(pid, partial=False):
    if not partial and not owned(pid):
        return

    def remove(*args):
        ns(pid, *args, check=False)

    remove("ip", "link", "del", "rdlan")
    for pref in ("9591", "9592"):
        remove("ip", "-4", "rule", "del", "pref", pref, "table", "8959")
    remove("ip", "-4", "route", "flush", "table", "8959")
    remove("nft", "delete", "table", "inet", "rbox_lan")


def up(c, pid, bridge):
    dev, gw, net = host(c)
    a = str(ip.IPv4Address(c["android_ip"]))
    gw = str(ip.IPv4Address(gw))
    if (
        ip.ip_address(a) not in net
        or a in (str(net.network_address), str(net.broadcast_address), gw, c["ip"])
        or ip.ip_address(gw) not in net
        or ip.ip_address(bridge) in net
    ):
        raise ValueError("Invalid or overlapping LAN")

    def n(*args, **kw):
        return ns(pid, *args, **kw)

    if owned(pid):
        down(pid)
    if (
        n("ip", "link", "show", "rdlan", check=False)
        or re.search(r"(?m)^959[12]:|lookup 8959\b", n("ip", "-4", "rule", "show"))
        or n("ip", "-4", "route", "show", "table", "8959", check=False)
        or n("nft", "list", "table", "inet", "rbox_lan", check=False)
    ):
        raise ValueError("Existing LAN interface/rules")
    arp = shutil.which("arping") or str(Path(__file__).with_name("arping"))
    run(arp, "-D", "-I", dev, "-c", "3", "-w", "4", a)
    if identify(c) != (pid, bridge):
        raise ValueError("Container changed")
    run(
        "ip",
        "link",
        "add",
        "link",
        dev,
        "name",
        "rdlan",
        "netns",
        pid,
        "type",
        "macvlan",
        "mode",
        "bridge",
    )
    try:
        n("ip", "link", "set", "rdlan", "alias", OWNER)
        n("nft", "-f", "-", data=firewall(c))
        n("ip", "link", "set", "rdlan", "up")
        n(arp, "-D", "-I", "rdlan", "-c", "3", "-w", "4", a)
        n(
            "ip",
            "-4",
            "addr",
            "add",
            a + "/" + str(net.prefixlen),
            "dev",
            "rdlan",
            "noprefixroute",
        )

        def route(*args):
            n("ip", "-4", "route", "add", "table", "8959", *args)

        route(net, "dev", "rdlan", "src", a)
        route("throw", c["ip"] + "/32")
        route("224.0.0.0/4", "dev", "rdlan", "src", a)
        route("default", "via", gw, "dev", "rdlan", "src", a)
        n("ip", "-4", "rule", "add", "pref", "9591", "from", a, "table", "8959")
        n(
            "ip",
            "-4",
            "rule",
            "add",
            "pref",
            "9592",
            "not",
            "from",
            bridge + "/32",
            "table",
            "8959",
            "suppress_prefixlength",
            "0",
        )
        n(arp, "-I", "rdlan", "-s", a, "-c", "2", "-w", "3", gw)
        return arp, gw
    except BaseException:
        down(pid, True)
        raise


def launch(c, pid, rejoin):
    name = c.get("container", "rbox-android")
    if not c["localsend"]:
        return True

    def app(*args, **kw):
        return run("docker", "exec", name, *args, **kw)

    if app("getprop", "sys.boot_completed") != "1" or not app(
        "pm", "path", APP, check=False
    ):
        return False
    if app("pidof", APP, check=False):
        if not rejoin or re.search(
            r"rdlan\s+:[^\n]*(?:\n\s+[0-9A-F]{8}[^\n]*)*?\n\s+A70000E0",
            Path("/proc/" + pid + "/net/igmp").read_text(),
            re.S,
        ):
            return True
        if ns(
            pid,
            "ss",
            "-Hnt",
            "state",
            "established",
            "sport",
            "=",
            ":" + str(c["localsend_port"]),
        ):
            return False
        app("am", "force-stop", APP)
    app("cmd", "deviceidle", "whitelist", "+" + APP, check=False)
    app("pm", "grant", APP, "android.permission.POST_NOTIFICATIONS", check=False)
    app("am", "start", "-W", "-n", APP + "/.MainActivity", timeout=30)
    return True


def status(s):
    print(s, flush=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(s + "\n")
    tmp.replace(STATE)


def monitor(c, path):
    def stop(*_):
        raise SystemExit()

    signal.signal(signal.SIGTERM, stop)
    pid, bridge = identify(c)
    proc = None
    relay = [sys.executable, "-I", str(Path(__file__).with_name("localsend.py")), path]
    dual = False
    try:
        if c["android_ip"]:
            try:
                arp, gw = up(c, pid, bridge)
                dual = True
            except (ValueError, OSError, sp.SubprocessError) as e:
                print("Macvlan unavailable:", str(e)[:220], flush=True)
        elif owned(pid):
            down(pid)
        if not dual and c["localsend"]:
            proc = sp.Popen(relay)
        status(
            "macvlan " + c["android_ip"]
            if dual
            else ("bridge fallback" if c["android_ip"] else "bridge")
        )
        launched = False
        failures = 0
        i = 0
        while identify(c) == (pid, bridge):
            if proc and proc.poll() is not None:
                raise RuntimeError("Relay exited")
            if not launched:
                try:
                    launched = launch(c, pid, dual)
                except sp.SubprocessError as e:
                    print("LocalSend not ready:", type(e).__name__, flush=True)
            if dual and i % 6 == 0:
                if not owned(pid):
                    raise RuntimeError("Missing LAN interface")
                try:
                    ns(
                        pid,
                        arp,
                        "-I",
                        "rdlan",
                        "-s",
                        c["android_ip"],
                        "-c",
                        "1",
                        "-w",
                        "2",
                        gw,
                    )
                    failures = 0
                except sp.CalledProcessError:
                    failures += 1
                    if failures >= 3:
                        raise RuntimeError("Gateway unavailable")
            i += 1
            time.sleep(5)
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        if proc:
            if proc.poll() is None:
                proc.terminate()
            try:
                proc.wait(timeout=15)
            except sp.TimeoutExpired:
                proc.kill()
                proc.wait()
            run(*relay, "--cleanup", check=False)
        if dual and Path("/proc/" + pid + "/ns/net").exists():
            down(pid)
        STATE.unlink(missing_ok=True)


if __name__ == "__main__":
    config = json.loads(Path(sys.argv[1]).read_text())
    monitor(config, sys.argv[1])
