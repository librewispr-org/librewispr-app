import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// Something that can be ticked, with what it means. A click anywhere on it does.
AbstractButton {
    id: root
    property string detail
    property string standing  // how it stands already, such as "Set up"
    property bool settled: false  // then there's nothing left to tick
    Layout.fillWidth: true; implicitHeight: contentItem.implicitHeight + 32; padding: 16; leftPadding: 20; rightPadding: 20
    checkable: true; focusPolicy: Qt.TabFocus; hoverEnabled: !settled; enabled: !settled
    Accessible.role: Accessible.CheckBox; Accessible.name: text; Accessible.description: [standing, detail].filter(t => t).join(". ")
    Keys.onReturnPressed: click()
    background: Rectangle {
        radius: 16; color: root.hovered ? Theme.hover : Theme.raised
        border.width: root.visualFocus ? 3 : root.checked ? 2 : 1; border.color: root.checked || root.visualFocus ? Theme.ink : root.hovered ? Theme.faint : Theme.line
        Behavior on color { ColorAnimation { duration: Theme.quick } }
    }
    contentItem: RowLayout {
        spacing: 18
        ColumnLayout {
            spacing: 5
            Text { text: root.text; textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink }
            Detail { visible: text !== ""; text: root.detail }
        }
        RowLayout {
            visible: root.standing !== ""; spacing: 5
            Icon { name: "check"; size: 14; stroke: 2.4; color: Theme.good }
            Text { text: root.standing; font.family: Theme.sans; font.pixelSize: 14; font.weight: Font.DemiBold; color: Theme.good }
        }
        Rectangle {
            visible: !root.settled; implicitWidth: 26; implicitHeight: 26; radius: 8; color: root.checked ? Theme.accent : "transparent"
            border.width: 1.5; border.color: root.checked ? Qt.darker(Theme.accent, 1.12) : Theme.faint
            Icon { anchors.centerIn: parent; visible: root.checked; name: "check"; size: 15; stroke: 2.6; color: Theme.accentInk }
        }
    }
    HoverHandler { enabled: !root.settled; cursorShape: Qt.PointingHandCursor }
}
