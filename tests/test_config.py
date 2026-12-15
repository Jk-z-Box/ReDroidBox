import os
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from ipaddress import IPv4Network
import runpy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import core, relay, main, runtime


class Settings(unittest.TestCase):
    def setUp(self):
        self.c = core.defaults("192.0.2.8", "192.0.2.0/24")

    def test_defaults(self):
        core.validate(self.c)
        self.assertTrue(self.c["rsa"])
        self.assertEqual(self.c["adb_mode"], "lan")
        self.assertEqual(self.c["shares"]["Debian"], "ro")
        self.assertNotIn("web_password", self.c)

    def test_validation(self):
        for field, value in [
            ("ip", "0.0.0.0"),
            ("lan", "0.0.0.0/0"),
            ("home", "/opt/redroid"),
            ("home", "/etc"),
            ("storage", "/opt/redroidbox/files"),
            ("storage", "/mnt/../root"),
            ("web_user", "bad name"),
            ("web_port", 5555),
            ("width", 541),
            ("rsa", 1),
            ("allow", ["::1"]),
            ("adb_mode", "allow"),
            ("shares", {"Shared": "rw", "Android": "rw"}),
            ("shares", {"Shared": "rw", "shared": "ro"}),
            ("shares", {"Shared": "rw", "../dir": "rw"}),
            ("shares", {"Download": "rw"}),
        ]:
            with self.subTest(field=field, value=value), self.assertRaises(ValueError):
                core.validate(dict(self.c, **{field: value}))

    def test_confirm(self):
        with patch("builtins.input", return_value=""):
            self.assertFalse(core.confirm("continue?"))
            self.assertTrue(core.confirm("continue?", True))

    def test_adb(self):
        nets = [IPv4Network(self.c["lan"])]
        self.assertTrue(relay.permits("192.0.2.4", nets))
        self.assertFalse(relay.permits("198.51.100.1", nets))
        self.assertFalse(relay.permits("192.0.2.4", []))
        self.c["adb_mode"] = "off"
        self.assertNotIn("rbox-adb", runtime.targets(self.c))

    def test_compose(self):
        import json

        files = {}
        self.c.update(
            web_hash="$2b$12$" + ("0" * 53), binder=["rb_binder", "rb_hwbinder", "rb_vndbinder"]
        )
        with (
            patch.object(runtime, "put", side_effect=lambda p, d, *a: files.update({Path(p).name: d})),
            patch.object(runtime, "service"),
        ):
            runtime.render(self.c)
        sv = json.loads(files["compose.json"])["services"]
        self.assertNotIn("ports", sv["redroid"])
        self.assertNotIn("ports", sv["farm"])
        self.assertEqual(sv["redroid"]["restart"], "no")
        self.assertIn("ro.adb.secure=1", sv["redroid"]["command"])
        self.assertIn("basic_auth", files["Caddyfile"])
        self.assertIn("Type=notify", files["rbox.service"])
        self.assertTrue(sv["redroid"]["volumes"][-1]["read_only"])

    @unittest.skipUnless(sys.platform == "linux", "requires Linux inotify")
    def test_media(self):
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, RBOX_SHARED=tmp):
            m = runpy.run_path(str(ROOT / "media-index/redroid-shared-index"))
            d = Path(tmp) / "nested"
            d.mkdir()
            for f in ("nested/a.jpg", "new album/test.MP4"):
                self.assertTrue(m["eligible"](Path(f)))
            for f in (
                "/tmp/a.jpg",
                "../a.jpg",
                ".tmp/a.jpg",
                "nested/.a.jpg",
                "nested/~syncthing~a.jpg",
                "nested/doc.txt",
            ):
                self.assertFalse(m["eligible"](Path(f)))
            (d / ".nomedia").touch()
            self.assertFalse(m["eligible"](Path("nested/a.jpg")))

    def test_password(self):
        for value in ("abc", "a" * 73, "b" * 15 + "\n"):
            with self.assertRaises(ValueError):
                core.checkpw(value)

    def test_shortcuts(self):
        with patch.object(main, "menu") as m:
            main.dispatch(["web"])
            m.assert_called_once_with("web")
