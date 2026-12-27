import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window
import Sotto

// Telling us about a problem. What goes along can all be read and changed here, and LibreWispr sends none of it. The text is put together in report.py.
Page {
    id: page
    objectName: "reportPage"
    function back() { Window.window.reporting = false; return true }
    property string gone  // the lower text, as it was copied, saved or taken to GitHub
    unsaved: about.text !== hub.report.text && about.text !== gone ? "your report" : ""  // what is in the upper box stays in any case, see report.py
    function given() { gone = about.text }
    Component.onCompleted: { what.text = hub.report.what; hub.report.begin(); what.forceActiveFocus() }
    Connections { target: hub.report; function onChanged() { about.text = hub.report.text } }

    component Label: Text { font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink; Layout.bottomMargin: 8 }
    component Area: TextArea {
        id: area
        wrapMode: TextEdit.Wrap; padding: 13; textFormat: TextEdit.PlainText
        font.family: Theme.sans; font.pixelSize: 14; color: Theme.ink; placeholderTextColor: Theme.faint; selectionColor: Theme.accent; selectedTextColor: Theme.accentInk
        KeyNavigation.priority: KeyNavigation.BeforeItem  // Tab goes on to the next one
        background: Rectangle { radius: 11; color: Theme.well; border.color: area.activeFocus ? Theme.ink : Theme.line }
    }

    Btn { text: "Back"; onClicked: page.back() }
    Text { text: "Report a problem"; Layout.topMargin: 14; font.family: Theme.serif; font.pixelSize: 40; color: Theme.ink }
    Detail { Layout.topMargin: 4; Layout.bottomMargin: 18; font.pixelSize: 15; text: "LibreWispr sends nothing by itself. Read this, change what you like, and then choose where it goes." }

    Label { text: "What went wrong?" }
    ScrollView {
        Layout.fillWidth: true; Layout.preferredHeight: 66; Layout.bottomMargin: 18
        Area {
            id: what
            Accessible.name: "What went wrong?"; KeyNavigation.tab: about; placeholderText: "For example: I held " + engine.hotkeyLabel + " in Firefox and talked. The pill appeared, but no text arrived."
            onTextChanged: hub.report.what = text
        }
    }
    Label { text: "What goes with it"; Layout.bottomMargin: 2 }
    Detail { Layout.bottomMargin: 8; font.pixelSize: 13; text: "This computer, and what LibreWispr did last. Nothing you said, typed or copied, and no names, files or addresses." }
    ScrollView {
        Layout.fillWidth: true; Layout.preferredHeight: Math.max(190, page.height - 470); Layout.bottomMargin: 14
        Area {
            id: about
            objectName: "about"
            Accessible.name: "What goes with it"; KeyNavigation.tab: github; KeyNavigation.backtab: what; placeholderText: "One moment"; font.family: "monospace"; font.pixelSize: 12
        }
    }
    RowLayout {
        spacing: 10
        Btn { id: github; text: "Open GitHub"; primary: true; enabled: about.text !== ""; onClicked: { hub.report.open(what.text, about.text); page.given() } }
        Btn { text: "Copy"; enabled: about.text !== ""; onClicked: { hub.report.copy(what.text, about.text); page.given() } }
        Btn { text: "Save"; enabled: about.text !== ""; onClicked: if (hub.report.save(what.text, about.text)) page.given() }
    }
    Detail { Layout.topMargin: 12; font.pixelSize: 13; text: "Open GitHub copies all of it and opens a form in your browser, where you paste it into the last box. Everybody can read it there once you've sent the form, and you need an account. Without one, copy or save it, and send it to whoever gave you LibreWispr." }
}
