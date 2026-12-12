#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Policy checks that do not need a container."""
import importlib.util
import pathlib
import re
import tempfile
import types
import unittest
import zipfile

_PATH = pathlib.Path(__file__).resolve().parents[1] / "tools" / "cella.py"
_spec = importlib.util.spec_from_file_location("cella_policy", _PATH)
cella = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(cella)



def pulse_packet(payload):
    return cella.PA_DESCRIPTOR.pack(len(payload), cella.PA_CONTROL_CHANNEL, 0, 0, 0) + payload


def pulse_auth(version, tag=1):
    return pulse_packet(cella._pulse_u32(cella.PA_COMMAND_AUTH) + cella._pulse_u32(tag)
                        + cella._pulse_u32(version) + cella._pulse_arbitrary(bytes(range(256))))


def pulse_client_name(props, tag=2):
    return pulse_packet(cella._pulse_u32(cella.PA_COMMAND_SET_CLIENT_NAME) + cella._pulse_u32(tag)
                        + cella._pulse_proplist(props))


def load_audio_manager():
    """services/audio_manager.py on its own, its `tools.cella` being the copy loaded above."""
    import sys
    tools = types.ModuleType("tools")
    tools.cella = cella
    saved = {name: sys.modules.get(name) for name in ("tools", "tools.cella")}
    sys.modules.update({"tools": tools, "tools.cella": cella})
    try:
        path = _PATH.parent / "services" / "audio_manager.py"
        spec = importlib.util.spec_from_file_location("cella_audio_manager", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


class PolicyTest(unittest.TestCase):
    def test_vendor_defaults(self):
        self.assertEqual(cella.vendor_for_arch("x86_64"), "MAINLINE")
        self.assertEqual(cella.vendor_for_arch("x86"), "MAINLINE")
        self.assertEqual(cella.vendor_for_arch("arm64"), "HALIUM_13")
        self.assertEqual(cella.vendor_for_arch("arm64_only"), "HALIUM_13")
        self.assertEqual(cella.vendor_for_arch("arm"), "HALIUM_13")

    def test_vendor_override(self):
        self.assertEqual(cella.vendor_for_arch("x86_64", "HALIUM_13"), "HALIUM_13")
        self.assertEqual(cella.vendor_for_arch("arm64", "MAINLINE"), "MAINLINE")

    def test_package_names(self):
        self.assertTrue(cella.valid_package("com.example.app"))
        self.assertTrue(cella.valid_package("org.lineageos.jelly"))
        self.assertFalse(cella.valid_package(""))
        self.assertFalse(cella.valid_package("com.example.app;reboot"))
        self.assertFalse(cella.valid_package("not a package"))
        self.assertFalse(cella.valid_package(".com.example"))

    def test_shell_packages_are_valid(self):
        for package in cella.SHELL_PACKAGES:
            self.assertTrue(cella.valid_package(package))

    def test_boot_props_hide_the_shell(self):
        text = "\n".join(cella.BOOT_PROPS)
        self.assertIn("persist.waydroid.multi_windows=true", text)
        self.assertIn("debug.sf.nobootanimation=1", text)

    def test_sailfish_boot_props(self):
        self.assertEqual(cella.boot_props(False), cella.BOOT_PROPS)
        props = cella.boot_props(True)
        self.assertIn("persist.waydroid.multi_windows=false", props)
        self.assertNotIn("persist.waydroid.multi_windows=true", props)
        self.assertIn("persist.waydroid.no_background_subsurface=true", props)
        self.assertIn("debug.sf.nobootanimation=1", props)
        self.assertTrue(cella.is_sailfish(__file__))
        self.assertFalse(cella.multi_windows(__file__))
        self.assertTrue(cella.multi_windows("/nonexistent/sailfish-release"))

    def test_adb_follows_auto_adb(self):
        self.assertEqual(cella.unlock_settings(True), [(cella.SETTINGS_GLOBAL, "adb_enabled", "1")])
        self.assertEqual(cella.unlock_settings(False), [(cella.SETTINGS_GLOBAL, "adb_enabled", "0")])

    def test_rotation_follows_the_orientation_lock(self):
        system = cella.SETTINGS_SYSTEM
        self.assertEqual(cella.rotation_settings("dynamic"), [(system, "accelerometer_rotation", "1")])
        self.assertEqual(cella.rotation_settings("something-new"), [(system, "accelerometer_rotation", "1")])
        self.assertEqual(cella.rotation_settings("portrait"),
                         [(system, "accelerometer_rotation", "0"), (system, "user_rotation", "0")])
        self.assertEqual(cella.rotation_settings("landscape"),
                         [(system, "accelerometer_rotation", "0"), (system, "user_rotation", "1")])
        self.assertEqual(cella.rotation_settings("portrait-inverted")[1], (system, "user_rotation", "2"))
        self.assertEqual(cella.rotation_settings("landscape-inverted")[1], (system, "user_rotation", "3"))

    def test_orientation_lock(self):
        read = lambda value: (lambda key: value if key == cella.ORIENTATION_LOCK_KEY else "")
        self.assertEqual(cella.orientation_lock(read("")), "dynamic")
        self.assertEqual(cella.orientation_lock(read("'landscape'\n")), "landscape")
        self.assertEqual(cella.orientation_lock(read("''")), "dynamic")
        self.assertEqual(cella.orientation_lock(read("true")), "dynamic")

    def test_dconf_change_covers(self):
        key = "/lipstick/orientationLock"
        self.assertTrue(cella.dconf_change_covers(key, "/lipstick/orientationLock", [""]))
        self.assertTrue(cella.dconf_change_covers(key, "/lipstick/", ["orientationLock", "other"]))
        self.assertTrue(cella.dconf_change_covers(key, "/lipstick/", [""]))
        self.assertTrue(cella.dconf_change_covers(key, "/", ["lipstick/"]))
        self.assertTrue(cella.dconf_change_covers(key, "/lipstick/orientationLock", []))
        self.assertFalse(cella.dconf_change_covers(key, "/lipstick/", ["orientationLockOld"]))
        self.assertFalse(cella.dconf_change_covers(key, "/apps/cella/", ["notifications"]))
        self.assertFalse(cella.dconf_change_covers(key, "/lipstick/orientationLock2", [""]))

    def test_keyboard_content_type(self):
        self.assertEqual(cella.keyboard_content_type(0), cella.CONTENT_FREE_TEXT)
        self.assertEqual(cella.keyboard_content_type(cella.IMH_NO_AUTO_UPPERCASE), cella.CONTENT_FREE_TEXT)
        self.assertEqual(cella.keyboard_content_type(cella.IMH_DIGITS_ONLY | 0x44), cella.CONTENT_NUMBER)
        self.assertEqual(cella.keyboard_content_type(cella.IMH_FORMATTED_NUMBERS_ONLY), cella.CONTENT_NUMBER)
        self.assertEqual(cella.keyboard_content_type(cella.IMH_DIALABLE_CHARACTERS_ONLY), cella.CONTENT_PHONE_NUMBER)
        self.assertEqual(cella.keyboard_content_type(cella.IMH_EMAIL_CHARACTERS_ONLY | 0x4), cella.CONTENT_EMAIL)
        self.assertEqual(cella.keyboard_content_type(cella.IMH_URL_CHARACTERS_ONLY), cella.CONTENT_URL)

    def test_keyboard_widget_info(self):
        info = cella.keyboard_widget_info(cella.IMH_HIDDEN_TEXT | cella.IMH_NO_PREDICTIVE_TEXT
                                          | cella.IMH_NO_AUTO_UPPERCASE, 2, "", 0, 0)
        self.assertTrue(info["focusState"])
        self.assertTrue(info["hiddenText"])
        self.assertFalse(info["predictionEnabled"])
        self.assertFalse(info["autocapitalizationEnabled"])
        self.assertFalse(info["hasSelection"])
        self.assertEqual(info["enterKeyType"], 2)
        info = cella.keyboard_widget_info(0, 0, "Hello world", 11, 6)
        self.assertEqual((info["surroundingText"], info["cursorPosition"], info["anchorPosition"]),
                         ("Hello world", 11, 6))
        self.assertTrue(info["hasSelection"])
        self.assertTrue(info["predictionEnabled"])
        self.assertTrue(info["autocapitalizationEnabled"])
        self.assertEqual(info["contentType"], cella.CONTENT_FREE_TEXT)

    def test_keyboard_angle(self):
        self.assertEqual([cella.keyboard_angle(r) for r in range(4)], [0, 90, 180, 270])

    def test_bundled_ime(self):
        for package, ime in cella.BUNDLED_IMES.items():
            self.assertIn(package, cella.BUNDLED_APPS)
            self.assertTrue(ime.startswith(package + "/"))

    def test_pulse_host_socket(self):
        session = {"xdg_runtime_dir": "/run/user/100000", "pulse_runtime_path": "/run/user/100000/pulse"}
        self.assertEqual(cella.pulse_host_socket(session), "/run/user/100000/pulse/native")
        session["pulse_bridge"] = "true"
        self.assertEqual(cella.pulse_host_socket(session), "/run/user/100000/cella/pulse")

    def test_pulse_next_packet(self):
        packet = pulse_packet(b"Labcd")
        self.assertEqual(cella.pulse_next_packet(packet[:7]), (None, packet[:7]))
        self.assertEqual(cella.pulse_next_packet(packet[:-1]), (None, packet[:-1]))
        self.assertEqual(cella.pulse_next_packet(packet + b"xy"), (packet, b"xy"))
        with self.assertRaises(ValueError):
            cella.pulse_next_packet(cella.PA_DESCRIPTOR.pack(cella.PA_FRAME_SIZE_MAX + 1, 0, 0, 0, 0))

    def test_pulse_handshake(self):
        identity = cella.pulse_bridge_identity(4321, "defaultuser")
        handshake = cella.PulseHandshake(identity)
        auth = pulse_auth(35 | cella.PA_PROTOCOL_FLAG_SHM | cella.PA_PROTOCOL_FLAG_MEMFD)
        out = handshake.rewrite(auth)
        self.assertEqual(len(out), len(auth))
        tags = cella._PulseTags(out[cella.PA_DESCRIPTOR.size:])
        self.assertEqual((tags.u32(), tags.u32(), tags.u32()), (cella.PA_COMMAND_AUTH, 1, 35))
        self.assertEqual(tags.arbitrary(256), bytes(range(256)))
        self.assertFalse(handshake.done)
        out = handshake.rewrite(pulse_client_name([("application.name", b"Waydroid\0"),
                                                   ("application.process.id", b"248\0"),
                                                   ("application.process.binary", b"hal\0")]))
        self.assertTrue(handshake.done)
        self.assertEqual(cella.PA_DESCRIPTOR.unpack_from(out)[0], len(out) - cella.PA_DESCRIPTOR.size)
        tags = cella._PulseTags(out[cella.PA_DESCRIPTOR.size:])
        self.assertEqual((tags.u32(), tags.u32()), (cella.PA_COMMAND_SET_CLIENT_NAME, 2))
        props = dict(tags.proplist())
        tags.end()
        self.assertEqual(props, {"application.name": b"Waydroid\0",
                                 "application.process.id": b"4321\0",
                                 "application.process.user": b"defaultuser\0",
                                 "application.process.binary": b"cella\0"})

    def test_pulse_handshake_refuses(self):
        identity = cella.pulse_bridge_identity(1, "u")
        broken = (pulse_client_name([]),                                   # not AUTH first
                  pulse_auth(12),                                          # no properties yet
                  pulse_auth(35)[:-1],                                     # cookie cut short
                  cella.PA_DESCRIPTOR.pack(5, 7, 0, 0, 0) + b"L\0\0\0\x08")  # not a control packet
        for packet in broken:
            with self.assertRaises(ValueError):
                cella.PulseHandshake(identity).rewrite(packet)
        handshake = cella.PulseHandshake(identity)
        handshake.rewrite(pulse_auth(35))
        with self.assertRaises(ValueError):  # AUTH again
            handshake.rewrite(pulse_auth(35))
        handshake = cella.PulseHandshake(identity)
        handshake.rewrite(pulse_auth(35))
        with self.assertRaises(ValueError):  # a key without its value
            handshake.rewrite(pulse_packet(b"L\0\0\0\x09L\0\0\0\x02Ptkey\0N"))

    def test_pulse_bridge_passes_through(self):
        import os
        import socket
        import threading
        audio_manager = load_audio_manager()
        identity = cella.pulse_bridge_identity(4321, "defaultuser")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "native")
            pulse = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            pulse.bind(path)
            pulse.listen(1)
            got = {}

            def fake_pulse():
                conn, _ = pulse.accept()
                buf = b""
                while len(buf) < 4096 and not buf.endswith(b"after"):
                    data = conn.recv(4096)
                    if not data:
                        break
                    buf += data
                got["up"] = buf
                conn.sendall(b"reply")
                conn.close()

            server = threading.Thread(target=fake_pulse)
            server.start()
            android, bridge_end = socket.socketpair()
            bridge = threading.Thread(target=audio_manager._bridge,
                                      args=(bridge_end, path, identity, 248))
            bridge.start()
            auth, name = pulse_auth(35 | cella.PA_PROTOCOL_FLAG_SHM), pulse_client_name([])
            android.sendall(auth[:10])
            android.sendall(auth[10:] + name + b"after")
            down = b""
            while True:
                data = android.recv(4096)
                if not data:
                    break
                down += data
            server.join(5)
            bridge.join(5)
            android.close()
            pulse.close()
        handshake = cella.PulseHandshake(identity)
        expected = handshake.rewrite(auth) + handshake.rewrite(name) + b"after"
        self.assertEqual(got["up"], expected)
        self.assertEqual(down, b"reply")
        self.assertFalse(bridge.is_alive())

    def test_bundled_apps(self):
        for package, apk in cella.BUNDLED_APPS.items():
            self.assertTrue(cella.valid_package(package))
            self.assertTrue(apk.endswith(".apk"))
        for package, service in cella.BUNDLED_SERVICES.items():
            self.assertIn(package, cella.BUNDLED_APPS)
            self.assertTrue(service.startswith(package + "/"))

    def test_with_service(self):
        s = "dev.local.oneback/dev.local.oneback.BackService"
        self.assertEqual(cella.with_service(None, s), s)
        self.assertEqual(cella.with_service("null", s), s)
        self.assertEqual(cella.with_service("", s), s)
        self.assertEqual(cella.with_service("a/.A", s), "a/.A:" + s)
        self.assertEqual(cella.with_service("a/.A:" + s, s), "a/.A:" + s)

    def test_desktop_entry_keys(self):
        self.assertEqual(cella.desktop_entry_keys("org.example.app", sailfish=False), [])
        keys = cella.desktop_entry_keys("org.example.app", sailfish=True)
        self.assertIn(("Desktop Entry", "X-apkd-packageName", "waydroid.org.example.app"), keys)
        self.assertIn(("X-Sailjail", "Sandboxing", "Disabled"), keys)

    def test_watch_waits_for_start_then_stops(self):
        seen, misses, action = cella.watch_tick(False, 0, 2, False)
        self.assertEqual((seen, misses, action), (False, 0, "wait"))
        seen, misses, action = cella.watch_tick(False, 0, 20, False)
        self.assertEqual(action, "stop")

    def test_watch_ignores_one_miss_after_start(self):
        seen, misses, action = cella.watch_tick(True, 0, 30, False)
        self.assertEqual((seen, action), (True, "wait"))
        self.assertEqual(misses, 1)
        seen, misses, action = cella.watch_tick(True, 1, 32, False)
        self.assertEqual(action, "stop")

    def test_watch_resets_when_the_process_returns(self):
        seen, misses, action = cella.watch_tick(True, 1, 32, True)
        self.assertEqual((seen, misses, action), (True, 0, "wait"))

    def test_session_unit_is_a_static_unit_name(self):
        # Settings and cella-boot.service start the same unit by this name (sfos/systemd).
        unit = pathlib.Path(__file__).resolve().parents[1] / "sfos" / "systemd" / cella.SESSION_UNIT
        self.assertTrue(unit.is_file())
        self.assertIn("ExecStart=/usr/bin/cella session\n", unit.read_text())

    def test_parse_gvariant(self):
        self.assertIsNone(cella.parse_gvariant(""))
        self.assertIs(cella.parse_gvariant("true\n"), True)
        self.assertIs(cella.parse_gvariant("false"), False)
        self.assertEqual(cella.parse_gvariant("120"), 120)
        self.assertEqual(cella.parse_gvariant("int64 -1"), -1)
        self.assertEqual(cella.parse_gvariant("600.0"), 600.0)
        self.assertEqual(cella.parse_gvariant("'text'"), "text")

    def test_read_setting_defaults_and_types(self):
        def reader(value):
            return lambda key: value
        self.assertEqual(cella.read_setting("keep_running", reader("")), cella.IDLE_SECONDS)
        self.assertEqual(cella.read_setting("keep_running", reader("1800.0")), 1800)
        self.assertEqual(cella.read_setting("keep_running", reader("-1")), -1)
        # A value of the wrong type is the default, not a crash.
        self.assertEqual(cella.read_setting("keep_running", reader("true")), cella.IDLE_SECONDS)
        self.assertIs(cella.read_setting("notifications", reader("")), True)
        self.assertIs(cella.read_setting("notifications", reader("false")), False)
        self.assertIs(cella.read_setting("start_at_boot", reader("1")), False)
        keys = []
        cella.read_setting("start_at_boot", lambda key: keys.append(key) or "")
        self.assertEqual(keys, ["/apps/cella/start_at_boot"])

    def test_forward_notifications_prop(self):
        self.assertEqual(cella.forward_notifications_prop(lambda key: ""), "true")
        self.assertEqual(cella.forward_notifications_prop(lambda key: "false"), "false")

    def test_idle_seconds(self):
        self.assertEqual(cella.idle_seconds(120, False), 120)
        self.assertEqual(cella.idle_seconds(0, False), 0)
        self.assertIsNone(cella.idle_seconds(-1, False))
        # Started at login: Android stays until the user stops it.
        self.assertIsNone(cella.idle_seconds(120, True))

    def test_settings_page_keys_match_the_session(self):
        page = (pathlib.Path(__file__).resolve().parents[1] / "sfos" / "settings" / "pages"
                / "cella.qml").read_text()
        for name, default in cella.SETTING_DEFAULTS.items():
            expected = str(default).lower() if isinstance(default, bool) else str(default)
            pattern = r'key: "{}"\s+defaultValue: {}\n'.format(re.escape(cella.SETTINGS_PATH + name),
                                                               re.escape(expected))
            self.assertRegex(page, pattern)

    def test_android_info(self):
        prop = ("# begin\nro.build.version.sdk=37\nro.build.version.release=17\n"
                "ro.build.version.release_or_codename=17\nro.build.version.security_patch=2026-12-01\n")
        self.assertEqual(cella.android_info(prop),
                         {"release": "17", "sdk": "37", "security_patch": "2026-12-01"})
        self.assertEqual(cella.android_info("ro.build.version.release=13\n")["release"], "13")
        self.assertEqual(cella.android_info("")["sdk"], "")

    def test_store_release_from_release_notes(self):
        notes = ("### Downloads\n- [AuroraStore-4.8.5.apk](/uploads/" + "a" * 32 + "/AuroraStore-4.8.5.apk)\n"
                 "- [AuroraStore-preload-4.8.5.apk](/uploads/" + "b" * 32
                 + "/AuroraStore-preload-4.8.5.apk)\n")
        releases = [{"tag_name": "4.9.0", "upcoming_release": True,
                     "description": notes.replace("4.8.5", "4.9.0")},
                    {"tag_name": "4.8.5", "description": notes},
                    {"tag_name": "4.8.4", "description": notes.replace("4.8.5", "4.8.4")}]
        self.assertEqual(cella.store_release(releases), (
            "4.8.5", "https://gitlab.com/-/project/6922885/uploads/" + "b" * 32
            + "/AuroraStore-preload-4.8.5.apk"))

    def test_store_release_rejects_other_hosts_and_names(self):
        self.assertIsNone(cella.store_release([{"tag_name": "1", "description":
            "[AuroraStore-preload-1.apk](/uploads/" + "c" * 32 + "/Other.apk)"}]))
        self.assertIsNone(cella.store_release([{"tag_name": "1", "assets": {"links": [
            {"name": "AuroraStore-preload-1.apk", "url": "http://example.org/a.apk"}]}}]))
        self.assertEqual(cella.store_release([{"tag_name": "1", "assets": {"links": [
            {"name": "AuroraStore-preload-1.apk",
             "direct_asset_url": "https://gitlab.com/x/AuroraStore-preload-1.apk"}]}}]),
            ("1", "https://gitlab.com/x/AuroraStore-preload-1.apk"))
        self.assertIsNone(cella.store_release({"message": "404 Not found"}))

    def test_privapp_permissions_xml(self):
        xml = cella.privapp_permissions_xml("com.aurora.store", cella.STORE["permissions"])
        self.assertIn('<privapp-permissions package="com.aurora.store">', xml)
        self.assertIn('<permission name="android.permission.INSTALL_PACKAGES"/>', xml)

    def test_idle_session_outlasts_android_screen_timeout(self):
        # Android suspends (and cella freezes it) after its 60 s screen timeout with no window.
        self.assertGreater(cella.IDLE_SECONDS, 60)

    def test_aidl_prefix_lineage_by_default(self):
        with tempfile.TemporaryDirectory() as root:
            fw = pathlib.Path(root, "system", "framework")
            fw.mkdir(parents=True)
            with zipfile.ZipFile(fw / "services.jar", "w") as jar:
                jar.writestr("classes.dex", b"dex\n035\0Llineageos/waydroid/IPlatform;")
            self.assertEqual(cella.aidl_prefix(root), cella.AIDL_PREFIX_LINEAGE)
        self.assertEqual(cella.aidl_prefix("/nonexistent"), cella.AIDL_PREFIX_LINEAGE)

    def test_aidl_prefix_waydro_from_jar_or_vdex(self):
        with tempfile.TemporaryDirectory() as root:
            fw = pathlib.Path(root, "system", "framework")
            fw.mkdir(parents=True)
            with zipfile.ZipFile(fw / "framework.jar", "w") as jar:
                jar.writestr("classes2.dex", b"dex\n039\0Lid/waydro/waydroid/IPlatform;")
            self.assertEqual(cella.aidl_prefix(root), cella.AIDL_PREFIX_WAYDRO)
        with tempfile.TemporaryDirectory() as root:
            oat = pathlib.Path(root, "system", "framework", "oat", "arm64")
            oat.mkdir(parents=True)
            (oat / "services.vdex").write_bytes(b"vdex\0Lid/waydro/waydroid/IPlatform;")
            self.assertEqual(cella.aidl_prefix(root), cella.AIDL_PREFIX_WAYDRO)

    def test_aidl_interface(self):
        args = types.SimpleNamespace()
        self.assertEqual(cella.aidl_interface(args, "IPlatform"), "lineageos.waydroid.IPlatform")
        args.AIDL_PREFIX = cella.AIDL_PREFIX_WAYDRO
        self.assertEqual(cella.aidl_interface(args, "INotifications.INotificationCallback"),
                         "id.waydro.waydroid.INotifications.INotificationCallback")

    def test_home_in_front(self):
        # as Android 13 prints it, with "}" right after the component
        line = "      topResumedActivity=ActivityRecord{27710b0 u0 com.android.settings/.FallbackHome} t5}\n"
        self.assertTrue(cella.home_in_front(line))
        self.assertTrue(cella.home_in_front(line.replace("/.FallbackHome", "/com.android.settings.FallbackHome")))
        self.assertTrue(cella.home_in_front(
            "topResumedActivity=ActivityRecord{1 u0 com.android.launcher3/.uioverrides.QuickstepLauncher} t9}"))
        self.assertFalse(cella.home_in_front(
            "topResumedActivity=ActivityRecord{b60ebd4 u0 com.android.settings/.SubSettings} t10}"))
        self.assertFalse(cella.home_in_front(
            "topResumedActivity=ActivityRecord{7a u0 org.fdroid.fdroid/.views.main.MainActivity} t8}"))
        # no line (nothing resumed yet, or the dump failed): the process check decides
        self.assertFalse(cella.home_in_front(""))

    def test_tools_config_stale(self):
        with tempfile.TemporaryDirectory() as d:
            d = pathlib.Path(d)
            config, base = d / "config", d / "waydroid_base.prop"
            hook = "/usr/lib/waydroid/data/scripts/waydroid-post-stop.sh"
            # not initialized: nothing to rewrite
            self.assertFalse(cella.tools_config_stale(config, hook, base, "1.6.3-cella1"))
            config.write_text("lxc.hook.post-stop = /usr/lib/cella/data/scripts/waydroid-post-stop.sh\n")
            base.write_text("waydroid.tools_version=1.6.3-cella1\n")
            self.assertTrue(cella.tools_config_stale(config, hook, base, "1.6.3-cella1"))
            config.write_text("lxc.rootfs.path = /x\nlxc.hook.post-stop = " + hook + "\n")
            self.assertFalse(cella.tools_config_stale(config, hook, base, "1.6.3-cella1"))
            self.assertTrue(cella.tools_config_stale(config, hook, base, "1.6.3-cella2"))
            base.unlink()
            self.assertTrue(cella.tools_config_stale(config, hook, base, "1.6.3-cella1"))



