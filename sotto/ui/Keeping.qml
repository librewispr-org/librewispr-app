import QtQuick
import QtQuick.Layouts
import Sotto

// What LibreWispr keeps of what somebody says, and for how long. In the settings and in the first run.
ColumnLayout {
    id: root
    readonly property var s: hub.settings
    readonly property bool asks: keep >= 0
    property bool last: false
    property int keep: -1  // the shorter time that was chosen for "Keep for", until there's a yes
    property string tooOld
    function keepFor(days) {
        if (days === 0 || s.keep_days > 0 && days >= s.keep_days) { keep = -1; return hub.set("keep_days", days) }
        tooOld = hub.olderThan(days); keep = days; calm.restart()
    }
    function back() { if (keep < 0) return false; keep = -1; kept.forceActiveFocus(); return true }
    Layout.fillWidth: true; spacing: 0
    SettingRow { title: "Save what I dictate"; detail: "The text, stored on this computer. When this is off, no word of it is kept, and LibreWispr picks up no new words by itself."; Toggle { checked: root.s.history; onClicked: hub.set("history", checked) } }
    SettingRow {
        title: "Keep for"; detail: root.s.keep_days > 0 ? "Older dictations and recordings are deleted automatically." : ""
        Dropdown { id: kept; width: 200; model: [{ value: 0, label: "Forever" }, { value: 1, label: "1 day" }, { value: 7, label: "1 week" }, { value: 30, label: "30 days" }, { value: 90, label: "90 days" }, { value: 365, label: "1 year" }]; value: root.keep < 0 ? root.s.keep_days : root.keep; onPicked: v => root.keepFor(v) }
    }
    SettingRow {  // a shorter time deletes at once and for good, so nothing is stored or deleted before a yes
        visible: root.keep >= 0; title: root.tooOld ? "Delete " + root.tooOld + " now?" : "Delete what gets older than that?"
        detail: root.tooOld ? "That is everything older, and it can't be undone. Later, what gets too old is deleted by itself." : "Nothing is that old yet. From then on it's deleted by itself, for good."
        Row {
            spacing: 8
            Btn { id: no; text: "Cancel"; onClicked: root.back() }
            Btn { danger: true; text: root.tooOld ? "Delete" : "Yes"; enabled: !calm.running; onClicked: { hub.set("keep_days", root.keep); root.back() } }  // not by the rest of a double click on the list
        }
        Timer { id: calm; interval: 600; onTriggered: if (root.keep >= 0) no.forceActiveFocus(Qt.TabFocusReason) }  // which also brings the question into view
    }
    SettingRow {
        title: "Keep the sound of dictations"; detail: "To hear in the history what you said, for example if a word is wrong. It stays on this computer, 10 MB for an hour of talking, and is deleted with the dictation or after this time."; opacity: root.s.history ? 1 : 0.4
        Dropdown { width: 200; enabled: root.s.history; model: [{ value: 0, label: "Don't keep it" }, { value: 1, label: "For 1 day" }, { value: 7, label: "For 1 week" }, { value: 30, label: "For 30 days" }]; value: root.s.keep_said; onPicked: v => hub.set("keep_said", v) }
    }
    SettingRow { last: root.last; title: "Keep the sound of long recordings"; detail: "Off deletes each piece of audio once it's been turned into text. On uses about 115 MB an hour."; Toggle { checked: root.s.keep_audio; onClicked: hub.set("keep_audio", checked) } }
}
