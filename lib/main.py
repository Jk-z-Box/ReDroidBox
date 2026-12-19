#!/usr/bin/python3
import sys, os
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from runtime import *
import manage_lan as lan
from build import build_android, download
import argparse, copy, tarfile, base64, fcntl

PACKAGES = "acl adb ca-certificates nftables busybox iputils-arping iproute2 iptables kmod openssl curl python3-bcrypt aapt apksigner zipalign default-jre-headless".split()


def deploy(src):
    dest = CODE.parent / "redroidbox.new"
    need(not dest.exists(), "发现未完成的升级，请检查 " + str(dest))
    manifest = src / "SHA256SUMS"
    files = {"SHA256SUMS": digest(manifest)}
    for line in manifest.read_text().splitlines():
        checksum, name = line.split("  ", 1)
        files[name] = checksum
    for name, checksum in files.items():
        entry = src / name
        need(
            not Path(name).is_absolute()
            and ".." not in Path(name).parts
            and entry.resolve() == entry
            and entry.is_file()
            and digest(entry) == checksum,
            "文件校验失败 " + name,
        )
    for name in files:
        (dest / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src / name, dest / name)
    for f in [dest, *dest.rglob("*")]:
        need(not f.is_symlink(), "部署目录不能包含符号链接")
        f.chmod(0o755 if f.is_dir() or os.access(f, os.X_OK) else 0o644)
    old = CODE.parent / "redroidbox.previous"
    if CODE.exists():
        if old.exists():
            shutil.rmtree(old)
        CODE.rename(old)
    dest.rename(CODE)
    put("/usr/local/bin/rbox", (CODE / "rbox").read_bytes(), 0o755)


def install(args):
    p = argparse.ArgumentParser()
    p.add_argument(
        "--config",
        type=Path,
        help="root-only JSON; web_password, sync_password and optional settings",
    )
    p.add_argument("--cache", type=Path)
    p.add_argument("--repair", action="store_true")
    xml = p.add_mutually_exclusive_group()
    xml.add_argument("--nexus", type=Path, help="使用本地 XML 替代内置 nexus.xml")
    xml.add_argument("--no-nexus", action="store_true", help="跳过 nexus.xml")
    p.add_argument("--no-mixplorer", action="store_true", help="跳过 MiXplorer")
    p.add_argument("--apk-dir", type=Path)
    ls = p.add_mutually_exclusive_group()
    ls.add_argument("--localsend", action="store_true")
    ls.add_argument("--no-localsend", action="store_true")
    a = p.parse_args(args)
    if a.repair:
        need(CONF.exists(), "找不到已有安装")
        deploy(ROOT) if ROOT != CODE else None
        return repair(read())
    need(
        not any(
            x.exists()
            for x in (ETC, CODE, VS, Path("/usr/local/bin/rbox"), UNIT / "rbox.service", PID)
        ),
        "检测到同名文件。请检查旧安装，避免覆盖。",
    )
    c = defaults(*detect())
    nexus = a.nexus
    if a.config:
        need(not a.config.is_symlink() and a.config.is_file(), "配置必须为普通文件")
        st = a.config.stat()
        need(st.st_uid == 0 and st.st_mode & 0o077 == 0, "配置必须由 root 拥有且权限为 600")
        params = json.loads(a.config.read_text())
        pw = params.pop("web_password")
        sp = params.pop("sync_password", None)
        need(not set(params) - set(c), "配置包含未知字段")
        c.update(params)
        if nexus:
            c["nexus"] = True
        need(c["adb_mode"] != "all" or c["rsa"], "非交互模式禁止向所有来源开放免认证 ADB")
    else:
        print("\nReDroidBox " + VERSION + " · Debian 13 amd64 · Android 13")
        print("1 完整安装   2 自定义安装   0 退出")
        choice = ask("安装模式", "1")
        if choice == "0":
            return
        need(choice in ("1", "2"), "选择无效")
        print("主机地址", c["ip"], "局域网", c["lan"])
        if choice == "2":
            for key, label in [
                ("home", "安装目录"),
                ("storage", "共享根目录"),
                ("ip", "固定 IPv4"),
                ("lan", "局域网 CIDR"),
                ("dns", "Android DNS"),
            ]:
                c[key] = ask(label, c[key])
            for key in ("width", "height", "dpi", "fps", "web_port", "adb_port", "sync_port"):
                c[key] = int(ask(key, c[key]))
            for key, label in [
                ("gapps", "Google 套件"),
                ("root", "Magisk"),
                ("pixel", "Pixel 属性"),
                ("web", "网页控制"),
                ("media", "Shared 媒体索引"),
                ("sync", "微力同步"),
                ("limit_pid", "全局 PID 限制"),
                ("autostart", "开机自启动"),
            ]:
                c[key] = confirm("启用 " + label + "？", True)
            c["adb_mode"] = ask("ADB 访问 off/local/lan/allow/all", "lan")
            if c["adb_mode"] == "allow":
                c["allow"] = ask("允许的 IPv4/CIDR，空格分隔").split()
            c["rsa"] = confirm("启用 Android RSA 认证？", True)
            if c["adb_mode"] == "all" and not c["rsa"]:
                need(
                    ask("高风险，能连接端口的人可控制 Android。输入 OPEN-ADB 继续") == "OPEN-ADB",
                    "已取消",
                )
            if not a.no_mixplorer:
                c["mixplorer"] = confirm("安装 MiXplorer 6.68.4？", True)
            if not nexus and not a.no_nexus:
                c["nexus"] = confirm("加入 nexus.xml？", True)
                if c["nexus"]:
                    custom_xml = ask("本地 nexus.xml 路径，回车使用内置文件")
                    if custom_xml:
                        nexus = Path(custom_xml)
            c["localsend"] = not a.no_localsend and (
                a.localsend or confirm("安装并管理 LocalSend？", True)
            )
            if c["localsend"]:
                c["localsend_port"] = int(ask("LocalSend 端口", 6680))
            if not a.apk_dir:
                loc = ask("本地 APK 目录，回车跳过")
                if loc:
                    a.apk_dir = Path(loc)
        print("独立网卡允许同网段设备访问 Android 的监听端口，请仅在可信网络启用。")
        mode = ask("1 Bridge   2 Macvlan DHCP   3 Macvlan 静态地址", "2")
        need(mode in ("1", "2", "3"), "网络模式无效")
        if mode == "2":
            c["android_ip"] = "dhcp"
        if mode == "3":
            c["android_ip"] = ask("路由器已预留的 IPv4")
            need(c["android_ip"] and c["android_ip"] != "dhcp", "请填写静态地址")
        if mode != "1":
            c["android_mac"] = ask("固定 MAC，回车保留自动生成值", c["android_mac"]).lower()
            if mode == "2":
                c["android_hostname"] = ask("DHCP 主机名", c["android_hostname"])
        c["web_user"] = ask("Web 用户名", "admin")
        pw = passinput("Web 密码")
        sp = None
        if c["sync"]:
            c["sync_user"] = ask("微力同步用户名", c["web_user"])
            sp = pw if confirm("微力同步与 Web 使用相同密码？") else passinput("微力同步密码")
        print("将安装 Docker 依赖、加载 Binder、创建特权安卓容器及系统服务。建议使用独立虚拟机。")
        print(
            "数据",
            c["home"],
            "共享目录",
            c["storage"],
            "全局 PID 65536",
            c["limit_pid"],
            "ADB",
            c["adb_mode"],
            "RSA",
            c["rsa"],
        )
        print(
            "MiXplorer 6.68.4",
            c["mixplorer"] and not a.no_mixplorer,
            "nexus.xml",
            c["nexus"] and not a.no_nexus,
        )
        print("第三方组件按各自许可提供，请在安装前确认。")
        need(confirm("确认安装？"), "已取消")
    if a.no_localsend:
        c["localsend"] = False
    if a.localsend:
        c["localsend"] = True
    if a.no_mixplorer:
        c["mixplorer"] = False
    if a.no_nexus:
        c["nexus"] = False
    checkpw(pw)
    validate(c)
    if c["sync"]:
        need(sp, "缺少微力同步密码")
        checkpw(sp)
    if nexus:
        need(nexus.is_file() and nexus.stat().st_size < 1048576, "nexus.xml 无效")
    if a.apk_dir:
        need(a.apk_dir.is_dir(), "APK 目录无效")
    h = Path(c["home"])
    need(not h.exists() or not any(h.iterdir()), "安装目录必须为空")
    need(not out("getent", "passwd", "rboxsync", check=False), "已有 rboxsync 用户")
    for name in c["shares"]:
        dest = Path(c["storage"]) / name
        need(
            not dest.exists() or (dest.is_dir() and not any(dest.iterdir())),
            "已有数据不会被接管，请选择新的共享根目录：" + str(dest),
        )
    for enabled, k in [(c["web"], "web"), (c["sync"], "sync"), (c["adb_mode"] != "off", "adb")]:
        if enabled:
            available(
                c[k + "_port"], "127.0.0.1" if k == "adb" and c["adb_mode"] == "local" else c["ip"]
            )
    if c["localsend"]:
        available(c["localsend_port"], c["ip"])
    need(shutil.disk_usage("/").free > 6 * 1024**3, "系统盘可用空间不足 6 GB")
    env = dict(os.environ, DEBIAN_FRONTEND="noninteractive")
    deps = PACKAGES.copy()
    if not shutil.which("docker"):
        deps += ["docker.io", "docker-cli", "docker-compose"]
    else:
        need(
            run("docker", "compose", "version", check=False).returncode == 0,
            "请先安装 Docker Compose V2",
        )
    if any(
        out("dpkg-query", "-W", "-f=\x24{Status}", n, check=False) != "install ok installed"
        for n in deps
    ):
        run("apt-get", "update", env=env)
        run("apt-get", "install", "-y", "--no-install-recommends", *deps, env=env)
    service("enable", "--now", "docker")
    run("modinfo", "binder_linux", capture=True)
    need(
        not out("docker", "ps", "-a", "--filter", "name=^/rbox-", "--format", "{{.Names}}"),
        "已有 rbox 容器",
    )
    c["web_hash"] = password_hash(pw)
    ETC.mkdir(mode=0o700)
    h.mkdir(parents=True, exist_ok=True)
    h.chmod(0o700)
    (h / "cache").mkdir()
    if a.cache:
        for n in ("gapps.zip", "magisk.apk", "farm", "vs.tar.gz", "LocalSend.apk", "MiXplorer.apk"):
            if (a.cache / n).is_file():
                shutil.copyfile(a.cache / n, h / "cache" / n)
    if nexus:
        shutil.copyfile(nexus, h / "nexus.xml")
    deploy(ROOT)
    save(c)
    provision(c, sp)
    if a.apk_dir:
        for f in sorted(a.apk_dir.glob("*.apk")):
            apk(c, f)
    info(c)
    print("安装完成。使用 rbox 打开菜单，rbox doctor 检查服务。")