class SessionProcessTest(unittest.TestCase):
    def _proc(self, root, pid, comm, starttime):
        d = pathlib.Path(root) / str(pid)
        d.mkdir()
        rest = ["S"] + ["0"] * 18 + [str(starttime)] + ["0"] * 30
        (d / "stat").write_text("{} ({}) {}\n".format(pid, comm, " ".join(rest)))

    def test_process_start_time(self):
        with tempfile.TemporaryDirectory() as root:
            self._proc(root, 4242, "python3 (x) y", 98765)
            self.assertEqual(cella.process_start_time(4242, root), "98765")
            self.assertIsNone(cella.process_start_time(4243, root))
            self.assertIsNone(cella.process_start_time("", root))

    def test_own_process_has_a_start_time(self):
        import os
        self.assertTrue(cella.process_start_time(os.getpid()))

    def test_session_process_alive(self):
        with tempfile.TemporaryDirectory() as root:
            self._proc(root, 4242, "python3", 98765)
            alive = cella.session_process_alive
            self.assertTrue(alive({"pid": "4242", "pid_starttime": "98765"}, root))
            # The pid now belongs to another process: the session is gone.
            self.assertFalse(alive({"pid": "4242", "pid_starttime": "11111"}, root))
            self.assertFalse(alive({"pid": "4243", "pid_starttime": "98765"}, root))
            # Tracked by an older cella, without a start time: the pid alone decides.
            self.assertTrue(alive({"pid": "4242"}, root))
            self.assertFalse(alive({"pid": "4243"}, root))


if __name__ == "__main__":
    unittest.main()
