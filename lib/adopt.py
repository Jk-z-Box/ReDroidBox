"""Attach the rbox CLI to the original rdctl layout without provisioning any services."""

from core import *
import fcntl, tarfile

API = 1
MARK = ETC / "adopted.json"
BIN = Path("/usr/local/bin/rbox")
BASE = Path("/opt/redroid")
COMPOSE = BASE / "compose.yaml"
CTL = BASE / "rdctl"
WEB = BASE / "config/Caddyfile"
CA = BASE / "config/caddy-data/caddy/pki/authorities/local/root.crt"
NET = Path("/etc/redroid-lan.json")
SYNC = Path("/var/lib/verysync/.local/state/verysync")
SYNCFILE = Path("/etc/verysync-web.Caddyfile")
CERT = SYNC / "https-cert.pem"
UNITS = ("redroid-lan", "redroid-shared-index", "verysync", "verysync-web", "verysync-cert.timer")
NAMES = ("redroid13", "mywebscrcpy", "redroid-caddy")
SVC = ("redroid", "farm", "caddy")
STORE = BASE / "backup/rbox"
AUTH = re.compile(
    r"(?m)^([ \t]*)([A-Za-z0-9_.@-]+)[ \t]+(\$2[aby]\$\d\d\$[./a-zA-Z0-9]{53})[ \t]*$"
)


def compose(*args, **kw):
    return run("docker", "compose", "-f", COMPOSE, *args, cwd=BASE, **kw)


def privileged(p):
    need(
        p.resolve() == p and p.is_file() and p.stat().st_uid == 0 and not p.stat().st_mode & 0o022,
        "需要受信任的 root 文件 " + str(p),
    )


def config():
    privileged(NET)
    c = json.loads(NET.read_text())
    need(c["container"] == NAMES[0], "网络配置与容器不匹配")
    address = ipaddress.IPv4Address(c["ip"])
    need(address in ipaddress.IPv4Network(c["lan"]), "主机 IP 与 LAN 不匹配")
    lease.validate(c["android_mac"], c["android_hostname"])
    return c


def web_user():
    found = AUTH.findall(WEB.read_text())
    need(len(found) == 1, "需要单用户 Caddy basic_auth 配置")
    return found[0][1]


def layout():
    for p in (
        CTL,
        COMPOSE,
        WEB,
        NET,
        SYNCFILE,
        Path("/usr/local/sbin/redroid-shared-index"),
        Path("/usr/local/sbin/verysync-cert"),
        Path("/usr/local/lib/redroid-lan/network.py"),
    ):
        privileged(p)
    need(
        os.access(CTL, os.X_OK)
        and CA.is_file()
        and CERT.is_file()
        and (SYNC / "setting.dat").is_file(),
        "缺少原管理脚本、证书或同步配置",
    )
    c = config()
    spec = json.loads(compose("config", "--format", "json", capture=True).stdout)
    need(
        spec["name"] == "redroid" and set(spec["services"]) == set(SVC),
        "只支持 redroid 三容器独立部署",
    )
    for svc, name in zip(SVC, NAMES):
        target = spec["services"][svc]
        need(target["container_name"] == name, "容器名不匹配 " + name)
        labels = json.loads(out("docker", "inspect", "-f", "{{json .Config.Labels}}", name))
        need(
            labels.get("com.docker.compose.project") == "redroid"
            and labels.get("com.docker.compose.service") == svc,
            "非预期的 Compose 项目",
        )
    for svc, port, proto in (
        ("redroid", 5555, "tcp"),
        ("caddy", 8443, "tcp"),
        ("caddy", 8443, "udp"),
    ):
        need(
            any(
                p.get("host_ip") == c["ip"]
                and p.get("protocol") == proto
                and int(p["published"]) == port
                and p["target"] == port
                for p in spec["services"][svc].get("ports", [])
            ),
            "不支持的端口映射",
        )
    need(
        c["adb_port"] == 5555
        and f"https://{c['ip']}:8886" in SYNCFILE.read_text()
        and "127.0.0.1:8886" in SYNCFILE.read_text(),
        "微力同步或 ADB 端口不匹配",
    )
    web_user()
    mounts = {
        v["Destination"]: (v["Source"], v["RW"])
        for v in json.loads(out("docker", "inspect", "-f", "{{json .Mounts}}", NAMES[0]))
    }
    expected = {"/data": (str(BASE / "data"), True)}
    for name, mode in DEFAULT_SHARES.items():
        expected["/data/media/0/" + name] = ("/mnt/data/" + name, mode == "rw")
    for target, (src, rw) in expected.items():
        need(
            mounts.get(target) == (src, rw)
            and Path(src).is_dir()
            and str(Path(src).resolve()) == src,
            "挂载不匹配 " + target,
        )
    for u in (*UNITS, "verysync-cert"):
        privileged(UNIT / (u if "." in u else u + ".service"))
    return c


