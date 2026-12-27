import QtQuick
import QtQuick.Layouts
import Sotto

// The first run, for whoever wants notes: calls. What a Mac has to allow for that is asked here, and not when a call has begun.
ColumnLayout {
    id: root
    readonly property string title: "When a call begins"
    readonly property string subtitle: capture.canSee ? "LibreWispr can offer to take notes as soon as you're in a call. It never starts by itself." : "LibreWispr takes notes when you tell it to. It never starts by itself."
    readonly property bool settled: capture.permission === ""
    readonly property bool byKey: engine.lastLabel !== "" && hub.settings.notes_key !== "" && !engine.typedInstead[hub.settings.notes_key]
    Layout.fillWidth: true; spacing: 14
    Timer { running: root.visible && capture.canHear; interval: 1500; repeat: true; triggeredOnStart: true; onTriggered: capture.lookAtPermission() }
    component Strong: Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink }

    Rectangle {
        visible: capture.permission !== ""; Layout.fillWidth: true; implicitHeight: ask.implicitHeight + 32; radius: 16; color: Theme.accent
        RowLayout {
            id: ask
            anchors { left: parent.left; right: parent.right; margins: 20; verticalCenter: parent.verticalCenter } spacing: 16
            Text {
                Layout.fillWidth: true; wrapMode: Text.Wrap; lineHeight: 1.3; font.family: Theme.sans; font.pixelSize: 14; color: Theme.accentInk
                text: capture.permission + " LibreWispr looks only at the window you choose, and only while it takes notes. If macOS asks, let it reopen LibreWispr: it goes on here."
            }
            Btn { text: "Allow"; onClicked: capture.allow() }
        }
    }
    SettingRow {
        visible: capture.canSee; last: true; title: "Offer to take notes when a call starts"; detail: "The pill asks once for each call. To notice one, LibreWispr looks at the titles of your windows, and at whether another program is using the microphone."
        Toggle { checked: hub.settings.offer_calls; onClicked: hub.set("offer_calls", checked) }
    }
    Card {
        ColumnLayout {
            spacing: 5
            Strong { text: "Ask the others first" }
            Detail { text: capture.rule }
        }
    }
    Card {
        ColumnLayout {
            spacing: 5
            Strong { text: "Or start it yourself" }
            Detail {
                text: (root.byKey && capture.canSee ? "Hold " + engine.hotkeyLabel + " and press " + hub.settings.notes_key.toUpperCase() + " to take notes of the window in front." : "Right-click the pill and choose \"Take notes of a window\".")
                    + " That works for lectures and videos too. The notes are on the Recordings page, also while they are being written."
            }
        }
    }
}
