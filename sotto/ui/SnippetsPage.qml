import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Sotto

Page {
    id: page
    property int changing: 0  // the snippet that is in the form at the top
    property var was: ({ trigger: "", text: "", shown: true })
    unsaved: trigger.text.trim() !== was.trigger.trim() || body.text.trim() !== was.text.trim() || changing && shown.checked !== was.shown ? "your snippet" : ""
    function change(snippet) {
        changing = snippet ? snippet.id : 0; trigger.text = snippet ? snippet.trigger : ""; body.text = snippet ? snippet.text : ""
        shown.checked = !snippet || snippet.formatted === 1 || !hub.isShaped(snippet.text)  // one from before there was any formatting stays as it is, unless somebody wants it now
        was = { trigger: trigger.text, text: body.text, shown: shown.checked }
        if (snippet) { contentY = 0; body.area.forceActiveFocus() }
    }
    function back() { if (!changing) return false; change(null); return true }
    title: "Snippets"
    subtitle: "Say a short phrase and get the long version: a link, an address, a prompt you use all the time."
    Rectangle {
        Layout.fillWidth: true; Layout.bottomMargin: 20; implicitHeight: form.implicitHeight + 36; radius: 16; color: Theme.raised; border.color: Theme.line
        ColumnLayout {
            id: form
            anchors { fill: parent; margins: 18 } spacing: 10
            Field { id: trigger; Layout.fillWidth: true; placeholderText: "When I say, for example \"my calendar link\"" }
            Write {
                id: body
                Layout.fillWidth: true; placeholder: "Type this, or paste it, for example your signature out of a mail"
                Item { Layout.fillWidth: true }
                Btn { visible: page.changing > 0; text: "Cancel"; Layout.rightMargin: 8; onClicked: page.change(null) }
                Btn {
                    id: save
                    text: page.changing ? "Save changes" : "Save snippet"; primary: true; enabled: trigger.text.trim() !== "" && body.text.trim() !== ""
                    onClicked: { if (page.changing) hub.changeSnippet(page.changing, trigger.text, body.text, shown.checked); else hub.addSnippet(trigger.text, body.text, shown.checked); page.change(null) }
                }
            }
            RowLayout {
                visible: hub.isShaped(body.text); spacing: 12
                Toggle { id: shown; label: "Formatted"; checked: true; Layout.alignment: Qt.AlignTop }
                Detail {
                    font.pixelSize: 13
                    text: shown.checked ? "Mail and documents show this formatted. Where only plain text goes, bold words lose their signs and a link shows its address. Terminals and code editors get it as it stands here."
                        : "Not formatted. It arrives letter for letter as it stands here."
                }
            }
        }
    }
    Empty { visible: hub.snippets.length === 0; Layout.topMargin: 16; text: "What do you type every week?" }
    Repeater {
        model: hub.snippets
        Rectangle {
            id: row
            required property var modelData
            Layout.fillWidth: true; Layout.leftMargin: -14; Layout.rightMargin: -14; implicitHeight: col.implicitHeight + 26; radius: 12; color: over.hovered || page.changing === modelData.id ? Theme.hover : "transparent"
            HoverHandler { id: over }
            Column {
                id: col
                x: 14; y: 13; width: parent.width - 108; spacing: 3
                Text { textFormat: Text.PlainText; text: row.modelData.trigger; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink; width: parent.width; elide: Text.ElideRight }
                SaidShort { size: 14; text: row.modelData.looks || row.modelData.text; textFormat: row.modelData.looks ? Text.StyledText : Text.PlainText; linkColor: Theme.ink; width: parent.width; maximumLineCount: 3 }
            }
            Row {
                anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter } opacity: over.hovered || children.some(b => b.visualFocus) ? 1 : 0
                IconBtn { glyph: "pen"; text: "Edit"; onClicked: page.change(row.modelData) }
                Bin { onBinned: { if (page.changing === row.modelData.id) page.change(null); hub.deleteSnippet(row.modelData.id) } }
            }
        }
    }
}
