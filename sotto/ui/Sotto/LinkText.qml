import QtQuick

// A sentence with one link in it, for the mouse, the keyboard and a screen reader.
Text {
    id: root
    property string label         // what the link does, for screen readers
    property color ring: linkColor
    signal followed()
    textFormat: Text.StyledText; wrapMode: Text.Wrap; linkColor: Theme.ink; font.family: Theme.sans; font.pixelSize: 14; color: Theme.soft
    onLinkActivated: followed()
    activeFocusOnTab: visible; Accessible.role: Accessible.Link; Accessible.name: label; Keys.onReturnPressed: followed(); Accessible.onPressAction: followed()
    Rectangle { visible: root.activeFocus; x: -6; y: -4; width: root.contentWidth + 12; height: root.height + 8; radius: 7; color: "transparent"; border.color: root.ring }
    HoverHandler { cursorShape: Qt.PointingHandCursor }
}
