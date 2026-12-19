from core import *
from build import build_web, build_sync
import pwd


def dir_for(p, user, mode=0o700):
    p.mkdir(exist_ok=True, parents=True)
    need(not p.is_symlink(), "目录不能为符号链接")
    os.chown(p, user, pwd.getpwnam("rboxsync").pw_gid if p == VS or VS in p.parents else user)
    p.chmod(mode)


def init_storage(c):
    h = Path(c["home"])
    base = Path(c["storage"])
    for name in ("keys", "cache", "data", "tls", "backups", "farm", "web"):
        (h / name).mkdir(exist_ok=True, parents=True)
    dir_for(h / "farm", 20000)
    base.mkdir(mode=0o755, parents=True, exist_ok=True)
    if not out("getent", "passwd", "rboxsync", check=False):
        run(
            "useradd",
            "--system",
            "--home-dir",
            VS,
            "--user-group",
            "--shell",
            "/usr/sbin/nologin",
            "rboxsync",
        )
    run("setfacl", "-m", "u:rboxsync:--x", base)
    for name in c["shares"]:
        d = base / name
        if not d.exists():
            dir_for(d, 1023, 0o2770)
        need(d.is_dir() and not d.is_symlink(), "共享目录错误")
        run(
            "setfacl",
            "-m",
            "u:rboxsync:rwx,u:1023:rwx,g:1023:rwx,d:u:rboxsync:rwx,d:u:1023:rwx,d:g:1023:rwx,d:o::---",
            d,
        )
    dest = h / "data/local/rbox-index/shared-index.dex"
    put(dest, (ROOT / "media-index/shared-index.dex").read_bytes(), 0o444)
    (h / "data/local").chmod(0o751)
    dest.parent.chmod(0o700)
    if not (h / "keys/farm.pub").exists():
        run("adb", "keygen", h / "keys/farm", capture=True)
    adir = h / "farm/.android"
    dir_for(adir, 20000)
    for ext in ("", ".pub"):
        f = adir / ("adbkey" + ext)
        put(f, (h / ("keys/farm" + ext)).read_bytes())
        os.chown(f, 20000, 20000)
    keys = h / "data/misc/adb/adb_keys"
    if not keys.exists():
        put(keys, (h / "keys/farm.pub").read_text().strip() + "\n", 0o640)
        os.chown(keys, 1000, 2000)
        os.chown(keys.parent, 1000, 2000)
        keys.parent.chmod(0o2750)


def modules(c):
    mods = "binder_linux xt_tcpudp xt_nat nft_chain_nat nft_compat xt_MASQUERADE".split()
    names = ["rb_binder", "rb_hwbinder", "rb_vndbinder"]
    opts = "devices=" + ",".join(names)
    if not Path("/sys/module/binder_linux").exists():
        run("modprobe", "binder_linux", opts)
    if not all(Path("/dev", x).is_char_device() for x in names):
        existing = (
            Path("/sys/module/binder_linux/parameters/devices").read_text().strip().split(",")
        )
        need(
            len(existing) >= 3
            and all(
                re.fullmatch("[a-zA-Z0-9_-]+", s) and Path("/dev", s).is_char_device()
                for s in existing[:3]
            ),
            "Binder 已被加载但缺少设备。请先在独立主机解决模块冲突。",
        )
        names = existing[:3]
    else:
        put("/etc/modprobe.d/redroidbox.conf", "options binder_linux " + opts + "\n", 0o644)
    for mod in mods[1:]:
        run("modprobe", mod, check=False)
    put("/etc/modules-load.d/redroidbox.conf", "\n".join(mods) + "\n", 0o644)
    c["binder"] = names
    if c["limit_pid"]:
        if not (ETC / "pid.before").exists():
            put(ETC / "pid.before", out("sysctl", "-n", "kernel.pid_max"))
        put(PID, "kernel.pid_max = 65536\n", 0o644)
        run("sysctl", "-p", PID)


