import hashlib
import json
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import build, core, main


class Components(unittest.TestCase):
    def setUp(self):
        self.cfg = core.defaults("192.0.2.8", "192.0.2.0/24")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)

    def test_default_and_upgrade(self):
        for key in ("mixplorer", "nexus"):
            self.assertIs(self.cfg.pop(key), True)
        path = self.folder / "old.json"
        path.write_text(json.dumps(self.cfg))
        migrated = core.read(path)
        self.assertTrue(migrated["mixplorer"] and migrated["nexus"])
        migrated.update(mixplorer=False, nexus=False)
        path.write_text(json.dumps(migrated))
        self.assertEqual(migrated, core.read(path))

    def test_nexus_and_custom_file(self):
        self.cfg["home"] = str(self.folder)
        dest = self.folder / "nexus.xml"
        build.prepare_nexus(dict(self.cfg, nexus=False))
        self.assertFalse(dest.exists())
        build.prepare_nexus(self.cfg)
        expected = hashlib.sha256(dest.read_bytes()).hexdigest()
        self.assertEqual(expected, "596c04efc3cb7cff5902b6136efdf035a7d7e452a3da6ae9b91a4e3fb6437f55")
        self.assertEqual(ET.parse(dest).getroot().tag, "config")
        dest.write_bytes(b"<config/>")
        build.prepare_nexus(self.cfg)
        self.assertEqual(dest.read_bytes(), b"<config/>")

    def test_existing_app_is_untouched(self):
        with (
            patch.object(main, "android", return_value="package:/data/app/base.apk"),
            patch.object(main, "download") as get,
            patch.object(main, "apk") as install,
        ):
            main.ensure_mixplorer(self.cfg)
            get.assert_not_called()
            install.assert_not_called()

    def test_mixplorer_install_and_check(self):
        with (
            patch.object(main, "android", side_effect=["", "package:/data/app/base.apk"]),
            patch.object(main, "download", return_value="MiXplorer.apk") as get,
            patch.object(main, "run") as verify,
            patch.object(main, "apk") as install,
        ):
            main.ensure_mixplorer(self.cfg)
            get.assert_called_once_with(self.cfg, "MiXplorer.apk")
            verify.assert_called_once_with("apksigner", "verify", "MiXplorer.apk", capture=True)
            install.assert_called_once_with(self.cfg, "MiXplorer.apk")

    def test_missing_package_after_install(self):
        with (
            patch.object(main, "android", return_value=""),
            patch.object(main, "download"),
            patch.object(main, "run"),
            patch.object(main, "apk"),
        ):
            with self.assertRaisesRegex(ValueError, "com.mixplorer"):
                main.ensure_mixplorer(self.cfg)

    def test_disabled_app_is_skipped(self):
        cfg = dict(self.cfg, mixplorer=False, web=False, sync=False, localsend=False)
        with (
            patch.multiple(
                main,
                **{
                    k: lambda *_: None
                    for k in (
                        "init_storage",
                        "modules",
                        "save",
                        "render",
                        "build_android",
                        "enable",
                        "start",
                    )
                },
            ),
            patch.object(main, "doctor", return_value=[]),
            patch.object(main, "ensure_mixplorer") as action,
        ):
            main.provision(cfg)
            action.assert_not_called()
            main.provision(dict(cfg, mixplorer=True))
            action.assert_called_once()
