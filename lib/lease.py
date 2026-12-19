#!/usr/bin/python3 -I
"""Receive BusyBox udhcpc events. Never run the host's network configuration hooks."""

import ipaddress as ip
import json
import os
import re
import secrets
import sys
import time
from pathlib import Path

RUNTIME = Path("/run/rbox-network")
EVENT = RUNTIME / "dhcp.json"
INFO = RUNTIME / "link.json"


def generated_mac():
    return "02:" + secrets.token_bytes(5).hex(":")


def validate(mac, name):
    if (
        not isinstance(mac, str)
        or not re.fullmatch(r"(?:[\da-fA-F]{2}:){5}[\da-fA-F]{2}", mac, re.ASCII)
        or int(mac[:2], 16) & 1
        or mac == "00:00:00:00:00:00"
    ):
        raise ValueError("需要单播 MAC 地址")
    if not isinstance(name, str) or not re.fullmatch(
        r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", name
    ):
        raise ValueError("主机名应为 1–63 个字母、数字或中间的连字符")


def write(path, obj):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, sort_keys=True) + "\n")
    tmp.replace(path)


def parse(data, host, bridge, lan):
    net = ip.IPv4Network(lan)
    addr = ip.IPv4Address(data["ip"])
    subnet = ip.IPv4Network((str(addr), data["subnet"]), strict=False)
    gateway = ip.IPv4Address((data["router"].split() or [""])[0])
    excluded = {ip.IPv4Address(host), net.network_address, net.broadcast_address}
    if (
        subnet != net
        or gateway not in net
        or addr in excluded
        or gateway in excluded
        or addr == gateway
        or ip.IPv4Address(bridge) in net
    ):
        raise ValueError("Invalid DHCP subnet, address or router")
    ttl = int(data["lease"])
    if not 1 <= ttl <= 4294967295:
        raise ValueError("Invalid lease duration")
    dns = list(dict.fromkeys(str(ip.IPv4Address(v)) for v in data.get("dns", "").split()))
    return dict(
        ip=str(addr),
        gateway=str(gateway),
        dns=dns,
        lease=ttl,
        server=str(ip.IPv4Address(data["serverid"])),
        received=data["received"],
        expires=data["received"] + ttl,
    )


def command(c):
    validate(c["android_mac"], c["android_hostname"])
    cmd = [
        "busybox",
        "udhcpc",
        "-f",
        "-n",
        "-B",
        "-a1200",
        "-i",
        "rdlan",
        "-s",
        str(Path(__file__).resolve()),
        "-t",
        "4",
        "-T",
        "3",
        "-x",
        "hostname:" + c["android_hostname"],
    ]
    hint = c.get("dhcp_hint")
    if hint:
        cmd.extend(["-r", str(ip.IPv4Address(hint))])
    return cmd


if __name__ == "__main__":
    if os.environ.get("interface") != "rdlan" or os.environ.get("RBOX_DHCP_NS") != str(
        os.stat("/proc/self/ns/net").st_ino
    ):
        sys.exit(1)
    action = sys.argv[1]
    if action in ("bound", "renew", "deconfig", "nak"):
        data = {
            k: os.environ.get(k, "") for k in ("ip", "subnet", "router", "dns", "serverid", "lease")
        }
        write(EVENT, dict(data, action=action, received=time.monotonic()))