def archive():
    need(STORE.resolve() == STORE, "备份目录不能是符号链接")
    STORE.mkdir(parents=True, exist_ok=True, mode=0o700)
    need(
        STORE.stat().st_uid == 0 and not STORE.stat().st_mode & 0o077, "备份目录权限应为 root:0700"
    )
    dest = STORE / (
        "config-" + time.strftime("%Y%m%d-%H%M%S") + "-" + str(time.time_ns() % 1000000) + ".tar.gz"
    )
    paths = [
        COMPOSE,
        CTL,
        BASE / "config",
        NET,
        SYNCFILE,
        SYNC / "setting.dat",
        SYNC / "cert.pem",
        SYNC / "key.pem",
        CERT,
        SYNC / "https-key.pem",
        Path("/usr/local/lib/redroid-lan"),
        Path("/usr/local/sbin/redroid-shared-index"),
        Path("/usr/local/sbin/verysync-cert"),
    ]
    paths.extend(UNIT / (u if "." in u else u + ".service") for u in (*UNITS, "verysync-cert"))
    if MARK.is_file():
        paths.append(MARK)
    with tempfile.TemporaryDirectory(dir=STORE) as tmp:
        part = Path(tmp) / "config.tar.gz"
        run(
            "tar",
            "--acls",
            "--xattrs",
            "--numeric-owner",
            "-czf",
            part,
            "-C",
            "/",
            *(p.relative_to("/") for p in paths),
        )
        run("tar", "-tzf", part, capture=True)
        part.chmod(0o600)
        part.rename(dest)
    put(str(dest) + ".sha256", digest(dest) + "  " + dest.name + "\n")
    print("配置备份", dest, "含敏感配置，请妥善保管。未复制 Android 数据及共享文件。")


def check_marker():
    privileged(MARK)
    need(
        not CONF.exists() and json.loads(MARK.read_text()) == {"api": API, "layout": "rdctl"},
        "管理模式冲突，已停止",
    )


def install(args, deploy):
    need(all(a in ("--check", "--yes") for a in args), "用法 install.sh --adopt [--check|--yes]")
    if MARK.exists():
        check_marker()
        layout()
        print("该实例已接管。输入 rbox 打开菜单。")
        return
    for p in (
        BIN,
        CODE,
        ETC,
        CODE.with_suffix(".new"),
        CODE.with_suffix(".previous"),
        UNIT / "rbox.service",
    ):
        need(not os.path.lexists(p), "已存在，拒绝覆盖 " + str(p))
    c = layout()
    print("兼容检查通过", c["ip"], "·", BASE, "· 3 个容器 / 4 个共享目录")
    if "--check" in args:
        return
    need("--yes" in args or confirm("备份配置并启用兼容管理？不会重建容器或改写原服务。"), "已取消")
    archive()
    ETC.mkdir(mode=0o700)
    try:
        put(MARK, json.dumps({"api": API, "layout": "rdctl"}) + "\n")
        deploy(ROOT)
        run(BIN, "status", timeout=45)
    except BaseException:
        # Move only the files created in this transaction out of the executable path.
        quarantine("failed", include_new=True)
        raise
    print("已接管。输入 rbox 打开菜单，原 rdctl 仍可使用。")