def provision(c, sp=None):
    init_storage(c)
    modules(c)
    save(c)
    render(c)
    build_android(c)
    if c["web"]:
        build_web(c)
    if c["sync"]:
        build_sync(c)
        if not (VS / "state/setting.dat").exists() and not sp:
            sp = passinput("微力同步密码")
        vs_set(c, sp)
    enable(c)
    start(c)
    if c["mixplorer"]:
        ensure_mixplorer(c)
    if c["localsend"]:
        service("stop", "rbox-network")
        try:
            if not android("pm", "path", lan.APP, check=False):
                path = download(c, "LocalSend.apk")
                run("apksigner", "verify", path, capture=True)
                apk(c, path)
            lan.configure_app(c)
        finally:
            service("start", "rbox-network")
        wait_for(lambda: lan.network.STATE.exists(), "网络服务未就绪", 40)
        if lan.state() != "bridge fallback":
            lan.ready(c)
    elif c["android_ip"]:
        wait_for(lambda: lan.network.STATE.exists(), "独立网络未就绪", 40)
    if c["android_ip"] and lan.state() == "bridge fallback":
        print("独立地址暂不可用，已回退 Bridge，保留配置并自动重试。")
    issues = doctor(c)
    need(not issues, "存在未通过的检查：" + ", ".join(issues) + "。请运行 rbox doctor 和 rbox logs")


def repair(c):
    missing = [
        pkg
        for pkg in ("iputils-arping", "nftables", "busybox")
        if out("dpkg-query", "-W", "-f=${Status}", pkg, check=False) != "install ok installed"
    ]
    if missing:
        run("apt-get", "update")
        run("apt-get", "install", "-y", "--no-install-recommends", *missing)
    if (UNIT / "rbox.service").exists():
        stop(c)
    provision(c)


