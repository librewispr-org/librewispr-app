import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Sotto

Page {
    id: page
    property string changing: ""     // the one that is in the form, "new", or "" while there's no form
    property var was: ({ name: "", order: "" })
    unsaved: changing !== "" && (name.text.trim() !== was.name.trim() || order.text.trim() !== was.order.trim()) ? "your rewrite" : ""
    property bool ready: false       // it came with LibreWispr, so it can be put back
    readonly property bool byKey: engine.lastLabel !== "" && hub.settings.rewrite_key !== "" && !engine.typedInstead[hub.settings.rewrite_key]
    readonly property var model: rewrites.model
    function change(entry) {
        changing = entry ? entry.id : "new"; ready = !!entry && entry.changed
        name.text = entry ? entry.name : ""; order.text = entry ? entry.order : ""
        was = { name: name.text, order: order.text }
        contentY = 0; (entry ? order : name).forceActiveFocus()
    }
    function back() { if (changing === "") return false; changing = ""; more.forceActiveFocus(); return true }
    title: "Rewrites"
    subtitle: (byKey ? "Mark some text in any app, hold " + engine.hotkeyLabel + " and press " + hub.settings.rewrite_key.toUpperCase() + ". When you let go, the first of these is done. Keep the key down to choose another one."
        : engine.lastLabel !== "" ? "Mark some text in any app, right-click the pill and choose what to do with it."
        : "Mark some text in any app, right-click the pill and choose what to do with it. Or put librewispr rewrite on a key in your desktop's settings.")

    component Body: Text { Layout.fillWidth: true; wrapMode: Text.Wrap; lineHeight: 1.35; textFormat: Text.PlainText; font.family: Theme.sans; font.pixelSize: 14; color: Theme.soft }
    Card {
        visible: !page.model.there; Layout.bottomMargin: 18
        RowLayout {
            spacing: 14
            ColumnLayout {
                spacing: 5
                Text { Layout.fillWidth: true; wrapMode: Text.Wrap; text: "This needs a model of its own"; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink }
                Body {
                    text: page.model.possible ? "The one for clean-up can only tidy up dictation. " + page.model.name + " follows instructions, runs on this computer, and your text stays here." : "Set up a server or an API key on the Models page."
                }
            }
            Btn {
                primary: !page.model.busy; enabled: !page.model.busy
                text: page.model.busy ? Math.floor(page.model.share * 100) + "%" : page.model.possible ? "Download, " + page.model.size : "Open Models"
                onClicked: page.model.possible ? rewrites.fetch() : hub.openPage("models")
            }
        }
        Progress { visible: page.model.busy; value: page.model.share; Layout.fillWidth: true; Layout.topMargin: 6 }
        Body { visible: text !== ""; color: page.model.trouble ? Theme.bad : Theme.soft; text: page.model.trouble || page.model.waits }
    }
    Card {
        visible: page.changing !== ""; Layout.bottomMargin: 18
        Field { id: name; Layout.fillWidth: true; placeholderText: "Name, for example \"In Spanish\""; maximumLength: 40 }
        ScrollView {
            Layout.fillWidth: true; Layout.preferredHeight: 116; Layout.topMargin: 4
            TextArea {
                id: order
                placeholderText: "What to do with the text, in your own words: \"Translate it to Spanish. Say tú, not usted.\""; Accessible.name: "What to do with the text"; wrapMode: TextEdit.Wrap; padding: 13; textFormat: TextEdit.PlainText
                font.family: Theme.sans; font.pixelSize: 14; color: Theme.ink; placeholderTextColor: Theme.faint
                selectionColor: Theme.accent; selectedTextColor: Theme.accentInk
                KeyNavigation.priority: KeyNavigation.BeforeItem; KeyNavigation.tab: save
                background: Rectangle { radius: 11; color: Theme.well; border.color: order.activeFocus ? Theme.ink : Theme.line }
            }
        }
        RowLayout {
            Layout.topMargin: 6; spacing: 10
            Btn { visible: page.ready; text: "As it was at first"; onClicked: { rewrites.asBefore(page.changing); page.back() } }
            Item { Layout.fillWidth: true }
            Btn { text: "Cancel"; onClicked: page.back() }
            Btn {
                id: save
                text: "Save"; primary: true; enabled: name.text.trim() !== "" && order.text.trim() !== ""
                onClicked: { rewrites.save(page.changing === "new" ? "" : page.changing, name.text, order.text); page.back() }
            }
        }
    }
    Empty { visible: rewrites.all.length === 0; Layout.topMargin: 16; text: "Nothing is saved." }
    Repeater {
        model: rewrites.all
        Rectangle {
            id: row
            required property var modelData
            required property int index
            Layout.fillWidth: true; Layout.leftMargin: -14; Layout.rightMargin: -14; implicitHeight: col.implicitHeight + 26; radius: 12; color: over.hovered || page.changing === modelData.id ? Theme.hover : "transparent"
            HoverHandler { id: over }
            Text { x: 14; y: 12; width: 24; text: row.modelData.n; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; font.features: ({ "tnum": 1 }); color: Theme.dim(over.hovered) }
            Column {
                id: col
                x: 42; y: 13; width: parent.width - 208; spacing: 3
                Text { textFormat: Text.PlainText; text: row.modelData.name; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink; width: parent.width; elide: Text.ElideRight }
                Text { textFormat: Text.PlainText; text: row.modelData.what; width: parent.width; wrapMode: Text.Wrap; maximumLineCount: 2; elide: Text.ElideRight; lineHeight: 1.3; font.family: Theme.sans; font.pixelSize: 14; color: Theme.soft }
            }
            Row {
                id: tools
                anchors { right: parent.right; rightMargin: 6; verticalCenter: parent.verticalCenter } opacity: over.hovered || children.some(b => b.visualFocus) ? 1 : 0
                IconBtn { glyph: "up"; text: "Move up"; enabled: row.index > 0; opacity: enabled ? 1 : 0.3; onClicked: rewrites.move(row.modelData.id, -1) }
                IconBtn { glyph: "down"; text: "Move down"; enabled: row.index < rewrites.all.length - 1; opacity: enabled ? 1 : 0.3; onClicked: rewrites.move(row.modelData.id, 1) }
                IconBtn { glyph: "pen"; text: "Edit"; onClicked: page.change(row.modelData) }
                Bin { onBinned: { if (page.changing === row.modelData.id) page.back(); hub.deleteRewrite(row.modelData.id) } }
            }
        }
    }
    RowLayout {
        Layout.topMargin: 12; Layout.bottomMargin: 18; spacing: 10
        Btn { id: more; text: "Add your own"; onClicked: page.change(null) }
        Btn { visible: rewrites.missing > 0; text: "Bring back the ready ones"; onClicked: rewrites.bringBack() }
    }
    SettingRow {
        visible: engine.lastLabel !== ""; title: "Key for rewriting"
        detail: "Together with the dictation key. You can also talk first and press it before you let go: then what you've just said is rewritten, and only that is typed. This works in a terminal too." + (engine.typedInstead[hub.settings.rewrite_key] || "")
        Dropdown {
            readonly property var taken: [hub.settings.fix_key, hub.settings.notes_key, hub.settings.ask_key, hub.settings.hide_key]
            width: 120; model: ["", ..."ABCDEFGHIJKLMNOPQRSTUVWXYZ"].map(l => ({ value: l.toLowerCase(), label: l || "No key" })).filter(l => !l.value || !taken.includes(l.value))
            value: hub.settings.rewrite_key; onPicked: v => hub.set("rewrite_key", v)
        }
    }
    SettingRow {
        last: true; title: "Afterwards"
        detail: "The new text takes the place of the old one, and a small card at the pill shows what changed and takes it back. The undo of the app does the same. If something in the new text can't be right, such as a link that is gone, yours stays as it was."
    }
    ScrollView {
        visible: page.model.there; Layout.fillWidth: true; Layout.preferredHeight: 104; Layout.topMargin: 8
        TextArea {
            id: trial
            Accessible.name: "A text to try it with"; wrapMode: TextEdit.Wrap; padding: 13; textFormat: TextEdit.PlainText; font.family: Theme.sans; font.pixelSize: 14; color: Theme.ink
            text: "hi sam, just wanted to quickly say that im afraid i wont make it on thursday, there going to look at the boiler and nobody else is home so could we maybe do friday instead?"
            selectionColor: Theme.accent; selectedTextColor: Theme.accentInk; persistentSelection: true
            KeyNavigation.priority: KeyNavigation.BeforeItem; KeyNavigation.tab: more
            background: Rectangle { radius: 11; color: Theme.well; border.color: trial.activeFocus ? Theme.ink : Theme.line }
        }
    }
    Body { visible: page.model.there; Layout.topMargin: 8; font.pixelSize: 13; text: "To try it, mark this text" + (page.byKey ? " and press the keys." : " and right-click the pill.") }
}
