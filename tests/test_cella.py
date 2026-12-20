#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-3.0-or-later
"""Policy checks that do not need a container."""
import importlib.util
import os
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


_HELPERS = _PATH.parent / "helpers"
_aspec = importlib.util.spec_from_file_location("cella_apk_for_store", _HELPERS / "apk.py")
apk_module = importlib.util.module_from_spec(_aspec)
_aspec.loader.exec_module(apk_module)
_bspec = importlib.util.spec_from_file_location("cella_binxml", pathlib.Path(__file__).parent / "binxml.py")
binxml = importlib.util.module_from_spec(_bspec)
_bspec.loader.exec_module(binxml)


def load_store_manager(overlay, work, lxc_state="STOPPED"):
    """actions/store_manager.py on its own, with a stand-in config and container."""
    import sys
    tools = types.ModuleType("tools")
    config = types.ModuleType("tools.config")
    config.defaults = {"overlay": overlay, "work": work}
    config.load = lambda args: {"waydroid": {"mount_overlays": "True", "arch": "arm64"}}
    helpers = types.ModuleType("tools.helpers")
    helpers.lxc = types.SimpleNamespace(status=lambda args: lxc_state)
    helpers.apk = apk_module
    tools.cella, tools.config, tools.helpers = cella, config, helpers
    names = ("tools", "tools.cella", "tools.config", "tools.helpers", "tools.helpers.apk")
    saved = {name: sys.modules.get(name) for name in names}
    sys.modules.update(dict(zip(names, (tools, cella, config, helpers, apk_module))))
    try:
        spec = importlib.util.spec_from_file_location(
            "cella_store_manager", _PATH.parent / "actions" / "store_manager.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


class ComponentTest(unittest.TestCase):
    """microG, Aurora Store and F-Droid (tools/cella.py, actions/store_manager.py)."""

    def release(self, tag, names, repo="microg/GmsCore", **flags):
        base = "https://github.com/{}/releases/download/{}/".format(repo, tag)
        return dict({"tag_name": tag, "assets": [
            {"name": n, "browser_download_url": base + n} for n in names]}, **flags)

    def test_github_release_picks_the_plain_builds(self):
        names = ["com.android.vending-84022636-hw.apk", "com.android.vending-84022636.apk",
                 "com.android.vending-84022636.apk.asc", "com.google.android.gms-252432036-hw.apk",
                 "com.google.android.gms-252432036.apk", "org.microg.gms-252432036-user.apk"]
        version, urls, codes = cella.github_release([self.release("v0.3.18.252432", names)])
        self.assertEqual(version, "0.3.18.252432")
        self.assertEqual(codes, [252432036, 84022636])
        self.assertEqual([u.rsplit("/", 1)[-1] for u in urls],
                         ["com.google.android.gms-252432036.apk", "com.android.vending-84022636.apk"])

    def test_github_release_skips_incomplete_drafts_prereleases_and_other_repos(self):
        both = ["com.google.android.gms-2.apk", "com.android.vending-2.apk"]
        older = self.release("v1", ["com.google.android.gms-1.apk", "com.android.vending-1.apk"])
        self.assertEqual(cella.github_release([self.release("v2", both, prerelease=True), older])[0], "1")
        self.assertEqual(cella.github_release([self.release("v2", both, draft=True), older])[0], "1")
        self.assertEqual(cella.github_release([self.release("v2", both[:1]), older])[0], "1")
        self.assertIsNone(cella.github_release([self.release("v2", both, repo="someone/GmsCore")]))
        self.assertIsNone(cella.github_release({"message": "API rate limit exceeded"}))

    def test_update_available(self):
        self.assertTrue(cella.update_available([252432036, 84022636], [252432037, 84022636]))
        self.assertTrue(cella.update_available([None, 84022636], [252432036, 84022636]))
        self.assertFalse(cella.update_available([252432036, 84022636], [252432036, 84022636]))
        self.assertFalse(cella.update_available([252432037, 84022636], [252432036, 84022636]))
        self.assertFalse(cella.update_available([1], [None]))

    def test_provisioned_settings(self):
        # What LineageOS's setup wizard sets when it finishes; cella disables that wizard.
        self.assertIn("org.lineageos.setupwizard", cella.SHELL_PACKAGES)
        self.assertEqual(dict((k, v) for _, k, v in cella.PROVISIONED_SETTINGS),
                         {"device_provisioned": "1", "user_setup_complete": "1"})

    def test_quiet_notifications(self):
        # The host's USB state: no "Charging this device via USB" from Android, Sailfish or not.
        for sailfish in (True, False):
            self.assertIn("persist.charging.notify=0", cella.boot_props(sailfish))
        self.assertEqual({(t, k): v for t, k, v in cella.LINEAGE_SETTINGS},
                         {("system", "trust_interface_hinted"): "1",
                          ("secure", "trust_warnings"): "0"})
        self.assertEqual(cella.content_value("Row: 0 value=1\n"), "1")
        self.assertEqual(cella.content_value("Row: 0 name=trust_warnings, value=0"), "0")
        self.assertIsNone(cella.content_value("No result found.\n"))

    def test_microg_xml_round_trip(self):
        chosen = dict(cella.MICROG_SERVICE_DEFAULTS, attestation=False)
        text = cella.microg_xml(chosen)
        self.assertIn('<boolean name="checkin_enable_service" value="true" />', text)
        self.assertIn('<boolean name="droidguard_enabled" value="false" />', text)
        self.assertIn('<boolean name="safetynet_enabled" value="false" />', text)
        self.assertEqual(cella.parse_microg_xml(text), chosen)
        self.assertIsNone(cella.parse_microg_xml("not xml"))
        self.assertIsNone(cella.parse_microg_xml("<permissions/>"))
        # The owner's choice: every service on.
        self.assertTrue(all(cella.MICROG_SERVICE_DEFAULTS.values()))

    def test_native_libs(self):
        names = ["lib/arm64-v8a/liba.so", "lib/arm64-v8a/sub/libb.so", "lib/x86/libc.so",
                 "lib/arm64-v8a/README", "classes.dex", "lib/arm64-v8a/.hidden.so"]
        self.assertEqual(cella.native_libs(names, "arm64"), [("lib/arm64-v8a/liba.so", "liba.so")])
        self.assertEqual(cella.native_libs(names, "x86"), [("lib/x86/libc.so", "libc.so")])
        self.assertEqual(cella.native_libs(names, "mips"), [])

    def test_user_app_apk(self):
        with tempfile.TemporaryDirectory() as data:
            app = pathlib.Path(data, "app", "~~abc==", "org.fdroid.fdroid-xyz==")
            app.mkdir(parents=True)
            (app / "base.apk").write_bytes(b"")
            self.assertEqual(cella.user_app_apk(data, "org.fdroid.fdroid"), str(app / "base.apk"))
            self.assertIsNone(cella.user_app_apk(data, "com.google.android.gms"))
            self.assertIsNone(cella.user_app_apk(data, "../etc"))
            self.assertIsNone(cella.user_app_apk(None, "org.fdroid.fdroid"))

    def test_package_version_codes(self):
        text = ("package:com.google.android.gms versionCode:252432036\n"
                "package:com.android.vending versionCode:84022636\nnoise\n"
                "package:bad versionCode:x\n")
        self.assertEqual(cella.package_version_codes(text),
                         {"com.google.android.gms": 252432036, "com.android.vending": 84022636})

    def test_setup_choices(self):
        values = {"/apps/cella/setup/pending": "true", "/apps/cella/setup/fdroid": "true",
                  "/apps/cella/setup/microg_attestation": "false"}
        choices = cella.read_setup(lambda key: values.get(key, ""))
        self.assertEqual(cella.setup_requests(choices), [
            ("services", True, dict(cella.MICROG_SERVICE_DEFAULTS, attestation=False)),
            ("component", "microg"), ("component", "aurora"), ("component", "fdroid")])
        # Not chosen, or no microG: nothing for it.
        self.assertEqual(cella.setup_requests(cella.read_setup(lambda key: "")), [])
        choices.update(microg=False, aurora=False)
        self.assertEqual(cella.setup_requests(choices), [("component", "fdroid")])

    def test_setup_retries_until_installed(self):
        # Only "on" counts: off (a failed download) and working stay missing, as does no answer.
        states = {"microg": {"state": "on"}, "aurora": {"state": "off"}, "fdroid": {"state": "working"}}
        self.assertEqual(cella.setup_missing(states, ["microg", "aurora", "fdroid"]), ["aurora", "fdroid"])
        self.assertEqual(cella.setup_missing({}, ["microg"]), ["microg"])
        self.assertEqual(cella.setup_missing(states, []), [])

    def test_download_names_per_component(self):
        # Parallel jobs (the wizard's setup) must never share a download file.
        names = [n for c in ("microg", "aurora", "fdroid") for n in cella.download_names(c, 3)]
        self.assertEqual(len(names), len(set(names)))
        self.assertEqual(cella.download_names("aurora", 1), ["download-aurora-0.apk"])

    def test_hidden_notification(self):
        hidden = cella.hidden_notification
        self.assertTrue(hidden("android", "Missing DMA-BUF support",
                               "DMA-BUF system heap does not exist (or not supported by the kernel), "
                               "video playback might not work properly"))
        self.assertTrue(hidden("android", "缺少 DMA-BUF 支援", ""))
        self.assertTrue(hidden("android", "Configure wayland_keyboard", "Tap to select language and layout"))
        self.assertTrue(hidden("android", "wayland_keyboard configured", "Keyboard layout set to English (US)"))
        # Other notices from Android itself, and apps mentioning the words, still go through.
        self.assertFalse(hidden("android", "Configure USB Keyboard", "Tap to select language and layout"))
        self.assertFalse(hidden("android", "Storage", ""))
        self.assertFalse(hidden("org.example.chat", "Configure wayland_keyboard", ""))
        self.assertFalse(hidden("org.example.news", "Linux news", "DMA-BUF heaps in 6.19"))

    def test_setup_waiting_text(self):
        self.assertEqual(cella.setup_waiting_text(["microg", "aurora"]),
                         "microG and Aurora Store are installed once the tablet is online.")
        self.assertEqual(cella.setup_waiting_text(["microg", "aurora", "fdroid"]),
                         "microG, Aurora Store and F-Droid are installed once the tablet is online.")
        self.assertEqual(cella.setup_waiting_text(["fdroid"]),
                         "F-Droid is installed once the tablet is online.")
        # Settings shows the same states the setup writes.
        page = (_PATH.parents[1] / "sfos" / "settings" / "pages" / "cella.qml").read_text()
        for status in cella.SETUP_STATUS:
            self.assertIn('setupStatus.value === "{}"'.format(status), page)

    def test_network_up(self):
        for state in ("ready", "online"):
            self.assertTrue(cella.network_up(state))
        for state in ("", "idle", "offline", "association"):
            self.assertFalse(cella.network_up(state))

    def test_preinstalled_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            etc, usr = os.path.join(tmp, "etc"), os.path.join(tmp, "usr")
            for folder in (etc, usr):
                os.mkdir(folder)
            self.assertIsNone(cella.preinstalled_images([etc, usr]))
            for name in ("system.img", "vendor.img"):
                open(os.path.join(usr, name), "w").close()
            # Only a system image in /etc: the package's folder.
            open(os.path.join(etc, "system.img"), "w").close()
            self.assertEqual(cella.preinstalled_images([etc, usr]), usr)
            # The owner's own pair in /etc wins, also as links.
            os.symlink(os.path.join(usr, "vendor.img"), os.path.join(etc, "vendor.img"))
            self.assertEqual(cella.preinstalled_images([etc, usr]), etc)
            # A dangling link doesn't count.
            os.remove(os.path.join(usr, "vendor.img"))
            self.assertIsNone(cella.preinstalled_images([etc, usr]))

    def test_wizard_defaults(self):
        # The owner's choice: cella, microG (preconfigured) and Aurora Store; F-Droid offered.
        self.assertTrue(cella.SETUP_DEFAULTS["microg"] and cella.SETUP_DEFAULTS["aurora"])
        self.assertTrue(cella.SETUP_DEFAULTS["microg_preconfigure"])
        self.assertFalse(cella.SETUP_DEFAULTS["fdroid"])
        wizard = (_PATH.parents[1] / "sfos" / "wizard" / "PageAfterFingerPrint.qml").read_text()
        for name in ("useCella", "microg", "microgPreconfigure", "aurora"):
            self.assertIn("property bool {}: true".format(name), wizard)
        self.assertIn("property bool fdroid: false", wizard)
        for name, _ in cella.MICROG_SERVICES:
            self.assertIn('"microg_{}"'.format(name), wizard)
            self.assertIn("property bool {}: true".format(name), wizard)
        # The owner's wish: cella's step comes after the network step (this page hosts it), and
        # "Use Android apps" is on the first page, not hidden in Advanced options.
        self.assertIn("NetworkCheckDialog {", wizard)
        self.assertLess(wizard.index("NetworkCheckDialog {"), wizard.index("id: cellaComponent"))
        self.assertLess(wizard.index('qsTr("Use Android apps")'), wizard.index("id: advancedPage"))
        self.assertIn('setup.setValue("pending", useCella)', wizard)

    def test_retry_delays(self):
        delays = [cella.download_retry_delay(i) for i in range(8)]
        self.assertEqual(delays[:5], [15, 30, 60, 120, 300])
        self.assertEqual(set(delays[5:]), {300})

    def test_components(self):
        self.assertEqual(set(cella.COMPONENTS), {"microg", "aurora", "fdroid"})
        apps = cella.component_apps(cella.MICROG)
        self.assertEqual([a["package"] for a in apps], ["com.google.android.gms", "com.android.vending"])
        self.assertTrue(all(a["permissions"] is None for a in apps))
        self.assertEqual(cella.component_apps(cella.STORE)[0]["permissions"], cella.STORE["permissions"])
        for component in cella.COMPONENTS.values():
            self.assertRegex(component["cert_sha256"], "^[0-9a-f]{64}$")

    def gms_apk(self, path, code=252432036):
        binxml.write_apk(path, [
            ("manifest", {"package": "com.google.android.gms", "versionCode": code, "versionName": "0.3.18"}),
            ("uses-permission", {"name": "android.permission.INSTALL_LOCATION_PROVIDER"}),
            ("uses-permission", {"name": "android.permission.INTERNET"}),
        ], [("lib/arm64-v8a/libcronet.so", b"64", True), ("lib/armeabi-v7a/libcronet.so", b"32", True),
            ("classes.dex", b"dex", True)])

    def test_system_app_layout(self):
        with tempfile.TemporaryDirectory() as overlay, tempfile.TemporaryDirectory() as work:
            store = load_store_manager(overlay, work)
            download = pathlib.Path(work, "download.apk")
            self.gms_apk(download)
            app = cella.component_apps(cella.MICROG)[0]
            store._install_system_app(app, str(download), "arm64")
            app_dir = pathlib.Path(overlay, "system", "priv-app", "GmsCore")
            self.assertEqual(sorted(str(p.relative_to(app_dir)) for p in app_dir.rglob("*") if p.is_file()),
                             ["GmsCore.apk", "lib/arm64/libcronet.so"])
            self.assertEqual((app_dir / "lib" / "arm64" / "libcronet.so").read_bytes(), b"64")
            xml = pathlib.Path(overlay, "system", "etc", "permissions",
                               "privapp-permissions-com.google.android.gms.xml").read_text()
            self.assertIn('<permission name="android.permission.INSTALL_LOCATION_PROVIDER"/>', xml)
            state = store.state(types.SimpleNamespace(), "microg")
            self.assertEqual((state["state"], state["installed"], state["version"]), ("on", "system", "0.3.18"))
            self.assertEqual(store.state(types.SimpleNamespace(), "aurora")["state"], "off")

    def test_prepare_overlay_repairs_native_libs(self):
        with tempfile.TemporaryDirectory() as overlay, tempfile.TemporaryDirectory() as work:
            store = load_store_manager(overlay, work)
            app_dir = pathlib.Path(overlay, "system", "priv-app", "GmsCore")
            app_dir.mkdir(parents=True)
            self.gms_apk(app_dir / "GmsCore.apk")  # installed by cella 1.6.3-14: no lib dir
            store.prepare_overlay(None)
            self.assertEqual((app_dir / "lib" / "arm64" / "libcronet.so").read_bytes(), b"64")
            (app_dir / "lib" / "arm64" / "libcronet.so").write_bytes(b"kept")
            store.prepare_overlay(None)  # a lib dir that is there stays as it is
            self.assertEqual((app_dir / "lib" / "arm64" / "libcronet.so").read_bytes(), b"kept")

    def test_update_check_and_staging(self):
        with tempfile.TemporaryDirectory() as overlay, tempfile.TemporaryDirectory() as work:
            store = load_store_manager(overlay, work, lxc_state="RUNNING")
            old = pathlib.Path(work, "old.apk")
            self.gms_apk(old, code=100)
            store._install_system_app(cella.component_apps(cella.MICROG)[0], str(old), "arm64")
            store._release_urls = lambda component: ("0.3.19", ["u1", "u2"], [200, None])
            store._check(None, "microg")
            state = store.state(types.SimpleNamespace(), "microg")
            self.assertEqual((state["checkable"], state["latest"], state["update"]),
                             ("true", "0.3.19", "true"))
            # While Android runs the download waits; the next start puts it in place.
            new = pathlib.Path(work, "new.apk")
            self.gms_apk(new, code=200)
            staged = pathlib.Path(store._staged_dir(cella.MICROG))
            staged.mkdir(parents=True)
            (staged / "GmsCore.apk").write_bytes(new.read_bytes())
            state = store.state(types.SimpleNamespace(), "microg")
            self.assertEqual((state["staged"], state["update"]), ("true", "false"))
            system = pathlib.Path(overlay, "system", "priv-app", "GmsCore", "GmsCore.apk")
            self.assertEqual(store._apk_info(str(system))["versionCode"], 100)
            store.prepare_overlay(None)
            self.assertFalse(staged.exists())
            self.assertEqual(store._apk_info(str(system))["versionCode"], 200)
            # Companion's staged copy was absent: it stays as it was (nothing there to begin with).
            self.assertFalse(pathlib.Path(overlay, "system", "priv-app", "MicrogCompanion").exists())

    def test_microg_services_file(self):
        with tempfile.TemporaryDirectory() as overlay, tempfile.TemporaryDirectory() as work:
            store = load_store_manager(overlay, work)
            self.assertEqual(store.microg_services()["preconfigured"], "false")
            store.set_microg_services(None, True, dict(cella.MICROG_SERVICE_DEFAULTS, location=False))
            services = store.microg_services()
            self.assertEqual((services["preconfigured"], services["location"], services["gcm"]),
                             ("true", "false", "true"))
            store.set_microg_services(None, False, {})
            self.assertFalse(pathlib.Path(overlay, "system", "etc", "microg.xml").exists())

    def test_microg_location_source(self):
        # Wi-Fi/cell location needs an online service: the owner chose beaconDB.
        source = '<string name="location_online_source">beacondb</string>'
        self.assertIn(source, cella.microg_xml(cella.MICROG_SERVICE_DEFAULTS))
        self.assertNotIn(source, cella.microg_xml(dict(cella.MICROG_SERVICE_DEFAULTS,
                                                       location=False)))
        with tempfile.TemporaryDirectory() as overlay, tempfile.TemporaryDirectory() as work:
            store = load_store_manager(overlay, work)
            # A file from 1.6.3-16: the same services, no source. The next start adds it.
            path = pathlib.Path(overlay, "system", "etc", "microg.xml")
            path.parent.mkdir(parents=True)
            old = cella.microg_xml(dict(cella.MICROG_SERVICE_DEFAULTS, gcm=False))
            path.write_text(old.replace("    " + source + "\n", ""))
            store.prepare_overlay(None)
            self.assertEqual(path.read_text(),
                             cella.microg_xml(dict(cella.MICROG_SERVICE_DEFAULTS, gcm=False)))
            path.write_text("<permissions/>")  # not microG's defaults: left alone
            store.prepare_overlay(None)
            self.assertEqual(path.read_text(), "<permissions/>")

    def test_unlock_drops_only_older_updates(self):
        with tempfile.TemporaryDirectory() as overlay, tempfile.TemporaryDirectory() as work:
            store = load_store_manager(overlay, work)
            download = pathlib.Path(work, "download.apk")
            self.gms_apk(download, code=200)
            store._install_system_app(cella.component_apps(cella.MICROG)[0], str(download), "arm64")
            pathlib.Path(store._state_dir()).mkdir(parents=True)
            pathlib.Path(store._revert_flag(cella.MICROG)).write_text("")
            calls = []

            def run(argv, capture=False):
                calls.append(argv)
                out = b"package:com.google.android.gms versionCode:%d\n" % active
                return types.SimpleNamespace(returncode=0, stdout=out, stderr=b"")

            active = 300  # the user's own update is newer: it stays
            store.after_unlock(types.SimpleNamespace(), run)
            self.assertNotIn(["/system/bin/pm", "uninstall-system-updates", "com.google.android.gms"], calls)
            self.assertFalse(os.path.exists(store._revert_flag(cella.MICROG)))
            pathlib.Path(store._revert_flag(cella.MICROG)).write_text("")
            calls.clear()
            active = 200
            store.after_unlock(types.SimpleNamespace(), run)
            self.assertIn(["/system/bin/pm", "uninstall-system-updates", "com.google.android.gms"], calls)

    def test_turning_off_needs_android(self):
        with tempfile.TemporaryDirectory() as overlay, tempfile.TemporaryDirectory() as work:
            store = load_store_manager(overlay, work)
            download = pathlib.Path(work, "download.apk")
            self.gms_apk(download)
            store._install_system_app(cella.component_apps(cella.MICROG)[0], str(download), "arm64")
            with self.assertRaises(RuntimeError):
                store._disable(types.SimpleNamespace(), cella.MICROG)
            self.assertTrue(pathlib.Path(overlay, "system", "priv-app", "GmsCore", "GmsCore.apk").exists())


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
        # card pictures are read with the CPU: no compressed buffers (only in single-window mode)
        self.assertIn("vendor.gralloc.disable_ubwc=1", props)
        self.assertNotIn("vendor.gralloc.disable_ubwc=1", cella.boot_props(False))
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

    def test_pulse_bridge_sends_credentials(self):
        # PulseAudio turns on SO_PASSCRED only after accepting and setting up a connection. An AUTH
        # that arrived in between carried no credentials unless the bridge attached them itself.
        import os
        import socket
        import struct
        import threading
        import time
        audio_manager = load_audio_manager()
        identity = cella.pulse_bridge_identity(4321, "defaultuser")
        ucred = struct.Struct("3i")
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "native")
            pulse = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            pulse.bind(path)
            pulse.listen(1)
            got = {}

            def slow_pulse():
                conn, _ = pulse.accept()
                time.sleep(0.3)  # the AUTH is sent meanwhile
                conn.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
                _, ancillary, _, _ = conn.recvmsg(4096, socket.CMSG_SPACE(ucred.size))
                got["creds"] = [ucred.unpack(data[:ucred.size]) for level, kind, data in ancillary
                                if (level, kind) == (socket.SOL_SOCKET, socket.SCM_CREDENTIALS)]
                conn.close()

            server = threading.Thread(target=slow_pulse)
            server.start()
            android, bridge_end = socket.socketpair()
            bridge = threading.Thread(target=audio_manager._bridge,
                                      args=(bridge_end, path, identity, 248))
            bridge.start()
            android.sendall(pulse_auth(35) + pulse_client_name([]))
            server.join(5)
            android.close()
            bridge.join(5)
            pulse.close()
        self.assertEqual(len(got["creds"]), 1)
        self.assertEqual(got["creds"][0][1:], (os.getuid(), os.getgid()))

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

    def test_launch_action(self):
        # Android's Settings opens by its action: its package has FallbackHome's task too.
        self.assertEqual(cella.launch_action("com.android.settings"), "android.settings.SETTINGS")
        self.assertIsNone(cella.launch_action("com.google.android.gms"))
        self.assertIsNone(cella.launch_action("dev.local.oneback"))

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

    def test_live_covers_prop(self):
        # Picture covers unless the user chose live ones.
        self.assertEqual(cella.live_covers_prop(lambda key: ""), "false")
        self.assertEqual(cella.live_covers_prop(lambda key: "true"), "true")
        self.assertEqual(cella.live_covers_prop(lambda key: "'live'"), "false")
        keys = []
        cella.live_covers_prop(lambda key: keys.append(key) or "")
        self.assertEqual(keys, ["/apps/cella/live_covers"])
        # Not persist.*: Android's saved value would outrank the boot prop.
        self.assertFalse(cella.LIVE_COVERS_PROP.startswith("persist."))
        key = cella.SETTINGS_PATH + "live_covers"
        self.assertTrue(cella.dconf_change_covers(key, "/apps/cella/", ["live_covers"]))
        self.assertTrue(cella.dconf_change_covers(key, "/apps/cella/live_covers", [""]))
        self.assertFalse(cella.dconf_change_covers(key, "/apps/cella/", ["notifications"]))

    def test_codecs_variant_prop(self):
        with tempfile.TemporaryDirectory() as d:
            root = pathlib.Path(d)
            guest, host, other = root / "guest", root / "host", root / "other"
            for p in (guest / "etc", host / "etc", other / "etc"):
                p.mkdir(parents=True)
            name = "media_codecs" + cella.CODECS_XML_VARIANT + ".xml"
            want = "ro.media.xml_variant.codecs=" + cella.CODECS_XML_VARIANT
            # A guest without the ffmpeg list keeps the default names.
            (host / "etc" / "media_codecs.xml").write_text("<MediaCodecs/>")
            self.assertIsNone(cella.codecs_variant_prop(str(guest), (str(host),)))
            (guest / "etc" / name).write_text("<MediaCodecs/>")
            # The host's list would hide the guest's.
            self.assertEqual(cella.codecs_variant_prop(str(guest), (str(other), str(host))), want)
            # No host list in the container's search path (MAINLINE, or none on the host).
            self.assertIsNone(cella.codecs_variant_prop(str(guest), ()))
            self.assertIsNone(cella.codecs_variant_prop(str(guest), (str(other),)))
            # A host that has the variant file itself would win again: leave it be.
            (host / "etc" / name).write_text("<MediaCodecs/>")
            self.assertIsNone(cella.codecs_variant_prop(str(guest), (str(host),)))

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
        # Android 17, as the session's any-app check sees it
        self.assertFalse(cella.home_in_front(
            "    topResumedActivity=ActivityRecord{165102234 u0 org.mozilla.focus/.activity.MainActivity t10}"))
        self.assertTrue(cella.ANY_APP_FRONT_SCRIPT in cella.APP_FRONT_SCRIPT)
        self.assertNotIn("$1", cella.ANY_APP_FRONT_SCRIPT)

    def test_time_zone(self):
        self.assertEqual(cella.time_zone("/usr/share/zoneinfo/Europe/Helsinki"), "Europe/Helsinki")
        self.assertEqual(cella.time_zone("/usr/share/zoneinfo/posix/America/Argentina/Buenos_Aires"),
                         "America/Argentina/Buenos_Aires")
        self.assertEqual(cella.time_zone("/usr/share/zoneinfo/Etc/GMT+2"), "Etc/GMT+2")
        self.assertEqual(cella.time_zone("/usr/share/zoneinfo/UTC"), "UTC")
        # /etc/localtime not resolved to a zoneinfo file, or a name no shell may see
        self.assertEqual(cella.time_zone("/var/lib/timed/localtime"), "")
        self.assertEqual(cella.time_zone("/usr/share/zoneinfo/"), "")
        self.assertEqual(cella.time_zone("/usr/share/zoneinfo/Europe/x;reboot"), "")
        self.assertEqual(cella.time_zone("/usr/share/zoneinfo/../../etc/passwd"), "")

    def test_time_script(self):
        script = cella.time_script("Europe/Helsinki", "24")
        self.assertEqual(script.split("; ")[:2], ["settings put global auto_time_zone 0",
                                                  "cmd alarm set-timezone Europe/Helsinki"])
        self.assertIn("settings put system time_12_24 24", script)
        self.assertIn("TIME_PREF_24_HOUR_FORMAT 1 ", script)
        self.assertIn("TIME_PREF_24_HOUR_FORMAT 0 ", cella.time_script("", "12"))
        # nothing known: nothing to run; a bad zone is never passed on
        self.assertEqual(cella.time_script("", ""), "")
        self.assertEqual(cella.time_script("Europe/x;reboot", ""), "")
        self.assertNotIn("alarm", cella.time_script("a b", "24"))
        self.assertNotIn("time_12_24", cella.time_script("UTC", "13"))

    def test_hour_format(self):
        self.assertEqual(cella.hour_format(lambda key: "'24'"), "24")
        self.assertEqual(cella.hour_format(lambda key: "'12'"), "12")
        self.assertEqual(cella.hour_format(lambda key: ""), "")
        self.assertEqual(cella.hour_format(lambda key: "'24h'"), "")
        self.assertEqual(cella.hour_format(lambda key: "24"), "")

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


