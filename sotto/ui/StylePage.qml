import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import Sotto

Page {
    id: page
    readonly property var kind: choice.kind
    unsaved: wish.text.trim() !== (hub.settings.style_notes[kind.key] ?? "") ? "your wish" : ""
    title: "Style"
    subtitle: "Choose how your words are written in each kind of app."
    StyleChoice { id: choice }
    Text { visible: hub.followsWishes; Layout.topMargin: 24; Layout.bottomMargin: 6; text: "Anything else to keep in mind?"; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink }
    Field {
        id: wish
        visible: hub.followsWishes; Layout.fillWidth: true; text: hub.settings.style_notes[page.kind.key] ?? ""
        placeholderText: ({ email: "For example: start with Hi and sign off with Best, Sam", prompts: "For example: put file names and commands on their own line" })[page.kind.key] ?? "For example: use British spelling, and never use exclamation marks"
        onEditingFinished: if (text.trim() !== (hub.settings.style_notes[page.kind.key] ?? "")) hub.setStyleNote(page.kind.key, text)
    }
    LinkText {
        visible: !hub.followsWishes; Layout.fillWidth: true; Layout.topMargin: 24; lineHeight: 1.3
        text: "If clean-up runs on Ollama, a server of your own or with an API key, it can also follow wishes, such as British spelling. <a href='models'>Open Models</a>"; label: "Open Models"; onFollowed: hub.openPage("models")
    }
}
