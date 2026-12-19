import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import adopt, legacy, main


class Adoption(unittest.TestCase):
    def test_menu_and_detach(self):
        self.assertEqual(len(legacy.TOP), 17)
        self.assertEqual(legacy.TOP[-1][1], "detach")
        self.assertNotIn("uninstall", str(legacy.TOP))
        self.assertNotIn("_repair", str(legacy.SUB))
        self.assertEqual((ROOT / "ADOPT_API").read_text().strip(), str(adopt.API))

    def test_guard_for_native_actions(self):
        with (
            patch.object(legacy, "config", return_value={}),
            patch.object(main, "provision") as provision,
        ):
            for cmd in ("_repair", "uninstall", "_up", "_down", "install"):
                with self.assertRaises(ValueError):
                    legacy.dispatch([cmd], None)
            provision.assert_not_called()

    def test_mode_conflict(self):
        with tempfile.TemporaryDirectory() as t:
            marker = Path(t) / "adopted.json"
            marker.write_text(json.dumps({"api": 1, "layout": "rdctl"}))
            conf = Path(t) / "settings.json"
            with (
                patch.object(adopt, "MARK", marker),
                patch.object(adopt, "CONF", conf),
                patch.object(adopt, "privileged"),
            ):
                adopt.check_marker()
                conf.touch()
                with self.assertRaises(ValueError):
                    adopt.check_marker()

    def test_check_does_not_deploy(self):
        deploy = MagicMock()
        with (
            patch.object(adopt, "MARK", MagicMock(exists=lambda: False)),
            patch.object(adopt.os.path, "lexists", return_value=False),
            patch.object(adopt, "layout", return_value=dict(ip="192.0.2.1")),
            patch.object(adopt, "archive") as back,
        ):
            adopt.install(["--check"], deploy)
            back.assert_not_called()
            deploy.assert_not_called()

    def test_idempotent(self):
        deploy = MagicMock()
        with (
            patch.object(adopt, "MARK", MagicMock(exists=lambda: True)),
            patch.object(adopt, "check_marker"),
            patch.object(adopt, "layout"),
        ):
            adopt.install(["--yes"], deploy)
            deploy.assert_not_called()

    def test_updates(self):
        self.assertGreater(adopt.version("v1.10.0"), adopt.version("v1.3.0"))
        for v in ("../main", "v1.2", "v1.3.0-rc", "https://example.com"):
            with self.assertRaises(ValueError):
                adopt.version(v)
        deploy = MagicMock()
        with (
            patch.object(adopt, "check_marker"),
            patch.object(adopt, "latest", return_value="v9.9.9"),
        ):
            adopt.upgrade(["--check"], deploy)
            with self.assertRaises(ValueError):
                adopt.upgrade(["v1.2.0"], deploy)
            deploy.assert_not_called()

    def test_proxy_warmup(self):
        response = MagicMock(status=502)
        response.getheader.return_value = ""
        with (
            patch.object(legacy.ssl, "create_default_context"),
            patch.object(legacy.http.client, "HTTPSConnection") as client,
        ):
            client.return_value.getresponse.return_value = response
            self.assertEqual(legacy.request({"ip": "192.0.2.10"}, 8886, ("lab", "test")), 503)
            client.return_value.close.assert_called_once()

    def test_only_known_layout(self):
        with (
            patch.object(adopt, "privileged", side_effect=ValueError("unsupported")),
            patch.object(adopt, "compose") as dc,
        ):
            with self.assertRaises(ValueError):
                adopt.layout()
            dc.assert_not_called()

    def test_original_mapping(self):
        with (
            patch.object(legacy, "running", return_value=False),
            patch.object(legacy.lan, "current_ip", return_value="192.0.2.25"),
            patch("builtins.print") as show,
        ):
            legacy.adb_info(dict(ip="192.0.2.10", adb_mode="lan"))
            self.assertIn("192.0.2.25:5555", str(show.call_args_list))
            self.assertIn("192.0.2.10:5555", str(show.call_args_list))
