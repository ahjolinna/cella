// Copyright 2026 cella contributors
// SPDX-License-Identifier: GPL-3.0-or-later
//
// cella's step in Sailfish OS's setup wizard. jolla-startupwizard loads
// extensions/PageAfterFingerPrint.qml, if it is there and loads without errors, after the security
// code and fingerprint steps, and skips it otherwise; the wizard's own ids (root, its network
// and date/time steps) are visible here.
//
// That is before the wizard's network step, and Android's apps want the network, so this page is
// the network step (the system's NetworkCheckDialog, with the wizard's own texts), and cella's
// choices come right after it, connected or skipped. Then the wizard goes on as its network step
// would: date and time, the store account, the tutorial.
//
// The choices go to dconf under /apps/cella/setup/. cella-setup.service carries them out: it
// waits for a network, however long, installs microG, Aurora Store and F-Droid from their own
// releases, tries again until they are in, then starts Android once so the apps show up in the
// app grid. "Use Android apps" off: nothing is set up, downloaded or started. Settings > cella
// has the same choices later.

import QtQuick 2.6
import Sailfish.Silica 1.0
import Sailfish.Settings.Networking 1.0
import Sailfish.AccessControl 1.0
import Sailfish.Policy 1.0
import Nemo.Configuration 1.0
import Nemo.DBus 2.0

