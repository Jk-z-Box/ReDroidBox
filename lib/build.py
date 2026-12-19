from core import *
import tarfile

SOURCES = {
    "gapps.zip": (
        "https://github.com/s1204IT/MindTheGappsBuilder/releases/download/20240226/MindTheGapps-13.0.0-x86_64-20240226.zip",
        "9fcb1531cb72df521bd49af5443f7a1b269ebb9c06d8f7dfa37b975da9ec0af1",
    ),
    "magisk.apk": (
        "https://github.com/ayasa520/Magisk/releases/download/v31.1/Magisk-v31.1.apk",
        "9d514204826bbe3765e6dbe1e958a9db97cb5c10a439b18125e63450ddf2cc3c",
    ),
    "farm": (
        "https://github.com/liuzhuogood/Farm/releases/download/v2026.12.4/farm-linux-amd64-cli",
        "231a44b9407a2c9c8ec16cf4584c5a988aab99fad68f1d15a3d15d27e3d7ff2a",
    ),
    "vs.tar.gz": (
        "https://dl-cn.verysync.com/releases/v2.33.2/verysync-linux-amd64-v2.33.2.tar.gz",
        "8a4b347669cd33def98b3bf1888576c8dc786ed77485080901bba0101c4413bd",
    ),
    "MiXplorer.apk": (
        f"https://github.com/{REPO}/releases/download/v1.0.2/MiXplorer-6.68.4.apk",
        "bc6c0ae33e9fb5baa259e32069113708a8ba9b94a04e7130288e4835e2eb06ad",
    ),
    "LocalSend.apk": (
        "https://github.com/localsend/localsend/releases/download/v1.19.0/LocalSend-1.19.0-android-x64.apk",
        "6eabd6a6074b2f03632cf521244d4d972bfdd4b9e9dfd201002cb9240930359b",
    ),
}
IMAGES = {
    "android": (
        "redroid/redroid",
        "41e5f0c1ff27a4a474c474e5595168cedf6c40fc5dd102c5617f48c80f511e9e",
        "439b3b1f65db3b66d699e1ffeb8d257012c1722c213dcb4f90db77173cf0b7a4",
    ),
    "farm": (
        "debian",
        "8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0",
        "cf7c9dcedc058a74762f2e1f01f6254e2376f3752452ddb347c1bb2a17618fd7",
    ),
    "proxy": (
        "caddy",
        "003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0",
        "5813f7eb9b94fac4970f9f576695fe1ed1d53d41586fd3eaa350caf7c4627d9c",
    ),
}


def download(c, name):
    url, sha = SOURCES[name]
    p = Path(c["home"]) / "cache" / name
    if p.exists() and digest(p) == sha:
        return p
    print("下载并校验", name, flush=True)
    tmp = p.with_suffix(".part")
    cmd = [
        "curl",
        "--proto",
        "=https",
        "--proto-redir",
        "=https",
        "-fLsS",
        "--connect-timeout",
        "15",
        "--max-time",
        "1200",
        "--retry",
        "3",
        "-o",
        tmp,
        url,
    ]
    rc = run(*cmd, check=False).returncode
    if rc == 60 and name == "vs.tar.gz":
        # Some CDN edges omit both intermediate certificates. Validate the
        # missing chain against Debian's CA set before using it for this request.
        chain = []
        for key, sha256 in [
            ("ye", "2681e97e939cab7cde4fad1dc733fc7c99e39a203190e8f298e1c02ab431b1e9"),
            ("ye2", "a1809226d01db1ae8df803a73a31a97330a924e3059c42b4be599449c43c5119"),
        ]:
            pem = p.parent / (key + ".pem")
            run("curl", "-fsS", "--max-time", "30", "-o", tmp, "http://" + key + ".i.lencr.org/")
            run("openssl", "x509", "-inform", "DER", "-in", tmp, "-out", pem)
            need(digest(pem) == sha256, "中间证书指纹不符")
            chain.append(pem)
        run("openssl", "verify", "-untrusted", *chain)
        bundle = p.parent / "dl-ca.pem"
        put(
            bundle,
            Path("/etc/ssl/certs/ca-certificates.crt").read_bytes()
            + b"".join(k.read_bytes() for k in chain),
        )
        run(*cmd, "--cacert", bundle)
    else:
        need(rc == 0, "下载失败 " + name + "，可将校验匹配的文件放入 " + str(p))
    need(digest(tmp) == sha, "下载文件 SHA256 不符 " + name)
    tmp.replace(p)
    return p


