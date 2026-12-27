import QtQuick
import QtQuick.Layouts
import Sotto

// A name and a few words, to be typed: while the download runs, and in SayWords.
GridLayout {
    id: root
    property bool withName: true
    property alias name: name.text
    property alias others: others.text
    readonly property bool typed: others.text.trim() !== "" || withName && name.text.trim() !== hub.teach.accountName
    signal edited()
    function begin() { others.forceActiveFocus() }
    Layout.fillWidth: true; columns: withName && width > 560 ? 2 : 1; columnSpacing: 12; rowSpacing: 12
    component Label: Text { font.family: Theme.sans; font.pixelSize: 13; font.weight: Font.DemiBold; color: Theme.soft }
    ColumnLayout {
        visible: root.withName; spacing: 6; Layout.preferredWidth: 2; Layout.fillWidth: true
        Label { text: "Your name" }
        Field { id: name; Layout.fillWidth: true; label: "Your name"; text: hub.teach.accountName; placeholderText: "First and last name"; onTextChanged: root.edited(); onAccepted: others.forceActiveFocus() }
    }
    ColumnLayout {
        spacing: 6; Layout.preferredWidth: 3; Layout.fillWidth: true
        Label { text: root.withName ? "A few words you use often" : "Words that are often misheard" }
        Field { id: others; Layout.fillWidth: true; label: "Words, with commas in between"; placeholderText: "Names, places, products: Priya, Kubernetes"; onTextChanged: root.edited() }
    }
}
