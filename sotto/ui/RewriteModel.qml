import QtQuick
import QtQuick.Layouts
import Sotto

// The model that rewriting needs, until it's here, and in words how it's done. On the Rewrites page and in the first run.
Card {
    id: root
    readonly property var model: rewrites.model
    readonly property bool byKey: engine.lastLabel !== "" && hub.settings.rewrite_key !== "" && !engine.typedInstead[hub.settings.rewrite_key]
    readonly property string how: byKey ? "Mark some text in any app, hold " + engine.hotkeyLabel + " and press " + hub.settings.rewrite_key.toUpperCase() + ". When you let go, the first of these is done. Keep the key down to choose another one."
        : engine.lastLabel !== "" ? "Mark some text in any app, right-click the pill and choose what to do with it."
        : "Mark some text in any app, right-click the pill and choose what to do with it. Or put librewispr rewrite on a key in your desktop's settings."
    visible: !model.there
    RowLayout {
        spacing: 14
        ColumnLayout {
            spacing: 5
            Text { Layout.fillWidth: true; wrapMode: Text.Wrap; text: root.model.busy ? "The download for rewriting is on its way" : root.model.possible ? "Rewriting needs one more download" : "Rewriting needs a larger model"; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink }
            Detail { text: root.model.possible ? "It also writes your notes and answers, and your text stays on this computer." : "Set up a server or an API key on the Models page." }
        }
        BigModel { primary: !root.model.busy }
    }
    Progress { visible: root.model.busy; value: root.model.share; Layout.fillWidth: true; Layout.topMargin: 6 }
    Detail { visible: text !== ""; color: root.model.trouble ? Theme.bad : Theme.soft; text: root.model.trouble || root.model.waits }
}
