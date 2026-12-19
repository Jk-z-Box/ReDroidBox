"""Keep the Docker bridge for Farm. Optionally add a LAN NIC in Android's netns."""

import ipaddress as ip, json, os, re, shutil, signal, subprocess as sp, sys, time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lease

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
    if int(pid) < 2 or os.path.samefile("/proc/" + pid + "/ns/net", "/proc/self/ns/net"):
        raise ValueError("Android private namespace required")
    (bridge,) = json.loads(net).values()
    return pid, str(ip.IPv4Address(bridge["IPAddress"]))


def host(c):
    route = json.loads(run("ip", "-j", "-4", "route", "get", "1.1.1.1", "from", c["ip"]))[0]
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
        rules.append('iifname "rdlan" tcp dport 5555 ip saddr != { ' + allow + " } drop")
    return (
        "table inet rbox_lan {\n chain input {\n type filter hook input priority -30; policy accept;\n"
        + "\n".join(rules)
        + "\n }\n}\n"
    )


def ns(pid, *args, **kw):
    if int(pid) < 2 or os.path.samefile("/proc/" + pid + "/ns/net", "/proc/self/ns/net"):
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
    mac = c["android_mac"].lower()
    lease.validate(mac, c["android_hostname"])
    local = {
        item.get("address", "").lower() for item in json.loads(run("ip", "-j", "link", "show"))
    }
    if mac in local or ip.ip_address(bridge) in net:
        raise ValueError("MAC or LAN overlaps host")
    if c["android_ip"] != "dhcp":
        a = str(ip.IPv4Address(c["android_ip"]))
        gw = str(ip.IPv4Address(gw))
        if (
            ip.ip_address(a) not in net
            or a in (str(net.network_address), str(net.broadcast_address), gw, c["ip"])
            or ip.ip_address(gw) not in net
        ):
            raise ValueError("Invalid LAN")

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
    if c["android_ip"] != "dhcp":
        run(arp, "-D", "-I", dev, "-c", "3", "-w", "4", a)
    if identify(c) != (pid, bridge):
        raise ValueError("Container changed")
    run(
        "ip",
        "link",
        "add",
        "link",
        dev,
        "address",
        mac,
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
        if c["android_ip"] != "dhcp":
            n(arp, "-D", "-I", "rdlan", "-c", "3", "-w", "4", a)
        return arp, gw
    except BaseException:
        down(pid, True)
        raise


def configure(c, pid, bridge, arp, a, gw):
    net = ip.IPv4Network(c["lan"])

    def n(*args, **kw):
        return ns(pid, *args, **kw)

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

    n(arp, "-U", "-I", "rdlan", "-c", "1", "-w", "1", a, check=False)


def status(s):
    print(s, flush=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(s + "\n")
    tmp.replace(STATE)


def terminate(proc):
    if proc and proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=12)
        except sp.TimeoutExpired:
            proc.kill()
            proc.wait()


def acquire(c, bridge, client, limit=20):
    deadline = time.monotonic() + limit
    while True:
        if client.poll() is not None:
            raise RuntimeError("DHCP client exited")
        if lease.EVENT.exists():
            data = json.loads(lease.EVENT.read_text())
            if data["action"] in ("bound", "renew"):
                return lease.parse(data, c["ip"], bridge, c["lan"])
        if time.monotonic() >= deadline:
            raise RuntimeError("No DHCP lease")
        time.sleep(0.25)


def monitor(c, path):
    renew = False

    def stop(*_):
        raise SystemExit()

    def refresh(*_):
        nonlocal renew
        renew = True

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGUSR1, refresh)
    pid, bridge = identify(c)
    relay = [sys.executable, "-I", str(Path(__file__).with_name("localsend.py")), path]
    dhcp = c["android_ip"] == "dhcp"
    proc = client = None
    dual = False

    def drop():
        nonlocal dual, client
        terminate(client)
        client = None
        if dual and Path("/proc/" + pid + "/ns/net").exists():
            down(pid)
        dual = False
        lease.INFO.unlink(missing_ok=True)
        lease.EVENT.unlink(missing_ok=True)

    try:
        if not c["android_ip"]:
            if owned(pid):
                down(pid)
            status("bridge")
            if c["localsend"]:
                proc = sp.Popen(relay)
            while identify(c) == (pid, bridge):
                if proc and proc.poll() is not None:
                    raise RuntimeError("Relay exited")
                time.sleep(5)
            return
        while identify(c) == (pid, bridge):
            try:
                arp, gw = up(c, pid, bridge)
                dual = True
                if dhcp:
                    lease.EVENT.unlink(missing_ok=True)
                    client = sp.Popen(
                        ["nsenter", "--no-fork", "-t", pid, "-n", "--", *lease.command(c)],
                        env=dict(
                            os.environ, RBOX_DHCP_NS=str(os.stat(f"/proc/{pid}/ns/net").st_ino)
                        ),
                    )
                    cur = acquire(c, bridge, client)
                else:
                    cur = dict(ip=c["android_ip"], gateway=gw)
                configure(c, pid, bridge, arp, cur["ip"], cur["gateway"])
                terminate(proc)
                proc = None
                lease.write(lease.INFO, cur)
                status("macvlan " + cur["ip"])
                failures = 0
                nextcheck = nextpid = 0
                while True:
                    now = time.monotonic()
                    if now >= nextpid:
                        if identify(c) != (pid, bridge):
                            return
                        nextpid = now + 5
                    if dhcp:
                        if renew:
                            renew = False
                            client.send_signal(signal.SIGUSR1)
                        if client.poll() is not None:
                            raise RuntimeError("DHCP client stopped")
                        data = json.loads(lease.EVENT.read_text())
                        if data["action"] not in ("bound", "renew"):
                            raise RuntimeError("Lease lost")
                        if data["received"] != cur["received"]:
                            new = lease.parse(data, c["ip"], bridge, c["lan"])
                            if (new["ip"], new["gateway"]) != (cur["ip"], cur["gateway"]):
                                # Rebuild only routing state owned by the rdlan interface.
                                for priority in ("9591", "9592"):
                                    ns(
                                        pid,
                                        "ip",
                                        "-4",
                                        "rule",
                                        "del",
                                        "pref",
                                        priority,
                                        "table",
                                        "8959",
                                    )
                                ns(pid, "ip", "-4", "route", "flush", "table", "8959")
                                bits = ip.IPv4Network(c["lan"]).prefixlen
                                ns(
                                    pid,
                                    "ip",
                                    "-4",
                                    "addr",
                                    "del",
                                    cur["ip"] + "/" + str(bits),
                                    "dev",
                                    "rdlan",
                                )
                                configure(c, pid, bridge, arp, new["ip"], new["gateway"])
                                status("macvlan " + new["ip"])
                            cur = new
                            lease.write(lease.INFO, cur)
                            print("Lease renewed", cur["ip"], flush=True)
                        if now >= cur["expires"]:
                            raise RuntimeError("Lease expired")
                    if now >= nextcheck:
                        if not owned(pid):
                            raise RuntimeError("LAN missing")
                        try:
                            ns(
                                pid,
                                arp,
                                "-I",
                                "rdlan",
                                "-s",
                                cur["ip"],
                                "-c",
                                "1",
                                "-w",
                                "2",
                                cur["gateway"],
                            )
                            failures = 0
                        except sp.CalledProcessError:
                            failures += 1
                            if failures >= 3:
                                raise RuntimeError("Gateway unavailable")
                        nextcheck = now + 30
                    time.sleep(1)
            except (OSError, sp.SubprocessError, RuntimeError, ValueError, KeyError) as exc:
                print("LAN fallback:", str(exc)[:200], flush=True)
                drop()
                if identify(c) != (pid, bridge):
                    return
                status("bridge fallback")
                if c["localsend"] and (not proc or proc.poll() is not None):
                    proc = sp.Popen(relay)
                for _ in range(24):
                    if renew:
                        renew = False
                        break
                    if identify(c) != (pid, bridge):
                        return
                    if proc and proc.poll() is not None:
                        raise RuntimeError("Relay exited")
                    time.sleep(5)
    finally:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        drop()
        terminate(proc)
        if proc:
            run(*relay, "--cleanup", check=False)
        STATE.unlink(missing_ok=True)


if __name__ == "__main__":
    monitor(json.loads(Path(sys.argv[1]).read_text()), sys.argv[1])
