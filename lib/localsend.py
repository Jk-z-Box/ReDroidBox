#!/usr/bin/python3
"""Bridge LocalSend between the designated LAN and the selected Android container only."""

import ipaddress, json, select, shlex, signal, socket, subprocess, sys, time
from pathlib import Path

CONFIG = json.loads(Path(sys.argv[1]).read_text())
NETWORK = ipaddress.IPv4Network(CONFIG["lan"])
GROUP = "224.0.0.167"
PORT = CONFIG["localsend_port"]
LABEL = "rbox-localsend"
APP = "org.localsend.localsend_app"


def command(*args):
    return subprocess.run(
        args, check=True, text=True, capture_output=True, timeout=8
    ).stdout.strip()


def ipt(table, *args):
    return command("/usr/sbin/iptables", "-w", "4", "-t", table, *args)


def cleanup():
    for table, chain in [("nat", "PREROUTING"), ("filter", "DOCKER-USER")]:
        try:
            lines = ipt(table, "-S", chain).splitlines()
        except subprocess.CalledProcessError:
            continue
        for line in lines:
            parts = shlex.split(line)
            if (
                parts[:2] == ["-A", chain]
                and "--comment" in parts
                and parts[parts.index("--comment") + 1] == LABEL
            ):
                ipt(table, "-D", *parts[1:])


def rules(host, bridge, target):
    match = [
        "-i",
        DEV,
        "-s",
        str(NETWORK),
        "-p",
        "tcp",
        "--dport",
        str(PORT),
        "-m",
        "comment",
        "--comment",
        LABEL,
    ]
    ipt(
        "filter",
        "-I",
        "DOCKER-USER",
        "1",
        *match,
        "-o",
        bridge,
        "-d",
        target,
        "-m",
        "conntrack",
        "--ctorigdst",
        host,
        "--ctorigdstport",
        str(PORT),
        "--ctstate",
        "DNAT",
        "-j",
        "ACCEPT",
    )
    ipt(
        "nat",
        "-I",
        "PREROUTING",
        "1",
        *match,
        "-d",
        host,
        "-j",
        "DNAT",
        "--to-destination",
        f"{target}:{PORT}",
    )


def topology():
    entries = json.loads(command("ip", "-j", "-4", "addr", "show", "dev", DEV))[0][
        "addr_info"
    ]
    host = CONFIG["ip"]
    if not any(a["local"] == host for a in entries):
        raise ValueError("LAN IP missing")
    fmt = "{{.State.Pid}} {{range .NetworkSettings.Networks}}{{.NetworkID}} {{.Gateway}} {{.IPAddress}}{{end}}"
    pid, netid, gw, target = command(
        "docker", "inspect", "-f", fmt, CONFIG.get("container", "rbox-android")
    ).split()
    if not pid.isdecimal() or int(pid) < 2 or not netid.isalnum():
        raise ValueError("Container not ready")
    bridge = "br-" + netid[:12]
    gateway, dest = ipaddress.IPv4Address(gw), ipaddress.IPv4Address(target)
    if (
        dest in NETWORK
        or not dest.is_private
        or dest.is_loopback
        or dest.is_unspecified
    ):
        raise ValueError("Unexpected container address")
    socket.if_nametoindex(bridge)
    return host, bridge, str(gateway), str(dest), pid


def ready(pid):
    proc = Path("/proc") / pid
    try:
        uid = (proc / "root/data/user/0" / APP).stat().st_uid
        if uid < 10000:
            return False
        for name, state in [("tcp", "0A"), ("udp", "07")]:
            rows = (proc / "net" / name).read_text().splitlines()[1:]
            if not any(
                r[1] == "00000000:%04X" % PORT and r[3] == state and int(r[7]) == uid
                for r in (line.split() for line in rows)
            ):
                return False
        return "A70000E0" in (proc / "net/igmp").read_text()
    except OSError:
        return False


def join(addr):
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.setsockopt(socket.IPPROTO_IP, 49, 0)  # Linux IP_MULTICAST_ALL
    s.bind((GROUP, PORT))
    s.setsockopt(
        socket.IPPROTO_IP,
        socket.IP_ADD_MEMBERSHIP,
        socket.inet_aton(GROUP) + socket.inet_aton(addr),
    )
    return s


def forward(data, source, iface):
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        if source != iface:
            # Keep the original LAN IP so Android can register back to the sender.
            s.setsockopt(socket.IPPROTO_IP, socket.IP_TRANSPARENT, 1)
        s.bind((source, 0))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(iface))
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 0)
        s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
        s.sendto(data, (GROUP, PORT))


def valid(data):
    try:
        msg = json.loads(data)
        return (
            isinstance(msg, dict)
            and isinstance(msg.get("alias"), str)
            and isinstance(msg.get("fingerprint"), str)
            and bool(msg["fingerprint"])
            and msg.get("port", PORT) == PORT
            and msg.get("protocol", "https") in ("http", "https")
        )
    except (ValueError, RecursionError):
        return False


def serve(info):
    host, bridge, gw, target, pid = info
    with join(host) as lan, join(gw) as box:
        rules(host, bridge, target)
        print("Active", host, PORT, "<->", target, flush=True)
        deadline = time.monotonic() + 12
        nextcheck = 0
        last = {}
        while True:
            now = time.monotonic()
            if now >= nextcheck:
                if not ready(pid):
                    return
                nextcheck = now + 2
            if now >= deadline:
                if topology() != info:
                    return
                deadline = now + 12
            for s in select.select([lan, box], [], [], 1)[0]:
                data, (src, _) = s.recvfrom(4097)
                if len(data) > 4096:
                    continue
                if s is lan:
                    if ipaddress.IPv4Address(src) not in NETWORK or src in (
                        host,
                        str(NETWORK.network_address),
                        str(NETWORK.broadcast_address),
                    ):
                        continue
                elif src != target:
                    continue
                if not valid(data) or now - last.get(src, -1) < 0.15:
                    continue
                last[src] = now
                if s is lan:
                    forward(data, src, gw)
                else:
                    forward(data, host, host)
                print(
                    "discovery",
                    "LAN -> Android" if s is lan else "Android -> LAN",
                    flush=True,
                )


def stop(*_):
    raise SystemExit(0)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop)
    cleanup()
    if "--cleanup" not in sys.argv:
        DEV = json.loads(
            subprocess.check_output(
                ["ip", "-j", "-4", "route", "get", "1.1.1.1", "from", CONFIG["ip"]]
            )
        )[0]["dev"]
        while True:
            try:
                info = topology()
                if ready(info[-1]):
                    try:
                        serve(info)
                    finally:
                        cleanup()
                    print("Rechecking LocalSend", flush=True)
            except (
                OSError,
                ValueError,
                StopIteration,
                subprocess.SubprocessError,
                KeyError,
                IndexError,
            ) as exc:
                print(
                    "Waiting:",
                    type(exc).__name__,
                    getattr(exc, "stderr", "")[:150],
                    flush=True,
                )
            time.sleep(5)
