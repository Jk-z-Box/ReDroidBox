"""Manage the local HTTPS endpoint of VerySync, leaving the sync identity intact."""

import ipaddress, os, pwd, re, socket, subprocess, sys, tempfile, time
from pathlib import Path


def run(*cmd, check=True):
    return subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        check=check,
        timeout=45,
    )


def issue(ip, port, home, user, unit, force=False):
    ip = str(ipaddress.IPv4Address(ip))
    port = int(port)
    home = Path(home)
    assert (
        home.resolve() == home
        and home.is_dir()
        and home.stat().st_uid == pwd.getpwnam(user).pw_uid
    )
    assert re.fullmatch("[a-zA-Z0-9_-]+", unit) and 1024 <= port <= 65535
    cert = home / "https-cert.pem"
    key = home / "https-key.pem"
    if not all(
        f.is_file() and not f.is_symlink() and f.stat().st_size < 65536
        for f in (key, cert)
    ):
        raise ValueError("Invalid HTTPS certificate or key")
    old = cert.read_bytes()
    if (
        not force
        and not run(
            "openssl",
            "x509",
            "-in",
            cert,
            "-checkend",
            str(86400 * 30),
            "-noout",
            check=False,
        ).returncode
    ):
        print("Certificate valid for more than 30 days")
        return
    # Keep the same public key for existing clients. Do not touch cert.pem/key.pem.
    name = socket.gethostname().split(".")[0].lower()
    san = f"IP:{ip},IP:127.0.0.1,DNS:localhost"
    if re.fullmatch(r"[a-z0-9-]{1,63}", name) and name != "localhost":
        san += ",DNS:" + name
    fresh = run(
        "runuser",
        "-u",
        user,
        "--",
        "openssl",
        "req",
        "-new",
        "-x509",
        "-key",
        key,
        "-days",
        "365",
        "-subj",
        "/CN=" + ip,
        "-addext",
        "subjectAltName=" + san,
        "-addext",
        "basicConstraints=critical,CA:FALSE",
        "-addext",
        "extendedKeyUsage=serverAuth",
    ).stdout.encode()

    def put(data):
        with tempfile.NamedTemporaryFile(dir=home, delete=False) as fh:
            fh.write(data)
            os.fchown(fh.fileno(), pwd.getpwnam(user).pw_uid, pwd.getpwnam(user).pw_gid)
            os.fchmod(fh.fileno(), 0o644)
        os.replace(fh.name, cert)

    active = run("systemctl", "is-active", "--quiet", unit, check=False).returncode == 0
    try:
        put(fresh)
        for opt, val in [
            ("-verify_ip", ip),
            ("-verify_ip", "127.0.0.1"),
            ("-verify_hostname", "localhost"),
        ]:
            run("openssl", "verify", "-CAfile", cert, opt, val, cert)
        if active:
            run("systemctl", "restart", unit)
            for _ in range(20):
                result = run(
                    "curl",
                    "--noproxy",
                    "*",
                    "-sS",
                    "-m",
                    "2",
                    "--cacert",
                    cert,
                    "-o",
                    "/dev/null",
                    "-w",
                    "%{http_code}",
                    f"https://{ip}:{port}/",
                    check=False,
                )
                if result.returncode == 0 and result.stdout in ("200", "401", "403"):
                    break
                time.sleep(1)
            else:
                raise RuntimeError("VerySync TLS check failed")
        print("VerySync HTTPS certificate renewed")
    except BaseException:
        put(old)
        if active:
            run("systemctl", "restart", unit)
        raise


if __name__ == "__main__":
    issue(*sys.argv[1:6], force="--force" in sys.argv[6:])
