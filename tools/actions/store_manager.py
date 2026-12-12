# Copyright 2026 cella contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings > cella > Aurora Store: make the store a privileged system app, or an ordinary one again.

On: download the store's "preload" build from its official release, verify that the store's own key
signed it (tools.helpers.apk; Android doesn't verify APKs on its system partition), and put it with
a privapp-permissions allowlist into the system overlay (/var/lib/waydroid/overlay, mounted over
the image at container start). Android picks it up at its next start. An ordinary copy the user
installed before then sits on top of the system app as its update and lacks the install
permission, so the next unlock removes that update (pm uninstall-system-updates keeps the data).

Off: while Android runs, the system copy is installed as an ordinary app first, so the store and
its data stay; then the overlay files go.
"""
import json
import logging
import os
import shutil
import threading
import urllib.request

import tools.cella
import tools.config
from tools import helpers
from tools.helpers import apk

API = "https://gitlab.com/api/v4/projects/{}/releases?per_page=5"
MAX_APK_BYTES = 200 * 1024 * 1024
MAX_API_BYTES = 4 * 1024 * 1024
TIMEOUT = 60

_lock = threading.Lock()
_busy = False
_message = ""
# Changed while Android ran: it takes effect when Android starts again.
_restart = False
_version_cache = {}


def _state_dir():
    return os.path.join(tools.config.defaults["work"], "cella-store")


def _revert_flag():
    return os.path.join(_state_dir(), "revert-updates")


def paths(store=tools.cella.STORE):
    overlay = tools.config.defaults["overlay"]
    app_dir = os.path.join(overlay, "system", "priv-app", store["app_dir"])
    return {
        "app_dir": app_dir,
        "apk": os.path.join(app_dir, store["app_dir"] + ".apk"),
        "xml": os.path.join(overlay, "system", "etc", "permissions",
                            "privapp-permissions-{}.xml".format(store["package"])),
    }


def _overlays_on(args):
    cfg = tools.config.load(args)
    return cfg["waydroid"].get("mount_overlays") == "True"


def _installed_version(path):
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        return ""
    if _version_cache.get("key") != (path, mtime):
        try:
            version = apk.manifest(path).get("versionName") or ""
        except apk.ApkError:
            version = ""
        _version_cache.clear()
        _version_cache.update(key=(path, mtime), version=version)
    return _version_cache["version"]


def state(args):
    """What Settings shows: state (off, working, on), version, message, restart, available."""
    p = paths()
    with _lock:
        busy, message, restart = _busy, _message, _restart
    on = os.path.isfile(p["apk"])
    return {
        "state": "working" if busy else ("on" if on else "off"),
        "version": _installed_version(p["apk"]) if on else "",
        "message": message,
        "restart": "true" if restart else "false",
        "available": "true" if _overlays_on(args) else "false",
    }


def set_enabled(args, enabled):
    """Start turning the store's system copy on or off; Settings polls state()."""
    global _busy, _message
    with _lock:
        if _busy:
            return
        _busy, _message = True, ""
    threading.Thread(target=_work, args=(args, enabled), daemon=True).start()


def _work(args, enabled):
    global _busy, _message, _restart
    message = ""
    try:
        changed = _enable(args) if enabled else _disable(args)
        if changed and helpers.lxc.status(args) != "STOPPED":
            with _lock:
                _restart = True
    except Exception as err:
        logging.error("Aurora Store system app: %s", err)
        message = str(err)
    with _lock:
        _busy, _message = False, message


def _fetch(url, limit):
    request = urllib.request.Request(url, headers={"User-Agent": "cella"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        if not response.geturl().startswith("https://"):
            raise RuntimeError("the download left HTTPS")
        data = response.read(limit + 1)
    if len(data) > limit:
        raise RuntimeError("the download is too large")
    return data


def _download(url, target):
    request = urllib.request.Request(url, headers={"User-Agent": "cella"})
    size = 0
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response, open(target, "wb") as out:
        if not response.geturl().startswith("https://"):
            raise RuntimeError("the download left HTTPS")
        while True:
            data = response.read(1024 * 1024)
            if not data:
                break
            size += len(data)
            if size > MAX_APK_BYTES:
                raise RuntimeError("the APK is too large")
            out.write(data)


def verify(path, store=tools.cella.STORE):
    """The APK's manifest info if store's own key signed it; RuntimeError if not."""
    try:
        certs = apk.verified_certificates(path)
        info = apk.manifest(path)
    except apk.ApkError as err:
        raise RuntimeError("the downloaded APK failed its check: {}".format(err))
    digests = [apk.certificate_sha256(c) for c in certs]
    if digests != [store["cert_sha256"]]:
        raise RuntimeError("the downloaded APK is not signed by {}'s key".format(store["name"]))
    if info.get("package") != store["package"]:
        raise RuntimeError("the downloaded APK is {}, not {}".format(
            info.get("package"), store["package"]))
    return info


def _write_atomic(path, data=None, source=None):
    os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    temp = path + ".cella-new"
    if source is not None:
        shutil.copyfile(source, temp)
    else:
        with open(temp, "w") as f:
            f.write(data)
    os.chmod(temp, 0o644)
    os.replace(temp, path)


def _enable(args, store=tools.cella.STORE):
    if not _overlays_on(args):
        raise RuntimeError("Android's system overlay is off (mount_overlays in waydroid.cfg)")
    releases = json.loads(_fetch(API.format(store["project"]), MAX_API_BYTES).decode("utf-8"))
    found = tools.cella.store_release(releases, store)
    if found is None:
        raise RuntimeError("no {} system build in its latest releases".format(store["name"]))
    version, url = found
    os.makedirs(_state_dir(), mode=0o700, exist_ok=True)
    download = os.path.join(_state_dir(), "download.apk")
    logging.info("Downloading %s %s system build", store["name"], version)
    try:
        _download(url, download)
        info = verify(download, store)
        p = paths(store)
        _write_atomic(p["apk"], source=download)
    finally:
        if os.path.exists(download):
            os.remove(download)
    _write_atomic(p["xml"], tools.cella.privapp_permissions_xml(store["package"], store["permissions"]))
    with open(_revert_flag(), "w"):
        pass
    logging.info("%s %s is a system app from Android's next start", store["name"],
                 info.get("versionName"))
    return True


def _disable(args, store=tools.cella.STORE):
    p = paths(store)
    if not os.path.exists(p["apk"]) and not os.path.exists(p["xml"]):
        return False
    session = getattr(args, "session", None)
    if session and os.path.isfile(p["apk"]) and helpers.lxc.status(args) != "STOPPED":
        # Install the same build as an ordinary app over the system one: when the system copy is
        # gone at the next start, Android keeps this one, with the store's data.
        tmp_dir = os.path.join(session["waydroid_data"], "waydroid_tmp")
        os.makedirs(tmp_dir, exist_ok=True)
        copy = os.path.join(tmp_dir, "cella-store.apk")
        shutil.copyfile(p["apk"], copy)
        os.chmod(copy, 0o644)
        try:
            result = helpers.lxc.attach_exec(
                args, ["/system/bin/pm", "install", "-r", "/data/waydroid_tmp/cella-store.apk"],
                unfreeze_if_frozen=True, capture=True)
            if result is not None and result.returncode != 0:
                logging.info("pm install %s: %s", store["package"],
                             result.stderr.decode(errors="replace").strip())
        finally:
            os.remove(copy)
    for path in (p["apk"], p["xml"], _revert_flag()):
        if os.path.exists(path):
            os.remove(path)
    if os.path.isdir(p["app_dir"]) and not os.listdir(p["app_dir"]):
        os.rmdir(p["app_dir"])
    logging.info("%s is an ordinary app from Android's next start", store["name"])
    return True


def container_started():
    global _restart
    with _lock:
        _restart = False


def after_unlock(args, run, store=tools.cella.STORE):
    """Drop an ordinary copy that sits on the new system app as its update (once, after turning on).

    run is the caller's attach helper: run(argv, capture=False) -> CompletedProcess or None.
    """
    flag = _revert_flag()
    if not os.path.exists(flag) or not os.path.isfile(paths(store)["apk"]):
        return
    result = run(["/system/bin/pm", "uninstall-system-updates", store["package"]], capture=True)
    if result is None:
        return
    os.remove(flag)
    logging.info("%s runs as its system app", store["name"])