def info(c):
    ip = c["ip"]
    print("ReDroidBox", VERSION, "| Android 13 |", ip, "|", c["home"])
    print("Web", f"https://{ip}:{c['web_port']}/", c["web_user"], "启用" if c["web"] else "关闭")
    print(
        "VerySync",
        f"https://{ip}:{c['sync_port']}/",
        c["sync_user"],
        "启用" if c["sync"] else "关闭",
    )
    lan.report(c)
    print("ADB", c["adb_mode"], "RSA", c["rsa"], "共享", c["storage"])
    if c["adb_mode"] != "off":
        addr = ("127.0.0.1" if c["adb_mode"] == "local" else ip) + ":" + str(c["adb_port"])
        print(
            "adb connect "
            + addr
            + "\nscrcpy --tcpip="
            + addr
            + " --video-codec=h264 --audio-codec=aac --max-fps=30"
        )


def status(c):
    info(c)
    for s in SERVICES:
        print(s, out("systemctl", "is-active", s, check=False))
    dc(c, "ps", "-a", "--format", "{{.Name}}  {{.Status}}", check=False)
    print(
        "PID max",
        out("sysctl", "-n", "kernel.pid_max"),
        "负载",
        os.getloadavg(),
        "可用空间 GiB",
        shutil.disk_usage(c["home"]).free // 2**30,
    )
    print(
        out(
            "journalctl",
            "-b",
            "-u",
            "rbox-media",
            "-o",
            "cat",
            "-n",
            "3",
            "--no-pager",
            check=False,
        )
    )


def doctor(c):
    bad = []

    def verify(label, fn):
        try:
            ok = bool(fn())
        except (OSError, subprocess.SubprocessError, ValueError):
            ok = False
        print("✓" if ok else "✗", label)
        if not ok:
            bad.append(label)

    if c["android_ip"] or c["localsend"]:
        verify("局域网和 LocalSend", lambda: lan.check(c))
    for name in targets(c):
        verify(name, lambda: active(name))
    if c["limit_pid"]:
        verify(
            "PID max",
            lambda: (
                out("sysctl", "-n", "kernel.pid_max") == "65536"
                and android("cat", "/proc/sys/kernel/pid_max") == "65536"
            ),
        )
    for prop, val in [
        ("sys.boot_completed", "1"),
        ("sys.debian.shares", "ready"),
        ("init.svc.vendor.media.omx", "running"),
        ("ro.adb.secure", str(int(c["rsa"]))),
    ]:
        verify(prop, lambda: android("getprop", prop) == val)
    verify("SurfaceFlinger", lambda: android("pidof", "surfaceflinger"))
    if c["mixplorer"]:
        verify("MiXplorer", mixplorer_installed)
    if c["nexus"]:
        verify("nexus.xml", lambda: nexus_matches(c))
    if c["gapps"]:
        verify("Google Play", lambda: android("pm", "path", "com.android.vending"))
    if c["root"]:
        verify("Magisk", lambda: android("/sbin/magisk", "-v"))
    if c["web"]:
        verify(
            "Farm ADB",
            lambda: (
                out(
                    "docker",
                    "exec",
                    "rbox-farm",
                    "adb",
                    "-s",
                    "redroid:5555",
                    "get-state",
                    timeout=8,
                )
                == "device"
            ),
        )
        ca = Path(c["home"]) / "tls/caddy/pki/authorities/local/root.crt"
        verify(
            "HTTPS Web 401",
            lambda: (
                out(
                    "curl",
                    "--max-time",
                    "6",
                    "-sS",
                    "--cacert",
                    ca,
                    "-o",
                    "/dev/null",
                    "-w",
                    "%{http_code}",
                    f"https://{c['ip']}:{c['web_port']}/",
                )
                == "401"
            ),
        )
    if c["sync"]:
        verify(
            "VerySync HTTPS",
            lambda: (
                out(
                    "curl",
                    "--max-time",
                    "6",
                    "-sS",
                    "--cacert",
                    VS / "state/https-cert.pem",
                    "-o",
                    "/dev/null",
                    "-w",
                    "%{http_code}",
                    f"https://{c['ip']}:{c['sync_port']}/",
                )
                in ("200", "401", "403")
            ),
        )
    if c["media"]:
        verify("MediaScannerConnection", lambda: "shared.idx." in android("ps", "-A", "-o", "NAME"))
    return bad


def nexus_matches(c):
    expected = digest(Path(c["home"]) / "nexus.xml")
    return android("sha256sum", "/system/etc/sysconfig/nexus.xml").startswith(expected + " ")


def mixplorer_installed():
    return android("pm", "path", "--user", "0", "com.mixplorer", check=False).startswith("package:")


def ensure_mixplorer(c):
    if mixplorer_installed():
        print("保留已安装的 MiXplorer")
        return
    path = download(c, "MiXplorer.apk")
    run("apksigner", "verify", path, capture=True)
    apk(c, path)
    need(mixplorer_installed(), "未找到已安装的 com.mixplorer")


def apk(c, path):
    path = Path(path).resolve()
    need(path.is_file() and path.suffix.lower() == ".apk", "APK 路径无效")
    # Stream directly to PackageManager. Re-mounting /dev via docker cp
    # can fail on some kernels when the Binder device binds are present.
    with path.open("rb") as source:
        result = out(
            "docker",
            "exec",
            "-i",
            "rbox-android",
            "pm",
            "install",
            "-r",
            "--user",
            "0",
            "-S",
            path.stat().st_size,
            stdin=source,
            timeout=180,
        )
    need("Success" in result, "安装失败 " + result[:200])
    print(result)


def web_apply(c):
    if c["web"]:
        if run(
            "docker", "image", "inspect", "rbox-farm:current", capture=True, check=False
        ).returncode:
            build_web(c)
        dc(c, "up", "-d", "--no-deps", "farm", "proxy")
        dc(c, "restart", "proxy")
        ca = Path(c["home"]) / "tls/caddy/pki/authorities/local/root.crt"
        wait_for(
            lambda: (
                out(
                    "curl",
                    "-sS",
                    "--max-time",
                    "4",
                    "--cacert",
                    ca,
                    "-o",
                    "/dev/null",
                    "-w",
                    "%{http_code}",
                    f"https://{c['ip']}:{c['web_port']}/",
                )
                == "401"
            ),
            "Web HTTPS 未通过，检查时间与证书",
            18,
        )
    else:
        dc(c, "stop", "proxy", "farm")


