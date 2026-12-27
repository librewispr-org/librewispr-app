import QtQuick
import QtQuick.Layouts

// Below what was heard: the same sound once more, with another model or in another language. What comes out is only shown, and takes the place of the old text when somebody says so.
ColumnLayout {
    id: root
    required property int dictation
    required property string now
    readonly property var v: hub.replay.view.id === dictation ? hub.replay.view : ({})
    readonly property bool done: v.busy === false
    readonly property bool same: done && !v.error && v.text === now
    spacing: 10
    Component.onDestruction: if (hub.replay.view.id === dictation) hub.replay.leave()
    Flow {
        Layout.fillWidth: true; spacing: 8
        Dropdown { id: model; objectName: "againModel"; visible: count > 1; width: 236; implicitHeight: 34; label: "Speech model"; model: hub.replay.models; value: hub.settings.stt_local; onPicked: v => value = v }
        Dropdown { id: language; objectName: "againLanguage"; visible: count > 0; width: 150; implicitHeight: 34; label: "Language"; model: hub.replay.languages(hub.replay.models.length ? model.value : ""); value: hub.settings.language === "more" ? "" : hub.settings.language; onPicked: v => value = v }
        Btn { objectName: "again"; implicitHeight: 34; enabled: !hub.replay.view.busy; text: root.v.busy ? "Listening" : "Recognize it again"; onClicked: hub.replay.again(root.dictation, hub.replay.models.length ? model.value : "", language.count ? language.value : "") }
    }
    Text { visible: text !== ""; Layout.fillWidth: true; wrapMode: Text.Wrap; textFormat: Text.PlainText; text: root.v.error || (root.same ? "It comes out the same." : ""); font.family: Theme.sans; font.pixelSize: 14; color: root.v.error ? Theme.bad : Theme.soft }
    Said { visible: root.done && !root.v.error && !root.same; Layout.fillWidth: true; text: root.v.text ?? "" }
    RowLayout {
        visible: root.done && !root.v.error && !root.same; spacing: 8
        Btn { objectName: "use"; implicitHeight: 34; primary: true; text: "Use this instead"; onClicked: hub.replay.use() }
        Btn { implicitHeight: 34; text: "Leave it as it was"; onClicked: hub.replay.leave() }
    }
}