def quarantine(label, include_new=False):
    d = Path(tempfile.mkdtemp(prefix="rbox-" + label + "-", dir=STORE))
    paths = [BIN, CODE]
    if include_new:
        paths.append(CODE.with_suffix(".new"))
    for p in paths:
        if p.exists():
            shutil.move(str(p), str(d / p.name))
    if MARK.exists():
        shutil.move(str(MARK), str(d / MARK.name))
    if ETC.is_dir() and not any(ETC.iterdir()):
        ETC.rmdir()
    print("已移出管理入口，文件保留于", d)


def detach():
    check_marker()
    need(ROOT == CODE and digest(BIN) == digest(CODE / "rbox"), "管理入口已变化，拒绝移除")
    need(ask("只撤销管理菜单，保留原部署。输入 DETACH 确认") == "DETACH", "已取消")
    archive()
    quarantine("detached")
    print("容器、数据、原配置和 rdctl 均已保留。")


def version(tag):
    need(
        isinstance(tag, str) and re.fullmatch(r"v\d{1,4}\.\d{1,4}\.\d{1,4}", tag),
        "需要 vX.Y.Z 正式版标签",
    )
    return tuple(map(int, tag[1:].split(".")))


def latest():
    url = f"https://github.com/{REPO}/releases/latest"
    end = out(
        "curl",
        "-fsSL",
        "--proto",
        "=https",
        "--proto-redir",
        "=https",
        "--max-time",
        "25",
        "-o",
        "/dev/null",
        "-w",
        "%{url_effective}",
        url,
    )
    prefix = f"https://github.com/{REPO}/releases/tag/"
    need(end.startswith(prefix), "无法识别最新正式版")
    tag = end[len(prefix) :]
    version(tag)
    return tag


def upgrade(args, deploy):
    check_marker()
    tag = latest() if not args or args == ["--check"] else args[0]
    target = version(tag)
    current = version("v" + VERSION)
    print("本机 v" + VERSION, "· GitHub", tag)
    if args == ["--check"] or target == current:
        return
    need(target > current, "接管模式不允许降级")
    need(confirm("只更新 rbox 兼容管理程序，保留现有容器和服务配置，继续？"), "已取消")
    with tempfile.TemporaryDirectory() as temp:
        tmp = Path(temp)
        run(
            "curl",
            "-fsSL",
            "--proto",
            "=https",
            "--proto-redir",
            "=https",
            "--max-time",
            "120",
            "--retry",
            "2",
            f"https://codeload.github.com/{REPO}/tar.gz/refs/tags/{tag}",
            "-o",
            tmp / "release.tgz",
        )
        src = tmp / ("ReDroidBox-" + tag[1:])
        with tarfile.open(tmp / "release.tgz") as tar:
            need(all(f.isfile() or f.isdir() for f in tar), "发布包包含非常规文件")
            tar.extractall(tmp, filter="data")
        need(
            (src / "VERSION").read_text().strip() == tag[1:]
            and (src / "lib/adopt.py").is_file()
            and (src / "ADOPT_API").read_text().strip() == str(API),
            "目标版本不兼容",
        )
        run("sha256sum", "-c", "--quiet", "SHA256SUMS", cwd=src)
        layout()
        archive()
        previous = CODE.with_suffix(".previous")
        need(not previous.exists() or (previous / "ADOPT_API").is_file(), "拒绝覆盖未知的旧目录")
        if previous.exists():
            shutil.move(str(previous), str(STORE / ("manager-" + str(time.time_ns()))))
        try:
            deploy(src)
            run(BIN, "doctor", timeout=90)
        except BaseException:
            if previous.exists():
                if CODE.exists():
                    shutil.move(str(CODE), str(STORE / ("failed-" + str(time.time_ns()))))
                previous.rename(CODE)
                put(BIN, (CODE / "rbox").read_bytes(), 0o755)
            raise
        shutil.move(str(previous), str(STORE / ("manager-" + str(time.time_ns()))))
        print("已更新管理菜单", tag)