def apply(c, kind="all", sp=None):
    old = read()
    validate(c)
    if old == c and sp is None:
        return
    was = active("rbox")
    for k in ("web", "sync", "adb"):
        if old[k + "_port"] != c[k + "_port"]:
            available(c[k + "_port"], c["ip"])

    def configure(v, prior, password):
        if kind in ("all", "storage") and was:
            stop(prior)
        if kind == "storage":
            init_storage(v)
            build_android(v)
        if kind == "web" and v["web"] and not was:
            build_web(v)
        if v["sync"] and (
            not prior["sync"]
            or prior["sync_port"] != v["sync_port"]
            or prior["ip"] != v["ip"]
            or password
        ):
            if not all(
                Path("/usr/local/bin/" + n).exists() for n in ("rbox-verysync", "rbox-caddy")
            ):
                build_sync(v)
            vs_set(v, password)
        save(v)
        render(v)
        enable(v)
        if kind in ("storage", "all"):
            if was:
                start(v)
        elif kind == "sync":
            service(
                "restart" if v["sync"] else "stop", "rbox-sync", "rbox-sync-web", "rbox-cert.timer"
            )
            if v["sync"]:
                wait_for(lambda: remote_ok(v), "微力同步管理端未就绪", 35)
        elif kind == "web":
            if was:
                web_apply(v)
        else:
            if kind == "adb" and was and v["android_ip"]:
                service("restart", "rbox-network")
            unit = "rbox-" + kind
            if unit in targets(v) and (was or kind == "sync"):
                service("restart", unit)
                time.sleep(0.6)
                need(active(unit), unit + " 启动失败")
            else:
                service("stop", unit)

    try:
        configure(c, old, sp)
    except Exception:
        print("变更失败，恢复原配置。")
        configure(old, c, None)
        raise


def edit(c, keys, kind="all"):
    for k in keys:
        s = ask(k, c[k])
        c[k] = int(s) if type(c[k]) is int else s
    apply(c, kind)


def media(c, op):
    if op in ("scan", "retry", "fullscan"):
        need(c["media"], "请先启用媒体服务")
        if op == "fullscan":
            need(confirm("重新提交全部 Shared 媒体路径？"), "已取消")
            put(ETC / "fullscan", "1")
        service("restart", "rbox-media")
        return
    if op == "config":
        return edit(c, ["batch", "quiet", "interval"], "media")
    if op == "logs":
        return logs("rbox-media")
    if op in ("on", "off", "start", "stop"):
        c["media"] = op in ("on", "start")
        return apply(c, "media")
    need(op in ("check", "status"), "未知媒体操作")
    import runpy

    os.environ["RBOX_SHARED"] = str(Path(c["storage"]) / "Shared")
    mod = runpy.run_path(str(CODE / "media-index/redroid-shared-index"))
    mod["android"].__globals__["mounted"] = mod["identity"]()
    try:
        files = mod["tree"]()
        rows = mod["database"]()
        print(
            "文件",
            len(files),
            "媒体记录",
            len(rows),
            "新增或变化",
            sum(rows.get(p) != s for p, s in files.items()),
            "旧记录",
            len(rows.keys() - files.keys()),
        )
    finally:
        mod["agent"].close()
    logs("rbox-media", 4)


def logs(unit, limit=50):
    run("journalctl", "-b", "-u", unit, "--no-pager", "-n", limit)


def web(c, op):
    if op in ("user", "password"):
        if op == "user":
            c["web_user"] = ask("新 Web 用户名")
        else:
            c["web_hash"] = password_hash(passinput("新 Web 密码"))
        return apply(c, "web")
    if op == "port":
        return edit(c, ["web_port"], "web")
    if op in ("on", "off", "start", "stop"):
        c["web"] = op in ("on", "start")
        return apply(c, "web")
    if op == "restart":
        return web_apply(c)
    if op == "cert":
        ca = Path(c["home"]) / "tls/caddy/pki/authorities/local/root.crt"
        print("只导出此公开根证书，勿分享私钥", ca)
        return run("openssl", "x509", "-in", ca, "-noout", "-sha256", "-fingerprint", "-dates")
    if op == "logs":
        return dc(c, "logs", "--tail", "40", "proxy", "farm")
    need(op in ("status", "info"), "未知 Web 操作")
    info(c)


def remote_ok(c):
    for addr in ("http://127.0.0.1", "https://" + c["ip"]):
        code = out(
            "curl",
            "--noproxy",
            "*",
            "-sS",
            "-m",
            "4",
            "--cacert",
            VS / "state/https-cert.pem",
            "-o",
            "/dev/null",
            "-w",
            "%{http_code}",
            addr + ":" + str(c["sync_port"]) + "/rest/system/version",
        )
        if code not in ("401", "403"):
            return False
    return True


def sync(c, op):
    if op == "remote":
        need(c["sync"] and remote_ok(c), "检查微力同步回环和 LAN HTTPS 服务")
        print("本机 HTTP、局域网 HTTPS 和未登录访问限制正常。请从已授权手机确认远程管理。")
        return
    if op in ("user", "password"):
        need(c["sync"], "请先启动微力同步")
        if op == "user":
            c["sync_user"] = ask("微力同步新用户名")
        return apply(c, "sync", passinput("微力同步新密码"))
    if op == "port":
        return edit(c, ["sync_port"], "sync")
    if op in ("on", "off", "start", "stop"):
        c["sync"] = op in ("on", "start")
        sp = (
            passinput("微力同步密码")
            if c["sync"] and not (VS / "state/setting.dat").exists()
            else None
        )
        return apply(c, "sync", sp)
    if op == "restart":
        return service("restart", "rbox-sync", "rbox-sync-web")
    if op == "logs":
        return logs("rbox-sync")
    if op == "update":
        need(c["sync"], "微力同步未启用")
        build_sync(c)
        return service("restart", "rbox-sync", "rbox-sync-web")
    need(op == "status", "未知同步操作")
    info(c)
    run("systemctl", "status", "rbox-sync", "--no-pager", check=False)


def direct_adb(c, who=None):
    address = lan.current_ip()
    if c["android_ip"] and address:
        pid, _ = lan.network.identify(c)
        args = ["ss", "-Htn"]
        if who:
            args.append("-K")
        args += ["state", "established", "src", address, "sport", "=", ":5555"]
        if who and who != "all":
            args += ["dst", str(ipaddress.IPv4Address(who))]
        print(lan.network.ns(pid, *args))