def binder_nodes(c):
    # Separate aliases: only the container needs world-readable binder nodes.
    folder = Path("/dev/rbox-private")
    folder.mkdir(exist_ok=True, mode=0o700)
    need(
        not folder.is_symlink()
        and folder.stat().st_uid == 0
        and folder.stat().st_mode & 0o077 == 0,
        "Binder 私有目录权限异常",
    )
    for name in c["binder"]:
        need(re.fullmatch("[a-zA-Z0-9_-]+", name), "Binder 名称错误")
        source = Path("/dev") / name
        need(source.is_char_device(), "Binder 设备不存在")
        dst = folder / name
        if not dst.is_char_device() or dst.stat().st_rdev != source.stat().st_rdev:
            dst.unlink(missing_ok=True)
            import stat

            os.mknod(dst, stat.S_IFCHR | 0o666, source.stat().st_rdev)
        dst.chmod(0o666)


def render(c):
    h = Path(c["home"])
    base = Path(c["storage"])
    ip = c["ip"]
    net = c["lan"]
    port = c["web_port"]
    need(re.fullmatch(r"\$2[aby]\$\d\d\$[./a-zA-Z0-9]{53}", c["web_hash"]), "无效 Web 密码散列")
    put(
        h / "web/Caddyfile",
        """{
  admin off
  default_sni %s
  auto_https disable_redirects
}
https://%s:8443 {
  tls internal
  @outside not remote_ip %s %s
  @restricted path /ws/adb-shell* /api/adb/commands*
  route {
    respond @outside 403
    basic_auth {
      %s %s
    }
    respond @restricted 403
    reverse_proxy farm:8080 {
      header_up -Authorization
    }
  }
}
"""
        % (ip, ip, net, ip, c["web_user"], c["web_hash"]),
    )
    vols = [
        dict(
            type="bind",
            source="/dev/rbox-private/" + a,
            target="/dev/" + b,
            bind={"create_host_path": False},
        )
        for a, b in zip(c["binder"], ["binder", "hwbinder", "vndbinder"])
    ] + [str(h / "data") + ":/data"]
    for name, mode in c["shares"].items():
        vols.append(
            dict(
                type="bind",
                source=str(base / name),
                target="/data/media/0/" + name,
                read_only=mode == "ro",
                bind={"create_host_path": False},
            )
        )
    cmd = [
        "androidboot.use_memfd=1",
        "androidboot.redroid_gpu_mode=guest",
        "androidboot.redroid_net_ndns=1",
        "androidboot.redroid_net_dns1=" + c["dns"],
        "persist.sys.timezone=Asia/Shanghai",
        "persist.sys.locale=zh-CN",
        "ro.setupwizard.mode=DISABLED",
        "ro.adb.secure=" + str(int(c["rsa"])),
    ]
    cmd += ["androidboot.redroid_" + k + "=" + str(c[k]) for k in ("width", "height", "dpi", "fps")]
    logging = {"driver": "local", "options": {"max-size": "10m", "max-file": "3"}}

    def svc(n, img, **kw):
        return dict(
            container_name="rbox-" + n,
            image=img,
            restart="no" if n == "android" else "on-failure:5",
            logging=logging,
            **kw,
        )

    services = {
        "redroid": svc(
            "android",
            "rbox-android:current",
            privileged=True,
            ulimits={"nofile": {"soft": 65536, "hard": 65536}},
            volumes=vols,
            command=cmd,
            healthcheck=dict(
                test=["CMD-SHELL", 'test "$$(getprop sys.debian.shares)" = ready'],
                interval="15s",
                timeout="6s",
                retries=6,
                start_period="60s",
            ),
        ),
        "farm": svc(
            "farm",
            "rbox-farm:current",
            depends_on=["redroid"],
            volumes=[str(h / "farm") + ":/state"],
            cap_drop=["ALL"],
            security_opt=["no-new-privileges:true"],
        ),
        "proxy": svc(
            "proxy",
            "rbox-base-proxy:pinned",
            depends_on=["farm"],
            ports=[f"{ip}:{port}:8443/tcp", f"{ip}:{port}:8443/udp"],
            volumes=[str(h / "web") + ":/etc/caddy:ro", str(h / "tls") + ":/data"],
        ),
    }
    put(h / "compose.json", json.dumps({"services": services}, indent=2))
    put(
        UNIT / "rbox.service",
        f"""[Unit]
Description=ReDroidBox Android and web
Wants=network-online.target
After=docker.service network-online.target
Requires=docker.service
RequiresMountsFor={h} {base}
StartLimitIntervalSec=120
StartLimitBurst=5
[Service]
Type=notify
NotifyAccess=main
ExecStart=/usr/local/bin/rbox _up
ExecStop=/usr/local/bin/rbox _down
Restart=on-failure
RestartSec=15
TimeoutStartSec=240
TimeoutStopSec=60
[Install]
WantedBy=multi-user.target
""",
        0o644,
    )
    for sub, execstart, opts in [
        (
            "media",
            "/usr/bin/python3 -I /usr/local/lib/redroidbox/media-index/redroid-shared-index",
            f"""ReadWritePaths=/etc/redroidbox
Environment=RBOX_SHARED={base}/Shared RBOX_BATCH={c["batch"]} RBOX_INTERVAL={c["interval"]} RBOX_QUIET={c["quiet"]}
RestrictAddressFamilies=AF_UNIX
KillMode=mixed
TimeoutStopSec=10""",
        ),
        ("adb", "/usr/local/bin/rbox _relay", "RuntimeDirectory=rbox-adb"),
    ]:
        put(
            UNIT / f"rbox-{sub}.service",
            f"""[Unit]
Description=ReDroidBox {sub}
After=rbox.service
Requires=rbox.service
PartOf=rbox.service
StartLimitIntervalSec=0
[Service]
ExecStart={execstart}
Restart=always
RestartSec=8
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=yes
ProtectKernelTunables=yes
ProtectControlGroups=yes
UMask=0077
{opts}
[Install]
WantedBy=rbox.service
""",
            0o644,
        )
    put(
        UNIT / "rbox-sync.service",
        f"""[Unit]
Description=ReDroidBox VerySync
After=network-online.target
Wants=network-online.target
RequiresMountsFor={VS} {base}
StartLimitIntervalSec=0
[Service]
User=rboxsync
Group=rboxsync
Environment=HOME={VS}
WorkingDirectory={VS}
ExecStartPre=/usr/bin/python3 -I {CODE}/lib/wait_ip.py {ip}
ExecStart=/usr/local/bin/rbox-verysync serve --home={VS}/state --no-restart --no-upgrade --no-browser
Restart=on-failure
RestartSec=8
SuccessExitStatus=3 4
RestartForceExitStatus=3 4
LimitNOFILE=65536
UMask=0007
NoNewPrivileges=true
ProtectSystem=strict
ProtectHome=true
PrivateTmp=true
PrivateDevices=true
ProtectKernelTunables=true
ProtectKernelModules=true
ProtectControlGroups=true
ReadWritePaths={VS} {" ".join(str(base / n) for n in c["shares"])}
InaccessiblePaths=-{h} -{ETC}
[Install]
WantedBy=multi-user.target
""",
        0o644,
    )
    put(
        UNIT / "rbox-network.service",
        f"""[Unit]
Description=ReDroidBox LAN and LocalSend
After=rbox.service
Requires=rbox.service
PartOf=rbox.service
StartLimitIntervalSec=0
[Service]
ExecStart=/usr/bin/python3 -I {CODE}/lib/network.py {CONF}
RuntimeDirectory=rbox-network
Restart=always
RestartSec=8
TimeoutStopSec=40
KillMode=mixed
UMask=0077
[Install]
WantedBy=rbox.service
""",
        0o644,
    )
    put(
        "/etc/rbox-sync-web.Caddyfile",
        f"""{{
 admin off
 persist_config off
 auto_https disable_redirects
 default_sni {ip}
 servers {{
  protocols h1 h2
 }}
}}
https://{ip}:{c["sync_port"]} {{
 bind {ip}
 tls {VS}/state/https-cert.pem {VS}/state/https-key.pem
 @outside not remote_ip {net}
 respond @outside 403
 reverse_proxy 127.0.0.1:{c["sync_port"]}
}}
""",
        0o644,
    )
    put(
        UNIT / "rbox-sync-web.service",
        f"""[Unit]
Description=VerySync LAN HTTPS
After=network-online.target rbox-sync.service
Requires=rbox-sync.service
PartOf=rbox-sync.service
StartLimitIntervalSec=0
[Service]
User=rboxsync
Group=rboxsync
Environment=HOME={VS}
WorkingDirectory={VS}
ExecStart=/usr/local/bin/rbox-caddy run --config /etc/rbox-sync-web.Caddyfile --adapter caddyfile
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
PrivateTmp=true
PrivateDevices=true
ProtectHome=true
ProtectSystem=strict
ReadWritePaths={VS}
ProtectKernelModules=true
ProtectKernelTunables=true
ProtectControlGroups=true
CapabilityBoundingSet=
UMask=0077
[Install]
WantedBy=rbox-sync.service
""",
        0o644,
    )
    put(
        UNIT / "rbox-cert.service",
        f"""[Unit]
Description=Check VerySync HTTPS certificate
After=network-online.target rbox-sync-web.service
[Service]
Type=oneshot
ExecStart=/usr/bin/python3 -I {CODE}/lib/vs_tls.py {ip} {c["sync_port"]} {VS}/state rboxsync rbox-sync-web
""",
        0o644,
    )
    put(
        UNIT / "rbox-cert.timer",
        """[Unit]
Description=Daily VerySync HTTPS certificate check
[Timer]
OnCalendar=*-*-* 04:20:00
Persistent=true
[Install]
WantedBy=timers.target
""",
        0o644,
    )
    service("daemon-reload")