_lspec = importlib.util.spec_from_file_location(
    "cella_launcher_patch", pathlib.Path(__file__).resolve().parents[1] / "sfos" / "launcher" / "launcher-patch.py")
launcher_patch = importlib.util.module_from_spec(_lspec)
_lspec.loader.exec_module(launcher_patch)

# The shape of the launcher's remorse component (written for this test, not Jolla's file).
LAUNCHER_QML = """import QtQuick 2.6
import Nemo.DBus 2.0

Item {
    Component {
        id: remorseComponent

        RemorsePopup {
            property string desktopFile

            function removePackageByDesktopFile() {
                if (desktopFile !== "") {
                    installationHandler.call("removePackageByDesktopFile", desktopFile)
                    desktopFile = ""
                }
            }

            DBusInterface {
                id: installationHandler

                service: "org.sailfishos.installationhandler"
            }
        }
    }
}
"""


class LauncherPatchTest(unittest.TestCase):
    def test_patch_routes_cella_entries_first(self):
        out = launcher_patch.patch_text(LAUNCHER_QML)
        self.assertTrue(out.startswith(launcher_patch.MARK))
        self.assertIn('cellaRemove(desktopFile) || installationHandler.call("removePackageByDesktopFile", '
                      'desktopFile)', out)
        self.assertEqual(out.count("id: cellaSystemd"), 1)
        # Added beside the installation handler, at its indent.
        self.assertIn("\n            function cellaRemove(file) {\n", out)
        self.assertIn("\n            DBusInterface {\n                id: cellaSystemd\n", out)
        self.assertLess(out.index("id: cellaSystemd"), out.index("id: installationHandler"))
        self.assertEqual(out.count("{"), out.count("}"))
        self.assertNotRegex(out, r"(?m)[ \t]+$")

    def test_regex_takes_the_package_from_a_cella_entry(self):
        out = launcher_patch.patch_text(LAUNCHER_QML)
        js = re.search(r"var m = /(.*)/\.exec\(file\)", out).group(1)
        pattern = re.compile(js.replace("\\/", "/"))
        m = pattern.search("/home/defaultuser/.local/share/applications/waydroid.org.example.app.desktop")
        self.assertEqual(m.group(1), "org.example.app")
        self.assertIsNone(pattern.search("/usr/share/applications/waydroid.app.install.desktop"))
        self.assertIsNone(pattern.search("/usr/share/applications/jolla-notes.desktop"))
        self.assertIsNone(pattern.search("/home/u/.local/share/applications/waydroid.a;b.desktop"))

    def test_no_patch_when_the_code_changed_or_is_patched(self):
        self.assertIsNone(launcher_patch.patch_text(launcher_patch.patch_text(LAUNCHER_QML)))
        self.assertIsNone(launcher_patch.patch_text(LAUNCHER_QML.replace("installationHandler.call", "x.call")))
        twice = LAUNCHER_QML.replace('                    desktopFile = ""\n',
                                     '                    installationHandler.call("removePackageByDesktopFile", '
                                     'desktopFile)\n', 1)
        self.assertIsNone(launcher_patch.patch_text(twice))
        self.assertIsNone(launcher_patch.patch_text(LAUNCHER_QML.replace("id: installationHandler", "id: other")))



