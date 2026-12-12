// Copyright 2026 cella contributors
// SPDX-License-Identifier: GPL-3.0-or-later
//
// Settings > cella. The Android session is the user unit cella-session.service (started through
// systemd's user manager, stopped through the session's own D-Bus Stop). Android's version and the
// Aurora Store switch come from cella's container service on the system bus. The other settings
// are the user's dconf keys under /apps/cella/, which the session reads when it needs them.

import QtQuick 2.6
import Sailfish.Silica 1.0
import Nemo.DBus 2.0
import Nemo.Configuration 1.0

Page {
    id: page

    readonly property string sessionUnit: "cella-session.service"
    property var info: ({})
    property var store: ({})
    property bool sessionUp
    property bool androidReady
    property bool startRequested
    property bool startFailed
    property double startRequestedAt
    property bool stopRequested
    property bool restartRequested
    property bool storeRequested
    property string storeError

    readonly property string androidState: stopRequested ? "stopping"
            : androidReady ? "running"
            : (sessionUp || startRequested) ? "starting"
            : "stopped"
    readonly property bool transitioning: androidState === "starting" || androidState === "stopping"

    ConfigurationValue {
        id: keepRunning
        key: "/apps/cella/keep_running"
        defaultValue: 120
    }

    ConfigurationValue {
        id: startAtBoot
        key: "/apps/cella/start_at_boot"
        defaultValue: false
    }

    ConfigurationValue {
        id: notifications
        key: "/apps/cella/notifications"
        defaultValue: true
    }

    DBusInterface {
        id: container
        bus: DBus.SystemBus
        service: "id.waydro.Container"
        path: "/ContainerManager"
        iface: "id.waydro.ContainerManager"
    }

    DBusInterface {
        id: session
        bus: DBus.SessionBus
        service: "id.waydro.Session"
        path: "/SessionManager"
        iface: "id.waydro.SessionManager"
    }

    DBusInterface {
        id: systemd
        bus: DBus.SessionBus
        service: "org.freedesktop.systemd1"
        path: "/org/freedesktop/systemd1"
        iface: "org.freedesktop.systemd1.Manager"
    }

    function startUnit(name) {
        systemd.typedCall("StartUnit", [
            { "type": "s", "value": name },
            { "type": "s", "value": "replace" }
        ], function() {}, function(error) {
            console.warn("cella: could not start", name, error)
            if (name === sessionUnit) {
                startRequested = false
                startFailed = true
            }
        })
    }

    function startAndroid() {
        startRequested = true
        startFailed = false
        startRequestedAt = Date.now()
        startUnit(sessionUnit)
    }

    function stopAndroid() {
        stopRequested = true
        session.typedCall("Stop", [], function() {}, function() {})
    }

    function updateInfo() {
        container.typedCall("GetAndroidInfo", [], function(result) { page.info = result }, function() {})
    }

    function updateStore() {
        container.typedCall("GetPrivilegedStore", [], function(result) {
            page.store = result
            if (result.state !== "working")
                storeRequested = false
        }, function() {})
    }

    function poll() {
        session.typedCall("IsReady", [], function(ready) {
            sessionUp = true
            startFailed = false
            if (ready && !androidReady)
                updateInfo()
            androidReady = ready
            if (ready)
                startRequested = false
        }, function() {
            sessionUp = false
            androidReady = false
            stopRequested = false
            if (restartRequested) {
                restartRequested = false
                startAndroid()
            } else if (startRequested && Date.now() - startRequestedAt > 20000) {
                // The session never came up (it exits when the container refuses it).
                startRequested = false
                startFailed = true
            }
        })
        updateStore()
    }

    function patchDate(text) {
        var date = new Date(text + "T00:00:00")
        return isNaN(date.getTime()) ? text : date.toLocaleDateString(Qt.locale(), Locale.ShortFormat)
    }

    Component.onCompleted: {
        updateInfo()
        poll()
    }

    Timer {
        interval: 1000
        repeat: true
        running: page.status === PageStatus.Active && Qt.application.active
        onTriggered: page.poll()
    }

    SilicaFlickable {
        anchors.fill: parent
        contentHeight: content.height + Theme.paddingLarge

        VerticalScrollDecorator {}

        Column {
            id: content
            width: parent.width

            PageHeader {
                title: "cella"
                description: qsTr("Android apps")
            }

            SectionHeader {
                text: qsTr("Info")
            }

            DetailItem {
                label: qsTr("Android version")
                value: info.release || "–"
            }

            DetailItem {
                label: qsTr("API level")
                value: info.sdk || "–"
            }

            DetailItem {
                label: qsTr("Security patch level")
                value: info.security_patch ? patchDate(info.security_patch) : "–"
            }

            DetailItem {
                label: qsTr("Android is")
                value: androidState === "running" ? qsTr("running")
                     : androidState === "starting" ? qsTr("starting")
                     : androidState === "stopping" ? qsTr("stopping")
                     : qsTr("stopped")
            }

            SectionHeader {
                text: qsTr("Actions")
            }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                wrapMode: Text.Wrap
                font.pixelSize: Theme.fontSizeExtraSmall
                color: Theme.secondaryHighlightColor
                text: qsTr("Starting Android takes about half a minute. Stopping it closes all Android apps, "
                           + "and their notifications stop until Android runs again.")
            }

            Item { width: 1; height: Theme.paddingLarge }

            ButtonLayout {
                Button {
                    enabled: !transitioning
                    text: androidState === "running" ? qsTr("Stop") : qsTr("Start")
                    onClicked: androidState === "running" ? stopAndroid() : startAndroid()
                }
                Button {
                    text: qsTr("Android settings")
                    onClicked: startUnit("cella-launch@com.android.settings.service")
                }
            }

            BusyIndicator {
                anchors.horizontalCenter: parent.horizontalCenter
                size: BusyIndicatorSize.Small
                running: transitioning
                visible: running
            }

            Label {
                visible: startFailed && androidState === "stopped"
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                wrapMode: Text.Wrap
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.highlightColor
                text: qsTr("Android did not start. Details are in /var/lib/waydroid/waydroid.log.")
            }

            Item { width: 1; height: Theme.paddingLarge }

            SectionHeader {
                text: qsTr("Running")
            }

            IconTextSwitch {
                automaticCheck: false
                checked: startAtBoot.value
                icon.source: "image://theme/icon-m-sync"
                text: qsTr("Start Android at login")
                description: qsTr("Android app notifications arrive from the start, and the first app opens at once. "
                                   + "Android then runs all the time, which takes about 1 GB of memory.")
                onClicked: startAtBoot.value = !startAtBoot.value
            }

            ComboBox {
                id: keepCombo
                readonly property var choices: [0, 120, 600, 1800, 3600, -1]
                enabled: !startAtBoot.value
                label: qsTr("Keep Android after the last app")
                description: startAtBoot.value
                    ? qsTr("Android started at login keeps running until you stop it.")
                    : qsTr("An app opened again in this time starts in about a second instead of half a minute. "
                           + "Meanwhile Android keeps its memory but is frozen.")
                currentIndex: {
                    var i = choices.indexOf(keepRunning.value)
                    return i < 0 ? 1 : i
                }
                menu: ContextMenu {
                    MenuItem { text: qsTr("no"); onClicked: keepRunning.value = 0 }
                    MenuItem { text: qsTr("2 minutes"); onClicked: keepRunning.value = 120 }
                    MenuItem { text: qsTr("10 minutes"); onClicked: keepRunning.value = 600 }
                    MenuItem { text: qsTr("30 minutes"); onClicked: keepRunning.value = 1800 }
                    MenuItem { text: qsTr("1 hour"); onClicked: keepRunning.value = 3600 }
                    MenuItem { text: qsTr("until stopped"); onClicked: keepRunning.value = -1 }
                }
            }

            Item { width: 1; height: Theme.paddingLarge }

            SectionHeader {
                text: qsTr("Notifications")
            }

            IconTextSwitch {
                automaticCheck: false
                checked: notifications.value
                icon.source: "image://theme/icon-m-notifications"
                text: qsTr("Show Android app notifications")
                description: qsTr("Notifications of Android apps appear in Events while Android runs. "
                                   + "Turning this on takes effect when Android starts again.")
                onClicked: notifications.value = !notifications.value
            }

            SectionHeader {
                text: qsTr("Aurora Store")
            }

            IconTextSwitch {
                automaticCheck: false
                checked: store.state === "on"
                busy: storeRequested || store.state === "working"
                enabled: store.available === "true" && !busy
                icon.source: "image://theme/icon-m-cloud-download"
                text: qsTr("Install apps without asking")
                description: qsTr("Downloads Aurora Store's system build from Aurora's own release, checks that "
                                  + "Aurora signed it and makes it a system app. Aurora Store then installs "
                                  + "and updates apps without asking each time. Takes effect when Android "
                                  + "starts again. Turned off while Android runs, Aurora Store stays as an "
                                  + "ordinary app. Caution: an app with this permission can install any app.")
                onClicked: {
                    storeRequested = true
                    storeError = ""
                    container.typedCall("SetPrivilegedStore", [{ "type": "b", "value": !checked }],
                                        function() { updateStore() },
                                        function(error) {
                                            storeRequested = false
                                            storeError = String(error)
                                        })
                }
            }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                visible: text !== ""
                wrapMode: Text.Wrap
                font.pixelSize: Theme.fontSizeExtraSmall
                color: Theme.highlightColor
                text: {
                    if (storeError)
                        return storeError
                    if (store.message)
                        return qsTr("Failed: %1").arg(store.message)
                    if (store.state === "working")
                        return qsTr("Working…")
                    if (store.restart === "true")
                        return qsTr("Restart Android to finish.")
                    if (store.state === "on" && store.version)
                        return qsTr("Aurora Store %1 is a system app.").arg(store.version)
                    return ""
                }
            }

            ButtonLayout {
                visible: store.restart === "true" && androidState === "running"
                Button {
                    text: qsTr("Restart Android")
                    onClicked: {
                        restartRequested = true
                        stopAndroid()
                    }
                }
            }

            Item { width: 1; height: Theme.paddingLarge }

            SectionHeader {
                visible: info.oneback === "true"
                text: qsTr("Back button")
            }

            Label {
                visible: info.oneback === "true"
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                wrapMode: Text.Wrap
                font.pixelSize: Theme.fontSizeExtraSmall
                color: Theme.secondaryHighlightColor
                text: qsTr("OneBack puts a Back button over Android apps. Its settings open from here; "
                           + "it has no icon in the app grid.")
            }

            Item { visible: info.oneback === "true"; width: 1; height: Theme.paddingLarge }

            ButtonLayout {
                visible: info.oneback === "true"
                Button {
                    text: qsTr("OneBack settings")
                    onClicked: startUnit("cella-launch@dev.local.oneback.service")
                }
            }
        }
    }
}
