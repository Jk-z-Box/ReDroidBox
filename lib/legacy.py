"""Operations for the original three-container deployment. No image builds or standard provisioning."""

from adopt import *
import base64, http.client, ssl, secrets
import manage_lan as lan
import network


def phone(*args, **kw):
    return out("docker", "exec", NAMES[0], *args, timeout=12, **kw)


def running(name):
    return out("docker", "inspect", "-f", "{{.State.Running}}", name, check=False) == "true"


def farm():
    return (
        out("docker", "exec", NAMES[1], "adb", "-s", "redroid:5555", "get-state", timeout=8)
        == "device"
    )


def gui(*args):
    return out(
        "runuser",
        "-u",
        "verysync",
        "--",
        "/usr/local/bin/verysync",
        "cli",
        "--home=" + str(SYNC),
        "config",
        "gui",
        *args,
        timeout=10,
        cwd="/",
    )


def request(c, port, credentials=None):
    address = c["ip"] if port else "127.0.0.1"
    if port:
        context = ssl.create_default_context(cafile=str(CA if port == 8443 else CERT))
        conn = http.client.HTTPSConnection(address, port, context=context, timeout=6)
    else:
        conn = http.client.HTTPConnection(address, 8886, timeout=6)
    try:
        headers = {}
        if credentials:
            headers["Authorization"] = (
                "Basic " + base64.b64encode(":".join(credentials).encode()).decode()
            )
        if credentials and port == 8886:
            conn.request("GET", "/")
            first = conn.getresponse()
            first.read()
            token = first.getheader("Set-Cookie", "").split(";")[0]
            if first.status != 200 or "=" not in token:
                return 503
            key, value = token.split("=", 1)
            headers.update({"Cookie": token, "X-" + key: value})
        conn.request("GET", "/" if port == 8443 else "/rest/system/version", headers=headers)
        res = conn.getresponse()
        res.read()
        return res.status
    except http.client.HTTPException:
        return 503
    finally:
        conn.close()


def remote(c):
    return request(c, 0) in (401, 403) and request(c, 8886) in (401, 403)


def adb_info(c):
    addresses = [c["ip"]]
    if lan.current_ip() and c["adb_mode"] not in ("off", "local"):
        addresses.append(lan.current_ip())
    for a in addresses:
        print(f"adb connect {a}:5555   ·   scrcpy -s {a}:5555")
    if running(NAMES[0]) and phone("getprop", "ro.adb.secure") == "0":
        print("注意：ADB 未启用 RSA 验证。请限制在可信网络内。")


def info(c):
    print("ReDroidBox", VERSION, "· 兼容接管 ·", BASE)
    print(f"网页控制   https://{c['ip']}:8443/    用户 {web_user()}")
    print(f"微力同步   https://{c['ip']}:8886/")
    lan.report(c)
    adb_info(c)


