from tools import helpers
import tools.cella
import tools.config
import logging

# Call me with rootfs mounted!
def set_aidl_version(args):
    cfg = tools.config.load(args)
    android_api = 0
    try:
        android_api = int(helpers.props.file_get(args,
                tools.config.defaults["rootfs"] + "/system/build.prop",
                "ro.build.version.sdk"))
    except Exception as e:
        logging.error("Failed to parse android version from system.img: %s", e)

    if android_api < 28:
        binder_protocol = "aidl"
        sm_protocol =     "aidl"
    elif android_api < 30:
        binder_protocol = "aidl2"
        sm_protocol =     "aidl2"
    elif android_api < 31:
        binder_protocol = "aidl3"
        sm_protocol =     "aidl3"
    elif android_api < 33:
        binder_protocol = "aidl4"
        sm_protocol =     "aidl3"
    elif android_api < 35:
        binder_protocol = "aidl3"
        sm_protocol =     "aidl3"
    elif android_api < 36:
        binder_protocol = "aidl3"
        sm_protocol =     "aidl5"
    else:
        binder_protocol = "aidl3"
        sm_protocol =     "aidl6"

    cfg["waydroid"]["binder_protocol"] = binder_protocol
    cfg["waydroid"]["service_manager_protocol"] = sm_protocol
    # Reading framework.jar takes ~1.5 s on a phone: redo it only when the system image changed.
    rootfs = tools.config.defaults["rootfs"]
    key = tools.cella.framework_key(rootfs)
    if not cfg["waydroid"].get("aidl_prefix") or cfg["waydroid"].get("aidl_prefix_key") != key:
        cfg["waydroid"]["aidl_prefix"] = tools.cella.aidl_prefix(rootfs)
        cfg["waydroid"]["aidl_prefix_key"] = key
    tools.config.save(args, cfg)