class UnitCommandTest(unittest.TestCase):
    """The units run cella verbs: each must be one cella's top-level parser has."""

    ROOT = pathlib.Path(__file__).resolve().parents[1]

    def verbs(self):
        text = (self.ROOT / "tools" / "helpers" / "arguments.py").read_text()
        names = dict(re.findall(r'def arguments_(\w+)\(subparser\):\n\s+(?:ret = |return )'
                                r'subparser\.add_parser\(\s*"([\w-]+)"', text))
        body = text[text.index("def arguments():"):]
        called = re.findall(r"^\s+arguments_(\w+)\(sub\)", body, re.M)
        self.assertTrue(called)
        return {names[c] for c in called}

    def test_units_run_existing_verbs(self):
        verbs = self.verbs()
        self.assertIn("remove", verbs)
        self.assertNotIn("app", verbs)
        units = sorted((self.ROOT / "sfos").glob("*/*.service"))
        commands = []
        for unit in units:
            for line in unit.read_text().splitlines():
                m = re.match(r"Exec\w*=-?/usr/bin/cella\s+(\S+)", line)
                if m:
                    commands.append((unit.name, m.group(1)))
        self.assertIn(("cella-remove@.service", "remove"), commands)
        for name, verb in commands:
            self.assertIn(verb, verbs, name)



