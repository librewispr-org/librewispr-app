import QtQuick
import QtQuick.Layouts
import Sotto

// The first run, for whoever works with coding agents: those on this computer, with a tick for each. Nothing is written before the button is pressed.
ColumnLayout {
    id: root
    readonly property string title: "Your coding agents"
    readonly property string subtitle: "An agent that is connected shows its questions at the pill, can ask you something by voice, and tells LibreWispr the names in your project, so that they come out right."
    readonly property bool settled: wanted.length === 0
    readonly property var plugs: hub.plugs
    readonly property string ids: plugs.agents.map(a => a.id).join(" ")  // as one string, or the list would be made anew with every change, and the cursor would be lost
    property var wanted: []
    function tick(id, on) { wanted = on ? [...wanted, id] : wanted.filter(w => w !== id) }
    Component.onCompleted: hub.lookForPlugs()
    onPlugsChanged: { const left = wanted.filter(w => plugs.agents.some(a => a.id === w && !a.connected)); if (left.length < wanted.length) wanted = left }
    Layout.fillWidth: true; spacing: 10

    Detail { visible: root.ids === ""; Layout.bottomMargin: 0; text: root.plugs.busy ? "Looking which ones are on this computer" : "There's none on this computer that LibreWispr knows. Once there is, type librewispr connect in a terminal, or open this page again from Settings." }
    Repeater {
        model: root.ids ? root.ids.split(" ") : []
        ColumnLayout {
            id: row
            required property string modelData
            readonly property var it: root.plugs.agents.find(a => a.id === modelData) ?? ({ name: "", connected: false, changes: [], trouble: "" })
            readonly property var said: root.plugs.said[modelData] ?? null
            Layout.fillWidth: true; spacing: 6
            RowLayout {
                spacing: 10
                Tick {
                    text: row.it.name; settled: row.it.connected || row.it.changes.length === 0; standing: row.it.connected ? "Connected" : ""
                    detail: row.it.connected ? "" : [...row.it.changes, row.it.trouble].filter(t => t).join("\n")
                    checked: root.wanted.includes(row.modelData); onClicked: root.tick(row.modelData, checked)
                }
                Btn { visible: row.it.connected; enabled: root.plugs.busy === ""; text: "Disconnect"; Accessible.name: "Disconnect " + row.it.name; onClicked: hub.disconnectAgent(row.modelData) }
            }
            Detail { visible: row.said !== null && text !== ""; Layout.leftMargin: 20; Layout.bottomMargin: 6; font.pixelSize: 13; color: row.said && !row.said.ok ? Theme.bad : Theme.soft; text: row.said ? row.said.text : "" }
        }
    }
    RowLayout {
        visible: root.plugs.agents.some(a => !a.connected && a.changes.length > 0); Layout.topMargin: 6; spacing: 14
        Btn { primary: enabled; enabled: root.wanted.length > 0 && root.plugs.busy === ""; text: root.plugs.busy === "connecting" ? "Connecting" : "Connect"; onClicked: hub.connectAgents(root.wanted) }
        Detail { Layout.bottomMargin: 0; font.pixelSize: 13; text: root.plugs.busy === "connecting" ? "This can take a minute, because each of them is asked whether it knows LibreWispr now." : "Nothing is changed before you press Connect. A file of yours is copied first, and Disconnect puts it back as it was." }
    }
    Detail { visible: root.ids !== ""; Layout.topMargin: 8; font.pixelSize: 13; text: "An agent that is connected can read your dictations and recordings, and passes what it reads to its own model. A recording that you mark as private is left out." }
}
