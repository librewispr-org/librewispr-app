import QtQuick
import QtQuick.Window
import Sotto

// What agents are waiting for, above the pill. They write these texts, so all of it is plain text, and a command is shown whole.
Window {
    id: root
    property int centre
    property int base   // the lowest line it may use, or the highest one
    property bool under: false  // it begins at that line, below the pill
    property rect area: Qt.rect(-100000, -100000, 200000, 200000)  // of the screen. All of the card has to be in it
    property var v: ({ id: 0, who: "", verb: "", next: "", text: "", exact: false, choices: [], keys: [], enter: false, hint: "", sending: 0, yes: false, no: false, zero: false, talk: "", later: false })
    readonly property bool up: v.id !== 0
    readonly property bool still: Theme.still  // less movement
    function look() {
        if (JSON.stringify(cards.view) === JSON.stringify(v)) return
        const other = cards.view.id !== v.id
        v = cards.view
        if (!other || !up) return
        if (!still) rise.restart()
        time.share = 1
        shrink.stop()
        if (v.sending && !still) shrink.start()
    }
    Connections { target: cards; function onChanged() { root.look() } }
    // What isn't all on the screen can't be allowed.
    Binding { target: cards; property: "shown"; value: root.visible && root.y >= root.Screen.virtualY && root.y + card.height <= root.area.y + root.area.height && !code.truncated }

    width: 440; height: card.height + 6
    x: Math.max(area.x + 6, Math.min(area.x + area.width - 6 - width, centre - width / 2)); y: Math.max(area.y + 6, Math.min(area.y + area.height - 6 - card.height, under ? base : base - card.height))
    visible: up && deck.top === "agent"
    color: "transparent"
    flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus | Qt.X11BypassWindowManagerHint | Qt.Tool
    title: "LibreWispr card"

    component Words: Text { textFormat: Text.PlainText; wrapMode: Text.Wrap; color: "#FDFCF0"; font.family: Theme.sans; font.pixelSize: 14 }
    // A key like the one in the first run. Only Enter is filled, because only that allows something.
    component Key: Rectangle {
        property string label
        property bool filled
        width: Math.max(22, cap.implicitWidth + 14); height: 22; radius: 6; color: filled ? "#A9A697" : "#262622"
        Rectangle {
            width: parent.width; height: 20; radius: 6; color: parent.filled ? "#FDFCF0" : "#3A3A35"
            Text { id: cap; anchors.centerIn: parent; text: parent.parent.label; textFormat: Text.PlainText; font.family: Theme.sans; font.pixelSize: 12; font.weight: Font.DemiBold; color: parent.parent.filled ? "#1A1A1A" : "#FDFCF0" }
        }
    }

    component Plain: Rectangle {
        property string label
        property string number  // the key for it, together with the two others
        signal clicked()
        width: words.width + 28; height: 32; radius: 16; color: over.containsMouse ? "#4A4A43" : "#3A3A35"
        Accessible.role: Accessible.Button; Accessible.name: label; Accessible.onPressAction: clicked()
        Row {
            id: words
            anchors.centerIn: parent; spacing: 7
            Words { visible: text !== ""; text: parent.parent.number; color: "#FFDB80"; font.weight: Font.DemiBold }
            Words { text: parent.parent.label; wrapMode: Text.NoWrap; font.weight: Font.DemiBold }
        }
        MouseArea { id: over; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: parent.clicked() }
    }

    Rectangle {
        id: card
        width: root.width; height: col.implicitHeight + 32
        radius: 16; color: "#161614"; border.color: root.v.sending ? "#FFDB80" : "#3DFDFCF0"
        NumberAnimation on y { id: rise; from: 6; to: 0; duration: 120; easing.type: Easing.OutCubic; running: false }
        Accessible.role: Accessible.AlertMessage
        Accessible.name: root.v.who + " " + root.v.verb + ": " + root.v.text

        Column {
            id: col
            x: 18; y: 16; width: parent.width - 36; spacing: 12
            Item {
                width: parent.width; height: Math.max(18, title.height)
                Row {
                    id: title
                    spacing: 4; width: parent.width - side.width - 10
                    Words { id: who; objectName: "who"; width: Math.min(implicitWidth, Math.max(title.width * 0.45, title.width - (verb.text ? verb.implicitWidth + 4 : 0))); text: root.v.who; font.pixelSize: 13; font.weight: Font.DemiBold; color: "#FFDB80" }
                    Words { id: verb; objectName: "verb"; text: root.v.verb; font.pixelSize: 13; color: "#B9B7A8"; width: Math.min(implicitWidth, title.width - who.width - 4) }  // both whole, over more lines if need be: this is who asks, and for what
                }
                Row {
                    id: side
                    anchors.right: parent.right; spacing: 10; height: 18
                    Words { objectName: "next"; text: root.v.next; width: Math.min(implicitWidth, col.width * 0.34); wrapMode: Text.NoWrap; elide: Text.ElideRight; font.pixelSize: 13; color: "#B9B7A8"; anchors.verticalCenter: parent.verticalCenter }
                    Icon {
                        visible: root.v.later; name: "x"; size: 13; stroke: 2.2; color: away.containsMouse ? "#FDFCF0" : "#B9B7A8"; anchors.verticalCenter: parent.verticalCenter
                        Accessible.role: Accessible.Button; Accessible.name: "Later"; Accessible.onPressAction: cards.later()
                        MouseArea { id: away; anchors.fill: parent; anchors.margins: -10; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: cards.later() }
                    }
                }
            }
            Words { visible: text !== "" && !root.v.exact; width: parent.width; text: root.v.text; font.pixelSize: 16; lineHeightMode: Text.FixedHeight; lineHeight: 22; maximumLineCount: 6; elide: Text.ElideRight }
            Rectangle {
                visible: root.v.exact; width: parent.width; height: code.implicitHeight + 18; radius: 9; color: "#262622"
                Words {  // comes with its lines already broken. Wrapping again is for a font that is wider than all we know
                    id: code
                    objectName: "command"
                    x: 10; y: 11; width: parent.width - 20; text: root.v.exact ? root.v.text : ""; font.pixelSize: 13; lineHeight: 1.35; wrapMode: Text.WrapAnywhere
                    font.family: Qt.platform.os === "windows" ? "Consolas" : Qt.platform.os === "osx" ? "Menlo" : "monospace"
                }
            }
            Flow {
                visible: root.v.choices.length > 0; width: parent.width; spacing: 8
                Repeater {
                    model: root.v.choices
                    Rectangle {
                        id: choice
                        required property int index
                        required property string modelData
                        readonly property bool numbered: root.v.choices.length > 1 || !root.v.enter
                        width: Math.min(row.implicitWidth + 28, col.width); height: 32; radius: 16; color: tap.containsMouse ? "#4A4A43" : "#3A3A35"
                        Accessible.role: Accessible.Button; Accessible.name: (numbered ? index + 1 + ", " : "") + modelData; Accessible.onPressAction: cards.pick(index)
                        Row {
                            id: row
                            x: 14; height: parent.height; spacing: 7
                            Words { visible: choice.numbered; text: choice.index + 1; color: "#FFDB80"; font.weight: Font.DemiBold; anchors.verticalCenter: parent.verticalCenter }
                            Words { text: choice.modelData; width: Math.min(implicitWidth, col.width - 46); wrapMode: Text.NoWrap; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter }
                        }
                        MouseArea { id: tap; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: cards.pick(choice.index) }
                    }
                }
            }
            Rectangle {
                id: time
                property real share: 1
                visible: root.v.sending > 0; height: 3; radius: 1.5; color: "#FFDB80"; width: col.width * share
                NumberAnimation { id: shrink; target: time; property: "share"; from: 1; to: 0; duration: Math.max(1, root.v.sending) }
            }
            Item {
                visible: root.v.hint !== "" || buttons.width > 0; width: parent.width; height: 32
                Row {
                    id: caps
                    spacing: 5; height: parent.height
                    Repeater { model: root.v.keys; Key { required property string modelData; label: modelData; anchors.verticalCenter: parent.verticalCenter } }
                    Key { visible: root.v.enter; label: "Enter"; filled: true; anchors.verticalCenter: parent.verticalCenter }
                }
                Words {
                    x: caps.width ? caps.width + 9 : 0; width: parent.width - x - (buttons.width ? buttons.width + 8 : 0)
                    text: root.v.hint; color: "#D9D7C8"; wrapMode: Text.NoWrap; elide: Text.ElideRight; anchors.verticalCenter: parent.verticalCenter
                }
                Row {  // No is always in the same place
                    id: buttons
                    anchors.right: parent.right; spacing: 8
                    Plain { visible: root.v.yes; objectName: "yes"; label: "Yes"; Accessible.name: "Yes, allow it"; onClicked: cards.agree() }
                    Plain { visible: root.v.no; objectName: "no"; label: "No"; number: root.v.zero ? "0" : ""; Accessible.name: (number ? number + ", " : "") + "No, don't allow it"; onClicked: cards.refuse() }
                    Plain { visible: root.v.talk !== "" && root.v.choices.length > 0; objectName: "talk"; label: root.v.talk; onClicked: cards.talk() }
                    Rectangle {
                        visible: root.v.talk !== "" && !root.v.choices.length; width: label.implicitWidth + 28; height: 32; radius: 16; color: press.containsMouse ? "#FFEBB8" : "#FFDB80"
                        Accessible.role: Accessible.Button; Accessible.name: root.v.talk; Accessible.onPressAction: cards.talk()
                        Text { id: label; anchors.centerIn: parent; text: root.v.talk; textFormat: Text.PlainText; color: "#1A1A1A"; font.family: Theme.sans; font.pixelSize: 14; font.weight: Font.DemiBold }
                        MouseArea { id: press; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: cards.talk() }
                    }
                }
            }
        }
    }
}
