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
            Text { Layout.fillWidth: true; wrapMode: Text.Wrap; text: "This needs a model of its own"; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink }
            Detail { text: root.model.possible ? "The one for clean-up can only tidy up dictation. " + root.model.name + " follows instructions, runs on this computer, and your text stays here." : "Set up a server or an API key on the Models page." }
        }
        Btn {
            primary: !root.model.busy; enabled: !root.model.busy
            text: root.model.busy ? Math.floor(root.model.share * 100) + "%" : root.model.possible ? "Download, " + root.model.size : "Open Models"
            onClicked: root.model.possible ? rewrites.fetch() : hub.openPage("models")
        }
    }
    Progress { visible: root.model.busy; value: root.model.share; Layout.fillWidth: true; Layout.topMargin: 6 }
    Detail { visible: text !== ""; color: root.model.trouble ? Theme.bad : Theme.soft; text: root.model.trouble || root.model.waits }
}
