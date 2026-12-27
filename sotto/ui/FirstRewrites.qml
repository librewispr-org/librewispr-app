import QtQuick
import QtQuick.Layouts
import Sotto

// The first run, for whoever wants to have texts rewritten: the model for it, and how it's done.
ColumnLayout {
    id: root
    readonly property string title: "Rewriting a text"
    readonly property string subtitle: needs.how
    readonly property bool settled: needs.model.there || needs.model.busy || !needs.model.possible
    Layout.fillWidth: true; spacing: 14
    component Strong: Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink }

    RewriteModel { id: needs }
    Card {
        visible: needs.model.there
        ColumnLayout {
            spacing: 5
            Strong { text: "It's ready" }
            Detail { text: "The model that does it is there. Try it with any text that you can mark." }
        }
    }
    Card {
        visible: rewrites.all.length > 0
        Strong { text: "What it can do" }
        Repeater {
            model: rewrites.all
            RowLayout {
                required property var modelData
                spacing: 12
                Text { text: parent.modelData.n; Layout.alignment: Qt.AlignTop; Layout.preferredWidth: 12; font.family: Theme.sans; font.pixelSize: 14; font.weight: Font.DemiBold; color: Theme.faint }
                Detail { text: parent.modelData.name; color: Theme.ink; maximumLineCount: 1; elide: Text.ElideRight }
            }
        }
        Detail { font.pixelSize: 13; text: "You can add your own on the Rewrites page, such as \"Translate it to Spanish\"." }
    }
}
