import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window
import Sotto

// One of the first tries. They talk, and the words land in the box as they would in any program. `how` is what is being tried: "hold", "free" (two taps) or "talk" (at length).
Rectangle {
    id: root
    property string how: "hold"
    property bool untidy: false  // the part that tidies up is still being downloaded
    readonly property bool plain: untidy || hub.tidiesSoon  // or it's here, and getting ready
    readonly property var last: hub.tries.last
    property bool landed: false  // the words are in the box, which is a moment after they are known
    readonly property bool done: !!last.text && landed
    readonly property bool shows: done && !trouble.on  // or there's something about the one after it
    readonly property bool talking: engine.state === "recording"
    signal answered()  // there's something to read
    readonly property real below: result.y  // the box ends here
    Layout.fillWidth: true; implicitHeight: inside.implicitHeight + 56; radius: 20; color: Theme.green

    function begin() { hub.tries.next(); box.clear(); box.forceActiveFocus() }
    onHowChanged: begin()
    Component.onCompleted: begin()
    Connections {
        target: engine
        function onChanged() { if (root.talking && root.Window.active) box.forceActiveFocus() }
        function onChooseMicrophone() { if (hub.tries.telling) { mics.asked = true; mics.forceActiveFocus(); mics.popup.open() } }
    }
    Connections {
        target: hub.tries
        function onTried() {
            root.landed = false; landing.stop()
            if (root.last.text) landing.start()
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
                    : hub.server.llm && !root.plain ? "Say: \"Um, let's meet on Friday, no wait, Thursday at three.\" Or something of your own." : "Say: \"Um, this is me talking instead of typing.\" Or something of your own."
            }
        }
        Text {
            visible: root.plain && root.how !== "talk"; Layout.fillWidth: true; wrapMode: Text.Wrap; font.family: Theme.sans; font.pixelSize: 14; color: "#C9DDD6"
            text: "The part that tidies up is " + (root.untidy ? "still coming" : "getting ready") + ". For now, only the ums go."
        }
        ColumnLayout {
            id: result
            visible: root.done || trouble.on || mics.asked; spacing: 8
            component Line: Text { Layout.fillWidth: true; wrapMode: Text.Wrap; lineHeight: 1.35; textFormat: Text.PlainText; font.family: Theme.sans; font.pixelSize: 14; color: "#C9DDD6" }
            Heard {
                id: said
                visible: root.shows && comparable && groups.length > 0; Layout.fillWidth: true; pen: 2; color: "#FDFCF0"; faded: "#A9C4BC"
                heard: root.last.raw ?? ""; wrote: root.last.text ?? ""
            }
            Line { visible: root.shows && !said.comparable; text: "Heard: " + (root.last.raw ?? ""); maximumLineCount: 4; elide: Text.ElideRight }
            Line { visible: root.shows; text: root.done ? "Typed " + root.last.seconds.toFixed(1) + " seconds after you " + (root.last.free ? "tapped the key." : "let go.") : "" }
            Line { visible: root.shows && !!root.last.rough && !root.plain; color: "#FFDB80"; text: "This one wasn't tidied up in time, so it stands there as you said it. Try it once more." }
            Line { visible: root.shows && root.how === "free" && !root.last.free; color: "#FFDB80"; text: "That was with the key held down. Tap it twice, quickly, and you can take your hand away." }
            Trouble { id: trouble; onOnChanged: if (on) Qt.callLater(root.answered) }
            Dropdown {
                id: mics
                property bool asked: false  // for another one
                visible: asked; Layout.fillWidth: true; Layout.maximumWidth: 380; label: "Microphone"; model: hub.mics; value: hub.settings.mic
                onPicked: v => { hub.set("mic", v); asked = false; box.forceActiveFocus() }
            }
        }
    }
}
