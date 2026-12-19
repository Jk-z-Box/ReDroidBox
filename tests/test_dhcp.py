import json, os, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import core, lease, manage_lan as lan, network, main, runtime


class DHCP(unittest.TestCase):
    def setUp(self):
        self.c = core.defaults("192.0.2.8", "192.0.2.0/24")
        self.c["android_ip"] = "dhcp"
        self.ack = dict(
            ip="192.0.2.33",
            subnet="255.255.255.0",
            serverid="192.0.2.2",
            router="192.0.2.1",
            dns="192.0.2.1 192.0.2.1",
            received=10,
            lease="7200",
        )

    def parse(self, **kw):
        return lease.parse(dict(self.ack, **kw), self.c["ip"], "172.18.0.4", self.c["lan"])

    def test_lease(self):
        data = self.parse()
        self.assertEqual(data["expires"], 7210)
        self.assertEqual(data["dns"], ["192.0.2.1"])
        self.assertNotEqual(data["server"], data["gateway"])

    def test_invalid_lease(self):
        for k, v in (
            ("ip", "192.0.2.8"),
            ("ip", "192.0.2.255"),
            ("ip", "192.0.2.1"),
            ("ip", "198.51.100.1"),
            ("router", ""),
            ("router", "192.0.2.8"),
            ("subnet", "255.255.0.0"),
            ("dns", "bad"),
            ("lease", "-5"),
        ):
            with self.subTest(k=k, v=v), self.assertRaises(ValueError):
                self.parse(**{k: v})

    def test_validation(self):
        core.validate(self.c)
        for mac in (
            "01:aa:bb:cc:dd:ee",
            "ff:ff:ff:ff:ff:ff",
            "00:00:00:00:00:00",
            "::",
            "example",
            None,
        ):
            with self.assertRaises(ValueError):
                core.validate(dict(self.c, android_mac=mac))
        for name in ("-bad", "bad-", "a b", "a" * 64, "a\n"):
            with self.assertRaises(ValueError):
                core.validate(dict(self.c, android_hostname=name))

    def test_saved_mac(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "settings.json"
            del self.c["android_mac"]
            del self.c["android_hostname"]
            path.write_text(json.dumps(self.c))
            upgraded = core.read(path)
            self.assertTrue(upgraded["android_mac"].startswith("02:"))
            path.write_text(json.dumps(upgraded))
            self.assertEqual(upgraded, core.read(path))

    def test_client(self):
        cmd = lease.command(self.c)
        self.assertIn("rdlan", cmd)
        self.assertIn("hostname:ReDroidBox", cmd)
        self.assertNotIn("-q", cmd)
        self.assertNotIn("-r", cmd)
        self.assertTrue(os.access(cmd[cmd.index("-s") + 1], os.X_OK))
        self.assertIn("rbox-network", runtime.targets(dict(self.c, localsend=False)))

    def test_dynamic_adb(self):
        with (
            patch.object(lan, "state", return_value="macvlan 192.0.2.33"),
            patch.object(network, "identify", return_value=("99", "172.18.0.4")),
            patch.object(network, "ns", return_value="") as query,
        ):
            main.direct_adb(self.c)
            self.assertIn("192.0.2.33", query.call_args.args)
            self.assertNotIn("dhcp", query.call_args.args)

    def test_idle_is_normal(self):
        c = dict(self.c, android_ip="")
        with (
            patch.object(network, "identify", return_value=("99", "172.18.0.4")),
            patch.object(lan, "android", side_effect=["package:base.apk", ""]) as calls,
        ):
            self.assertTrue(lan.check(c))
            self.assertFalse(any("start" in call.args for call in calls.call_args_list))

    def test_disable_only_boot_receiver(self):
        with (
            patch.object(network, "identify", return_value=("99", "172.18.0.4")),
            patch.object(
                lan, "android", side_effect=[lan.RECEIVER, "disabled", lan.prefs("", 6680)]
            ) as app,
        ):
            lan.configure_app(self.c)
            app.assert_any_call("pm", "disable", "--user", "0", lan.APP + "/" + lan.RECEIVER)
            self.assertFalse(any("start" in call.args for call in app.call_args_list))

    def test_manual_renew(self):
        with (
            patch.object(lan, "active", return_value=True),
            patch.object(lan, "report"),
            patch.object(lan, "link_info", side_effect=[dict(received=1), dict(received=2)]),
            patch.object(lan, "service") as ctl,
        ):
            lan.change(self.c, "network", "renew", [])
            ctl.assert_called_once_with("kill", "--kill-whom=main", "--signal=USR1", "rbox-network")

    def test_expired(self):
        with (
            patch.object(network, "identify", return_value=("99", "172.18.0.4")),
            patch.object(lan, "current_ip", return_value="192.0.2.33"),
            patch.object(network, "owned", return_value=True),
            patch.object(network, "ns", side_effect=["192.0.2.33/24", self.c["android_mac"]]),
            patch.object(
                lan, "link_info", return_value=dict(ip="192.0.2.33", expires=time.monotonic() - 1)
            ),
        ):
            with self.assertRaisesRegex(ValueError, "DHCP"):
                lan.check(self.c)