def up(c):
    binder_nodes(c)
    wait_for(
        lambda: (" " + c["ip"] + "/") in out("ip", "-4", "-o", "addr", "show"),
        "本机 IP 未就绪，请检查 DHCP 和 rbox config",
        80,
    )
    dc(c, "up", "-d", *(["redroid", "farm", "proxy"] if c["web"] else ["redroid"]))
    wait_for(
        lambda: android("getprop", "sys.debian.shares", check=False) == "ready",
        "Android 启动或共享挂载超时",
        125,
    )
    if c["web"]:
        wait_for(
            lambda: (
                out(
                    "docker",
                    "exec",
                    "rbox-farm",
                    "adb",
                    "-s",
                    "redroid:5555",
                    "get-state",
                    check=False,
                    timeout=8,
                )
                == "device"
            ),
            "Farm 无法连接内部 ADB，请检查密钥",
            25,
        )
    # systemd owns the Android lifecycle. Docker must not start Android before
    # the host's temporary Binder device aliases exist after a reboot.
    if "NOTIFY_SOCKET" in os.environ:
        address = os.environ["NOTIFY_SOCKET"]
        if address.startswith("@"):
            address = chr(0) + address[1:]
        with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as notify:
            notify.sendto(b"READY=1", address)
        result = out("docker", "wait", "rbox-android")
        if active("rbox"):
            raise RuntimeError("Android 容器已退出 " + result)


