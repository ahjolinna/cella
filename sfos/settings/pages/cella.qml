// Copyright 2026 cella contributors
// SPDX-License-Identifier: GPL-3.0-or-later
//
// Settings > cella. The Android session is the user unit cella-session.service (started through
// systemd's user manager, stopped through the session's own D-Bus Stop). Android's version and the
// microG, Aurora Store and F-Droid switches come from cella's container service on the system bus
// (store_manager). The other settings are the user's dconf keys under /apps/cella/, which the
// session reads when it needs them.

import QtQuick 2.6
import Sailfish.Silica 1.0
import Nemo.DBus 2.0
import Nemo.Configuration 1.0

Page {
    id: page

    readonly property string sessionUnit: "cella-session.service"
    property var info: ({})
    // microG, Aurora Store and F-Droid (store_manager.state), and microG's online services.
    property var microgState: ({})
    property var auroraState: ({})
    property var fdroidState: ({})
    property var microgServices: ({})
    property var requested: ({})
    // The request's own reply came: only a state read after it can end the request. One sent
    // before it (the 1 s poll) still has the old state, and the switch stopped looking busy.
    property var confirmed: ({})
    property var errors: ({})
    property bool sessionUp
    property bool androidReady
    property bool startRequested
    property bool startFailed
    property double startRequestedAt
    property bool stopRequested
    // Restart: systemd restarts the session unit (Stop, then Start once the old session is gone).
    // 1: the old session still answers, 2: it went, waiting for the new one to be ready.
    property int restartPhase
    property double restartRequestedAt
    property bool servicesRequested
    property string servicesError
    // microG has an entry in the app grid, hidden like WayDroid's other system apps: the
    // session writes it when the package is installed and removes it when it goes.
    property bool microgInstalled
    readonly property bool microgPresent: microgInstalled || (microgState.installed || "") !== ""
    readonly property bool restartNeeded: microgState.restart === "true" || auroraState.restart === "true"
            || microgState.staged === "true" || auroraState.staged === "true"

    readonly property string androidState: restartPhase === 1 ? "stopping"
            : restartPhase === 2 ? "starting"
            : stopRequested ? "stopping"
            : androidReady ? "running"
            : (sessionUp || startRequested) ? "starting"
            : "stopped"
    readonly property bool transitioning: androidState === "starting" || androidState === "stopping"

    // The setup wizard's choices that `cella setup` hasn't finished (tools/actions/setup_manager.py).
    ConfigurationValue {
        id: setupPending
        key: "/apps/cella/setup/pending"
        defaultValue: false
    }

    ConfigurationValue {
        id: setupStatus
        key: "/apps/cella/setup/status"
        defaultValue: ""
    }

    ConfigurationValue { id: setupMicrog; key: "/apps/cella/setup/microg"; defaultValue: false }
    ConfigurationValue { id: setupAurora; key: "/apps/cella/setup/aurora"; defaultValue: false }
    ConfigurationValue { id: setupFdroid; key: "/apps/cella/setup/fdroid"; defaultValue: false }

    // "microG and Aurora Store", from the wizard's choices.
    readonly property string setupNames: {
        var names = []
        if (setupMicrog.value)
            names.push(qsTr("microG"))
        if (setupAurora.value)
            names.push(qsTr("Aurora Store"))
        if (setupFdroid.value)
            names.push(qsTr("F-Droid"))
        if (names.length > 1)
            return qsTr("%1 and %2").arg(names.slice(0, -1).join(", ")).arg(names[names.length - 1])
        return names.length ? names[0] : ""
    }
    readonly property string setupText: {
        if (!setupPending.value || setupNames === "")
            return ""
        if (setupStatus.value === "network")
            return qsTr("From the setup wizard: %1 need an internet connection. They are downloaded "
                        + "and installed once the tablet is online.").arg(setupNames)
        if (setupStatus.value === "installing")
            return qsTr("From the setup wizard: installing %1…").arg(setupNames)
        if (setupStatus.value === "retry")
            return qsTr("From the setup wizard: %1 could not all be installed yet. cella tries again "
                        + "every 15 minutes.").arg(setupNames)
        return qsTr("From the setup wizard: %1 are still to be installed; this goes on after the "
                    + "next login.").arg(setupNames)
    }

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

    ConfigurationValue {
        id: liveCovers
        key: "/apps/cella/live_covers"
        defaultValue: false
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

    function restartAndroid() {
        restartPhase = 1
        restartRequestedAt = Date.now()
        startFailed = false
        systemd.typedCall("RestartUnit", [
            { "type": "s", "value": sessionUnit },
            { "type": "s", "value": "replace" }
        ], function() {}, function(error) {
            console.warn("cella: could not restart", sessionUnit, error)
            restartPhase = 0
            startFailed = true
        })
    }

    function checkUpdate(name) {
        requested = setFlag(requested, name, true)
        confirmed = setFlag(confirmed, name, false)
        errors = setFlag(errors, name, "")
        container.typedCall("CheckComponentUpdate", [{ "type": "s", "value": name }],
                            function() {
                                confirmed = setFlag(confirmed, name, true)
                                updateComponent(name)
                            },
                            function(error) {
                                requested = setFlag(requested, name, false)
                                errors = setFlag(errors, name, String(error))
                            })
    }

    function stopAndroid() {
        stopRequested = true
        session.typedCall("Stop", [], function() {}, function() {})
    }

    function updateInfo() {
        container.typedCall("GetAndroidInfo", [], function(result) { page.info = result }, function() {})
    }

    function setFlag(map, name, value) {
        var copy = {}
        for (var key in map)
            copy[key] = map[key]
        copy[name] = value
        return copy
    }

    function updateComponent(name) {
        container.typedCall("GetComponent", [{ "type": "s", "value": name }], function(result) {
            if (name === "microg")
                microgState = result
            else if (name === "aurora")
                auroraState = result
            else
                fdroidState = result
            if (result.state !== "working" && requested[name] && confirmed[name])
                requested = setFlag(requested, name, false)
        }, function() {})
    }

    function updateComponents() {
        updateComponent("microg")
        updateComponent("aurora")
        updateComponent("fdroid")
    }

    function setComponent(name, enabled) {
        requested = setFlag(requested, name, true)
        confirmed = setFlag(confirmed, name, false)
        errors = setFlag(errors, name, "")
        container.typedCall("SetComponent", [{ "type": "s", "value": name }, { "type": "b", "value": enabled }],
                            function() {
                                confirmed = setFlag(confirmed, name, true)
                                updateComponent(name)
                            },
                            function(error) {
                                requested = setFlag(requested, name, false)
                                errors = setFlag(errors, name, String(error))
                            })
    }

    function updateServices() {
        container.typedCall("GetMicrogServices", [], function(result) {
            microgServices = result
            servicesRequested = false
        }, function() {})
    }

    function setServices(preconfigure, changedKey, changedValue) {
        var keys = ["checkin", "gcm", "attestation", "location", "vending"]
        var enabled = []
        for (var i = 0; i < keys.length; i++) {
            if (keys[i] === changedKey ? changedValue : microgServices[keys[i]] !== "false")
                enabled.push(keys[i])
        }
        servicesRequested = true
        servicesError = ""
        container.typedCall("SetMicrogServices", [{ "type": "b", "value": preconfigure },
                                                  { "type": "as", "value": enabled }],
                            function() { updateServices(); updateComponent("microg") },
                            function(error) {
                                servicesRequested = false
                                servicesError = String(error)
                            })
    }

    // The status line under a component's switch.
    function componentStatus(state, error, name) {
        if (error)
            return error
        if (state.state === "working") {
            if (state.status === "check")
                return qsTr("Checking for updates…")
            if (state.status === "network")
                return qsTr("Waiting for the network…")
            if (state.status === "download")
                return qsTr("Downloading…")
            if (state.status === "install")
                return qsTr("Installing…")
            return qsTr("Working…")
        }
        if (state.message)
            return qsTr("Failed: %1").arg(state.message)
        if (state.restart === "true" || state.staged === "true")
            return qsTr("Restart Android to finish.")
        if (state.update === "true")
            return qsTr("%1 %2 is available.").arg(name).arg(state.latest)
        if (state.latest && state.installed === "system")
            return qsTr("%1 %2 is a system app, and up to date.").arg(name).arg(state.version)
        if (state.pending === "true")
            return qsTr("%1 installs when Android starts.").arg(name)
        if (state.installed === "system" && state.version)
            return qsTr("%1 %2 is a system app.").arg(name).arg(state.version)
        if (state.installed === "user" && state.version)
            return qsTr("%1 %2 is installed as an ordinary app.").arg(name).arg(state.version)
        return ""
    }

    function poll() {
        if (restartPhase !== 0 && Date.now() - restartRequestedAt > 120000) {
            restartPhase = 0
            startFailed = !androidReady
        }
        session.typedCall("IsReady", [], function(ready) {
            sessionUp = true
            startFailed = false
            if (ready && !androidReady)
                updateInfo()
            androidReady = ready
            if (ready)
                startRequested = false
            // Ready again; or, back on this page after a while, the new session already is.
            if (ready && (restartPhase === 2
                          || (restartPhase === 1 && Date.now() - restartRequestedAt > 45000)))
                restartPhase = 0
        }, function() {
            sessionUp = false
            androidReady = false
            stopRequested = false
            if (restartPhase === 1) {
                restartPhase = 2
            } else if (startRequested && Date.now() - startRequestedAt > 20000) {
                // The session never came up (it exits when the container refuses it).
                startRequested = false
                startFailed = true
            }
        })
        updateComponents()
    }

    function patchDate(text) {
        var date = new Date(text + "T00:00:00")
        return isNaN(date.getTime()) ? text : date.toLocaleDateString(Qt.locale(), Locale.ShortFormat)
    }

    function checkMicrog() {
        var xhr = new XMLHttpRequest()
        xhr.onreadystatechange = function() {
            if (xhr.readyState === XMLHttpRequest.DONE)
                microgInstalled = xhr.responseText.indexOf("[Desktop Entry]") >= 0
        }
        xhr.open("GET", "file://" + StandardPaths.home
                 + "/.local/share/applications/waydroid.com.google.android.gms.desktop")
        xhr.send()
    }

    onAndroidReadyChanged: checkMicrog()

    Component.onCompleted: {
        updateInfo()
        poll()
        checkMicrog()
        updateServices()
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

            Label {
                visible: setupText !== ""
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                wrapMode: Text.Wrap
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.highlightColor
                text: setupText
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

            ComboBox {
                label: qsTr("Android app covers")
                description: liveCovers.value
                    ? qsTr("Android apps keep running when they are not on screen, and their covers move. "
                           + "A game or a video goes on playing, which uses battery and memory.")
                    : qsTr("An Android app that is not on screen pauses, as on a phone with its screen off, "
                           + "and its cover shows it as you left it. Music and other playback meant for "
                           + "the background go on.")
                currentIndex: liveCovers.value ? 1 : 0
                menu: ContextMenu {
                    MenuItem { text: qsTr("picture"); onClicked: liveCovers.value = false }
                    MenuItem { text: qsTr("live"); onClicked: liveCovers.value = true }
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
                text: qsTr("Google services")
            }

            IconTextSwitch {
                automaticCheck: false
                checked: microgState.installed === "system"
                busy: !!requested.microg || microgState.state === "working"
                enabled: microgState.available === "true" && !busy
                icon.source: "image://theme/icon-m-sync"
                text: qsTr("microG")
                description: qsTr("A free stand-in for Google's services, which many Android apps need: "
                                  + "accounts, push messages, maps and location. Downloads microG's own "
                                  + "release, checks that microG signed it and makes it a system app; a "
                                  + "microG you installed yourself becomes the system app, with its data. "
                                  + "Takes effect when Android starts again. Turned off while Android "
                                  + "runs, microG stays as an ordinary app.")
                onClicked: setComponent("microg", !checked)
            }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                visible: text !== ""
                wrapMode: Text.Wrap
                font.pixelSize: Theme.fontSizeExtraSmall
                color: Theme.highlightColor
                text: componentStatus(microgState, errors.microg || "", "microG")
            }

            Item { visible: microgPresent; width: 1; height: Theme.paddingLarge }

            ButtonLayout {
                visible: microgPresent
                Button {
                    text: qsTr("microG settings")
                    onClicked: startUnit("cella-launch@com.google.android.gms.service")
                }
                Button {
                    visible: microgState.checkable === "true"
                    enabled: !requested.microg && microgState.state !== "working"
                    text: qsTr("Check for updates")
                    onClicked: checkUpdate("microg")
                }
                Button {
                    visible: microgState.update === "true"
                    enabled: !requested.microg && microgState.state !== "working"
                    text: qsTr("Download update")
                    onClicked: setComponent("microg", true)
                }
            }

            Label {
                visible: microgPresent
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                wrapMode: Text.Wrap
                font.pixelSize: Theme.fontSizeExtraSmall
                color: Theme.secondaryHighlightColor
                text: qsTr("microG has no icon in the app grid: its settings open from here.")
            }

            Item { width: 1; height: Theme.paddingLarge }

            TextSwitch {
                automaticCheck: false
                checked: microgServices.preconfigured === "true"
                busy: servicesRequested
                enabled: !busy && microgState.available === "true"
                text: qsTr("Preconfigure online services")
                description: qsTr("Sets microG's defaults for the services below. A setting you change "
                                  + "in microG itself stays as you set it. Takes effect when Android "
                                  + "starts again.")
                onClicked: setServices(!checked, "", false)
            }

            Repeater {
                model: [
                    { "key": "checkin", "text": qsTr("Device registration"),
                      "description": qsTr("Registers the tablet with Google. Most of the other services need it.") },
                    { "key": "gcm", "text": qsTr("Cloud messaging"),
                      "description": qsTr("Push messages for apps that get theirs through Google.") },
                    { "key": "attestation", "text": qsTr("Device attestation"),
                      "description": qsTr("Lets apps check the device with Google (SafetyNet, Play Integrity); "
                                          + "YouTube needs it to play videos. Runs code from Google.") },
                    { "key": "location", "text": qsTr("Network location"),
                      "description": qsTr("Finds the location from nearby Wi-Fi networks and cell towers through "
                                          + "an online service, and addresses through OpenStreetMap.") },
                    { "key": "vending", "text": qsTr("Play Store services"),
                      "description": qsTr("License checks, in-app purchases and downloads of app content for "
                                          + "apps from Google Play.") }
                ]

                TextSwitch {
                    automaticCheck: false
                    leftMargin: Theme.horizontalPageMargin + Theme.itemSizeExtraSmall
                    visible: microgServices.preconfigured === "true"
                    checked: microgServices[modelData.key] === "true"
                    enabled: !servicesRequested
                    text: modelData.text
                    description: modelData.description
                    onClicked: setServices(true, modelData.key, !checked)
                }
            }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                visible: servicesError !== ""
                wrapMode: Text.Wrap
                font.pixelSize: Theme.fontSizeExtraSmall
                color: Theme.highlightColor
                text: servicesError
            }

            Item { width: 1; height: Theme.paddingLarge }

            SectionHeader {
                text: qsTr("App stores")
            }

            IconTextSwitch {
                automaticCheck: false
                checked: auroraState.installed === "system"
                busy: !!requested.aurora || auroraState.state === "working"
                enabled: auroraState.available === "true" && !busy
                icon.source: "image://theme/icon-m-cloud-download"
                text: qsTr("Aurora Store")
                description: qsTr("Installs apps from Google Play, anonymously or with your Google account. "
                                  + "Downloads Aurora Store's system build from Aurora's own release, checks "
                                  + "that Aurora signed it and makes it a system app, so it installs and "
                                  + "updates apps without asking each time. Takes effect when Android starts "
                                  + "again. Turned off while Android runs, Aurora Store stays as an ordinary "
                                  + "app. Caution: an app with this permission can install any app.")
                onClicked: setComponent("aurora", !checked)
            }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                visible: text !== ""
                wrapMode: Text.Wrap
                font.pixelSize: Theme.fontSizeExtraSmall
                color: Theme.highlightColor
                text: componentStatus(auroraState, errors.aurora || "", "Aurora Store")
            }

            IconTextSwitch {
                automaticCheck: false
                checked: fdroidState.state === "on"
                busy: !!requested.fdroid || fdroidState.state === "working"
                // Once F-Droid is installed it is the user's app: it goes like any other app.
                enabled: !busy && fdroidState.installed !== "user"
                icon.source: "image://theme/icon-m-device-download"
                text: qsTr("F-Droid")
                description: qsTr("Installs free and open source apps from F-Droid's catalogue. Downloads "
                                  + "F-Droid from f-droid.org, checks that F-Droid signed it and installs it "
                                  + "as an ordinary app; Android asks before each app it installs. Remove it "
                                  + "in Android's settings like any other app.")
                onClicked: setComponent("fdroid", !checked)
            }

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                visible: text !== ""
                wrapMode: Text.Wrap
                font.pixelSize: Theme.fontSizeExtraSmall
                color: Theme.highlightColor
                text: componentStatus(fdroidState, errors.fdroid || "", "F-Droid")
            }

            ButtonLayout {
                visible: restartNeeded && androidState === "running"
                Button {
                    text: qsTr("Restart Android")
                    onClicked: restartAndroid()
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
