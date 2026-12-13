// Copyright 2026 cella contributors
// SPDX-License-Identifier: GPL-3.0-or-later
//
// cella's step in Sailfish OS's setup wizard. jolla-startupwizard loads
// extensions/PageAfterFingerPrint.qml, if it is there and loads without errors, after the security
// code and fingerprint steps, and skips it otherwise. The wizard's next step, its network check,
// is networkCheckComponent in the wizard's main.qml, whose ids this page sees.
//
// The choices go to dconf under /apps/cella/setup/. cella-setup.service carries them out: it
// waits for the network, installs microG, Aurora Store and F-Droid from their own releases,
// then starts Android once so the apps show up in the app grid. Settings > cella has the same
// choices later.

import QtQuick 2.6
import Sailfish.Silica 1.0
import Nemo.Configuration 1.0
import Nemo.DBus 2.0

Dialog {
    id: dialog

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

    readonly property string summary: {
        if (!useCella)
            return qsTr("Android apps are not set up now. You can set them up later in Settings > cella.")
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

    acceptDestination: typeof networkCheckComponent !== "undefined" ? networkCheckComponent : null
    backNavigation: false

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

            Label {
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                wrapMode: Text.Wrap
                color: Theme.secondaryHighlightColor
                text: dialog.summary
            }

            Label {
                visible: dialog.useCella
                x: Theme.horizontalPageMargin
                width: parent.width - 2 * x
                wrapMode: Text.Wrap
                font.pixelSize: Theme.fontSizeSmall
                color: Theme.secondaryHighlightColor
                text: qsTr("The apps come from their projects' own releases, checked against each "
                           + "project's signing key, once the tablet is online.")
            }

            Button {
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

                    TextSwitch {
                        text: qsTr("Android apps (cella)")
                        description: qsTr("Sets Android up after this wizard. Off: nothing is "
                                          + "downloaded now; Settings > cella can set it up later.")
                        checked: dialog.useCella
                        onCheckedChanged: dialog.useCella = checked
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
