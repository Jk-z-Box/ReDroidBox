"""Host primitives and data model. No shell evaluation of user values."""

import getpass, hashlib, ipaddress, json, os, re, shutil, socket, subprocess, sys, tempfile, time
from pathlib import Path
import lease

ROOT = Path(__file__).resolve().parents[1]
CODE = Path("/usr/local/lib/redroidbox")
ETC = Path("/etc/redroidbox")
CONF = ETC / "settings.json"
VS = Path("/var/lib/rbox-sync")
UNIT = Path("/etc/systemd/system")
PID = Path("/etc/sysctl.d/99-redroidbox.conf")
VERSION = (ROOT / "VERSION").read_text().strip()
REPO = "Jk-z-Box/ReDroidBox"
SERVICES = [
    "rbox",
    "rbox-media",
    "rbox-adb",
    "rbox-sync",
    "rbox-sync-web",
    "rbox-network",
    "rbox-cert.timer",
]
DEFAULT_SHARES = {"Shared": "rw", "VerySync": "rw", "Download": "rw", "Debian": "ro"}


def need(test, msg):
    if not test:
        raise ValueError(msg)


def run(*args, capture=False, check=True, **kw):
    return subprocess.run(
        [str(a) for a in args], check=check, text=True, capture_output=capture, **kw
    )


def out(*args, **kw):
    return run(*args, capture=True, **kw).stdout.strip()


def service(action, *names, check=True):
    run("systemctl", action, *names, check=check)


def active(name):
    return run("systemctl", "is-active", "--quiet", name, check=False).returncode == 0


def put(p, data, mode=0o600):
    p = Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as f:
        f.write(data.encode() if isinstance(data, str) else data)
        os.fchmod(f.fileno(), mode)
    os.replace(f.name, p)


def read(cpath=CONF):
    c = json.loads(cpath.read_text())
    # Settings and backups from v1.0.0 and v1.0.1 predate both switches.
    c.setdefault("mixplorer", True)
    c.setdefault("nexus", True)
    # Don't silently add a new listener during an upgrade.
    c.setdefault("localsend", False)
    c.setdefault("localsend_port", 6680)
    c.setdefault("android_ip", "")
    if "android_mac" not in c:
        c["android_mac"] = lease.generated_mac()
    c.setdefault("android_hostname", "ReDroidBox")
    validate(c)
    return c


def save(c):
    validate(c)
    put(CONF, json.dumps(c, indent=2, ensure_ascii=False) + "\n")


def ask(text, default=""):
    return input(text + (f" [{default}]" if default != "" else "") + "  ").strip() or str(default)


def confirm(text, default=False):
    reply = input(text + (" [Y/n]  " if default else " [y/N]  ")).strip().lower()
    return reply in ("y", "yes") if reply else default


def passinput(title):
    need(sys.stdin.isatty(), "交互式密码设置需要终端")
    p = getpass.getpass(title + "  ")
    need(p == getpass.getpass("再次输入  "), "两次密码不一致")
    checkpw(p)
    return p


def checkpw(v):
    need(
        10 <= len(v.encode()) <= 72 and not any(x in v for x in "\r\n\0"),
        "密码要求 10–72 字节，不能有换行符",
    )


def password_hash(v):
    import bcrypt

    checkpw(v)
    return bcrypt.hashpw(v.encode(), bcrypt.gensalt(12)).decode()


def checkuser(u):
    need(
        re.fullmatch("[a-zA-Z0-9_.-]{1,40}", u) and not u.startswith("-"),
        "用户名请使用字母、数字、点、下划线或连字符",
    )


def detect():
    route = json.loads(out("ip", "-j", "route", "get", "1.1.1.1"))[0]
    ip = route["prefsrc"]
    iface = json.loads(out("ip", "-j", "-4", "addr", "show", "dev", route["dev"]))[0]
    bits = next(x["prefixlen"] for x in iface["addr_info"] if x["local"] == ip)
    return ip, str(ipaddress.ip_network(f"{ip}/{bits}", strict=False))


def defaults(ip, lan):
    return dict(
        home="/opt/redroidbox",
        storage="/mnt/data",
        ip=ip,
        lan=lan,
        dns="1.1.1.1",
        width=1080,
        height=1920,
        dpi=420,
        fps=30,
        web_port=8443,
        sync_port=8886,
        adb_port=5555,
        web=True,
        sync=True,
        media=True,
        pixel=True,
        mixplorer=True,
        localsend=True,
        localsend_port=6680,
        android_ip="",
        android_mac=lease.generated_mac(),
        android_hostname="ReDroidBox",
        nexus=True,
        gapps=True,
        root=True,
        limit_pid=True,
        adb_mode="lan",
        allow=[],
        rsa=True,
        shares=DEFAULT_SHARES.copy(),
        batch=100,
        quiet=2,
        interval=900,
        autostart=True,
        web_user="admin",
        sync_user="admin",
    )