class RemoveTest(unittest.TestCase):
    def test_cellas_own_apps_are_left_to_settings(self):
        for package in ("dev.local.oneback", "cella.keyboard", "com.google.android.gms",
                        "com.android.vending", "com.aurora.store", "org.fdroid.fdroid"):
            self.assertTrue(cella.settings_managed(package), package)
        self.assertFalse(cella.settings_managed("com.kanishka_developer.SketchPad"))

    def test_pm_output(self):
        self.assertTrue(cella.pm_succeeded("Success\n"))
        self.assertTrue(cella.pm_succeeded("some warning\nSuccess\n"))
        self.assertFalse(cella.pm_succeeded("Failure [DELETE_FAILED_INTERNAL_ERROR]\n"))
        self.assertFalse(cella.pm_succeeded(""))
        self.assertFalse(cella.pm_succeeded("Success\nFailure [x]\n"))

    def test_dbus_error_text(self):
        tb = ("Traceback (most recent call last):\n  File \"x.py\", line 1, in f\n"
              "ValueError: dev.local.oneback is part of cella: Settings > cella turns it off\n")
        self.assertEqual(cella.dbus_error_text(tb),
                         "dev.local.oneback is part of cella: Settings > cella turns it off")
        self.assertEqual(cella.dbus_error_text("dbus.exceptions.DBusException: gone"), "gone")
        self.assertEqual(cella.dbus_error_text("No such object"), "No such object")
        self.assertEqual(cella.dbus_error_text(None), "unknown error")



