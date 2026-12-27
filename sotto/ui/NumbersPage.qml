import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window
import Sotto

// What is behind the number on Home. All of it is worked out in tally.py, from the history that is there. No praise, no comparing with others, and no missed days.
Page {
    id: page
    objectName: "numbersPage"
    readonly property var v: hub.tally.view
    unsaved: own.text !== String(hub.settings.typing_speed || "") ? "your typing speed" : ""
    readonly property bool there: v.words !== undefined
    readonly property bool wide: width > 700
    function back() { Window.window.counting = false; return true }
    function n(x) { return (x ?? 0).toLocaleString(Qt.locale(), "f", 0) }
    Component.onCompleted: hub.tally.look(true)
    Component.onDestruction: hub.tally.look(false)

    component Head: Text { Layout.fillWidth: true; Layout.bottomMargin: 6; textFormat: Text.PlainText; wrapMode: Text.Wrap; font.family: Theme.serif; font.pixelSize: 27; color: Theme.ink }
    component Figure: ColumnLayout {
        property string value
        property string of
        Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.alignment: Qt.AlignTop; spacing: 2
        Text { Layout.fillWidth: true; text: parent.value; textFormat: Text.PlainText; wrapMode: Text.Wrap; font.family: Theme.serif; font.pixelSize: 34; color: Theme.ink }
        Detail { text: parent.of }
    }
    // A name, a number, and a bar that compares it with the others.
    component Row: ColumnLayout {
        id: row
        property string name
        property string value
        property string more
        property real share: -1
        property color tint: Theme.bar
        Layout.fillWidth: true; Layout.topMargin: 9; spacing: 5
        Accessible.role: Accessible.StaticText; Accessible.name: name + ": " + value + (more ? ". " + more : "")
        RowLayout {
            spacing: 12
            Text { Layout.fillWidth: true; text: row.name; textFormat: Text.PlainText; elide: Text.ElideRight; font.family: Theme.sans; font.pixelSize: 15; color: Theme.ink }
            Text { text: row.value; textFormat: Text.PlainText; font.family: Theme.sans; font.pixelSize: 14; color: Theme.soft }
        }
        Item {
            visible: row.share >= 0; Layout.fillWidth: true; implicitHeight: 8; clip: true
            Rectangle { x: -4; width: 4 + Math.max(3, parent.width * row.share); height: 8; radius: 4; color: row.tint }
        }
        Detail { visible: text !== ""; text: row.more; font.pixelSize: 13 }
    }

    Btn { text: "Back"; onClicked: page.back() }
    Text { text: "Your numbers"; Layout.topMargin: 14; font.family: Theme.serif; font.pixelSize: 40; color: Theme.ink }
    Detail {
        Layout.topMargin: 4; Layout.bottomMargin: 26; font.pixelSize: 15
        text: v.trouble ? v.trouble + "." : !page.there ? "One moment" : v.words === 0 ? "There's nothing in your history to count." : "From the " + (v.dictations === 1 ? "one dictation" : page.n(v.dictations) + " dictations") + " in your history" + (hub.tally.span ? " of " + hub.tally.span + ". What is older gets deleted, as you chose in Settings, and no longer counts." : " since " + v.since + ". What you delete no longer counts.")
              + (hub.settings.history ? "" : " History is off, so nothing new is counted.")
              + " Long recordings aren't in it. This is worked out on this computer whenever you look, and it's neither kept nor sent."
    }
    ColumnLayout {
        visible: page.there && v.words > 0; spacing: 0
        RowLayout {
            Layout.fillWidth: true; Layout.bottomMargin: 26; spacing: 24
            Figure { value: page.n(v.words); of: v.words === 1 ? "word said" : "words said" }
            Figure { visible: v.speed > 0; value: page.n(v.speed); of: "words a minute, pauses included" }
            Figure { visible: v.speed > 0; value: v.less ?? ""; of: v.sooner ? "less than typing them would have taken" : "more than typing them would have taken" }
        }
        Card {
            Layout.bottomMargin: 30
            Days { objectName: "days"; visible: days.length > 2; Layout.fillWidth: true; days: v.days ?? []; }
        }
        GridLayout {
            columns: page.wide ? 2 : 1; columnSpacing: 44; rowSpacing: 34; uniformCellWidths: true
            ColumnLayout {
                visible: v.speed > 0; Layout.alignment: Qt.AlignTop; spacing: 0
                Head { text: "Talking and typing" }
                Row { name: "You, talking"; value: page.n(v.speed) + " words a minute"; share: v.speed / Math.max(v.speed, hub.tally.typing) }
                Row { name: hub.tally.typing === hub.tally.average ? "The average, typing" : "You, typing"; value: page.n(hub.tally.typing) + " words a minute"; share: hub.tally.typing / Math.max(v.speed, hub.tally.typing); tint: Theme.faint }
                Detail { Layout.topMargin: 14; text: "Typing all of this takes about " + (v.typed ?? "") + ". Saying it took " + (v.said ?? "") + ", with the wait for the text. How long you spend on putting things right isn't known, so it isn't in there." }
                RowLayout {
                    Layout.topMargin: 16; spacing: 10
                    Text { text: "I type"; font.family: Theme.sans; font.pixelSize: 14; color: Theme.ink }
                    Field {
                        id: own
                        objectName: "typing"
                        Layout.preferredWidth: 64; leftPadding: 10; rightPadding: 10; horizontalAlignment: Text.AlignHCenter; label: "How many words a minute you type"; placeholderText: hub.tally.average
                        text: hub.settings.typing_speed || ""; validator: RegularExpressionValidator { regularExpression: /\d{0,3}/ }
                        onEditingFinished: hub.set("typing_speed", Number(text) >= 5 ? Math.min(250, Number(text)) : 0)
                    }
                    Text { Layout.fillWidth: true; text: "words a minute"; elide: Text.ElideRight; font.family: Theme.sans; font.pixelSize: 14; color: Theme.ink }
                }
                Detail {
                    id: study
                    Layout.topMargin: 10; font.pixelSize: 13; textFormat: Text.StyledText; linkColor: Theme.ink
                    text: "Without your own number, it's " + hub.tally.average + ": the average of 168,000 people who copied sentences <a href=\"" + hub.tally.study + "\">in a study</a>. Thinking of them first takes longer."
                    onLinkActivated: l => Qt.openUrlExternally(l)
                    HoverHandler { cursorShape: study.hoveredLink ? Qt.PointingHandCursor : Qt.ArrowCursor }
                }
            }
            ColumnLayout {
                visible: (v.places ?? []).length > 0; Layout.alignment: Qt.AlignTop; spacing: 0
                Head { text: "Where your words went" }
                Repeater {
                    model: v.places ?? []
                    Row { required property var modelData; name: modelData.name; value: page.n(modelData.words); share: modelData.words / v.places[0].words }
                }
                Row { visible: v.elsewhere > 0; name: "Everywhere else"; value: page.n(v.elsewhere) }
            }
            ColumnLayout {
                id: known
                readonly property var l: v.learned ?? ({})
                readonly property int all: (l.fixed ?? 0) + (l.used ?? 0) + (l.notes ?? 0)
                Layout.alignment: Qt.AlignTop; spacing: 0
                Head { text: known.all === 0 ? "No words learned yet" : known.all === 1 ? "One word learned from you" : page.n(known.all) + " words learned from you" }
                Row { visible: known.l.fixed > 0; name: "Put right by you"; value: page.n(known.l.fixed) }
                Row { visible: known.l.used > 0; name: "Picked up while you dictated"; value: page.n(known.l.used) }
                Row { visible: known.l.notes > 0; name: "From your notes"; value: page.n(known.l.notes) }
                Row { visible: known.l.you > 0; name: known.all ? "And added by you" : "Added by you"; value: page.n(known.l.you) }
                Btn { Layout.topMargin: 16; text: "Open the dictionary"; onClicked: page.Window.window.go("dictionary") }
            }
            ColumnLayout {
                visible: (v.right ?? []).length > 0; Layout.alignment: Qt.AlignTop; spacing: 0
                Head { text: "Put right most often" }
                Repeater {
                    model: v.right ?? []
                    Row { required property var modelData; name: modelData.word; value: modelData.times === 1 ? "in one dictation" : "in " + page.n(modelData.times) + " dictations"; more: modelData.heard ? "Heard as \u201c" + modelData.heard + "\u201d" : "" }
                }
            }
        }
    }
}