def image(k):
    repo, manifest, sha = IMAGES[k]
    tag = "rbox-base-" + k + ":pinned"
    if (
        out("docker", "image", "inspect", "sha256:" + sha, "-f", "{{.Id}}", check=False)
        != "sha256:" + sha
    ):
        run("docker", "pull", "--platform", "linux/amd64", repo + "@sha256:" + manifest)
    run("docker", "tag", "sha256:" + sha, tag)
    return tag


def prepare_nexus(c):
    # A local XML imported at installation or restored from a backup wins.
    dest = Path(c["home"]) / "nexus.xml"
    if c["nexus"] and not dest.exists():
        put(dest, (ROOT / "android/nexus.xml").read_bytes())


def build_android(c):
    prepare_nexus(c)
    h = Path(c["home"])
    if c["root"]:
        download(c, "magisk.apk")
    if c["gapps"]:
        download(c, "gapps.zip")
    tag = image("android")
    with tempfile.TemporaryDirectory(dir=h) as tmp:
        b = Path(tmp)
        cid = out("docker", "create", tag)
        try:
            paths = [
                "system/build.prop",
                "vendor/build.prop",
                "vendor/vendor_dlkm/etc/build.prop",
                "vendor/odm/etc/build.prop",
                "system/product/etc/build.prop",
                "system/system_ext/etc/build.prop",
                "system/etc/init/hw/init.rc",
                "system/etc/init/llkd.rc",
                "system/etc/init/bpfloader.rc",
                "system/etc/init/atrace.rc",
                "vendor/etc/init/redroid.common.rc",
            ]
            for p in paths:
                dest = b / "layer" / p
                dest.parent.mkdir(parents=True, exist_ok=True)
                run("docker", "cp", cid + ":/" + p, dest)
            run(
                "docker",
                "cp",
                cid + ":/system/framework/framework-res.apk",
                b / "framework-res.apk",
            )
        finally:
            run("docker", "rm", "-v", cid)
        env = dict(
            os.environ,
            PIXEL=str(int(c["pixel"])),
            NEXUS=str(int(c["nexus"])),
            ROOTED=str(int(c["root"])),
            GAPPS=str(int(c["gapps"])),
        )
        run("python3", "-I", ROOT / "android/prepare.py", *c["shares"], cwd=b, env=env, umask=0o022)
        put(b / "layer/Dockerfile", "FROM " + tag + "\nCOPY --chown=0:0 . /\n")
        put(b / "layer/.dockerignore", "Dockerfile\n.dockerignore\n")
        run("docker", "build", "-t", "rbox-android:current", b / "layer")


def build_web(c):
    h = Path(c["home"])
    exe = download(c, "farm")
    tag = image("farm")
    image("proxy")
    with tempfile.TemporaryDirectory(dir=h) as tmp:
        b = Path(tmp)
        for p in [Path("/usr/bin/adb"), Path("/etc/ssl/certs/ca-certificates.crt")] + [
            Path(x) for x in re.findall(r"(/\S+) \(0x", out("ldd", "/usr/bin/adb"))
        ]:
            dst = b / p.relative_to("/")
            dst.parent.mkdir(parents=True, exist_ok=True, mode=0o755)
            shutil.copy2(p, dst)
        shutil.copy2(exe, b / "farm")
        (b / "farm").chmod(0o755)
        shutil.copy2(ROOT / "android/farm.sh", b / "farm.sh")
        (b / "farm.sh").chmod(0o755)
        for p in b.rglob("*"):
            if p.is_dir():
                p.chmod(0o755)
        put(
            b / "Dockerfile",
            "FROM "
            + tag
            + '\nCOPY . /\nENV HOME=/state\nWORKDIR /state\nUSER 20000:20000\nENTRYPOINT ["/bin/sh","/farm.sh"]\n',
        )
        run("docker", "build", "-t", "rbox-farm:current", b)


def build_sync(c):
    tag = image("proxy")
    container = out("docker", "create", tag)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            binary = Path(tmp) / "caddy"
            run("docker", "cp", container + ":/usr/bin/caddy", binary)
            put("/usr/local/bin/rbox-caddy", binary.read_bytes(), 0o755)
    finally:
        run("docker", "rm", "-v", container)

    with tarfile.open(download(c, "vs.tar.gz")) as tar:
        data = tar.extractfile("verysync-linux-amd64-v2.33.2/verysync").read()
    need(
        hashlib.sha256(data).hexdigest()
        == "770324d3411bf6ff7d18109ba5fa1e5057056b5e93441f29185b50895f55693a",
        "微力同步校验失败",
    )
    put("/usr/local/bin/rbox-verysync", data, 0o755)
