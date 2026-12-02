# SPDX-License-Identifier: MIT
"""Run with python3 tests/test-macos.py on macOS."""

import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "macos/cc-doit.py"
spec = importlib.util.spec_from_file_location("cc_doit", SCRIPT)
cc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cc)


class MacOS(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.home = Path(directory.name)
        self.state = self.home / "isolated-state"
        self.env = dict(os.environ, HOME=str(self.home), CC_DOIT_STATE=str(self.state),
                        CC_DOIT_PROXY="http://127.0.0.1:7897", CC_DOIT_EXPECT_COUNTRY="JP")
        self.patches = patch.multiple(cc, HOME=self.home, STATE=self.state, CONFIG=self.state / "config.json")
        self.patches.start()
        self.addCleanup(self.patches.stop)

    def cli(self, *args):
        return subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, env=self.env)

    def test_proxy_detection_and_config(self):
        mac_proxy = "  HTTPSEnable : 1\n  HTTPSProxy : ::1\n  HTTPSPort : 8080\n"
        self.assertEqual(cc.system_proxy(mac_proxy), "http://[::1]:8080")
        self.assertEqual(cc.system_proxy(mac_proxy.replace("Enable : 1", "Enable : 0")), "")
        self.assertEqual(self.cli("setup", "save").returncode, 0)
        self.env.pop("CC_DOIT_PROXY")
        self.assertEqual(json.loads(self.cli("setup", "detect").stdout)["source"], "config.json")
        self.assertEqual(self.cli("setup", "clear").returncode, 0)
        self.env["CC_DOIT_PROXY"] = "http://someone:secret@localhost:7897"
        self.assertNotIn("secret", self.cli("setup", "detect").stdout)
        self.assertEqual(self.cli("setup", "save").returncode, 2)
        self.assertFalse(cc.CONFIG.exists())

    def test_browser_apply_and_rollback_preserve_other_preferences(self):
        path = cc.profile_path("chrome", "Profile 1")
        initial = {"webrtc": {"ip_handling_policy": "default", "udp_port_range": "12000-13000"}, "other": True}
        cc.write_json(path, initial)
        with patch.object(cc, "run", return_value=subprocess.CompletedProcess([], 1)):
            self.assertEqual(cc.browser_policy("chrome", "Profile 1", "apply"), "applied")
            self.assertEqual(cc.browser_policy("chrome", "Profile 1", "apply"), "already-applied")
            updated = cc.read_json(path)
            self.assertEqual(updated["webrtc"]["ip_handling_policy"], cc.POLICY)
            updated["other"] = False
            cc.write_json(path, updated)
            self.assertEqual(cc.browser_policy("chrome", "Profile 1", "rollback"), "rolled-back")
        initial["other"] = False
        self.assertEqual(cc.read_json(path), initial)

    def test_browser_refuses_running_browser_and_invalid_profile(self):
        path = cc.profile_path("edge", "Default")
        cc.write_json(path, {"other": True})
        with patch.object(cc, "run", return_value=subprocess.CompletedProcess([], 0)):
            with self.assertRaises(ValueError):
                cc.browser_policy("edge", "Default", "apply")
        self.assertEqual(cc.read_json(path), {"other": True})
        self.assertFalse(self.state.exists())
        with self.assertRaises(ValueError):
            cc.browser_policy("edge", "../Default", "apply")

    def test_browser_can_restore_absent_policy(self):
        path = cc.profile_path("edge", "Default")
        cc.write_json(path, {})
        with patch.object(cc, "run", return_value=subprocess.CompletedProcess([], 1)):
            cc.browser_policy("edge", "Default", "apply")
            cc.browser_policy("edge", "Default", "rollback")
        self.assertEqual(cc.read_json(path), {})

    def test_browser_preserves_external_policy_change(self):
        path = cc.profile_path("edge", "Default")
        cc.write_json(path, {})
        with patch.object(cc, "run", return_value=subprocess.CompletedProcess([], 1)):
            cc.browser_policy("edge", "Default", "apply")
            edited = {"webrtc": {"ip_handling_policy": "default_public_interface_only"}}
            cc.write_json(path, edited)
            for action in ("apply", "rollback"):
                with self.assertRaises(ValueError):
                    cc.browser_policy("edge", "Default", action)
        self.assertEqual(cc.read_json(path), edited)
        self.assertTrue((self.state / "edge-Default-webrtc.json").is_file())

    def test_verify_distinguishes_probe_success_failure_and_skip(self):
        with patch.multiple(cc, auth_status=lambda: "logged-in", desktop=lambda: None,
                            routing=lambda action: {"configured": True, "runtime": "active", "outbound": "proxy"}, firewall=lambda action: "not-installed", direct_check=lambda proxy: "same-exit",
                            settings=lambda: ("http://localhost:7897", "test", "JP")):
            self.assertEqual(cc.snapshot(False, True)["overall"], "WARN")
            with patch.object(cc, "probe", return_value=("401", "192.0.2.1", "JP")):
                self.assertEqual(cc.snapshot(True, True)["overall"], "PASS")
            with patch.object(cc, "probe", return_value=("401", "192.0.2.1", "US")):
                self.assertEqual(cc.snapshot(True, True)["overall"], "FAIL")
            with patch.object(cc, "probe", return_value=("403", "", "")):
                self.assertEqual(cc.snapshot(True, True)["overall"], "FAIL")

    def test_verify_secondary_profile_and_outbound(self):
        path = cc.profile_path("chrome", "Profile 1")
        cc.write_json(path, {"webrtc": {"ip_handling_policy": "default"}})
        route = {"configured": True, "runtime": "active", "outbound": "proxy"}
        with patch.multiple(cc, auth_status=lambda: "logged-in", desktop=lambda: None,
                            routing=lambda _: route, firewall=lambda _: "not-installed",
                            probe=lambda _: ("401", "", ""), direct_check=lambda _: "same-exit",
                            settings=lambda: ("http://localhost:1234", "test", "")):
            report = cc.snapshot(True, True)
            self.assertEqual(report["browser_preferences"]["chrome/Profile 1"], "default")
            self.assertEqual(report["overall"], "WARN")
            cc.write_json(path, {"webrtc": {"ip_handling_policy": cc.POLICY}})
            self.assertEqual(cc.snapshot(True, True)["overall"], "PASS")
            for outbound in ("direct", "unknown"):
                route["outbound"] = outbound
                self.assertEqual(cc.snapshot(True, True)["overall"], "WARN")

    def test_selected_outbound(self):
        nodes = {"a": {"type": "Selector", "now": "b"}, "b": {"type": "Fallback", "now": "leaf"}}
        for leaf, expected in (({"type": "Direct"}, "direct"), ({"type": "Shadowsocks"}, "proxy"),
                               ({"type": "Selector", "now": "a"}, "unknown"), ({}, "unknown")):
            nodes["leaf"] = leaf
            self.assertEqual(cc.selected_outbound(nodes, "a"), expected)

    def test_weekly_proxy_and_country(self):
        agent = self.home / "agent.plist"
        def launch(*args):
            loaded_query = args[1] == "print" and args[-1].endswith(cc.LABEL)
            return subprocess.CompletedProcess(args, int(loaded_query))
        with patch.object(cc, "AGENT", agent), patch.object(cc, "run", side_effect=launch), patch.dict(os.environ, self.env):
            cc.schedule("install", True)
            env = cc.plistlib.loads(agent.read_bytes())["EnvironmentVariables"]
            self.assertEqual(env["CC_DOIT_EXPECT_COUNTRY"], "JP")
            self.assertEqual(env["CC_DOIT_PROXY"], self.env["CC_DOIT_PROXY"])
            agent.unlink()
            os.environ["CC_DOIT_PROXY"] = "http://user:secret@localhost:1234"
            with self.assertRaisesRegex(ValueError, "credentials"):
                cc.schedule("install", True)
            self.assertFalse(agent.exists())

    def test_verge_profile_lifecycle_and_conflict(self):
        root = self.home / "Library/Application Support/io.github.clash-verge-rev.clash-verge-rev"
        (root / "profiles").mkdir(parents=True)
        index = {"current": "sub", "items": [{"uid": "sub", "option": {"rules": "r"}},
                                              {"uid": "r", "type": "rules", "file": "r.yaml"}]}
        (root / "profiles.yaml").write_text(json.dumps(index))
        (root / "clash-verge.yaml").write_text('{"proxy-groups":[{"name":"Test"}]}')
        path = root / "profiles/r.yaml"
        original = "# user comment\nprepend: []\nappend: []\n"
        path.write_text(original)
        self.assertEqual(self.cli("routing", "apply", "--group", "missing").returncode, 2)
        for _ in range(2):
            self.assertEqual(self.cli("routing", "apply", "--group", "Test").returncode, 0)
        applied = path.read_text()
        self.assertEqual(applied.count("DOMAIN-SUFFIX"), 4)
        self.assertTrue(json.loads(self.cli("routing", "status").stdout)["configured"])
        path.write_text(applied + "# concurrent user edit\n")
        self.assertEqual(self.cli("routing", "rollback").returncode, 2)
        path.write_text(applied)
        self.assertEqual(self.cli("routing", "rollback").returncode, 0)
        self.assertEqual(path.read_text(), original)

    def test_standalone_mihomo_without_verge(self):
        report = json.loads(self.cli("routing", "status").stdout)
        self.assertEqual(report["backend"], "unmanaged")
        config = self.home / "my router.yaml"
        original = "proxy-groups: [{name: Office}]\nproxies: [{username: on}] # keep\nrules:\n  - MATCH,DIRECT\n"
        config.write_text(original)
        config.chmod(0o640)
        self.env["CC_DOIT_MIHOMO_CONFIG"] = str(config)
        self.assertEqual(self.cli("routing", "apply", "--group", "Office").returncode, 0)
        self.assertEqual(config.stat().st_mode & 0o777, 0o640)
        self.assertIn("proxies: [{username: on}] # keep", config.read_text())
        report = json.loads(self.cli("routing", "status").stdout)
        self.assertEqual(report["backend"], "mihomo")
        self.assertTrue(report["configured"])
        del self.env["CC_DOIT_MIHOMO_CONFIG"]
        self.assertEqual(self.cli("routing", "rollback").returncode, 0)
        self.assertEqual(config.read_text(), original)
        self.assertEqual(config.stat().st_mode & 0o777, 0o640)

    def test_relocated_desktop(self):
        bundle = self.home / "Custom Apps/Assistant.app"
        contents = bundle / "Contents"
        contents.mkdir(parents=True)
        (contents / "Info.plist").write_bytes(cc.plistlib.dumps({
            "CFBundleIdentifier": "com.anthropic.claudefordesktop", "CFBundleShortVersionString": "test"}))
        self.env["CC_DOIT_DESKTOP_APP"] = str(bundle)
        self.assertEqual(json.loads(self.cli("desktop").stdout)["claude_desktop"]["version"], "test")

    def test_rollback_continues_after_failure(self):
        with patch.object(cc, "firewall", side_effect=ValueError("test")), patch.object(cc, "schedule"), \
                patch.object(cc, "routing") as route:
            result = cc.rollback_all()
        self.assertEqual(result["overall"], "FAIL")
        route.assert_called_once_with("rollback")

    def test_install_and_route_exit_code(self):
        destination = self.home / ".dsh/skills/cc-doit"
        self.assertEqual(self.cli("install").returncode, 0)
        self.assertTrue((destination / "macos/cc-doit.py").exists())
        self.assertEqual(self.cli("install").returncode, 2)
        self.assertEqual(self.cli("install", "--force").returncode, 0)
        binary = self.home / "claude"
        binary.write_text('#!/bin/sh\nprintf "%s|%s|%s" "$HTTPS_PROXY" "$NO_PROXY" "$1"\nexit 7\n')
        binary.chmod(0o700)
        self.env["PATH"] = f"{self.home}:{os.defpath}"
        self.env["NO_PROXY"] = "*"
        route = self.cli("route", "--", "--version")
        self.assertEqual(route.returncode, 7)
        self.assertEqual(route.stdout, "http://127.0.0.1:7897||--version")


if __name__ == "__main__":
    unittest.main()
