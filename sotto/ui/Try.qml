import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window
import Sotto

// One of the first tries. They talk, and the words land in the box as they would in any program. `how` is what is being tried: "hold", "free" (two taps) or "talk" (at length).
Rectangle {
    id: root
    property string how: "hold"
    readonly property var last: hub.tries.last
    property bool landed: false  // the words are in the box, which is a moment after they are known
    readonly property bool done: !!last.text && landed
    readonly property bool talking: engine.state === "recording"
    signal answered()  // there's something to read
    readonly property real below: result.y  // the box ends here
    Layout.fillWidth: true; implicitHeight: inside.implicitHeight + 56; radius: 20; color: Theme.green

    function begin() { hub.tries.next(); box.clear(); box.forceActiveFocus() }
    onHowChanged: begin()
    Component.onCompleted: begin()
    Component.onDestruction: hub.tries.on = false
    Binding { target: hub.tries; property: "on"; value: root.visible && root.Window.active; restoreMode: Binding.RestoreNone }
    Connections { target: engine; function onChanged() { if (root.talking && root.Window.active) box.forceActiveFocus() } }
    Connections {
        target: hub.tries
        function onChanged() {
            root.landed = false; landing.stop()
            if (root.last.text) landing.start()
            else if (root.last.trouble) { Qt.callLater(root.answered); root.Accessible.announce(trouble.text) }
        }
    }
    function land() { landing.stop(); landed = true; said.done = 0; said.draw(); Qt.callLater(root.answered); root.Accessible.announce("Typed: " + last.text) }
    Timer { id: landing; interval: 1500; onTriggered: root.land() }  // at the latest

    ColumnLayout {
        id: inside
        anchors { left: parent.left; right: parent.right; margins: 32; verticalCenter: parent.verticalCenter } spacing: 16
        RowLayout {
            spacing: 12
            Flow {
                id: line
                Layout.fillWidth: true; spacing: 10
                component Big: Text { font.family: Theme.serif; font.pixelSize: inside.width > 480 ? 34 : 25; height: 44; verticalAlignment: Text.AlignVCenter; color: "#FDFCF0" }
                readonly property bool ends: root.talking && engine.free
                Big { text: root.how === "free" || line.ends ? "Tap" : "Hold" }
                KeyCap { held: root.talking && !engine.free; transform: Translate { y: 3 } }
                Big { text: line.ends ? "once when you're done" : root.how === "free" ? "twice and talk" : root.how === "talk" ? "or tap it twice, and talk" : "and talk" }
            }
            Bars { visible: inside.width > 400; Layout.alignment: Qt.AlignVCenter; Layout.rightMargin: 6; count: inside.width > 480 ? 9 : 7; maxHeight: 30; bands: engine.bands; live: engine.live; thinking: engine.state === "processing"; color: "#FFDB80" }
        }
        Rectangle {
            Layout.fillWidth: true; implicitHeight: Math.max(root.how === "hold" ? 84 : 112, box.implicitHeight); radius: 14; color: Theme.raised
            border.width: 2; border.color: box.activeFocus ? "#F2B93B" : "transparent"
            TextArea {
                id: box
                anchors.fill: parent; padding: 16; wrapMode: TextArea.Wrap; textFormat: TextArea.PlainText; background: null
                font.family: Theme.sans; font.pixelSize: 17; color: Theme.ink; placeholderTextColor: Theme.soft
                selectionColor: Theme.accent; selectedTextColor: Theme.accentInk; Accessible.name: "A place to try it"; Accessible.description: placeholderText
                Keys.onTabPressed: nextItemInFocusChain().forceActiveFocus(Qt.TabFocusReason)  // on to the buttons
                Keys.onBacktabPressed: nextItemInFocusChain(false).forceActiveFocus(Qt.BacktabFocusReason)
                onTextChanged: if (landing.running) root.land()
                placeholderText: root.how === "free" ? "Say what you've done today, and what is left to do."
                    : root.how === "talk" ? "Say what you'd like to do this week, and why. Half a minute or longer."
                    : hub.server.llm ? "Say: \"Um, let's meet on Friday, no wait, Thursday at three.\" Or something of your own." : "Say: \"Um, this is me talking instead of typing.\" Or something of your own."
            }
        }
        ColumnLayout {
            id: result
            visible: root.done || !!root.last.trouble; spacing: 8
            component Line: Text { Layout.fillWidth: true; wrapMode: Text.Wrap; lineHeight: 1.35; textFormat: Text.PlainText; font.family: Theme.sans; font.pixelSize: 14; color: "#C9DDD6" }
            Heard {
                id: said
                visible: root.done && comparable && groups.length > 0; Layout.fillWidth: true; pen: 2; color: "#FDFCF0"; faded: "#A9C4BC"
                heard: root.last.raw ?? ""; wrote: root.last.text ?? ""
            }
            Line { visible: root.done && !said.comparable; text: "Heard: " + (root.last.raw ?? ""); maximumLineCount: 4; elide: Text.ElideRight }
            Line { visible: root.done; text: root.done ? "Typed " + root.last.seconds.toFixed(1) + " seconds after you " + (root.last.free ? "tapped the key." : "let go.") : "" }
            Line { visible: root.done && !!root.last.rough; color: "#FFDB80"; text: "This one wasn't tidied up in time, so it stands there as you said it. Try it once more." }
            Line { visible: root.done && root.how === "free" && !root.last.free; color: "#FFDB80"; text: "That was with the key held down. Tap it twice, quickly, and you can take your hand away." }
            Line { id: trouble; visible: !!root.last.trouble; color: "#FFDB80"; text: root.last.deaf ? root.last.trouble + ". Try it once more, a little louder, or with another microphone:" : root.last.trouble ? root.last.trouble + "." : "" }
            Dropdown { visible: !!root.last.deaf; Layout.fillWidth: true; Layout.maximumWidth: 380; label: "Microphone"; model: hub.mics; value: hub.settings.mic; onPicked: v => { hub.set("mic", v); box.forceActiveFocus() } }
        }
    }
}
