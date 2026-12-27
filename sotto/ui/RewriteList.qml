import QtQuick
import Sotto

// What can be done with a text, at the pill, for as long as the dictation key is held. It never gets the keyboard: the digits and arrows are kept from the app in front meanwhile.
Rectangle {
    id: root
    readonly property bool on: rewrites.shown
    property real lift: 50
    // Kept while it fades out.
    property var kept: []
    function keep() { if (on) kept = rewrites.rows }
    onOnChanged: { keep(); if (on) Accessible.announce(rewrites.title + ". " + kept.map(r => (r.n ? r.n + " " : "") + r.name).join(", ")) }
    Connections {
        target: rewrites
        function onChanged() { root.keep(); list.positionViewAtIndex(rewrites.at, ListView.Contain) }
    }
    readonly property int at: rewrites.at
    onAtChanged: if (on && kept[at]) Accessible.announce(kept[at].name)

    width: 292; height: head.height + list.height + foot.height + 34; radius: 16
    color: "#161614"; border.color: "#3DFDFCF0"
    opacity: on ? 1 : 0; visible: opacity > 0
    transform: Translate { y: root.on ? 0 : 6; Behavior on y { NumberAnimation { duration: Theme.ms(120); easing.type: Easing.OutCubic } } }
    Behavior on opacity { NumberAnimation { duration: Theme.ms(90) } }
    Accessible.role: Accessible.List; Accessible.name: rewrites.title

    Text { id: head; x: 18; y: 12; text: rewrites.title; color: "#B9B7A8"; font.family: Theme.sans; font.pixelSize: 13 }
    ListView {
        id: list
        x: 6; anchors.top: head.bottom; anchors.topMargin: 6; width: parent.width - 12; height: Math.min(contentHeight, 7 * 32); clip: true; boundsBehavior: Flickable.StopAtBounds
        model: root.kept
        delegate: Item {
            id: row
            required property var modelData
            required property int index
            readonly property bool here: rewrites.at === index
            width: ListView.view.width; height: 32
            Accessible.role: Accessible.ListItem; Accessible.name: modelData.name; Accessible.selected: here
            Rectangle { anchors.fill: parent; radius: 10; color: row.here ? "#FFDB80" : over.containsMouse ? "#2C2C27" : "transparent" }
            Text { visible: row.modelData.n !== ""; x: 12; anchors.verticalCenter: parent.verticalCenter; text: row.modelData.n; color: row.here ? "#1A1A1A" : "#FFDB80"; font.family: Theme.sans; font.pixelSize: 14; font.weight: Font.DemiBold; font.features: ({ "tnum": 1 }) }
            Icon { visible: row.modelData.what !== "do"; x: 9; anchors.verticalCenter: parent.verticalCenter; name: row.modelData.what === "undo" ? "back" : "redo"; size: 14; stroke: 2; color: row.here ? "#1A1A1A" : "#B9B7A8" }
            Text { x: 32; width: parent.width - 44; anchors.verticalCenter: parent.verticalCenter; text: row.modelData.name; textFormat: Text.PlainText; elide: Text.ElideRight; color: row.here ? "#1A1A1A" : "#FDFCF0"; font.family: Theme.sans; font.pixelSize: 14; font.weight: row.here ? Font.DemiBold : Font.Normal }
            MouseArea { id: over; anchors.fill: parent; hoverEnabled: true; cursorShape: Qt.PointingHandCursor; onClicked: rewrites.choose(row.index) }
        }
    }
    Text { id: foot; x: 18; anchors.top: list.bottom; anchors.topMargin: 6; text: rewrites.hint; color: "#8F8D80"; font.family: Theme.sans; font.pixelSize: 12 }
}