def status(c):
    info(c)
    print("\n容器和服务")
    compose("ps", "-a", "--format", "{{.Name}}  {{.Status}}")
    for u in UNITS:
        print("●" if active(u) else "○", u, out("systemctl", "is-enabled", u, check=False))
    if running(NAMES[0]):
        print(
            "Android",
            phone("getprop", "ro.build.version.release"),
            phone("getprop", "ro.product.model"),
            "· OMX",
            phone("getprop", "init.svc.vendor.media.omx"),
            "· 共享",
            phone("getprop", "sys.debian.shares"),
        )
        print("LocalSend", "运行中" if phone("pidof", lan.APP, check=False) else "等待手动打开")
    print("可用空间", shutil.disk_usage(BASE).free // 2**30, "GiB")


def doctor(c):
    bad = []

    def test(label, fn):
        try:
            ok = bool(fn())
        except (
            ValueError,
            RuntimeError,
            OSError,
            KeyError,
            subprocess.SubprocessError,
            http.client.HTTPException,
        ):
            ok = False
        print("✓" if ok else "✗", label)
        if not ok:
            bad.append(label)

    test("Compose、目录和权限", layout)
    for name in NAMES:
        test(name, lambda: running(name))
    for u in UNITS:
        test(u, lambda: active(u))
    for key, value in [
        ("sys.boot_completed", "1"),
        ("sys.debian.shares", "ready"),
        ("init.svc.vendor.media.omx", "running"),
        ("ro.build.version.release", "13"),
    ]:
        test(key, lambda: phone("getprop", key) == value)
    for pkg in ["com.android.vending", "com.mixplorer", lan.APP]:
        test(pkg, lambda: phone("pm", "path", pkg))
    test("Magisk", lambda: phone("/sbin/magisk", "-v"))
    test("nexus.xml", lambda: phone("stat", "-c", "%s", "/system/etc/sysconfig/nexus.xml") != "0")
    test("Farm ADB", farm)
    test("Web HTTPS 与访问验证", lambda: request(c, 8443) == 401)
    test("微力同步回环与 HTTPS 访问验证", lambda: remote(c))
    test("局域网地址与租约", lambda: lan.check(c, strict=True))
    test("媒体扫描进程", lambda: "shared.idx." in phone("ps", "-A", "-o", "NAME"))
    test(
        "管理程序文件校验",
        lambda: (
            run("sha256sum", "-c", "--quiet", "SHA256SUMS", cwd=ROOT, capture=True).returncode == 0
        ),
    )
    need(not bad, "未通过：" + ", ".join(bad))
    print("全部检查通过")
    adb_info(c)


def storage(op):
    need(op in ("list", "test"), "仅支持 list 或 test")
    layout()
    for name, mode in DEFAULT_SHARES.items():
        base = Path("/mnt/data") / name
        print(str(base), "→ /sdcard/" + name, mode)
        if op == "list" or mode == "ro":
            continue
        key = "rbox-test-" + secrets.token_hex(12)
        path = base / key
        remote_path = "/sdcard/" + name + "/" + key

        def vs(*args):
            return out("runuser", "-u", "verysync", "--", *args, cwd="/")

        vs("mkdir", path)
        try:
            vs("sh", "-ec", 'echo sync > "$1/from-sync"', "_", path)
            need(phone("cat", remote_path + "/from-sync") == "sync", "Android 读取失败")
            phone("sh", "-ec", 'echo android > "$1/from-android"', "_", remote_path)
            need(vs("cat", path / "from-android") == "android", "微力同步读取失败")
            phone("rm", remote_path + "/from-sync")
            vs("rm", path / "from-android")
            print("✓ 双向读写和删除")
        finally:
            for n in ("from-sync", "from-android"):
                (path / n).unlink(missing_ok=True)
            path.rmdir()


def live_change(c, kind, op):
    """Keep both secret inputs off argv and check the new login before committing."""
    web = kind == "web"
    need((running(NAMES[2]) if web else active("verysync-web")), "请先启动服务")
    user = web_user() if web else gui("user", "get")
    if op == "user":
        user = ask("新用户名", user)
        checkuser(user)
    password = passinput("新密码")
    need(confirm("将备份并短暂重启对应服务，继续？"), "已取消")
    archive()
    file = WEB if web else SYNC / "setting.dat"
    old = file.read_bytes()
    st = file.stat()
    identity = digest(SYNC / "cert.pem")
    try:
        if web:
            hashed = out(
                "/usr/local/bin/verysync-caddy",
                "hash-password",
                "--algorithm",
                "bcrypt",
                input=password + "\n",
            )
            need(re.fullmatch(r"\$2[aby]\$\d\d\$[./a-zA-Z0-9]{53}", hashed), "密码散列失败")
            data = AUTH.sub(lambda m: m[1] + user + " " + hashed, old.decode())
            put(file, data)
            run(
                "/usr/local/bin/verysync-caddy",
                "validate",
                "--adapter",
                "caddyfile",
                "--config",
                file,
                capture=True,
            )
            compose("restart", "caddy", capture=True)
        else:
            service("stop", "verysync")
            run(
                "runuser",
                "-u",
                "verysync",
                "--",
                "/usr/local/bin/verysync",
                "generate",
                "--home=" + str(SYNC),
                "--gui-user=" + user,
                "--gui-password=-",
                input=password + "\n",
                capture=True,
                cwd="/",
            )
            need(digest(SYNC / "cert.pem") == identity, "同步身份变化，已中止")
            service("start", "verysync", "verysync-web")
        wait_for(lambda: request(c, 8443 if web else 8886, (user, password)) == 200, "认证失败", 30)
        if web and (BASE / "config/web.pass").is_file():
            # The original unused plaintext file is already archived. Never write a new plaintext copy.
            (BASE / "config/web.pass").unlink()
    except BaseException:
        if not web:
            service("stop", "verysync")
        put(file, old, st.st_mode & 0o777)
        os.chown(file, st.st_uid, st.st_gid)
        if web:
            compose("restart", "caddy")
        else:
            service("start", "verysync", "verysync-web")
        raise
    print("新登录已验证。请单独保存新凭据。")


def network_change(c, cmd, op, args):
    if op == "status":
        return lan.report(c)
    if op == "test":
        lan.check(c, strict=True)
        print("局域网检查通过")
        return
    need(active("redroid-lan"), "网络服务未运行")
    if op == "renew":
        need(c["android_ip"] == "dhcp", "当前未使用 DHCP")
        stamp = lan.link_info().get("received", 0)
        service("kill", "--kill-whom=main", "--signal=USR1", "redroid-lan")
        wait_for(lambda: lan.link_info().get("received", 0) > stamp, "续租超时", 35)
        return lan.report(c)
    new = dict(c)
    lan.parameters(new, "localsend" if op == "port" else cmd, op, args)
    if op == "port":
        need(
            new["localsend_port"] not in (8443, 8886, 5555)
            and 1024 <= new["localsend_port"] <= 65535,
            "端口冲突或超出范围",
        )
    lease.validate(new["android_mac"], new["android_hostname"])
    if new["android_ip"] not in ("", "dhcp"):
        addr = ipaddress.IPv4Address(new["android_ip"])
        net = ipaddress.IPv4Network(c["lan"])
        need(
            addr in net
            and str(addr) != c["ip"]
            and addr not in (net.network_address, net.broadcast_address),
            "独立地址无效",
        )
    if new == c:
        return lan.report(c)
    need(confirm("重建独立网络会短暂断开连接。已结束文件传输并继续？"), "已取消")
    archive()
    old = NET.read_bytes()
    try:
        if op == "port":
            lan.configure_app(new)
        put(NET, json.dumps(new, indent=2) + "\n")
        service("restart", "redroid-lan")
        wait_for(lambda: network.STATE.exists(), "网络服务启动超时", 40)
        lan.ready(new)
    except BaseException:
        put(NET, old)
        service("restart", "redroid-lan")
        if op == "port":
            lan.configure_app(c)
        raise
    lan.report(new)


def app_control(op):
    need(op in ("start", "stop", "restart"), "未知服务操作")
    layout()
    units = [u for u in ("redroid-lan", "redroid-shared-index") if active(u)]
    if op != "start" and units:
        service("stop", *units)
    try:
        if op in ("stop", "restart"):
            compose("stop", "-t", "15", "caddy", "farm", "redroid")
        if op != "stop":
            compose("start", "redroid", "farm", "caddy")
            wait_for(
                lambda: phone("getprop", "sys.debian.shares") == "ready" and farm(),
                "Android 启动超时",
                120,
            )
    finally:
        if op == "start":
            service("start", "redroid-lan", "redroid-shared-index")
        if op == "restart" and units:
            service("start", *units)
    print("操作完成。微力同步保持独立运行。")


def boot(op):
    policies = {
        n: out("docker", "inspect", "-f", "{{.HostConfig.RestartPolicy.Name}}", n) for n in NAMES
    }
    states = {u: out("systemctl", "is-enabled", u, check=False) for u in UNITS}
    for n, x in {**policies, **states}.items():
        print(n, x)
    if op == "status":
        return
    need(op in ("on", "off") and confirm("修改当前三个容器及关联服务的开机策略？"), "已取消")
    need(
        all(v in ("enabled", "disabled") for v in states.values())
        and all(v in ("no", "unless-stopped") for v in policies.values()),
        "原策略不兼容",
    )
    try:
        run("docker", "update", "--restart=" + ("unless-stopped" if op == "on" else "no"), *NAMES)
        service("enable" if op == "on" else "disable", *UNITS)
    except BaseException:
        for n, v in policies.items():
            run("docker", "update", "--restart=" + v, n, check=False)
        for u, v in states.items():
            service("enable" if v == "enabled" else "disable", u, check=False)
        raise
    print("已应用。原 Compose 文件未修改，手动重建容器后请重新检查。")


def android_action(op, args):
    if op in ("start", "stop", "restart"):
        return app_control(op)
    if op == "shell":
        return run("docker", "exec", "-it", NAMES[0], "sh")
    if op == "apk":
        file = Path(args[0] if args else ask("Debian APK 绝对路径"))
        need(
            file.is_absolute() and file.is_file() and file.suffix.lower() == ".apk", "无效 APK 文件"
        )
        with file.open("rb") as f:
            result = out(
                "docker",
                "exec",
                "-i",
                NAMES[0],
                "pm",
                "install",
                "-r",
                "--user",
                "0",
                "-S",
                file.stat().st_size,
                stdin=f,
                timeout=180,
            )
            need("Success" in result, "安装未成功")
            print(result)
        return
    if op in ("resolution", "dpi"):
        cmd = "size" if op == "resolution" else "density"
        value = args[0] if args else ask("宽x高 / reset" if cmd == "size" else "DPI / reset")
        if value != "reset":
            if cmd == "size":
                need(
                    re.fullmatch(r"[0-9]{3,4}x[0-9]{3,4}", value)
                    and all(320 <= int(n) <= 4096 and int(n) % 2 == 0 for n in value.split("x")),
                    "请使用 320–4096 的偶数",
                )
            else:
                need(value.isdigit() and 120 <= int(value) <= 640, "DPI 应为 120–640")
        print(phone("wm", cmd, value))
        return
    if op == "omx":
        if args == ["restart"]:
            old = phone("getprop", "init.svc_debug_pid.vendor.media.omx")
            phone("setprop", "ctl.restart", "vendor.media.omx")
            wait_for(
                lambda: (
                    phone("getprop", "init.svc.vendor.media.omx") == "running"
                    and phone("getprop", "init.svc_debug_pid.vendor.media.omx") != old
                ),
                "OMX 未恢复",
                25,
            )
        print("OMX", phone("getprop", "init.svc.vendor.media.omx"))
        return
    need(op in ("info", "status", "config"), "未知 Android 操作")
    print(
        "Android",
        phone("getprop", "ro.build.version.release"),
        phone("getprop", "ro.product.model"),
    )
    print(phone("wm", "size"), phone("wm", "density"), sep="\n")
    print("持久化数据", BASE / "data", "· 网络", NET, "· Compose", COMPOSE)


def web_or_sync(c, kind, op):
    web = kind == "web"
    if op in ("user", "password"):
        return live_change(c, kind, op)
    if op in ("info", "status"):
        if web:
            print(
                f"https://{c['ip']}:8443/", web_user(), "运行中" if running(NAMES[2]) else "已停止"
            )
        else:
            print(f"https://{c['ip']}:8886/", "运行中" if active("verysync") else "已停止")
        return
    if op in ("start", "stop", "restart"):
        if web:
            return compose(op, "farm", "caddy")
        return service(op, "verysync", "verysync-web")
    if op == "renew" and not web:
        need(confirm("续签微力同步证书并重启 HTTPS 代理？"), "已取消")
        return run(
            "/usr/bin/python3",
            "-I",
            "/usr/local/sbin/verysync-cert",
            c["ip"],
            "8886",
            SYNC,
            "verysync",
            "verysync-web",
            "--force",
        )
    if op == "cert":
        path = CA if web else CERT
        print(path)
        return run("openssl", "x509", "-in", path, "-noout", "-fingerprint", "-sha256", "-dates")
    if op == "remote" and not web:
        need(remote(c), "请检查微力同步管理和 HTTPS 入口")
        print("回环 HTTP 和 LAN HTTPS 均要求认证。手机远程管理需在配对端核对。")
        return
    raise ValueError("未知操作")


def media(op):
    unit = "redroid-shared-index"
    if op in ("on", "off"):
        return service("enable" if op == "on" else "disable", "--now", unit)
    if op == "scan":
        return service("restart", unit)
    need(op in ("check", "status"), "未知媒体操作")
    print("/mnt/data/Shared → /sdcard/Shared", "运行中" if active(unit) else "已停止")
    print("最近一次索引核对")
    print(
        out(
            "journalctl",
            "-u",
            unit,
            "--grep",
            "audit files=",
            "-n",
            "1",
            "--no-pager",
            "--output",
            "short-iso",
        )
    )


def backups(op, args):
    if op in ("", "config"):
        return archive()
    if op == "list":
        for p in sorted((BASE / "backup").glob("android-*.tar")) + sorted(
            STORE.glob("config-*.tar.gz")
        ):
            print(p.name, p.stat().st_size, "bytes")
        return
    layout()
    if op == "android":
        need(
            confirm("调用原 rdctl 冷备份，会短暂停止安卓及投屏，不含宿主共享和微力同步。继续？"),
            "已取消",
        )
        return run(CTL, "backup")
    need(op == "restore", "支持 backup config、backup android、backup list、restore")
    backups("list", [])
    name = args[0] if args else ask("原 rdctl 生成的 Android 备份文件名")
    need(re.fullmatch(r"android-[0-9]{8}-[0-9]{6}\.tar", name), "只支持原 rdctl 的 Android 备份")
    file = BASE / "backup" / name
    privileged(file)
    privileged(Path(str(file) + ".sha256"))
    need(
        ask("恢复 Android 数据及 Farm 状态会短暂停服，原数据将保留。输入 RESTORE") == "RESTORE",
        "已取消",
    )
    return run(CTL, "restore", "backup/" + name, "--confirm")


def adb(c, op):
    if op in ("info", "status"):
        return adb_info(c)
    if op == "doctor":
        return doctor(c)
    if op == "clients":
        run("ss", "-Hnt", "state", "established", "sport", "=", ":5555")
        pid, _ = network.identify(c)
        print(network.ns(pid, "ss", "-Hnt", "state", "established", "sport", "=", ":5555"))
        return run("docker", "exec", NAMES[1], "adb", "devices")
    if op == "restart":
        need(confirm("将断开投屏和当前 ADB 连接，继续？"), "已取消")
        phone("setprop", "ctl.restart", "adbd")
        return wait_for(farm, "Farm 未恢复", 45)
    raise ValueError(
        "现有 ADB 由 Docker 直接映射，接管模式仅支持 info / clients / doctor / restart"
    )


def repair():
    layout()
    need(confirm("启动已停止的容器和原有服务？不会重建容器或重写配置。"), "已取消")
    compose("start", "redroid", "farm", "caddy")
    service("start", *UNITS)
    wait_for(lambda: farm() and phone("getprop", "sys.debian.shares") == "ready", "服务未就绪", 120)
    wait_for(lambda: network.STATE.exists(), "网络未就绪", 45)
    doctor(config())


def dispatch(args, deploy):
    cmd, *rest = args
    op = rest[0] if rest else ""
    more = rest[1:]
    if cmd == "detach":
        return detach()
    if cmd == "update":
        return upgrade(rest, deploy)
    c = config()
    if cmd == "info":
        return info(c)
    if cmd == "status":
        return status(c)
    if cmd == "doctor":
        return doctor(c)
    if cmd in ("start", "stop", "restart"):
        return app_control(cmd)
    if cmd == "config":
        return android_action("config", [])
    if cmd == "android":
        return android_action(op, more)
    if cmd == "adb":
        return adb(c, op)
    if cmd in ("web", "sync"):
        return web_or_sync(c, cmd, op)
    if cmd == "cert" and op == "renew":
        return web_or_sync(c, "sync", "renew")
    if cmd == "storage":
        return storage(op)
    if cmd == "media":
        return media(op)
    if cmd in ("network", "localsend"):
        return network_change(c, cmd, op, more)
    if cmd == "autostart":
        return boot(op or "status")
    if cmd == "backup":
        return backups(op, more)
    if cmd == "restore":
        return backups("restore", rest)
    if cmd == "repair":
        return repair()
    if cmd == "logs":
        return run(
            "journalctl", "--no-pager", "-n", "40", "-b", *[a for u in UNITS for a in ("-u", u)]
        )
    raise ValueError("未支持的接管命令。运行 rbox help 查看列表")


TOP = [
    ("运行状态", "status"),
    ("服务开关", "service"),
    ("Android / APK", "android"),
    ("网页控制", "web"),
    ("ADB 远程连接", "adb"),
    ("微力同步", "sync"),
    ("共享目录", "storage"),
    ("媒体索引", "media"),
    ("局域网与 LocalSend", "network"),
    ("配置与显示", "config"),
    ("开机启动", "boot"),
    ("备份与恢复", "save"),
    ("更新管理程序", "upgrade"),
    ("健康检查", "doctor"),
    ("服务日志", "logs"),
    ("修复服务", "repair"),
    ("撤销接管", "detach"),
]
SUB = {
    "service": [
        ("启动 Android 与投屏", "start"),
        ("停止 Android 与投屏", "stop"),
        ("重启 Android 与投屏", "restart"),
    ],
    "android": [
        ("设备信息", "android info"),
        ("安装本地 APK", "android apk"),
        ("进入 Shell", "android shell"),
        ("OMX 状态", "android omx"),
        ("重启 OMX", "android omx restart"),
    ],
    "web": [
        ("查看入口", "web info"),
        ("启动", "web start"),
        ("停止", "web stop"),
        ("重启", "web restart"),
        ("修改用户名及密码", "web user"),
        ("修改密码", "web password"),
        ("根证书", "web cert"),
    ],
    "adb": [
        ("连接命令", "adb info"),
        ("连接列表", "adb clients"),
        ("重启 adbd", "adb restart"),
        ("诊断", "adb doctor"),
    ],
    "sync": [
        ("状态", "sync status"),
        ("远程管理检测", "sync remote"),
        ("启动", "sync start"),
        ("停止", "sync stop"),
        ("重启", "sync restart"),
        ("修改用户名及密码", "sync user"),
        ("修改密码", "sync password"),
        ("证书", "sync cert"),
        ("续签证书", "cert renew"),
    ],
    "storage": [("查看共享", "storage list"), ("双向读写验证", "storage test")],
    "media": [
        ("最近一次索引核对", "media check"),
        ("启动监听", "media on"),
        ("关闭监听", "media off"),
        ("重启并补扫", "media scan"),
    ],
    "network": [
        ("网络状态", "network status"),
        ("测试网络", "network test"),
        ("切换网络模式", "network switch"),
        ("切换 DHCP", "network dhcp"),
        ("立即续租", "network renew"),
        ("固定 MAC", "network mac"),
        ("DHCP 主机名", "network hostname"),
        ("回退 Bridge", "network rollback"),
        ("LocalSend 端口", "localsend port"),
    ],
    "config": [
        ("原配置路径及显示", "config"),
        ("调整分辨率", "android resolution"),
        ("调整 DPI", "android dpi"),
    ],
    "boot": [
        ("查看开机策略", "autostart status"),
        ("开启", "autostart on"),
        ("关闭", "autostart off"),
    ],
    "save": [
        ("备份列表", "backup list"),
        ("配置备份", "backup config"),
        ("Android 冷备份", "backup android"),
        ("恢复 Android 备份", "restore"),
    ],
    "upgrade": [("检查更新", "update --check"), ("更新兼容管理菜单", "update")],
}


def cli(args, deploy):
    check_marker()
    if args in (["help"], ["--help"], ["-h"]):
        print("ReDroidBox", VERSION, "· 兼容接管模式 · 原 rdctl 保留")
        for label, op in TOP:
            print(label, " / ".join("rbox " + v for _, v in SUB.get(op, [(label, op)])))
        return
    if not args or (len(args) == 1 and args[0] in SUB and args[0] != "config"):
        return menu(args[0] if args else "main", deploy)
    if args[0] in ("status", "info", "doctor", "logs"):
        return dispatch(args, deploy)
    with open("/run/redroidbox.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return dispatch(args, deploy)


def menu(section, deploy):
    need(sys.stdin.isatty(), "请在 SSH 终端运行 rbox，或使用 rbox help")
    choices = TOP if section == "main" else SUB[section]
    while MARK.exists():
        title = "管理菜单" if section == "main" else dict((k, v) for v, k in TOP)[section]
        print("\n ReDroidBox  " + VERSION + "  ·  兼容接管  /  " + title)
        print("─" * 50)
        if section == "main":
            print(
                "  ".join(
                    label + (" ●" if ok else " ○")
                    for label, ok in [
                        ("Android", running(NAMES[0])),
                        ("投屏", running(NAMES[2])),
                        ("微力同步", active("verysync")),
                        ("索引", active("redroid-shared-index")),
                    ]
                )
            )
            print("Debian", config()["ip"], "  Android", lan.current_ip() or "Bridge")
        for i, (label, _) in enumerate(choices, 1):
            print(f" {i:2}. {label}")
        print("  0. " + ("退出" if section == "main" else "返回"))
        choice = ask("请选择", "0")
        if choice == "0":
            return
        if not choice.isdecimal() or not 1 <= int(choice) <= len(choices):
            continue
        op = choices[int(choice) - 1][1]
        if section == "main" and op in SUB:
            menu(op, deploy)
            continue
        try:
            if op in (
                "stop",
                "restart",
                "web stop",
                "web restart",
                "sync stop",
                "sync restart",
                "android omx restart",
                "media off",
                "media scan",
            ) and not confirm("该操作会中断对应服务，继续？"):
                continue
            cli(op.split(), deploy)
        except (
            ValueError,
            RuntimeError,
            OSError,
            KeyError,
            subprocess.SubprocessError,
            http.client.HTTPException,
        ) as exc:
            print("操作未完成", str(exc)[:160])
        if op == "detach" or op == "update" or not MARK.exists():
            return
        input("按回车返回 ")