def adb(c, op, args):
    if op in ("info", "status"):
        return info(c)
    if op == "doctor":
        return doctor(c)
    if op == "logs":
        return logs("rbox-adb")
    if op == "restart":
        need(c["adb_mode"] != "off", "外部 ADB 已关闭")
        return service("restart", "rbox-adb")
    if op == "clients":
        direct_adb(c)
        run("ss", "-Htn", "state", "established", "sport", "=", ":" + str(c["adb_port"]))
        if c["web"]:
            run("docker", "exec", "rbox-farm", "adb", "devices")
        return
    if op == "disconnect":
        who = args[0] if args else ask("断开来源 IP 或 all")
        if who != "all":
            ipaddress.IPv4Address(who)
        need(active("rbox-adb"), "外部 ADB 未运行")
        direct_adb(c, who)
        put("/run/rbox-adb/drop", who, 0o644)
        return service("kill", "--kill-whom=main", "--signal=USR1", "rbox-adb")
    if op == "auth":
        action = args[0] if args else ask("RSA 操作 list/add/revoke/clear/on/off/repair", "list")
        h = Path(c["home"])
        key = h / "data/misc/adb/adb_keys"
        internal = (h / "keys/farm.pub").read_text().strip()
        if action in ("on", "off"):
            if action == "off":
                need(ask("将关闭密钥验证。输入 NO-RSA 确认") == "NO-RSA", "已取消")
            c["rsa"] = action == "on"
            return apply(c)
        lines = key.read_text().splitlines() if key.exists() else []
        lines = [x for x in lines if x.strip() and x.split()[0] != internal.split()[0]]
        if action == "list":
            print("内部 Farm 密钥已保留，外部公钥摘要如下")
            for i, x in enumerate(lines):
                print(i + 1, hashlib.sha256(x.split()[0].encode()).hexdigest()[:20])
            return
        if action == "add":
            pub = (
                Path(args[1] if len(args) > 1 else ask("本地 adbkey.pub 文件路径"))
                .read_text()
                .strip()
                .split()[0]
            )
            need(len(base64.b64decode(pub, validate=True)) == 524, "ADB 公钥无效")
            lines.append(pub + " rbox-client")
        elif action == "clear":
            need(confirm("撤销所有外部授权？"), "已取消")
            lines = []
        elif action == "revoke":
            n = int(ask("要撤销的序号"))
            need(1 <= n <= len(lines), "序号错误")
            lines.pop(n - 1)
        else:
            need(action == "repair", "未知密钥操作")
        service("stop", "rbox")
        try:
            put(key, "\n".join([internal, *lines]) + "\n", 0o640)
            os.chown(key, 1000, 2000)
            (key.parent / "adb_temp_keys.xml").unlink(missing_ok=True)
        finally:
            start(c)
        return
    if op == "port":
        if not args:
            return edit(c, ["adb_port"], "adb")
        c["adb_port"] = int(args[0])
    elif op == "whitelist":
        print(c["allow"])
        entries = args or ask("替换允许的来源 IPv4/CIDR，空格分隔").split()
        need(entries, "空白名单请使用 rbox adb off")
        c["allow"] = [str(ipaddress.IPv4Network(x)) for x in entries]
        c["adb_mode"] = "allow"
    elif op in ("on", "off", "access", "reset"):
        mode = {"on": "lan", "off": "off", "reset": "lan"}.get(op)
        if not mode:
            mode = args[0] if args else ask("off/local/lan/allow/all", "lan")
        if mode == "all":
            need(ask("允许所有来源访问本机指定 IP 的端口，输入 OPEN-ADB") == "OPEN-ADB", "已取消")
        if mode == "allow" and not c["allow"]:
            return adb(c, "whitelist", args[1:])
        c["adb_mode"] = mode
        if op == "reset":
            c.update(adb_port=5555, allow=[], rsa=True)
            return apply(c)
    else:
        raise ValueError("未知 ADB 操作")
    apply(c, "adb")


def storage(c, op):
    base = Path(c["storage"])
    for n, v in c["shares"].items():
        print(base / n, "→", "/sdcard/" + n, v, "自动索引" if n == "Shared" else "")
    if op == "list":
        return
    if op == "test":
        for name, mode in c["shares"].items():
            marker = "rbox-test-" + os.urandom(8).hex() + ".txt"
            p = base / name / marker
            dest = "/storage/emulated/0/" + name + "/" + marker
            try:
                run("runuser", "-u", "rboxsync", "--", "tee", p, input="sync-ok", capture=True)
                need(android("cat", dest) == "sync-ok", name + " 读失败")
                r = run(
                    "docker",
                    "exec",
                    "rbox-android",
                    "sh",
                    "-c",
                    'echo android-ok > "$1"',
                    "_",
                    dest,
                    capture=True,
                    check=False,
                )
                if mode == "ro":
                    need(r.returncode and p.read_text() == "sync-ok", name + " 只读校验失败")
                else:
                    need(
                        r.returncode == 0
                        and out("runuser", "-u", "rboxsync", "--", "cat", p) == "android-ok",
                        name + " 回写失败",
                    )
                print("✓", name, mode)
            finally:
                p.unlink(missing_ok=True)
        return
    if op == "repair":
        return init_storage(c)
    name = ask("共享目录名称")
    if op == "add":
        need(not (base / name).exists(), "请选择未使用的新名称")
        c["shares"][name] = ask("权限 rw/ro", "rw")
    elif op == "remove":
        need(name in c["shares"] and name != "Shared", "不可移除此共享目录")
        del c["shares"][name]
    elif op == "mode":
        need(name in c["shares"], "目录不存在")
        c["shares"][name] = ask("权限 rw/ro", "rw")
    else:
        raise ValueError("未知共享目录操作")
    need(confirm("将重建容器并保留原文件，继续？"), "已取消")
    apply(c, "storage")


def backup(c, kind="full"):
    need(kind in ("config", "android", "full"), "备份类型 config/android/full")
    home = Path(c["home"])
    dest = home / "backups" / ("rbox-" + kind + "-" + time.strftime("%Y%m%d-%H%M%S") + ".tar.gz")
    need(not dest.exists(), "备份名冲突，请稍后重试")
    paths = []
    if kind != "android":
        paths += [ETC, home / "keys", home / "web", home / "nexus.xml"]
    if kind != "config":
        paths.append(home / "data")
    if kind == "full":
        paths += [home / "farm", home / "tls", VS]
    paths = [str(p.relative_to("/")) for p in paths if p.exists()]
    running = [n for n in targets(c) if active(n)]
    tmp = dest.with_suffix(".partial")
    try:
        if kind != "config" and running:
            stop(c)
        run(
            "tar",
            "--acls",
            "--xattrs",
            "--numeric-owner",
            "--exclude=*.sock",
            "-czf",
            tmp,
            "-C",
            "/",
            *paths,
        )
        tmp.chmod(0o600)
        put(str(dest) + ".sha256", digest(tmp) + "  " + dest.name + "\n")
        tmp.rename(dest)
        print("已备份，含私密数据，请另存到安全设备", dest)
    finally:
        tmp.unlink(missing_ok=True)
        if kind != "config" and running:
            if running == targets(c):
                start(c)
            else:
                service("start", *running)
    return dest


