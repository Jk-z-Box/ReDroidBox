"""Generate a thin layer on the pinned Android image without copying any user data."""

from pathlib import Path
import re, shutil, sys, zipfile, subprocess, os

src = Path(__file__).resolve().parent
out = Path("layer")
names = sys.argv[1:]
for f in out.rglob("*.rc"):
    f.write_text(
        re.sub(r"(?m)^(\s*write\s+/proc/sys/(?:kernel|vm)/.*)$", r"# host-managed: \1", f.read_text())
    )
if os.getenv("PIXEL") == "1":
    import runpy

    runpy.run_path(str(src / "pixel.py"))
if os.getenv("GAPPS") == "1":
    with zipfile.ZipFile("../cache/gapps.zip") as z:
        for n in z.namelist():
            if n.startswith("system/") and not n.endswith("/"):
                z.extract(n, out)
if os.getenv("ROOTED") == "1":
    d = out / "system/etc/init/magisk"
    d.mkdir(parents=True)
    (out / "sbin").mkdir(exist_ok=True)
    with zipfile.ZipFile("../cache/magisk.apk") as z:
        for n in z.namelist():
            if re.fullmatch("lib/x86_64/lib[^/]+[.]so", n):
                p = d / Path(n).name[3:-3]
                p.write_bytes(z.read(n))
                p.chmod(0o755)
            elif re.fullmatch("assets/[^/]+[.]sh", n):
                (d / Path(n).name).write_bytes(z.read(n))
    shutil.copyfile("../cache/magisk.apk", d / "magisk.apk")
    shutil.copyfile(src / "bootanim.rc", d.parent / "bootanim.rc")
if Path("../nexus.xml").is_file():
    import xml.etree.ElementTree as ET

    ET.parse("../nexus.xml")
    dest = out / "system/etc/sysconfig/nexus.xml"
    dest.parent.mkdir(exist_ok=True, parents=True)
    shutil.copyfile("../nexus.xml", dest)
etc = out / "system/etc"
(etc / "init/rbox-share.rc").write_text(
    "on property:sys.boot_completed=1\n    exec -- /system/bin/sh /system/etc/rbox-share.sh\n"
)
script = (src / "share.sh").read_text().replace("@DIRS@", " ".join(names))
(etc / "rbox-share.sh").write_text(script)
values = Path("res/values")
values.mkdir(parents=True)
(values / "config.xml").write_text(
    '<resources><string-array name="config_supported_uncached_relative_paths" translatable="false">'
    + "".join("<item>" + n + "/</item>" for n in names)
    + "</string-array></resources>"
)


def run(*args):
    subprocess.run(args, check=True)


run("aapt2", "compile", "--dir", "res", "-o", "res.zip")
run(
    "aapt2",
    "link",
    "-o",
    "unsigned.apk",
    "--manifest",
    src / "AndroidManifest.xml",
    "-I",
    "framework-res.apk",
    "--no-resource-deduping",
    "--no-resource-removal",
    "--auto-add-overlay",
    "res.zip",
)
run("zipalign", "-f", "4", "unsigned.apk", "aligned.apk")
keys = Path("../keys")
if not (keys / "overlay.pk8").exists():
    run(
        "openssl",
        "req",
        "-new",
        "-x509",
        "-newkey",
        "rsa:2048",
        "-nodes",
        "-keyout",
        "private.tmp",
        "-out",
        keys / "overlay.pem",
        "-days",
        "5000",
        "-subj",
        "/CN=ReDroidBox Storage/",
    )
    run(
        "openssl",
        "pkcs8",
        "-topk8",
        "-inform",
        "PEM",
        "-outform",
        "DER",
        "-in",
        "private.tmp",
        "-nocrypt",
        "-out",
        keys / "overlay.pk8",
    )
    Path("private.tmp").unlink()
apk = out / "system/product/overlay/SharedStorageOverlay.apk"
apk.parent.mkdir(parents=True, exist_ok=True)
run(
    "apksigner",
    "sign",
    "--key",
    keys / "overlay.pk8",
    "--cert",
    keys / "overlay.pem",
    "--out",
    "signed.apk",
    "aligned.apk",
)
run("apksigner", "verify", "signed.apk")
shutil.move("signed.apk", apk)
for p in out.rglob("*"):
    p.chmod(0o755 if p.is_dir() or p.stat().st_mode & 0o111 else 0o644)