def load_screen_hold():
    """services/screen_hold.py on its own, its `tools.cella` being the copy loaded above."""
    import sys
    tools = types.ModuleType("tools")
    tools.cella = cella
    saved = {name: sys.modules.get(name) for name in ("tools", "tools.cella")}
    sys.modules.update({"tools": tools, "tools.cella": cella})
    try:
        path = _PATH.parent / "services" / "screen_hold.py"
        spec = importlib.util.spec_from_file_location("cella_screen_hold", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    finally:
        for name, module in saved.items():
            if module is None:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = module


class FakeSignalMatch:
    def __init__(self, bus, handler, rule):
        self.bus, self.handler, self.rule, self.removed = bus, handler, rule, False

    def remove(self):
        self.removed = True
        self.bus.receivers.remove(self)


class FakeBus:
    """The dbus-python calls ScreenHold makes: proxies without introspection, async calls,
    signal receivers. The topmost-window query answers at once unless auto_reply is off."""

    def __init__(self, topmost=0):
        self.topmost = topmost
        self.auto_reply = True
        self.pending = []
        self.calls = []
        self.receivers = []

    def add_signal_receiver(self, handler, signal_name=None, dbus_interface=None,
                            bus_name=None, path=None):
        match = FakeSignalMatch(self, handler, (signal_name, dbus_interface, bus_name, path))
        self.receivers.append(match)
        return match

    def get_object(self, name, path, introspect=True):
        if introspect:
            raise AssertionError("ScreenHold must not introspect")
        bus = self

        class Proxy:
            def get_dbus_method(self, method, interface):
                def call(reply_handler=None, error_handler=None):
                    if reply_handler is None or error_handler is None:
                        raise AssertionError("ScreenHold must call asynchronously")
                    bus.calls.append((name, path, interface, method))
                    if method == "privateTopmostWindowProcessId":
                        if bus.auto_reply:
                            reply_handler(bus.topmost)
                        else:
                            bus.pending.append(reply_handler)
                    else:
                        reply_handler()
                return call
        return Proxy()

    def emit_topmost(self, pid):
        for match in list(self.receivers):
            match.handler(pid)

    def mce(self):
        return [c[3] for c in self.calls if c[0] == "com.nokia.mce"]


class FakeGLib:
    def __init__(self):
        self.timers = {}
        self._next = 1

    def timeout_add_seconds(self, seconds, callback):
        timer, self._next = self._next, self._next + 1
        self.timers[timer] = (seconds, callback)
        return timer

    def source_remove(self, timer):
        del self.timers[timer]  # a KeyError means a timer removed twice or never added

    def fire(self):
        for timer, (seconds, callback) in list(self.timers.items()):
            if not callback():
                self.timers.pop(timer, None)


ANDROID_PID = 4242


class InContainerTest(unittest.TestCase):
    def proc(self, entries):
        root = tempfile.mkdtemp()
        self.addCleanup(__import__("shutil").rmtree, root)
        for pid, text in entries.items():
            os.makedirs(os.path.join(root, str(pid)))
            with open(os.path.join(root, str(pid), "cgroup"), "w") as f:
                f.write(text)
        return root

    def test_cgroup_v1_lines(self):
        proc = self.proc({7: "12:freezer:/lxc.payload.waydroid\n11:memory:/lxc.payload.waydroid\n"
                             "1:name=systemd:/lxc.payload.waydroid\n"})
        self.assertTrue(cella.in_container(7, proc))

    def test_cgroup_v2_and_nested(self):
        proc = self.proc({8: "0::/lxc.payload.waydroid\n", 9: "0::/lxc.payload.waydroid/system\n"})
        self.assertTrue(cella.in_container(8, proc))
        self.assertTrue(cella.in_container("9", proc))

    def test_host_processes(self):
        proc = self.proc({10: "0::/user.slice/user-100000.slice/session-2.scope\n",
                          11: "12:freezer:/\n11:memory:/system.slice/cella-container.service\n",
                          12: "0::/lxc.payload.waydroid2\n", 13: "0::/lxc.monitor.waydroid\n",
                          14: ""})
        for pid in (10, 11, 12, 13, 14):
            self.assertFalse(cella.in_container(pid, proc), pid)

    def test_no_process(self):
        proc = self.proc({15: "0::/lxc.payload.waydroid\n"})
        for pid in (0, -1, 16, "abc", None, "15/../15"):
            self.assertFalse(cella.in_container(pid, proc), pid)


class ScreenHoldTest(unittest.TestCase):
    def setUp(self):
        self.mod = load_screen_hold()
        self.glib = FakeGLib()
        self.bus = FakeBus(topmost=ANDROID_PID)
        self.factory_calls = 0

        def factory():
            self.factory_calls += 1
            return self.bus
        self.hold = self.mod.ScreenHold(factory, self.glib, in_container=lambda pid: pid == ANDROID_PID)

    def test_android_in_front_pauses_and_renews(self):
        self.hold.set_held(True)
        self.assertEqual(self.bus.mce(), ["req_display_blanking_pause"])
        self.assertEqual([s for s, _ in self.glib.timers.values()], [self.mod.RENEW_SECONDS])
        self.assertLess(self.mod.RENEW_SECONDS, 60)  # mce ends a pause after 60 s
        self.glib.fire()
        self.glib.fire()
        self.assertEqual(self.bus.mce(), ["req_display_blanking_pause"] * 3)
        self.assertEqual(len(self.glib.timers), 1)
        rule = self.bus.receivers[0].rule
        self.assertEqual(rule, ("privateTopmostWindowProcessIdChanged", "org.nemomobile.compositor",
                                "org.nemomobile.compositor", "/"))
        call = [c for c in self.bus.calls if c[0] == "com.nokia.mce"][0]
        self.assertEqual(call[1:3], ("/com/nokia/mce/request", "com.nokia.mce.request"))

    def test_front_lost_and_back(self):
        self.hold.set_held(True)
        self.bus.emit_topmost(1)  # lipstick's home or another native app
        self.assertEqual(self.bus.mce(), ["req_display_blanking_pause", "req_display_cancel_blanking_pause"])
        self.assertEqual(self.glib.timers, {})
        self.bus.emit_topmost(0)  # lock screen: still not Android
        self.assertEqual(len(self.bus.mce()), 2)
        self.bus.emit_topmost(ANDROID_PID)
        self.assertEqual(self.bus.mce()[-1], "req_display_blanking_pause")
        self.assertEqual(len(self.glib.timers), 1)
        self.bus.emit_topmost(ANDROID_PID)  # same front again: no second pause or timer
        self.assertEqual(len(self.bus.mce()), 3)
        self.assertEqual(len(self.glib.timers), 1)

    def test_release_cancels_and_unwatches(self):
        self.hold.set_held(True)
        match = self.bus.receivers[0]
        self.hold.set_held(False)
        self.assertEqual(self.bus.mce()[-1], "req_display_cancel_blanking_pause")
        self.assertEqual(self.glib.timers, {})
        self.assertTrue(match.removed)
        self.assertEqual(self.bus.receivers, [])
        self.bus.emit_topmost(ANDROID_PID)  # nobody listens any more
        self.assertEqual(len(self.bus.mce()), 2)

    def test_held_behind_the_home_screen_never_pauses(self):
        self.bus.topmost = 1
        self.hold.set_held(True)
        self.assertEqual(self.bus.mce(), [])
        self.assertEqual(self.glib.timers, {})
        self.hold.set_held(False)
        self.assertEqual(self.bus.mce(), [])  # nothing to cancel
        self.assertEqual(self.bus.receivers, [])

    def test_late_reply_after_release(self):
        self.bus.auto_reply = False
        self.hold.set_held(True)
        self.hold.set_held(False)
        self.bus.pending[0](ANDROID_PID)
        self.assertEqual(self.bus.mce(), [])
        self.assertEqual(self.glib.timers, {})

    def test_late_reply_after_release_and_new_hold(self):
        self.bus.auto_reply = False
        self.hold.set_held(True)
        self.hold.set_held(False)
        self.hold.set_held(True)
        for reply in self.bus.pending:
            reply(ANDROID_PID)
        self.assertEqual(self.bus.mce(), ["req_display_blanking_pause"])
        self.assertEqual(len(self.glib.timers), 1)

    def test_idempotent_and_reset(self):
        self.hold.set_held(1)
        self.hold.set_held(True)
        self.assertEqual(len(self.bus.receivers), 1)
        self.assertEqual(self.bus.mce(), ["req_display_blanking_pause"])
        self.hold.reset()
        self.hold.reset()
        self.hold.set_held(False)
        self.assertEqual(self.bus.mce(), ["req_display_blanking_pause", "req_display_cancel_blanking_pause"])
        self.assertEqual(self.glib.timers, {})
        self.assertEqual(self.factory_calls, 1)  # one bus for the service's life

    def test_renew_after_cancel_stops_its_timer(self):
        self.hold.set_held(True)
        (seconds, renew), = self.glib.timers.values()
        self.hold.set_held(False)
        self.assertFalse(renew())
        self.assertEqual(self.bus.mce()[-1], "req_display_cancel_blanking_pause")

    def test_no_bus(self):
        def broken():
            raise self.mod.DBusException("no system bus")
        hold = self.mod.ScreenHold(broken, self.glib, in_container=lambda pid: True)
        with self.assertLogs(level="WARNING"):
            hold.set_held(True)
        self.assertEqual(self.glib.timers, {})
        hold.set_held(False)
        self.assertEqual(self.glib.timers, {})

    def test_dbus_errors_are_logged(self):
        class FailingBus(FakeBus):
            def get_object(self, name, path, introspect=True):
                raise mod.DBusException("name has no owner")
        mod = self.mod
        bus = FailingBus()
        hold = mod.ScreenHold(lambda: bus, self.glib, in_container=lambda pid: True)
        with self.assertLogs(level="WARNING"):
            hold.set_held(True)
        hold.set_held(False)
        self.assertEqual(bus.receivers, [])


if __name__ == "__main__":
    unittest.main()
