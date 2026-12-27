import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window
import Sotto

// Does the dictation key arrive, and does the microphone hear anybody? Both with one movement, and without a model: nothing is transcribed. What doesn't work can be changed right there.
Rectangle {
    id: root
    property bool arrived: false
    property bool heard: false
    property bool deaf: false       // they held it, and there was no voice
    property bool forbidden: false  // because the system doesn't let LibreWispr listen
    property bool asked: false      // macOS asks for the microphone while the key is held for the first time, and until there's an answer it hears nothing
    property bool once: false
    property bool another: false    // a key went down, but not this one
    readonly property bool done: arrived && heard
    readonly property bool talking: engine.state === "recording"
    Layout.fillWidth: true; implicitHeight: inside.implicitHeight + 56; radius: 20; color: Theme.green
    focus: true

    Connections {
        target: engine
        function onChanged() {
            if (!root.talking || !root.Window.active) return
            stray.stop(); root.another = false
            if (!root.arrived && !engine.free) { root.arrived = true; root.Accessible.announce("The key works.") }  // free: the pill was clicked
        }
        function onRehearsed(heard) {
            root.heard = root.heard || heard; root.deaf = !heard; root.asked = !heard && !root.once && Qt.platform.os === "osx"; root.once = true; root.forbidden = !heard && hub.micForbidden()
            root.Accessible.announce(heard ? "The microphone hears you." : mic.detail)
        }
    }
    // The window gets every key while it's in front. If one comes here and not to the part that listens for the dictation key, it was another one, most often the same on the left.
    Timer { id: stray; interval: 300; onTriggered: root.another = !root.arrived && hub.permission === "" }
    Keys.onPressed: e => { if (!e.isAutoRepeat && ![Qt.Key_Tab, Qt.Key_Backtab, Qt.Key_Return, Qt.Key_Escape].includes(e.key)) stray.restart(); e.accepted = false }

    component Point: RowLayout {
        id: row
        property bool good: false
        property string label
        property string detail
        property bool wrong: false
        default property alias control: slot.data
        Layout.fillWidth: true; spacing: 14
        Rectangle {
            implicitWidth: 26; implicitHeight: 26; radius: 13; color: row.good ? "#FFDB80" : "transparent"; border.width: row.good ? 0 : 1.5; border.color: "#5E8A81"
            Icon { anchors.centerIn: parent; visible: row.good; name: "check"; size: 15; stroke: 2.4; color: "#1A1A1A" }
        }
        ColumnLayout {
            spacing: 3
            Text { text: row.label; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: "#FDFCF0" }
            Text { Layout.fillWidth: true; text: row.detail; textFormat: Text.PlainText; wrapMode: Text.Wrap; lineHeight: 1.25; font.family: Theme.sans; font.pixelSize: 14; color: row.wrong ? "#FFDB80" : "#C9DDD6" }
        }
        RowLayout { id: slot; spacing: 8 }
    }
    ColumnLayout {
        id: inside
        anchors { left: parent.left; right: parent.right; margins: 32; verticalCenter: parent.verticalCenter } spacing: 20
        RowLayout {
            spacing: 12
            Flow {
                Layout.fillWidth: true; spacing: 10
                component Big: Text { font.family: Theme.serif; font.pixelSize: inside.width > 480 ? 34 : 25; height: 44; verticalAlignment: Text.AlignVCenter; color: "#FDFCF0" }
                Big { text: "Hold" }
                KeyCap { held: root.talking; transform: Translate { y: 3 } }
                Big { text: "and say something" }
            }
            Bars { visible: inside.width > 400; Layout.alignment: Qt.AlignVCenter; Layout.rightMargin: 6; count: inside.width > 480 ? 9 : 7; maxHeight: 34; bands: engine.bands; live: engine.live; color: "#FFDB80" }
        }
        Point {
            id: key
            readonly property bool ours: hub.hotkeys.some(k => k.label === engine.hotkeyLabel)  // on some desktops, their own settings say which key it is
            good: root.arrived; label: "The key"; wrong: root.another
            detail: root.arrived ? "It works." : root.another ? "That was another key, not " + engine.hotkeyLabel + ". You can also choose another one here."
                : ours ? "It turns gold. No such key on your keyboard? Choose another." : "It turns gold when you press it."
            Dropdown { visible: key.ours; implicitWidth: inside.width > 560 ? 180 : 150; label: "Dictation key"; model: hub.hotkeys; value: hub.settings.hotkey; onPicked: v => { hub.set("hotkey", v); root.arrived = root.another = false; root.forceActiveFocus() } }
        }
        Point {
            id: mic
            good: root.heard; label: "The microphone"; wrong: root.deaf
            detail: root.forbidden ? (Qt.platform.os === "osx" ? "macOS" : "Windows") + " keeps it from LibreWispr. Allow it in the settings, then hold the key once more."
                : root.asked ? "No voice came through. If macOS has just asked you, hold the key once more." : root.deaf ? "No voice came through. Speak up, or choose another one." : root.heard ? "It hears you." : "The bars move. Nothing you say here is written down."
            Btn { visible: root.forbidden; text: "Open settings"; onClicked: hub.openMicSettings() }
            Dropdown { visible: !root.forbidden; implicitWidth: inside.width > 560 ? 180 : 150; label: "Microphone"; model: hub.mics; value: hub.settings.mic; onPicked: v => { hub.set("mic", v); root.heard = root.deaf = false; root.forceActiveFocus() } }
        }
    }
}
