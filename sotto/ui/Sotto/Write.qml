import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts

// A box for a text that may be formatted. It holds Markdown: the signs are faint, and the words between them look as they will arrive. What is pasted keeps its bold words, links and lists.
ColumnLayout {
    id: root
    property alias text: area.text
    property alias area: area
    property string placeholder
    property string label  // for screen readers, where the placeholder doesn't say what the box is for
    property real least: 92
    property real most: 300
    property int size: 14
    default property alias more: bar.data  // what comes behind the four buttons
    spacing: 8

    function put(a, b, words) { area.remove(a, b); area.insert(a, words) }
    function add(words) {  // at the cursor, or at the end if nobody has been here
        const at = area.cursorPosition, before = area.text.slice(0, at)
        area.insert(at, (/\S$/.test(before) ? " " : "") + words)
    }
    function chosen() {  // what is marked, or else the word at the cursor, without the spaces around it
        if (area.selectionStart === area.selectionEnd) area.selectWord()
        let a = area.selectionStart, b = area.selectionEnd
        while (a < b && /\s/.test(area.text[a])) a++
        while (b > a && /\s/.test(area.text[b - 1])) b--
        return [a, b]
    }
    function bold() {
        const [a, b] = chosen(), t = area.text, words = t.slice(a, b)
        if (t.slice(a - 2, a) === "**" && t.slice(b, b + 2) === "**") { put(a - 2, b + 2, words); area.select(a - 2, b - 2) }
        else if (/^\*\*[^*]+\*\*$/.test(words)) { put(a, b, words.slice(2, -2)); area.select(a, b - 4) }
        else if (!words) { area.insert(a, "****"); area.cursorPosition = a + 2 }
        else {  // line by line, because the signs can't go over the end of one
            const now = words.split("\n").map(x => x.replace(/^(\s*(?:[-*+]\s+|\d+[.)]\s+)?)(.*\S)/, "$1**$2**")).join("\n")
            put(a, b, now)
            if (now.includes("\n")) area.select(a, a + now.length); else area.select(a + 2, a + now.length - 2)
        }
        area.forceActiveFocus()
    }
    function address(words) { const t = words.trim(); return /^(?:https?:\/\/|mailto:)\S+$/.test(t) ? t.replace(/\(/g, "%28").replace(/\)/g, "%29") : "" }
    function link() {
        const [a, b] = chosen(), words = area.text.slice(a, b), own = address(words), to = own || address(hub.pasted()) || "https://"
        put(a, b, "[" + (own ? "" : words) + "](" + to + ")")
        if (own || !words) area.cursorPosition = a + 1
        else area.select(a + words.length + 3, a + words.length + 3 + to.length)
        area.forceActiveFocus()
    }
    function list() {  // each marked line, or none of them any more
        const t = area.text, a = area.selectionStart ? t.lastIndexOf("\n", area.selectionStart - 1) + 1 : 0, to = t.indexOf("\n", area.selectionEnd), b = to < 0 ? t.length : to
        const rows = t.slice(a, b).split("\n"), item = /^(\s*)[-*+]\s+/, all = rows.some(r => r.trim()) && rows.every(r => item.test(r) || !r.trim())
        const now = rows.map(r => all ? r.replace(item, "$1") : item.test(r) || !r.trim() && rows.length > 1 ? r : r.replace(/^\s*/, "$&- ")).join("\n")
        put(a, b, now)
        if (rows.length > 1) area.select(a, a + now.length); else area.cursorPosition = a + now.length
        area.forceActiveFocus()
    }
    function goOn(e) {  // Enter in a list begins the next item, and in an empty one ends the list
        const at = area.cursorPosition, line = area.text.slice(at ? area.text.lastIndexOf("\n", at - 1) + 1 : 0, at), m = /^(\s*)(?:([-*+])|(\d+)([.)]))\s+(.*)$/.exec(line)
        e.accepted = !!m && area.selectionStart === area.selectionEnd && !(e.modifiers & Qt.ShiftModifier)
        if (!e.accepted) return
        if (m[5].trim()) area.insert(at, "\n" + m[1] + (m[2] || Number(m[3]) + 1 + m[4]) + " ")
        else area.remove(at - line.length, at)
    }

    ScrollView {
        Layout.fillWidth: true; Layout.preferredHeight: Math.max(root.least, Math.min(root.most, area.implicitHeight))
        TextArea {
            id: area
            placeholderText: root.placeholder; Accessible.name: root.label || placeholderText; wrapMode: TextEdit.Wrap; padding: 13; textFormat: TextEdit.PlainText
            font.family: Theme.sans; font.pixelSize: root.size; color: Theme.ink; placeholderTextColor: Theme.faint
            selectionColor: Theme.accent; selectedTextColor: Theme.accentInk; selectByMouse: true
            background: Rectangle { radius: 11; color: Theme.well; border.color: area.activeFocus ? Theme.ink : Theme.line }
            readonly property color faint: Theme.faint
            onFaintChanged: hub.showSigns(textDocument, faint)
            Component.onCompleted: hub.showSigns(textDocument, faint)
            // Also for the menu of the right mouse button. What is pasted over marked words makes a link of them, if it's an address.
            function paste() {
                const a = selectionStart, b = selectionEnd, words = selectedText, now = hub.pasted(), to = root.address(now)
                if (now === "") return  // a picture, for example. What is marked stays
                root.put(a, b, to && words.trim() && !words.includes("\n") && !root.address(words) ? "[" + words + "](" + to + ")" : now)
            }
            Keys.onPressed: e => {
                if (e.matches(StandardKey.Paste)) { paste(); e.accepted = true }
                else if (e.matches(StandardKey.Bold)) { root.bold(); e.accepted = true }
            }
            Keys.onReturnPressed: e => root.goOn(e)
            // Tab goes to the next button, as everywhere else. With Ctrl, it's written.
            Keys.onTabPressed: e => { if (e.modifiers & Qt.ControlModifier) insert(cursorPosition, "\t"); else nextItemInFocusChain().forceActiveFocus(Qt.TabFocusReason) }
            Keys.onBacktabPressed: nextItemInFocusChain(false).forceActiveFocus(Qt.BacktabFocusReason)
        }
    }
    RowLayout {
        id: bar
        Layout.fillWidth: true; spacing: 2
        IconBtn { glyph: "bold"; text: "Bold"; onClicked: root.bold() }
        IconBtn { glyph: "link"; text: "Link"; onClicked: root.link() }
        IconBtn { glyph: "list"; text: "List"; onClicked: root.list() }
        IconBtn { glyph: "tab"; text: "Insert a tab"; onClicked: { area.insert(area.cursorPosition, "\t"); area.forceActiveFocus() } }
    }
}
