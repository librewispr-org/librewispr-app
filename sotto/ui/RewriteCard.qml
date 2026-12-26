import QtQuick
import Sotto

// After a text was rewritten: what was done, what changed, and the way back. It goes by itself, and as soon as somebody types or clicks somewhere else.
Rectangle {
    id: root
    property bool free: true      // nothing else wants this place
    property real room: 400       // the widest it can be
    property real lift: 30
    readonly property bool on: rewrites.card && free
    readonly property bool hovered: hover.hovered
    onHoveredChanged: rewrites.linger(hovered)
    property var kept: ({ title: "", detail: "", undo: "", again: false, changes: "", read: "" })
    property bool open: false
    function keep() { if (!on) return; kept = rewrites.view; open = rewrites.looking }
    onOnChanged: { keep(); if (on) Accessible.announce(kept.title + ", " + kept.detail) }
    Connections { target: rewrites; function onChanged() { root.keep() } }

    width: Math.ceil(open ? room : Math.min(room, Math.max(words.implicitWidth, 60) + buttons.width + 46)); height: 52 + (open ? page.height + 8 : 0); radius: 16
    color: "#161614"; border.color: "#3DFDFCF0"
    opacity: on ? 1 : 0; visible: opacity > 0
    transform: Translate { y: root.on ? 0 : 6; Behavior on y { NumberAnimation { duration: Theme.ms(120); easing.type: Easing.OutCubic } } }
    Behavior on opacity { NumberAnimation { duration: Theme.ms(110) } }
    Accessible.role: Accessible.AlertMessage; Accessible.name: kept.title + ", " + kept.detail

    component Small: Rectangle {
        id: small
        property string label
        property string hint: label
        property bool strong: false
        signal acted()
        width: name.implicitWidth + 24; height: 30; radius: 15
        color: strong ? (tap.containsMouse ? "#FFEBB8" : "#FFDB80") : tap.containsMouse ? "#3A3A35" : "#2C2C27"; scale: tap.pressed ? 0.95 : 1
        Accessible.role: Accessible.Button; Accessible.name: hint; Accessible.onPressAction: acted()
        Text { id: name; anchors.centerIn: parent; text: small.label; color: small.strong ? "#1A1A1A" : "#FDFCF0"; font.family: Theme.sans; font.pixelSize: 13; font.weight: Font.DemiBold }
        MouseArea { id: tap; anchors.fill: parent; anchors.margins: -3; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: small.acted() }
    }
    Flickable {
        id: page
        visible: root.open; x: 18; y: 14; width: parent.width - 30; height: Math.min(contentHeight, 214); contentHeight: changes.implicitHeight; clip: true; boundsBehavior: Flickable.StopAtBounds
        Text {
            id: changes
            width: page.width - 12; text: root.kept.changes; textFormat: Text.StyledText; wrapMode: Text.Wrap; lineHeight: 1.25; color: "#FDFCF0"; font.family: Theme.sans; font.pixelSize: 14
            Accessible.role: Accessible.StaticText; Accessible.name: root.kept.read
        }
        Rectangle { visible: page.contentHeight > page.height; x: page.width - 4; y: page.contentY + page.visibleArea.yPosition * page.height; width: 4; height: page.visibleArea.heightRatio * page.height; radius: 2; color: "#55554C" }
    }
    Column {
        id: words
        x: 18; anchors.bottom: parent.bottom; anchors.bottomMargin: 26 - height / 2; width: Math.min(implicitWidth, root.width - buttons.width - 40); spacing: 1
        Text { width: Math.min(implicitWidth, root.room - buttons.width - 40); text: root.kept.title; textFormat: Text.PlainText; elide: Text.ElideRight; color: "#FDFCF0"; font.family: Theme.sans; font.pixelSize: 14; font.weight: Font.DemiBold }
        Text { width: Math.min(implicitWidth, root.room - buttons.width - 40); text: root.kept.detail; textFormat: Text.PlainText; elide: Text.ElideRight; color: "#B9B7A8"; font.family: Theme.sans; font.pixelSize: 13 }
    }
    Row {
        id: buttons
        anchors { right: parent.right; rightMargin: 10; bottom: parent.bottom; bottomMargin: 11 } spacing: 6
        Small { label: root.open ? "Hide" : "What changed"; onActed: rewrites.look() }
        Small { visible: root.kept.again; label: "Again"; hint: "Again, in other words"; onActed: rewrites.again() }
        Small { label: root.kept.undo; strong: true; onActed: rewrites.undo() }
        Item {
            width: 20; height: 30
            Accessible.role: Accessible.Button; Accessible.name: "Close"; Accessible.onPressAction: rewrites.close()
            Icon { anchors.centerIn: parent; name: "x"; size: 13; stroke: 2.2; color: shut.containsMouse ? "#FDFCF0" : "#8F8D80" }
            MouseArea { id: shut; anchors.fill: parent; anchors.margins: -3; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: rewrites.close() }
        }
    }
    HoverHandler { id: hover }
}
