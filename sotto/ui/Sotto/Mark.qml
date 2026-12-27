import QtQuick

// What stands out about something in a list, such as "Fastest here".
Rectangle {
    property string text
    visible: text !== ""; implicitWidth: said.implicitWidth + 16; implicitHeight: 22; radius: 11; color: Theme.hover
    Text { id: said; anchors.centerIn: parent; text: parent.text; font.family: Theme.sans; font.pixelSize: 12; font.weight: Font.DemiBold; color: Theme.soft }
}