def restore(c, name):
    h = Path(c["home"])
    p = h / "backups" / name
    need(
        p.parent == h / "backups"
        and re.fullmatch(r"rbox-(full|android|config)-[0-9-]+\.tar\.gz", name),
        "只接受本机备份目录中的文件名",
    )
    need(
        p.is_file()
        and not p.is_symlink()
        and p.stat().st_uid == 0
        and not p.stat().st_mode & 0o022,
        "拒绝不可信备份",
    )
    need(digest(p) == Path(str(p) + ".sha256").read_text().split()[0], "备份损坏")
    need(ask("将暂停服务，替换对应数据。输入 RESTORE") == "RESTORE", "已取消")
    kind = name.split("-")[1]
    with tempfile.TemporaryDirectory(dir=h / "backups") as tmp:
        # Extract only backups created by the administrator. Never extract over live paths.
        tmp = Path(tmp)
        parts = [h / "data"] if kind != "config" else []
        if kind != "android":
            parts += [ETC, h / "keys", h / "web", h / "nexus.xml"]
        if kind == "full":
            parts.extend([h / "farm", h / "tls", VS])
        run("tar", "--acls", "--xattrs", "--numeric-owner", "-xzf", p, "-C", tmp)
        newer = read(tmp / ETC.relative_to("/") / "settings.json") if kind != "android" else c
        need(
            all(
                newer[k] == c[k]
                for k in (
                    "home",
                    "storage",
                    "shares",
                    "ip",
                    "gapps",
                    "pixel",
                    "root",
                    "rsa",
                    "sync_port",
                )
            ),
            "请先恢复相同的安装路径、共享映射、网络与镜像选项",
        )
        moved = []
        stop(c)
        try:
            for d in parts:
                source = tmp / d.relative_to("/")
                if not source.exists():
                    continue
                need(not source.is_symlink(), "无效备份")
                old = d.with_name(d.name + ".prev-" + str(time.time_ns()))
                if d.exists():
                    d.rename(old)
                moved.append((d, old))
                shutil.move(source, d)
            init_storage(newer)
            save(newer)
            if newer["sync"]:
                vs_set(newer, None)
            render(newer)
            enable(newer)
            start(newer)
            print("恢复完成，旧目录保留为对应的 .prev-*")
        except Exception:
            stop(newer)
            for d, old in reversed(moved):
                if d.exists():
                    d.rename(d.with_name(d.name + ".failed-" + str(time.time_ns())))
                if old.exists():
                    old.rename(d)
            render(c)
            enable(c)
            start(c)
            raise


def update(c, tag=None):
    if not tag:
        data = json.loads(
            out(
                "curl",
                "-fsSL",
                "--proto",
                "=https",
                "https://api.github.com/repos/" + REPO + "/releases/latest",
            )
        )
        tag = data["tag_name"]
        print(data.get("body", "")[:1500])
    need(re.fullmatch(r"v[0-9]+\.[0-9]+\.[0-9]+", tag), "请使用 vX.Y.Z 标签")
    if tag == "v" + VERSION:
        print("已是该版本")
        return
    need(confirm(f"从官方仓库安装 {tag}，期间将停止服务并备份配置？"), "已取消")
    with tempfile.TemporaryDirectory() as t:
        pkg = Path(t) / "src"
        pkg.mkdir()
        for url in (
            f"https://codeload.github.com/{REPO}/tar.gz/refs/tags/{tag}",
            f"https://api.github.com/repos/{REPO}/tarball/{tag}",
        ):
            if not run(
                "curl",
                "-fsSL",
                "--proto",
                "=https",
                "--proto-redir",
                "=https",
                "--retry",
                "2",
                "--retry-all-errors",
                "--connect-timeout",
                "15",
                "--max-time",
                "120",
                url,
                "-o",
                Path(t) / "src.tgz",
                check=False,
            ).returncode:
                break
        else:
            raise RuntimeError("下载发布包失败")
        run("tar", "-xzf", Path(t) / "src.tgz", "--strip-components=1", "-C", pkg)
        need("v" + (pkg / "VERSION").read_text().strip() == tag, "版本不符")
        run("sha256sum", "-c", "--quiet", "SHA256SUMS", cwd=pkg)
        backup(c, "config")
        deploy(pkg)
        try:
            run("/usr/local/bin/rbox", "_repair")
        except Exception:
            prev = CODE.parent / "redroidbox.previous"
            CODE.rename(CODE.parent / ("redroidbox.failed-" + str(time.time_ns())))
            prev.rename(CODE)
            put("/usr/local/bin/rbox", (CODE / "rbox").read_bytes(), 0o755)
            run("/usr/local/bin/rbox", "_repair")
            raise