NetworkCheckDialog {
    id: networkStep

    readonly property bool _wizard: typeof root !== "undefined" && typeof root._accountSetupPage === "function"
    readonly property bool _storeAccount: _wizard && !!root._accountPage

    headingText: qsTrId("startupwizard-he-internet_connection_heading")
    bodyText: _storeAccount ? qsTrId("startupwizard-la-internet_connection_body") : ""
    skipText: (_storeAccount ? qsTrId("startupwizard-la-skip_internet_connection_account_specific")
                             : qsTrId("startupwizard-la-skip_internet_connection"))
              .arg("<u><font color=\"" + (skipPressed ? Theme.highlightColor : Theme.primaryColor) + "\">")
              .arg("</font></u>")

    // Pushed, not replaced (the dialog's default): cellaComponent lives in this page, and its
    // page would lose its context with it.
    acceptDestination: cellaComponent
    acceptDestinationAction: PageStackAction.Push
    acceptDestinationProperties: ({ "online": true })

    onSkipClicked: pageStack.animatorPush(cellaComponent, { "online": false })

    Component.onCompleted: {
        if (_wizard)
            root._createStoreAccountPage()
    }

    Component {
        id: cellaComponent

        Dialog {
            id: dialog

            // Connected at the network step; false when it was skipped.
            property bool online: true
            property bool useCella: true
            property bool microg: true
            property bool microgPreconfigure: true
            property bool aurora: true
            property bool fdroid: false
            // microG's online services (tools/cella.py MICROG_SERVICES): all on by default.
            property bool checkin: true
            property bool gcm: true
            property bool attestation: true
            property bool location: true
            property bool vending: true

            readonly property bool downloads: useCella && (microg || aurora || fdroid)
            readonly property string summary: {
                if (!useCella)
                    return qsTr("cella stays off: Android isn't set up, nothing is downloaded, and "
                                + "Android doesn't start. You can turn it on later in Settings > cella.")
                var parts = []
                if (microg)
                    parts.push(microgPreconfigure ? qsTr("microG, with its online services set up")
                                                  : qsTr("microG"))
                if (aurora)
                    parts.push(qsTr("Aurora Store"))
                if (fdroid)
                    parts.push(qsTr("F-Droid"))
                if (parts.length === 0)
                    return qsTr("Android apps are set up after this wizard, without app stores or microG.")
                return qsTr("Android apps are set up after this wizard, with %1.").arg(parts.join(", "))
            }

            // Skipped network: the user may go back and connect after all.
            backNavigation: !online

            function wizardNext() {
                if (!networkStep._wizard)
                    return null
                root._internetConnectionSkipped = !online
                var dateTime = typeof dateTimeComponent !== "undefined"
                        && AccessPolicy.dateTimeSettingsEnabled
                        && AccessControl.hasGroup(AccessControl.RealUid, "sailfish-datetime")
                return dateTime ? dateTimeComponent : root._accountSetupPage()
            }

            onStatusChanged: {
                if (status === PageStatus.Active)
                    acceptDestination = wizardNext()
            }

            ConfigurationGroup {
                id: setup
                path: "/apps/cella/setup"
                synchronous: true
            }

            DBusInterface {
                id: systemd
                bus: DBus.SessionBus
                service: "org.freedesktop.systemd1"
                path: "/org/freedesktop/systemd1"
                iface: "org.freedesktop.systemd1.Manager"
            }

            onAccepted: {
                setup.setValue("microg", useCella && microg)
                setup.setValue("microg_preconfigure", microgPreconfigure)
                setup.setValue("microg_checkin", checkin)
                setup.setValue("microg_gcm", gcm)
                setup.setValue("microg_attestation", attestation)
                setup.setValue("microg_location", location)
                setup.setValue("microg_vending", vending)
                setup.setValue("aurora", useCella && aurora)
                setup.setValue("fdroid", useCella && fdroid)
                setup.setValue("pending", useCella)
                setup.sync()
                // Offline too: the setup waits for a network, and cella-boot starts it again at
                // each login until it is done.
                if (useCella) {
                    systemd.typedCall("StartUnit", [{ "type": "s", "value": "cella-setup.service" },
                                                    { "type": "s", "value": "replace" }],
                                      function() {}, function() {})
                }
            }

            SilicaFlickable {
                anchors.fill: parent
                contentHeight: column.height + Theme.paddingLarge

                VerticalScrollDecorator {}

                Column {
                    id: column
                    width: parent.width
                    spacing: Theme.paddingLarge

                    DialogHeader {
                        dialog: dialog
                    }

                    Label {
                        x: Theme.horizontalPageMargin
                        width: parent.width - 2 * x
                        wrapMode: Text.Wrap
                        font.pixelSize: Theme.fontSizeExtraLarge
                        font.family: Theme.fontFamilyHeading
                        color: Theme.highlightColor
                        text: qsTr("Android apps")
                    }

                    Label {
                        x: Theme.horizontalPageMargin
                        width: parent.width - 2 * x
                        wrapMode: Text.Wrap
                        color: Theme.highlightColor
                        text: qsTr("cella runs Android apps next to your Sailfish OS apps. Android starts when "
                                   + "you open one of its apps, and stops again when you no longer use them.")
                    }

                    TextSwitch {
                        text: qsTr("Use Android apps")
                        description: qsTr("Off: cella stays off until you turn it on in Settings > cella.")
                        checked: dialog.useCella
                        onCheckedChanged: dialog.useCella = checked
                    }

                    Label {
                        x: Theme.horizontalPageMargin
                        width: parent.width - 2 * x
                        wrapMode: Text.Wrap
                        color: Theme.secondaryHighlightColor
                        text: dialog.summary
                    }

                    Label {
                        visible: dialog.downloads
                        x: Theme.horizontalPageMargin
                        width: parent.width - 2 * x
                        wrapMode: Text.Wrap
                        font.pixelSize: Theme.fontSizeSmall
                        color: Theme.secondaryHighlightColor
                        text: dialog.online
                              ? qsTr("The apps come from their projects' own releases, checked against each "
                                     + "project's signing key.")
                              : qsTr("The apps come from their projects' own releases, checked against each "
                                     + "project's signing key. There's no internet connection now: they are "
                                     + "downloaded and installed once the tablet is online.")
                    }

                    Button {
                        visible: dialog.useCella
                        anchors.horizontalCenter: parent.horizontalCenter
                        text: qsTr("Advanced options")
                        onClicked: pageStack.animatorPush(advancedPage)
                    }
                }
            }

            Component {
                id: advancedPage

                Page {
                    SilicaFlickable {
                        anchors.fill: parent
                        contentHeight: options.height + Theme.paddingLarge

                        VerticalScrollDecorator {}

                        Column {
                            id: options
                            width: parent.width

                            PageHeader {
                                title: qsTr("Advanced options")
                                description: qsTr("Android apps")
                            }

                            SectionHeader {
                                text: qsTr("Google services")
                            }

                            TextSwitch {
                                text: qsTr("microG")
                                description: qsTr("A free stand-in for Google's services, which many apps "
                                                  + "need: accounts, push messages, maps and location. "
                                                  + "Installed from microG's own release as a system app.")
                                enabled: dialog.useCella
                                checked: dialog.microg
                                onCheckedChanged: dialog.microg = checked
                            }

                            TextSwitch {
                                leftMargin: Theme.horizontalPageMargin + Theme.itemSizeExtraSmall
                                text: qsTr("Preconfigure online services")
                                description: qsTr("Turns on the services below. Off: microG starts with "
                                                  + "them all off, and you turn on what you need in microG.")
                                enabled: dialog.useCella && dialog.microg
                                checked: dialog.microgPreconfigure
                                onCheckedChanged: dialog.microgPreconfigure = checked
                            }

                            Repeater {
                                model: [
                                    { "key": "checkin", "text": qsTr("Device registration"),
                                      "description": qsTr("Registers the tablet with Google. Most of the "
                                                          + "other services need it.") },
                                    { "key": "gcm", "text": qsTr("Cloud messaging"),
                                      "description": qsTr("Push messages for apps that get theirs through "
                                                          + "Google.") },
                                    { "key": "attestation", "text": qsTr("Device attestation"),
                                      "description": qsTr("Lets apps check the device with Google (SafetyNet, "
                                                          + "Play Integrity); YouTube needs it to play videos. "
                                                          + "Runs code from Google.") },
                                    { "key": "location", "text": qsTr("Network location"),
                                      "description": qsTr("Finds the location from nearby Wi-Fi networks and "
                                                          + "cell towers through an online service, and "
                                                          + "addresses through OpenStreetMap.") },
                                    { "key": "vending", "text": qsTr("Play Store services"),
                                      "description": qsTr("License checks, in-app purchases and downloads of "
                                                          + "app content for apps from Google Play.") }
                                ]

                                TextSwitch {
                                    leftMargin: Theme.horizontalPageMargin + 2 * Theme.itemSizeExtraSmall
                                    text: modelData.text
                                    description: modelData.description
                                    enabled: dialog.useCella && dialog.microg && dialog.microgPreconfigure
                                    checked: dialog[modelData.key]
                                    onCheckedChanged: dialog[modelData.key] = checked
                                }
                            }

                            SectionHeader {
                                text: qsTr("App stores")
                            }

                            TextSwitch {
                                text: qsTr("Aurora Store")
                                description: qsTr("Installs apps from Google Play, anonymously or with your "
                                                  + "Google account. A system app, so it installs and "
                                                  + "updates apps without asking each time.")
                                enabled: dialog.useCella
                                checked: dialog.aurora
                                onCheckedChanged: dialog.aurora = checked
                            }

                            TextSwitch {
                                text: qsTr("F-Droid")
                                description: qsTr("Installs free and open source apps from F-Droid's "
                                                  + "catalogue. Android asks before each install.")
                                enabled: dialog.useCella
                                checked: dialog.fdroid
                                onCheckedChanged: dialog.fdroid = checked
                            }
                        }
                    }
                }
            }
        }
    }
}
