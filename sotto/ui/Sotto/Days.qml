import QtQuick

// How much was said on each day, as bars. The mouse or the arrow keys pick one, and it's named above them. days: [{day, words, count, mark}], the newest last. mark: what stands below that day, if anything
Item {
    id: root
    property var days: []
    readonly property string title: "Words a day" + (shown.length > 80 ? ", last three months" : "")
    readonly property real gutter: Math.max(28, top.implicitWidth + 10)
    readonly property var shown: days.slice(-Math.max(1, Math.floor((width - gutter) / 6)))  // in a narrow window fewer, not thinner ones
    readonly property real slot: (width - gutter) / Math.max(1, shown.length)
    property int picked: -1
    readonly property var at: shown[picked < 0 || picked >= shown.length ? shown.length - 1 : picked] ?? { day: "", words: 0, count: 0 }
    readonly property string told: at.day + ": " + number(at.words) + (at.words === 1 ? " word" : " words") + (at.count ? " in " + number(at.count) + (at.count === 1 ? " dictation" : " dictations") : "")
    readonly property real most: {  // a round number above the longest bar of all
        const high = Math.max(4, ...days.map(d => d.words)), ten = Math.pow(10, Math.floor(Math.log10(high)))
        return ten * [1, 2, 4, 6, 8, 10].find(n => n * ten >= high)
    }
    function number(n) { return n.toLocaleString(Qt.locale(), "f", 0) }
    function go(to) { picked = Math.max(0, Math.min(shown.length - 1, to)); Accessible.announce(told) }
    function step(by) { go((picked < 0 ? shown.length - 1 : picked) + by) }  // it begins at today
    onShownChanged: picked = -1
    implicitHeight: 218
    activeFocusOnTab: true
    onActiveFocusChanged: if (!activeFocus) picked = -1
    Accessible.role: Accessible.Chart; Accessible.name: title + ". " + told; Accessible.description: "The arrow keys go from day to day"
    Keys.onLeftPressed: step(-1)
    Keys.onRightPressed: step(1)
    Keys.onPressed: e => { if (e.key === Qt.Key_Home) go(0); else if (e.key === Qt.Key_End) go(shown.length - 1); else return; e.accepted = true }

    Text { id: head; text: root.title; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink }
    Text {
        anchors { right: parent.right; left: head.right; leftMargin: 16; baseline: head.baseline } horizontalAlignment: Text.AlignRight; elide: Text.ElideRight
        text: root.told; textFormat: Text.PlainText; font.family: Theme.sans; font.pixelSize: 14; color: root.picked < 0 ? Theme.soft : Theme.ink
    }
    Item {
        id: plot
        anchors { fill: parent; topMargin: 42; bottomMargin: 24; leftMargin: root.gutter }
        Repeater {
            model: [0, 0.5, 1]
            Item {
                required property real modelData
                y: Math.round(plot.height * (1 - modelData)); width: plot.width
                Rectangle { width: parent.width; height: 1; color: modelData ? Theme.line : Theme.faint; opacity: modelData ? 1 : 0.6 }
                Text { anchors { right: parent.left; rightMargin: 10; verticalCenter: parent.top } text: root.number(root.most * parent.modelData); font.family: Theme.sans; font.pixelSize: 12; color: Theme.faint }
            }
        }
        Text { id: top; visible: false; text: root.number(root.most); font.family: Theme.sans; font.pixelSize: 12 }
        Repeater {
            model: root.shown
            Item {
                id: day
                required property var modelData
                required property int index
                x: index * root.slot; width: root.slot; height: plot.height
                Rectangle { visible: root.picked === day.index; anchors { fill: parent; topMargin: -6 } color: Theme.ink; opacity: 0.08 }
                Item {  // round above, square on the line
                    clip: true; anchors { bottom: parent.bottom; horizontalCenter: parent.horizontalCenter } width: Math.min(24, parent.width - 2)
                    height: day.modelData.words ? Math.max(2, Math.round(plot.height * day.modelData.words / root.most)) : 0
                    Rectangle { width: parent.width; height: parent.height + radius; radius: Math.min(4, width / 2); color: Theme.bar }
                }
                Rectangle { visible: mark.visible && mark.x === 5; y: plot.height + 1; width: 1; height: 5; color: Theme.faint }
                Text {
                    id: mark
                    visible: text !== "" && x + parent.x + implicitWidth <= plot.width; x: parent.width > implicitWidth + 4 ? (parent.width - implicitWidth) / 2 : 5; y: plot.height + 5
                    text: day.modelData.mark; font.family: Theme.sans; font.pixelSize: 12; color: Theme.faint
                }
            }
        }
        MouseArea {
            anchors { fill: parent; topMargin: -10; bottomMargin: -20 } hoverEnabled: true; acceptedButtons: Qt.NoButton
            onPositionChanged: e => { const n = Math.floor(e.x / root.slot); root.picked = n >= 0 && n < root.shown.length ? n : -1 }
            onExited: root.picked = -1
        }
    }
    Rectangle { visible: root.activeFocus; anchors { fill: parent; margins: -10 } radius: 12; color: "transparent"; border.width: 2; border.color: Theme.ink }
}