def remove(c):
    h = Path(c["home"])
    print("1 停止并移除容器与服务，保留代码、配置及数据以便 repair 恢复")
    print("2 另移除 Android 数据，保留共享目录和备份")
    print("3 清理程序、配置和运行数据，保留备份和共享文件")
    n = ask("模式", "0")
    need(n in ("1", "2", "3") and ask("输入 UNINSTALL 确认") == "UNINSTALL", "已取消")
    if n != "1":
        need(ask("删除数据不可恢复。输入安装目录确认") == str(h), "已取消")
    stop(c)
    dc(c, "down", "--remove-orphans")
    service("disable", *SERVICES)
    for name in SERVICES:
        (UNIT / (name if "." in name else name + ".service")).unlink(missing_ok=True)
    (UNIT / "rbox-cert.service").unlink(missing_ok=True)
    Path("/etc/rbox-sync-web.Caddyfile").unlink(missing_ok=True)
    service("daemon-reload")
    if n != "1" and (h / "data").exists():
        need(
            not any(
                (" " + str(h / "data") + "/") in line or (" " + str(h / "data") + " ") in line
                for line in Path("/proc/self/mountinfo").read_text().splitlines()
            ),
            "发现嵌套挂载，请先卸载",
        )
        shutil.rmtree(h / "data")
    if n == "3":
        if PID.exists() and (ETC / "pid.before").exists() and confirm("撤销本项目的 PID 设置？"):
            PID.unlink()
            run("sysctl", "-w", "kernel.pid_max=" + str(int((ETC / "pid.before").read_text())))
        for d in [
            VS,
            ETC,
            CODE,
            CODE.parent / "redroidbox.previous",
            h / "keys",
            h / "farm",
            h / "web",
            h / "tls",
            h / "cache",
        ]:
            if d.is_dir() and not d.is_symlink():
                need(
                    not any(
                        (" " + str(d) + "/") in line or (" " + str(d) + " ") in line
                        for line in Path("/proc/self/mountinfo").read_text().splitlines()
                    ),
                    "发现挂载，已中止清理",
                )
                shutil.rmtree(d)
        for f in [
            h / "compose.json",
            h / "nexus.xml",
            Path("/usr/local/bin/rbox"),
            Path("/usr/local/bin/rbox-verysync"),
            Path("/usr/local/bin/rbox-caddy"),
            Path("/etc/modules-load.d/redroidbox.conf"),
            Path("/etc/modprobe.d/redroidbox.conf"),
        ]:
            f.unlink(missing_ok=True)
        print("Docker、镜像缓存、共享目录、rboxsync 用户及目录 ACL 保留。")
    print("服务已移除。共享目录保持不变。")


def android_action(c, op, args):
    if op in ("start", "stop", "restart"):
        service(op, "rbox")
        if op != "stop":
            service("start", *[n for n in targets(c) if n in ("rbox-adb", "rbox-media")]) if any(
                n in targets(c) for n in ("rbox-adb", "rbox-media")
            ) else None
    elif op == "shell":
        run("docker", "exec", "-it", "rbox-android", "/system/bin/sh")
    elif op == "omx":
        if args and args[0] == "restart":
            before = android("getprop", "init.svc_debug_pid.vendor.media.omx")
            android("setprop", "ctl.restart", "vendor.media.omx")
            wait_for(
                lambda: (
                    android("getprop", "init.svc.vendor.media.omx") == "running"
                    and android("getprop", "init.svc_debug_pid.vendor.media.omx") != before
                ),
                "OMX 重启超时",
                20,
            )
        print(
            "OMX",
            android("getprop", "init.svc.vendor.media.omx"),
            android("getprop", "init.svc_debug_pid.vendor.media.omx"),
        )
    elif op == "apk":
        loc = args[0] if args else ask("APK 绝对路径、mixplorer 或 localsend")
        if loc == "mixplorer":
            return ensure_mixplorer(c)
        apk(c, download(c, "LocalSend.apk") if loc == "localsend" else loc)
    elif op in ("resolution", "dpi", "fps", "config"):
        edit(
            c,
            {
                "resolution": ["width", "height"],
                "config": ["width", "height", "dpi", "fps", "dns"],
            }.get(op, [op]),
        )
    elif op == "logs":
        dc(c, "logs", "--tail", "50", "redroid")
    else:
        raise ValueError("Android 操作无效")


MENU = {
    "main": [
        ("运行状态", "status"),
        ("服务开关", "service"),
        ("Android / APK", "android"),
        ("网页控制", "web"),
        ("ADB 远程连接", "adb"),
        ("微力同步", "sync"),
        ("共享目录", "storage"),
        ("媒体索引", "media"),
        ("局域网与 LocalSend", "network"),
        ("主机与显示配置", "config"),
        ("开机启动", "boot"),
        ("备份恢复", "save"),
        ("升级", "update"),
        ("健康检查", "doctor"),
        ("日志", "logs"),
        ("修复", "repair"),
        ("卸载", "uninstall"),
    ],
    "network": [
        ("网络状态", "status"),
        ("检测网络", "test"),
        ("切换网络", "switch"),
        ("切换为 DHCP", "dhcp"),
        ("重新申请或续租 DHCP", "renew"),
        ("设置固定 MAC", "mac"),
        ("设置 DHCP 主机名", "hostname"),
        ("回退 Bridge", "rollback"),
        ("托管 LocalSend", "enable"),
        ("LocalSend 端口", "port"),
    ],
    "service": [("全部启动", "start"), ("全部停止", "stop"), ("全部重启", "restart")],
    "save": [
        ("配置备份", "backup config"),
        ("安卓备份", "backup android"),
        ("完整备份", "backup full"),
        ("恢复", "restore"),
    ],
    "boot": [("开启自启动", "autostart on"), ("关闭自启动", "autostart off")],
    "android": [
        ("启动", "start"),
        ("停止", "stop"),
        ("重启", "restart"),
        ("分辨率", "resolution"),
        ("密度", "dpi"),
        ("帧率", "fps"),
        ("安装 APK", "apk"),
        ("Shell", "shell"),
        ("编解码状态", "omx"),
        ("重启编解码", "omx restart"),
        ("日志", "logs"),
    ],
    "web": [
        ("查看地址", "info"),
        ("开启", "start"),
        ("关闭", "stop"),
        ("重启", "restart"),
        ("用户名", "user"),
        ("密码", "password"),
        ("端口", "port"),
        ("证书", "cert"),
        ("日志", "logs"),
    ],
    "adb": [
        ("连接命令", "info"),
        ("开启 LAN", "on"),
        ("关闭外部访问", "off"),
        ("重启转发", "restart"),
        ("端口", "port"),
        ("访问范围", "access"),
        ("白名单", "whitelist"),
        ("RSA 公钥与验证", "auth"),
        ("连接列表", "clients"),
        ("断开外部连接", "disconnect"),
        ("诊断", "doctor"),
        ("日志", "logs"),
        ("恢复 LAN 和 RSA", "reset"),
    ],
    "sync": [
        ("远程管理检测", "remote"),
        ("续签 HTTPS 证书", "renew"),
        ("状态", "status"),
        ("开启", "start"),
        ("关闭", "stop"),
        ("重启", "restart"),
        ("账号与密码", "user"),
        ("密码", "password"),
        ("端口", "port"),
        ("重装锁定版本", "update"),
        ("日志", "logs"),
    ],
    "storage": [
        ("查看映射", "list"),
        ("添加", "add"),
        ("移除映射", "remove"),
        ("只读或读写", "mode"),
        ("修复顶层 ACL", "repair"),
        ("双向读写验证", "test"),
    ],
    "media": [
        ("核对媒体库", "check"),
        ("开启", "on"),
        ("关闭", "off"),
        ("立即补扫", "scan"),
        ("全量扫描", "fullscan"),
        ("重试", "retry"),
        ("扫描参数", "config"),
        ("日志", "logs"),
    ],
}


