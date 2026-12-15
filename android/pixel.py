from pathlib import Path
import shutil, re

src = Path("layer")
values = {
    "model": "Pixel",
    "brand": "Google",
    "manufacturer": "Google",
    "name": "Pixel",
    "device": "Pixel",
}
core = {f"ro.product.{k}": v for k, v in values.items()}
core["ro.opa.eligible_device"] = "true"
files = list(src.rglob("build.prop"))
assert len(files) == 6
for p in files:
    rel = p.relative_to(src)
    out = src / rel
    out.parent.mkdir(parents=True, exist_ok=True)
    lines = p.read_text().splitlines()
    keys = set()
    updates = {}
    for i, line in enumerate(lines):
        if line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        new = v
        m = re.fullmatch(
            r"ro\.product\.(?:(?:system|system_ext|vendor|vendor_dlkm|product|odm)\.)?(brand|model|name|manufacturer|device)",
            k,
        )
        if m:
            new = values[m[1]]
        elif k in core:
            new = core[k]
        elif k in {"ro.build.product", "net.bt.name"}:
            new = "Pixel"
        elif k in {"ro.build.display.id", "ro.build.description", "ro.build.flavor"}:
            new = v.replace("redroid_x86_64", "Pixel")
        elif k.endswith(".build.fingerprint"):
            assert v.startswith("redroid/redroid_x86_64/redroid_x86_64:")
            new = "Google/Pixel/Pixel:" + v.split(":", 1)[1]
        if new != v:
            assert k not in keys
            lines[i] = k + "=" + new
            updates[k] = new
        keys.add(k)
    if str(rel) == "system/build.prop":
        additions = [f"{k}={v}" for k, v in core.items() if k not in keys]
        pos = lines.index("# end of file") if "# end of file" in lines else len(lines)
        lines[pos:pos] = ["# Local product settings"] + additions
        assert all(lines.count(f"{k}={v}") == 1 for k, v in core.items())
    assert all("redroid" not in l.lower() for l in lines if not l.startswith(("#", "ro.hardware=")))
    out.write_text("\n".join(lines) + "\n")
