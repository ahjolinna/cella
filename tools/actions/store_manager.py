# Copyright 2026 cella contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Settings > cella and the setup wizard: microG, Aurora Store and F-Droid from their own releases.

Each download is checked against its project's own key (tools.helpers.apk). Android doesn't verify
APKs on its system partition, so for a system app this check is all there is.

microG and Aurora Store become privileged system apps. Their APKs go into the system overlay
(/var/lib/waydroid/overlay, mounted over the image at container start), with:
- the native libraries unpacked next to them (Android doesn't unpack them for a system app);
- a privapp-permissions allowlist;
- for microG, a power-save exemption.
Android picks them up at its next start. A copy the user installed before sits on top of the
system app as its update, and that update lacks the privileged permissions. So the next unlock
drops it if it is not newer than the system copy (pm uninstall-system-updates keeps the data).
Turned off, the system copy is installed as an ordinary app first, so the app and its data stay;
that needs Android running.

microG's online services (the wizard's and Settings' choices) go into the system's microg.xml,
microG's own file of defaults.

F-Droid is an ordinary app. It is downloaded and checked, then installed with pm while Android
runs: at once, or at Android's next unlock.

A download waits for the network for a while. During the setup wizard, the network often comes
up later.

Updates (Settings > cella > Check for updates) download the newest release the same way. While
Android runs, the system app's files stay as they are: Android has the APK open. The update waits
in cella's state directory and goes into the overlay at the next container start, before the
overlay is mounted.
"""
import json
import logging
import os
import shutil
import socket
import threading
import time
import urllib.error
import urllib.request
import zipfile

import tools.cella
import tools.config
from tools import helpers
from tools.helpers import apk

GITLAB_API = "https://gitlab.com/api/v4/projects/{}/releases?per_page=5"
GITHUB_API = "https://api.github.com/repos/{}/releases?per_page=5"
MAX_APK_BYTES = 200 * 1024 * 1024
MAX_API_BYTES = 4 * 1024 * 1024
TIMEOUT = 60

_lock = threading.Lock()  # guards _jobs
_install_lock = threading.Lock()  # see _install_pending
# Per component: busy, status (what it does now), message (why it failed), restart (changed
# while Android ran: it takes effect when Android starts again).
_jobs = {}
_version_cache = {}


class _Retry(Exception):
    """The network failed: try again later."""


def _job(name):
    return _jobs.setdefault(name, {"busy": False, "status": "", "message": "", "restart": False,
                                   "latest": "", "update": False})


def _set(name, **values):
    with _lock:
        _job(name).update(values)


def _state_dir():
    return os.path.join(tools.config.defaults["work"], "cella-store")


def _revert_flag(component):
    # Aurora Store's flag keeps the name it had before cella installed other components.
    suffix = "" if component["id"] == "aurora" else "-" + component["id"]
    return os.path.join(_state_dir(), "revert-updates" + suffix)


def _staged_dir(component):
    return os.path.join(_state_dir(), "staged-" + component["id"])


def _pending_apk(component):
    return os.path.join(_state_dir(), "pending-{}.apk".format(component["package"]))


def _data_file():
    return os.path.join(_state_dir(), "android-data")


def _android_data(args):
    """The user's Android data directory: the running session's, else the last one's."""
    session = getattr(args, "session", None)
    if session and session.get("waydroid_data"):
        return session["waydroid_data"]
    try:
        with open(_data_file()) as f:
            return f.read().strip() or None
    except OSError:
        return None


def _overlay():
    return tools.config.defaults["overlay"]


def app_paths(app):
    app_dir = os.path.join(_overlay(), "system", "priv-app", app["app_dir"])
    return {
        "app_dir": app_dir,
        "apk": os.path.join(app_dir, app["app_dir"] + ".apk"),
        "lib": os.path.join(app_dir, "lib"),
        "xml": os.path.join(_overlay(), "system", "etc", "permissions",
                            "privapp-permissions-{}.xml".format(app["package"])),
    }


def _power_save_path(component):
    return os.path.join(_overlay(), "system", "etc", "sysconfig",
                        "cella-{}.xml".format(component["id"]))


def microg_xml_path():
    return os.path.join(_overlay(), "system", "etc", "microg.xml")


# For older callers: Aurora Store's paths.
def paths(store=tools.cella.STORE):
    return app_paths(tools.cella.component_apps(store)[0])


def _overlays_on(args):
    cfg = tools.config.load(args)
    return cfg["waydroid"].get("mount_overlays") == "True"


def _android_running(args):
    return helpers.lxc.status(args) != "STOPPED"


def _apk_info(path):
    """versionName and versionCode of the APK at path, cached by its mtime; {} if unreadable."""
    try:
        mtime = os.stat(path).st_mtime_ns
    except OSError:
        return {}
    cached = _version_cache.get(path)
    if not cached or cached[0] != mtime:
        try:
            info = apk.manifest(path)
        except apk.ApkError:
            info = {}
        cached = (mtime, info)
        _version_cache[path] = cached
    return cached[1]


def state(args, name="aurora"):
    """What Settings shows for component name.

    state: off, working, on. installed: system (cella's copy), user (the user's own), or "".
    version, status, message, restart, available, and pending (F-Droid installs at Android's start).
    """
    component = tools.cella.COMPONENTS[name]
    with _lock:
        job = dict(_job(name))
    data = _android_data(args)
    package = tools.cella.component_apps(component)[0]["package"]
    user = tools.cella.user_app_apk(data, package)
    pending = False
    if component["kind"] == "privileged":
        system = app_paths(tools.cella.component_apps(component)[0])["apk"]
        on = os.path.isfile(system)
        installed = "system" if on else ("user" if user else "")
        version_from = system if on else user
        available = _overlays_on(args)
    else:
        pending = os.path.isfile(_pending_apk(component)) and not user
        on = bool(user) or pending
        installed = "user" if user else ""
        version_from = user
        available = True
    staged = os.path.isdir(_staged_dir(component))
    return {
        "state": "working" if job["busy"] else ("on" if on else "off"),
        "installed": installed,
        # Settings' Check for updates: for the system apps cella installed from a GitHub release.
        "checkable": "true" if installed == "system" and "repo" in component else "false",
        "latest": job["latest"],
        "update": "true" if job["update"] and not staged else "false",
        "staged": "true" if staged else "false",
        "version": (_apk_info(version_from).get("versionName") or "") if version_from else "",
        "status": job["status"] if job["busy"] else "",
        "message": job["message"],
        "restart": "true" if job["restart"] else "false",
        "available": "true" if available else "false",
        "pending": "true" if pending else "false",
    }


def set_enabled(args, enabled, name="aurora"):
    """Start turning component name on or off; Settings polls state()."""
    with _lock:
        job = _job(name)
        if job["busy"]:
            return
        job.update(busy=True, status="", message="")
    threading.Thread(target=_work, args=(args, name, enabled), daemon=True).start()


def check_update(args, name):
    """Start looking for a newer release of a system app cella installed; Settings polls state()."""
    with _lock:
        job = _job(name)
        if job["busy"]:
            return
        job.update(busy=True, status="check", message="")
    threading.Thread(target=_check, args=(args, name), daemon=True).start()


def _check(args, name):
    component = tools.cella.COMPONENTS[name]
    message = ""
    try:
        version, _, codes = _release_urls(component)
        installed = [_apk_info(app_paths(app)["apk"]).get("versionCode")
                     for app in tools.cella.component_apps(component)]
        update = tools.cella.update_available(installed, codes)
        _set(name, latest=version, update=update)
        logging.info("%s: newest release %s%s", component["name"], version,
                     ", newer than the system app" if update else "")
    except _Retry as err:
        message = "no connection: {}".format(err)
    except Exception as err:
        logging.error("%s update check: %s", component["name"], err)
        message = str(err)
    _set(name, busy=False, status="", message=message)


def _work(args, name, enabled):
    component = tools.cella.COMPONENTS[name]
    message = ""
    try:
        if enabled:
            changed = _with_retries(name, lambda: _enable(args, component))
            if changed:
                _set(name, latest="", update=False)
        else:
            changed = _disable(args, component)
        if changed and component["kind"] == "privileged" and _android_running(args):
            _set(name, restart=True)
    except Exception as err:
        logging.error("%s: %s", component["name"], err)
        message = str(err)
    _set(name, busy=False, status="", message=message)


def _with_retries(name, work):
    deadline = time.monotonic() + tools.cella.NETWORK_WAIT_SECONDS
    attempt = 0
    while True:
        try:
            return work()
        except _Retry as err:
            delay = tools.cella.download_retry_delay(attempt)
            attempt += 1
            if time.monotonic() + delay > deadline:
                raise RuntimeError("no connection to the download: {}".format(err))
            logging.info("%s: %s; trying again in %d s", name, err, delay)
            _set(name, status="network")
            time.sleep(delay)


def _open(url):
    request = urllib.request.Request(url, headers={"User-Agent": "cella"})
    try:
        response = urllib.request.urlopen(request, timeout=TIMEOUT)
    except urllib.error.HTTPError as err:
        if err.code >= 500 or err.code == 429:
            raise _Retry("HTTP {}".format(err.code))
        raise RuntimeError("the download failed: HTTP {}".format(err.code))
    except (urllib.error.URLError, socket.timeout, ConnectionError, TimeoutError) as err:
        raise _Retry(str(getattr(err, "reason", err)))
    if not response.geturl().startswith("https://"):
        response.close()
        raise RuntimeError("the download left HTTPS")
    return response


def _fetch(url, limit):
    with _open(url) as response:
        try:
            data = response.read(limit + 1)
        except (socket.timeout, ConnectionError, TimeoutError) as err:
            raise _Retry(str(err))
    if len(data) > limit:
        raise RuntimeError("the download is too large")
    return data


def _download(url, target):
    size = 0
    with _open(url) as response, open(target, "wb") as out:
        while True:
            try:
                data = response.read(1024 * 1024)
            except (socket.timeout, ConnectionError, TimeoutError) as err:
                raise _Retry(str(err))
            if not data:
                break
            size += len(data)
            if size > MAX_APK_BYTES:
                raise RuntimeError("the APK is too large")
            out.write(data)


def verify(path, store=tools.cella.STORE, package=None):
    """The APK's manifest info if the component's own key signed it; RuntimeError if not."""
    package = package or store["package"]
    try:
        certs = apk.verified_certificates(path)
        info = apk.manifest(path)
    except apk.ApkError as err:
        raise RuntimeError("the downloaded APK failed its check: {}".format(err))
    digests = [apk.certificate_sha256(c) for c in certs]
    if digests != [store["cert_sha256"]]:
        raise RuntimeError("the downloaded APK is not signed by {}'s key".format(store["name"]))
    if info.get("package") != package:
        raise RuntimeError("the downloaded APK is {}, not {}".format(info.get("package"), package))
    return info


def _signed_by(path, component):
    try:
        return [apk.certificate_sha256(c) for c in apk.verified_certificates(path)] == \
            [component["cert_sha256"]]
    except apk.ApkError:
        return False


def _write_atomic(path, data=None, source=None, zip_entry=None):
    os.makedirs(os.path.dirname(path), mode=0o755, exist_ok=True)
    temp = path + ".cella-new"
    if source is not None and zip_entry is not None:
        with zipfile.ZipFile(source) as z, z.open(zip_entry) as entry, open(temp, "wb") as out:
            shutil.copyfileobj(entry, out)
    elif source is not None:
        shutil.copyfile(source, temp)
    else:
        with open(temp, "w") as f:
            f.write(data)
    os.chmod(temp, 0o644)
    os.replace(temp, path)


def _release_urls(component):
    """(version, [URL per app], [versionCode per app or None]) of the component's newest release."""
    if "repo" in component:
        releases = json.loads(_fetch(GITHUB_API.format(component["repo"]), MAX_API_BYTES).decode("utf-8"))
        found = tools.cella.github_release(releases, component)
    elif "project" in component:
        releases = json.loads(_fetch(GITLAB_API.format(component["project"]), MAX_API_BYTES).decode("utf-8"))
        found = tools.cella.store_release(releases, component)
        if found is not None:
            found = (found[0], [found[1]], [None])
    else:
        found = ("", [component["url"]], [None])
    if found is None:
        raise RuntimeError("no {} build in its latest releases".format(component["name"]))
    return found


def _enable(args, component):
    if component["kind"] == "app":
        return _enable_app(args, component)
    if not _overlays_on(args):
        raise RuntimeError("Android's system overlay is off (mount_overlays in waydroid.cfg)")
    apps = tools.cella.component_apps(component)
    data = _android_data(args)
    for app in apps:
        user = tools.cella.user_app_apk(data, app["package"])
        if user and not _signed_by(user, component):
            # Android would remove that copy, with its data, for a system app signed otherwise.
            raise RuntimeError("the installed {} is not signed by {}'s key: uninstall it in "
                               "Android first".format(app["package"], component["name"]))
    _set(component["id"], status="download")
    version, urls, _ = _release_urls(component)
    os.makedirs(_state_dir(), mode=0o700, exist_ok=True)
    downloads = [os.path.join(_state_dir(), name)
                 for name in tools.cella.download_names(component["id"], len(apps))]
    arch = tools.config.load(args)["waydroid"].get("arch", "arm64")
    try:
        logging.info("Downloading %s %s", component["name"], version)
        infos = []
        for app, url, download in zip(apps, urls, downloads):
            _download(url, download)
            infos.append(verify(download, component, app["package"]))
        _set(component["id"], status="install")
        # An update while Android runs from the system copy waits for the next container start.
        # Decided after the download, which can take minutes: Android may have started or
        # stopped meanwhile.
        stage = _android_running(args) and any(os.path.isfile(app_paths(app)["apk"])
                                               for app in apps)
        if stage:
            staged = _staged_dir(component)
            if os.path.isdir(staged):
                shutil.rmtree(staged)
            temp = staged + ".new"
            if os.path.isdir(temp):
                shutil.rmtree(temp)
            os.makedirs(temp, mode=0o700)
            for app, download in zip(apps, downloads):
                os.replace(download, os.path.join(temp, app["app_dir"] + ".apk"))
            os.replace(temp, staged)
        else:
            for app, download in zip(apps, downloads):
                _install_system_app(app, download, arch)
    finally:
        for download in downloads:
            if os.path.exists(download):
                os.remove(download)
    if component.get("power_save"):
        _write_atomic(_power_save_path(component), tools.cella.power_save_xml(component["power_save"]))
    with open(_revert_flag(component), "w"):
        pass
    logging.info("%s %s is a system app from Android's next start%s", component["name"],
                 infos[0].get("versionName"), " (waits for it)" if stage else "")
    return True


def _unpack_libs(app, source, arch):
    """Put the APK's native libraries for arch in the system app's lib directory."""
    p = app_paths(app)
    with zipfile.ZipFile(source) as z:
        names = [i.filename for i in z.infolist()]
    libs = tools.cella.native_libs(names, arch)
    if os.path.isdir(p["lib"]):
        shutil.rmtree(p["lib"])
    for entry, name in libs:
        _write_atomic(os.path.join(p["lib"], tools.cella.NATIVE_LIB_DIRS[arch][1], name),
                      source=source, zip_entry=entry)
    return len(libs)


def _install_system_app(app, download, arch):
    p = app_paths(app)
    _unpack_libs(app, download, arch)
    _write_atomic(p["apk"], source=download)
    permissions = app["permissions"]
    if permissions is None:
        try:
            permissions = apk.requested_permissions(p["apk"])
        except apk.ApkError as err:
            raise RuntimeError("cannot read {}'s permissions: {}".format(app["package"], err))
    _write_atomic(p["xml"], tools.cella.privapp_permissions_xml(app["package"], permissions))


def _enable_app(args, component):
    if tools.cella.user_app_apk(_android_data(args), component["package"]):
        return False
    _set(component["id"], status="download")
    version, urls = _release_urls(component)
    os.makedirs(_state_dir(), mode=0o700, exist_ok=True)
    download = os.path.join(_state_dir(), "download-{}.apk".format(component["id"]))
    try:
        _download(urls[0], download)
        info = verify(download, component)
        os.replace(download, _pending_apk(component))
    finally:
        if os.path.exists(download):
            os.remove(download)
    logging.info("%s %s downloaded", component["name"], info.get("versionName"))
    session = getattr(args, "session", None)
    if session and _android_running(args):
        _set(component["id"], status="install")
        _install_pending(args, component, _attach_runner(args))
    return True


def _attach_runner(args):
    def run(argv, capture=False):
        result = helpers.lxc.attach_exec(args, argv, unfreeze_if_frozen=True, capture=capture)
        if result is not None and result.returncode != 0:
            logging.info("%s: %s", " ".join(argv[:3]), result.stderr.decode(errors="replace").strip())
        return result
    return run


def _pm_install(args, run, source, name):
    """pm install -r of the APK at source inside Android; True if it worked."""
    session = getattr(args, "session", None)
    if not session:
        return False
    tmp_dir = os.path.join(session["waydroid_data"], "waydroid_tmp")
    os.makedirs(tmp_dir, exist_ok=True)
    copy = os.path.join(tmp_dir, name)
    shutil.copyfile(source, copy)
    os.chmod(copy, 0o644)
    try:
        result = run(["/system/bin/pm", "install", "-r", "/data/waydroid_tmp/" + name], capture=True)
    finally:
        os.remove(copy)
    return result is not None and result.returncode == 0


def _install_pending(args, component, run):
    # One at a time: the download's thread (_enable_app) and the unlock's (after_unlock) can both
    # find the APK waiting, and they share its copy in Android's data.
    with _install_lock:
        pending = _pending_apk(component)
        if not os.path.isfile(pending):
            return
        listed = run(["/system/bin/pm", "list", "packages", component["package"]], capture=True)
        if listed is None:
            return
        if ("package:" + component["package"]) not in listed.stdout.decode(errors="replace").split():
            if not _pm_install(args, run, pending, "cella-{}.apk".format(component["id"])):
                return
            logging.info("%s is installed", component["name"])
        os.remove(pending)


def _disable(args, component):
    if component["kind"] == "app":
        # Only a download that waits for Android is dropped: the installed app is the user's.
        with _install_lock:
            pending = _pending_apk(component)
            if os.path.exists(pending):
                os.remove(pending)
                return True
            return False
    apps = tools.cella.component_apps(component)
    files = [app_paths(app) for app in apps]
    if not any(os.path.exists(p["apk"]) or os.path.exists(p["xml"]) for p in files):
        return False
    if not getattr(args, "session", None) or not _android_running(args):
        raise RuntimeError("start Android first: {} then stays as an ordinary app, with its data"
                           .format(component["name"]))
    run = _attach_runner(args)
    for app, p in zip(apps, files):
        # Install the same build as an ordinary app over the system one: when the system copy is
        # gone at the next start, Android keeps this one, with the app's data.
        # A copy named for the package: two components turned off at once shared one name.
        if os.path.isfile(p["apk"]) and not _pm_install(args, run, p["apk"],
                                                        "cella-{}.apk".format(app["package"])):
            raise RuntimeError("{} could not be installed as an ordinary app".format(app["package"]))
    for p in files:
        for path in (p["apk"], p["xml"]):
            if os.path.exists(path):
                os.remove(path)
        if os.path.isdir(p["lib"]):
            shutil.rmtree(p["lib"])
        if os.path.isdir(p["app_dir"]) and not os.listdir(p["app_dir"]):
            os.rmdir(p["app_dir"])
    for path in (_revert_flag(component), _power_save_path(component)):
        if os.path.exists(path):
            os.remove(path)
    logging.info("%s is an ordinary app from Android's next start", component["name"])
    return True


def microg_services():
    """Settings' microG online services: preconfigured, and each service on or off."""
    try:
        with open(microg_xml_path()) as f:
            services = tools.cella.parse_microg_xml(f.read())
    except OSError:
        services = None
    result = {"preconfigured": "true" if services is not None else "false"}
    for name, value in (services or tools.cella.MICROG_SERVICE_DEFAULTS).items():
        result[name] = "true" if value else "false"
    return result


def set_microg_services(args, preconfigure, services):
    """Write microG's defaults for the chosen services, or remove them."""
    if not _overlays_on(args):
        raise RuntimeError("Android's system overlay is off (mount_overlays in waydroid.cfg)")
    path = microg_xml_path()
    if preconfigure:
        chosen = {name: bool(services.get(name, default))
                  for name, default in tools.cella.MICROG_SERVICE_DEFAULTS.items()}
        text = tools.cella.microg_xml(chosen)
        try:
            with open(path) as f:
                if f.read() == text:
                    return
        except OSError:
            pass
        _write_atomic(path, text)
    elif os.path.exists(path):
        os.remove(path)
    else:
        return
    if _android_running(args):
        _set("microg", restart=True)


def prepare_overlay(args):
    """At container start, before the overlay is mounted: put staged updates in place, and
    unpack native libraries a system app's APK has and its lib directory lacks (cella 1.6.3-14
    and older didn't; Aurora Store's system build has one). The APKs were checked when they were
    downloaded."""
    try:
        arch = tools.config.load(args)["waydroid"].get("arch", "arm64")
    except Exception:
        return
    if arch not in tools.cella.NATIVE_LIB_DIRS:
        return
    for component in tools.cella.COMPONENTS.values():
        if component["kind"] != "privileged":
            continue
        staged = _staged_dir(component)
        if os.path.isdir(staged):
            try:
                for app in tools.cella.component_apps(component):
                    apk_path = os.path.join(staged, app["app_dir"] + ".apk")
                    if os.path.isfile(apk_path):
                        _install_system_app(app, apk_path, arch)
                shutil.rmtree(staged)
                logging.info("%s: the downloaded update is in place", component["name"])
            except (OSError, RuntimeError, zipfile.BadZipFile) as err:
                logging.error("%s: the downloaded update: %s", component["name"], err)
        for app in tools.cella.component_apps(component):
            p = app_paths(app)
            lib_dir = os.path.join(p["lib"], tools.cella.NATIVE_LIB_DIRS[arch][1])
            if not os.path.isfile(p["apk"]) or os.path.isdir(lib_dir):
                continue
            try:
                count = _unpack_libs(app, p["apk"], arch)
            except (OSError, zipfile.BadZipFile) as err:
                logging.info("%s: native libraries: %s", app["package"], err)
                continue
            if count:
                logging.info("%s: unpacked %d native libraries", app["package"], count)
    _refresh_microg_xml()


def _refresh_microg_xml():
    """Rewrite microG's defaults in this cella's form, with the same services on (1.6.3-16 and
    older had no location service preset). Android reads them when it starts."""
    path = microg_xml_path()
    try:
        with open(path) as f:
            text = f.read()
    except OSError:
        return
    services = tools.cella.parse_microg_xml(text)
    if services is None:
        return
    current = tools.cella.microg_xml(services)
    if current != text:
        try:
            _write_atomic(path, current)
            logging.info("microG: online services defaults brought up to date")
        except OSError as err:
            logging.info("microG: online services defaults: %s", err)


def container_started(session=None):
    with _lock:
        for job in _jobs.values():
            job["restart"] = False
    if session and session.get("waydroid_data"):
        try:
            os.makedirs(_state_dir(), mode=0o700, exist_ok=True)
            _write_atomic(_data_file(), session["waydroid_data"] + "\n")
        except OSError as err:
            logging.debug("Android data path: %s", err)


def after_unlock(args, run, store=None):
    """At each Android unlock: drop an older copy that sits on a new system app as its update
    (once, after turning it on), and install F-Droid if it waits for Android.

    run is the caller's attach helper: run(argv, capture=False) -> CompletedProcess or None.
    """
    for component in tools.cella.COMPONENTS.values():
        if component["kind"] == "app":
            _install_pending(args, component, run)
            continue
        flag = _revert_flag(component)
        apps = tools.cella.component_apps(component)
        if not os.path.exists(flag) or not os.path.isfile(app_paths(apps[0])["apk"]):
            continue
        listed = run(["/system/bin/cmd", "package", "list", "packages", "--show-versioncode"],
                     capture=True)
        if listed is None:
            return
        codes = tools.cella.package_version_codes(listed.stdout.decode(errors="replace"))
        for app in apps:
            system = _apk_info(app_paths(app)["apk"]).get("versionCode")
            active = codes.get(app["package"])
            if active is not None and system is not None and active > system:
                logging.info("%s: the installed update is newer than the system copy; it stays",
                             app["package"])
                continue
            run(["/system/bin/pm", "uninstall-system-updates", app["package"]], capture=True)
        os.remove(flag)
        logging.info("%s runs as its system app", component["name"])