def menu(section="main"):
    need(sys.stdin.isatty(), "请在交互终端运行菜单，或使用 rbox help")
    while True:
        print("\n  ReDroidBox  " + VERSION + "    /    " + section + "\n" + "─" * 42)
        if section == "main":
            print(
                "  ".join(n.removeprefix("rbox-") + (" ●" if active(n) else " ○") for n in SERVICES)
            )
            print("Web", read()["ip"], "  PID max", out("sysctl", "-n", "kernel.pid_max"))
        for i, (label, cmd) in enumerate(MENU[section], 1):
            print(f"{i:>2}  {label}")
        n = ask("选择编号，0 返回", "0")
        if n == "0":
            return
        if not n.isdigit() or not 1 <= int(n) <= len(MENU[section]):
            continue
        op = MENU[section][int(n) - 1][1]
        if op in MENU:
            menu(op)
            continue
        args = [] if section in ("main", "service", "save", "boot") else [section]
        try:
            cli(args + op.split(), nested=True)
        except (RuntimeError, OSError, ValueError, subprocess.SubprocessError) as e:
            print("操作未完成", str(e)[:200])
        if not CONF.exists() or op == "uninstall":
            return
        input("按回车返回 ")


def dispatch(args):
    if not args:
        return menu()
    cmd, *args = args
    if cmd in ("-h", "--help", "help"):
        print(
            "rbox [status|info|start|stop|restart|config|doctor|logs|backup|restore|autostart|update|repair|uninstall]"
        )
        print(
            "rbox localsend port [端口] | rbox cert renew | rbox network switch dhcp | rbox network switch macvlan <预留IPv4>"
        )
        for k in ("android", "web", "adb", "sync", "storage", "media", "network"):
            print("rbox", k, " | ".join(x[1] for x in MENU[k]))
        return
    if cmd in MENU and not args:
        return menu(cmd)
    c = read()
    op = args[0] if args else ""
    if cmd == "status":
        status(c)
    elif cmd == "info":
        info(c)
    elif cmd == "start":
        start(c)
    elif cmd == "stop":
        stop(c)
    elif cmd == "restart":
        stop(c)
        start(c)
    elif cmd == "config":
        edit(c, ["ip", "lan", "dns", "width", "height", "dpi", "fps"])
    elif cmd == "doctor":
        need(not doctor(c), "部分检查未通过，请查看日志")
    elif cmd == "logs":
        run("journalctl", "-b", "--no-pager", "-n", "70", *[v for n in SERVICES for v in ("-u", n)])
    elif cmd == "autostart":
        need(op in ("on", "off"), "on 或 off")
        c["autostart"] = op == "on"
        save(c)
        enable(c)
    elif cmd == "web":
        web(c, op)
    elif cmd == "android":
        android_action(c, op, args[1:])
    elif cmd == "adb":
        adb(c, op, args[1:])
    elif cmd in ("network", "localsend") and op == "enable":
        need(active("rbox"), "请先启动 Android")
        if not android("pm", "path", lan.APP, check=False):
            path = download(c, "LocalSend.apk")
            run("apksigner", "verify", path, capture=True)
            apk(c, path)
        c["localsend"] = True
        lan.change(c, "localsend", "port", args[1:] or [str(c["localsend_port"])])
    elif cmd in ("network", "localsend"):
        lan.change(c, "localsend" if op == "port" else cmd, op, args[1:])
    elif cmd in ("sync", "cert") and op == "renew":
        need(c["sync"], "微力同步未启用")
        run(
            "/usr/bin/python3",
            "-I",
            CODE / "lib/vs_tls.py",
            c["ip"],
            c["sync_port"],
            VS / "state",
            "rboxsync",
            "rbox-sync-web",
            "--force",
        )
        print("请在客户端重新核对并信任证书", VS / "state/https-cert.pem")
    elif cmd == "sync":
        sync(c, op)
    elif cmd == "storage":
        storage(c, op)
    elif cmd == "media":
        media(c, op)
    elif cmd == "backup":
        backup(c, op or "full")
    elif cmd == "restore":
        print([f.name for f in (Path(c["home"]) / "backups").glob("*.tar.gz")])
        restore(c, op or ask("备份文件名"))
    elif cmd == "update":
        update(c, op)
    elif cmd in ("repair", "_repair"):
        repair(c)
    elif cmd == "uninstall":
        remove(c)
    else:
        raise ValueError("未知命令，请运行 rbox help")


def cli(args, nested=False):
    os.umask(0o077)
    try:
        if args and args[0] == "_adopt":
            import adopt

            with open("/run/redroidbox.lock", "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return adopt.install(args[1:], deploy)
        if (ETC / "adopted.json").exists():
            import legacy

            return legacy.cli(args, deploy)
        if args and args[0] == "_up":
            return up(read())
        if args and args[0] == "_down":
            return dc(read(), "down", "-t", "10", check=False)
        if args and args[0] == "_relay":
            return relay(read())
        if (
            args
            and not (len(args) == 1 and args[0] in MENU)
            and args[0] not in ("status", "info", "logs", "help", "doctor", "_repair")
        ):
            with open("/run/redroidbox.lock", "w") as lock:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                if args[0] == "install":
                    return install(args[1:])
                return dispatch(args)
        dispatch(args)
    except BlockingIOError:
        if nested:
            raise RuntimeError("已有管理操作正在运行")
        print("已有管理操作正在运行", file=sys.stderr)
        sys.exit(1)
    except subprocess.CalledProcessError as e:
        if nested:
            raise RuntimeError("命令失败 " + str(e.cmd[0]))
        print("命令失败", e.cmd[0], e.returncode, (e.stderr or "")[:280], file=sys.stderr)
        sys.exit(1)
    except (RuntimeError, OSError, ValueError, KeyError, subprocess.SubprocessError, EOFError) as e:
        if nested:
            raise RuntimeError(str(e))
        print("错误", e, file=sys.stderr)
        sys.exit(1)
    except KeyboardInterrupt:
        sys.exit(130)


if __name__ == "__main__":
    cli(sys.argv[1:])
