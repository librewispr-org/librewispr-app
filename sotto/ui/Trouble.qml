import QtQuick
import QtQuick.Layouts
import Sotto

// What the pill would say, on the page where somebody is trying things out: the same words and the same button.
RowLayout {
    id: root
    readonly property var message: hub.tries.message
    readonly property bool on: !!message.said
    visible: on; Layout.fillWidth: true; spacing: 16
    onMessageChanged: if (message.said) root.Accessible.announce(message.said + ". " + message.detail)
    ColumnLayout {
        spacing: 3
        Text { Layout.fillWidth: true; text: root.message.said ?? ""; textFormat: Text.PlainText; wrapMode: Text.Wrap; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: "#FFDB80" }
        Text { visible: text !== ""; Layout.fillWidth: true; text: root.message.detail ?? ""; textFormat: Text.PlainText; wrapMode: Text.Wrap; lineHeight: 1.25; font.family: Theme.sans; font.pixelSize: 14; color: "#C9DDD6" }
    }
    Btn { visible: !!root.message.button; text: root.message.button ?? ""; onClicked: engine.act() }
}
