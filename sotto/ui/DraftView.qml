import QtQuick
import QtQuick.Layouts
import Sotto

// A text of the user's own: for a thought without a text box, or one that grows over several dictations. It's saved as it's written.
ColumnLayout {
    id: root
    property int draft: 0
    property real tall: 300
    readonly property alias text: box.text
    property int shown: 0  // the one whose words are in the box
    function save() { later.stop(); if (shown) hub.saveDraft(shown, box.text) }
    function open() {
        save()
        shown = 0
        box.text = draft ? hub.draftText(draft) : ""
        shown = draft
        hub.writeIn(draft)
        if (draft) { box.area.forceActiveFocus(); box.area.cursorPosition = box.area.length }
    }
    onDraftChanged: soon.restart()
    Component.onDestruction: { save(); hub.writeIn(0) }
    Timer { id: soon; interval: 1; onTriggered: root.open() }  // not at once: it may change the list that the draft comes from
    Timer { id: later; interval: 600; onTriggered: root.save() }
    Connections { target: hub; function onGoesOn(words) { box.add(words) } }
    Write {
        id: box
        Layout.fillWidth: true; least: root.tall; most: root.tall; size: 16; label: "The draft"; placeholder: "Hold " + engine.hotkeyLabel + " and talk, or type"
        onTextChanged: if (root.shown) later.restart()
        Connections { target: box.area; function onActiveFocusChanged() { if (!box.area.activeFocus) root.save() } }
    }
}
