import QtQuick
import QtQuick.Controls.Basic

// A few words, one of them active, and what is below belongs to that one. The arrow keys go from one to the next, so that Tab passes all of them at once. options: [{value, label}]
Flow {
    id: root
    property var options: []
    property string value
    signal picked(string value)
    spacing: 6
    Repeater {
        id: all
        model: root.options
        AbstractButton {
            id: tab
            required property var modelData
            required property int index
            readonly property bool on: root.value === modelData.value
            implicitHeight: 34; implicitWidth: said.implicitWidth + 28; focusPolicy: on ? Qt.StrongFocus : Qt.ClickFocus
            onClicked: root.picked(modelData.value)
            Keys.onReturnPressed: click()
            Keys.onPressed: e => {
                const to = e.key === Qt.Key_Right ? index + 1 : e.key === Qt.Key_Left ? index - 1 : e.key === Qt.Key_Home ? 0 : e.key === Qt.Key_End ? all.count - 1 : -1
                if (to < 0 || to >= all.count) return
                e.accepted = true
                const next = all.itemAt(to)
                next.forceActiveFocus(Qt.TabFocusReason)  // first: Qt lets no item out of the Tab order while the cursor is in it
                root.picked(next.modelData.value)
            }
            Accessible.role: Accessible.PageTab; Accessible.name: modelData.label; Accessible.selected: on
            background: Rectangle { radius: 17; color: tab.on ? Theme.ink : tab.hovered ? Theme.hover : "transparent"; border.width: tab.visualFocus ? 2 : 1; border.color: tab.on || tab.visualFocus ? Theme.ink : Theme.line }
            contentItem: Text { id: said; text: tab.modelData.label; textFormat: Text.PlainText; font.family: Theme.sans; font.pixelSize: 14; font.weight: Font.Medium; color: tab.on ? Theme.paper : Theme.soft; horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter }
            // Black on black, the focus would be lost on the active one.
            Rectangle { visible: tab.visualFocus && tab.on; anchors.fill: parent; anchors.margins: 3; radius: 14; color: "transparent"; border.color: Theme.paper }
            HoverHandler { cursorShape: Qt.PointingHandCursor }
        }
    }
}