def relay(c):
    need(c["adb_mode"] != "off", "外部 ADB 已关闭")
    ip = android("getprop", "ro.adb.secure")
    need(not c["rsa"] or ip == "1", "镜像未开启 RSA，拒绝启动转发")
    addr = out(
        "docker",
        "inspect",
        "-f",
        "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}",
        "rbox-android",
    )
    policy = {
        "local": ["127.0.0.1/32"],
        "lan": [c["lan"]],
        "allow": c["allow"],
        "all": ["0.0.0.0/0"],
    }[c["adb_mode"]]
    need(policy, "请设置允许的网段")
    bind = "127.0.0.1" if c["adb_mode"] == "local" else c["ip"]
    # Bind only the designated IPv4, with no published Docker ADB port.
    nobody = pwd.getpwnam("nobody")
    os.chown("/run/rbox-adb", nobody.pw_uid, nobody.pw_gid)
    os.setgroups([])
    os.setgid(nobody.pw_gid)
    os.setuid(nobody.pw_uid)
    os.execv(
        "/usr/bin/python3",
        [
            "python3",
            "-I",
            str(CODE / "lib/relay.py"),
            bind,
            str(c["adb_port"]),
            str(ipaddress.IPv4Address(addr)),
            *policy,
        ],
    )


def vs_set(c, pw):
    u = pwd.getpwnam("rboxsync").pw_uid
    dir_for(VS, u)
    d = VS / "state"
    dir_for(d, u)
    binary = "/usr/local/bin/rbox-verysync"

    def asuser(*args, **kw):
        return run("runuser", "-u", "rboxsync", "--", binary, *args, **kw)

    service("stop", "rbox-sync", check=False)
    if pw:
        checkpw(pw)
        asuser(
            "generate",
            "--home=" + str(d),
            "--gui-user=" + c["sync_user"],
            "--gui-password=-",
            input=pw + "\n",
            capture=True,
        )
    need((d / "setting.dat").exists(), "请先运行 rbox sync password")
    address = f"127.0.0.1:{c['sync_port']}"
    signature = address + " " + c["ip"]
    if (
        (VS / "address").exists()
        and (VS / "address").read_text() == signature
        and all((d / f).is_file() for f in ("https-cert.pem", "https-key.pem"))
    ):
        return
    # A private network namespace prevents exposure while enabling TLS.
    for s in ["https-cert.pem", "https-key.pem"]:
        (d / s).unlink(missing_ok=True)
    run(
        "openssl",
        "req",
        "-x509",
        "-nodes",
        "-newkey",
        "ec",
        "-pkeyopt",
        "ec_paramgen_curve:prime256v1",
        "-days",
        "365",
        "-keyout",
        d / "https-key.pem",
        "-out",
        d / "https-cert.pem",
        "-subj",
        "/CN=" + c["ip"],
        "-addext",
        "subjectAltName=IP:" + c["ip"] + ",IP:127.0.0.1,DNS:localhost",
        "-addext",
        "basicConstraints=critical,CA:FALSE",
        "-addext",
        "extendedKeyUsage=serverAuth",
        capture=True,
    )
    for s in ["https-cert.pem", "https-key.pem"]:
        os.chown(d / s, u, pwd.getpwnam("rboxsync").pw_gid)
    run(
        "systemd-run",
        "--quiet",
        "--collect",
        "--service-type=exec",
        "--unit=rbox-vs-setup",
        "-p",
        "PrivateNetwork=yes",
        "-p",
        "User=rboxsync",
        "-p",
        "Group=rboxsync",
        binary,
        "serve",
        "--home=" + str(d),
        "--no-browser",
        "--no-restart",
        "--no-upgrade",
    )
    try:
        pid = out("systemctl", "show", "rbox-vs-setup", "-p", "MainPID", "--value")
        need(
            pid.isdigit()
            and int(pid) > 1
            and os.stat("/proc/" + pid + "/ns/net").st_ino != os.stat("/proc/self/ns/net").st_ino,
            "微力同步配置网络隔离未就绪",
        )
        for ip in {
            c["ip"],
            (VS / "address").read_text().split(":")[0] if (VS / "address").exists() else c["ip"],
        }:
            if ip == "127.0.0.1":
                continue
            run(
                "nsenter",
                "-t",
                pid,
                "-n",
                "ip",
                "addr",
                "add",
                str(ipaddress.IPv4Address(ip)) + "/32",
                "dev",
                "lo",
            )

        def cli(*args):
            return run(
                "nsenter",
                "-t",
                pid,
                "-n",
                "runuser",
                "-u",
                "rboxsync",
                "--",
                binary,
                "cli",
                "--home=" + str(d),
                "config",
                "gui",
                *args,
                capture=True,
                timeout=6,
            ).stdout.strip()

        wait_for(lambda: cli("raw-address", "get") != "", "微力同步配置端未就绪", 35)
        cli("raw-address", "set", address)
        wait_for(lambda: cli("raw-address", "get") == address, "微力同步地址未生效", 25)
        cli("raw-use-tls", "set", "false")
        wait_for(lambda: cli("raw-use-tls", "get") == "false", "回环 HTTP 未就绪", 25)
        put(VS / "address", signature)
    finally:
        service("stop", "rbox-vs-setup", check=False)


def targets(c):
    return (
        ["rbox"]
        + (["rbox-adb"] if c["adb_mode"] != "off" else [])
        + (["rbox-media"] if c["media"] else [])
        + (["rbox-network"] if c["android_ip"] or c["localsend"] else [])
        + (["rbox-sync", "rbox-sync-web", "rbox-cert.timer"] if c["sync"] else [])
    )


def enable(c):
    for s in SERVICES:
        service("enable" if c["autostart"] and s in targets(c) else "disable", s)


def start(c):
    service("start", *targets(c))
    if c["media"]:
        wait_for(lambda: "shared.idx." in android("ps", "-A", "-o", "NAME"), "媒体进程未就绪", 45)
    if c["sync"]:
        wait_for(
            lambda: (
                out(
                    "curl",
                    "-sS",
                    "--max-time",
                    "5",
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
            "微力同步未就绪",
            45,
        )


def stop(c):
    service("stop", *[u for u in SERVICES if (UNIT / (u if "." in u else u + ".service")).exists()])
    dc(c, "stop", "-t", "10", check=False)