def validate(c):
    for k in ["home", "storage"]:
        s = c[k]
        p = Path(s)
        need(
            re.fullmatch(r"/(?:opt|srv|mnt|media|data)/[A-Za-z0-9_/-]+", s)
            and str(p.resolve()) == s
            and ".." not in s
            and s != "/opt/redroid"
            and not s.startswith("/opt/redroid/"),
            "请使用 /opt、/mnt、/media、/srv 或 /data 下的独立绝对路径，不允许符号链接",
        )
    a, b = Path(c["home"]), Path(c["storage"])
    need(a != b and a not in b.parents and b not in a.parents, "安装目录和共享目录不能重叠")
    ip = ipaddress.IPv4Address(c["ip"])
    ipaddress.IPv4Address(c["dns"])
    need(not ip.is_unspecified and not ip.is_loopback and not ip.is_multicast, "需要本机单播 IPv4")
    net = ipaddress.IPv4Network(c["lan"])
    need(ip in net and net.prefixlen >= 8, "LAN 应包含本机 IPv4 且范围不大于 /8")
    for k, lo, hi in [
        ("width", 320, 4096),
        ("height", 320, 4096),
        ("dpi", 120, 800),
        ("fps", 1, 120),
        ("batch", 1, 100),
        ("quiet", 1, 60),
        ("interval", 60, 86400),
    ] + [(s + "_port", 1024, 65535) for s in ("web", "sync", "adb")]:
        need(type(c[k]) is int and lo <= c[k] <= hi, f"{k} 范围 {lo}–{hi}")
    need(c["width"] % 2 == 0 and c["height"] % 2 == 0, "分辨率须为偶数")
    need(len({c[s + "_port"] for s in ("web", "sync", "adb")}) == 3, "端口不能重复")
    need(isinstance(c["android_ip"], str), "独立地址应为 IPv4 或空字符串")
    lease.validate(c["android_mac"], c["android_hostname"])
    if c["android_ip"] and c["android_ip"] != "dhcp":
        addr = ipaddress.IPv4Address(c["android_ip"])
        need(
            addr in net
            and addr not in (ip, net.network_address, net.broadcast_address)
            and not addr.is_multicast,
            "请填写同一网段内预留的可用地址",
        )
    port = c["localsend_port"]
    need(type(port) is int and 1024 <= port <= 65535, "LocalSend 端口无效")
    if c["localsend"]:
        need(port not in (5555, c["web_port"], c["sync_port"], c["adb_port"]), "LocalSend 端口冲突")
    need(c["adb_mode"] in ["off", "local", "lan", "allow", "all"], "ADB 模式无效")
    need(c["adb_mode"] != "allow" or c["allow"], "请填写白名单")
    for n in c["allow"]:
        ipaddress.IPv4Network(n)
    for name, mode in c["shares"].items():
        need(
            re.fullmatch("[A-Za-z][A-Za-z0-9_-]{0,40}", name)
            and name.lower() not in ("android", "obb", "data")
            and mode in ("ro", "rw"),
            "共享目录名称或权限无效",
        )
        need((b / name).resolve() == b / name, "共享目录不能是符号链接")
    need(
        "Shared" in c["shares"] and len(set(n.lower() for n in c["shares"])) == len(c["shares"]),
        "须保留 Shared，名称不能重复",
    )
    for k, v in defaults("127.0.0.1", "127.0.0.0/8").items():
        if isinstance(v, bool):
            need(type(c[k]) is bool, "布尔设置无效 " + k)
    checkuser(c["web_user"])
    checkuser(c["sync_user"])


def dc(c, *args, **kw):
    return run(
        "docker", "compose", "-p", "redroidbox", "-f", Path(c["home"]) / "compose.json", *args, **kw
    )


def android(*args, check=True, timeout=10):
    return out("docker", "exec", "rbox-android", *args, check=check, timeout=timeout)


def wait_for(fn, msg, limit=120):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        try:
            if fn():
                return
        except (subprocess.SubprocessError, OSError):
            pass
        time.sleep(2)
    raise RuntimeError(msg)


def available(port, ip):
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((ip, port))


def digest(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()
