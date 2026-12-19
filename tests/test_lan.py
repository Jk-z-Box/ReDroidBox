import json, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree as ET

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import core, main, runtime, manage_lan, network


class Lan(unittest.TestCase):
    def setUp(self):
        self.cfg = core.defaults("192.0.2.8", "192.0.2.0/24")

    def test_policy(self):
        for mode in ("off", "local"):
            self.assertIn("5555 drop", network.firewall(dict(self.cfg, adb_mode=mode)))
        self.assertIn("5555 drop", network.firewall(dict(self.cfg, adb_port=6000)))
        self.assertIn(
            "192.0.2.10/32",
            network.firewall(dict(self.cfg, adb_mode="allow", allow=["192.0.2.10"])),
        )
        self.assertNotIn("5555 drop", network.firewall(self.cfg))
        self.assertIn("ip saddr != 192.0.2.0/24 drop", network.firewall(self.cfg))

    def test_bad_addresses(self):
        for addr in ("192.0.2.0", "192.0.2.255", "192.0.2.8", "::1", "198.51.100.8", False):
            with self.assertRaises(ValueError):
                core.validate(dict(self.cfg, android_ip=addr))
        core.validate(dict(self.cfg, android_ip="192.0.2.17"))

    def test_ports(self):
        for port in (True, 0, 443, 5555, 8886, 8443, 65536):
            with self.assertRaises(ValueError):
                core.validate(dict(self.cfg, localsend_port=port))

    def test_prefs(self):
        data = '<map><string name="flutter.ls_alias">中文 &amp; Test</string><string name="flutter.ls_security_context">keep</string></map>'
        for port in (6680, 6681, 6680):
            data = manage_lan.prefs(data, port)
            xml = ET.fromstring(data)
            self.assertEqual(xml[0].text, "中文 & Test")
            self.assertEqual(xml[1].text, "keep")
            self.assertEqual(len(xml.findall("long")), 1)
            self.assertEqual(xml[2].attrib["value"], str(port))
        with self.assertRaises(ValueError):
            manage_lan.prefs("<map", 6680)
        self.assertIn('value="6680"', manage_lan.prefs("", 6680))

    def test_network_rollback(self):
        old = dict(self.cfg)
        with (
            patch.object(manage_lan, "active", return_value=True),
            patch.object(manage_lan, "read", return_value=old),
            patch.object(manage_lan, "service"),
            patch.object(manage_lan, "save") as save,
            patch.object(manage_lan, "ready", side_effect=RuntimeError),
        ):
            with self.assertRaises(RuntimeError):
                manage_lan.change(self.cfg, "network", "switch", ["macvlan", "192.0.2.18"])
            save.assert_called_with(old)
            self.assertEqual(save.call_count, 2)

    def test_migration(self):
        self.assertTrue(self.cfg["localsend"])
        self.assertEqual(self.cfg["android_ip"], "")
        for k in ("localsend", "android_ip", "localsend_port"):
            del self.cfg[k]
        with tempfile.TemporaryDirectory() as t:
            p = Path(t) / "old.json"
            p.write_text(json.dumps(self.cfg))
            c = core.read(p)
            self.assertFalse(c["localsend"])
            self.assertNotIn("rbox-network", runtime.targets(c))
            self.assertIn("rbox-sync-web", runtime.targets(c))

    def test_units(self):
        files = {}
        self.cfg.update(web_hash="$2b$12$" + "0" * 53, binder=["a", "b", "c"])
        with (
            patch.object(
                runtime, "put", side_effect=lambda p, d, *a: files.update({Path(p).name: d})
            ),
            patch.object(runtime, "service"),
        ):
            runtime.render(self.cfg)
        self.assertIn("8443/udp", files["compose.json"])
        self.assertIn("reverse_proxy 127.0.0.1:8886", files["rbox-sync-web.Caddyfile"])
        self.assertIn("bind 192.0.2.8", files["rbox-sync-web.Caddyfile"])
        self.assertIn("rbox-sync-web", files["rbox-cert.service"])
        self.assertIn("Restart=always", files["rbox-network.service"])
        self.assertEqual(len(main.MENU["main"]), 17)
