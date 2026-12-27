import QtQuick
import QtQuick.Layouts
import Sotto

// The first run, for whoever wants notes: which model writes them. What is said is written down without one, so this page can be passed by.
ColumnLayout {
    id: root
    readonly property string title: "Written notes"
    readonly property string subtitle: "LibreWispr writes down what is said, and needs nothing more for that. With one of these models it also writes notes from it: what it was about, what was decided and who does what. The model runs on this computer."
    readonly property bool settled: hub.notesModels.some(m => m.installed || coming(m.id)) || hub.notesModels.length === 0
    property var ids: []  // the best one for this computer first, and then they stay where they are
    function coming(id) { return hub.jobs[id] !== undefined && !hub.jobs[id].error }  // on its way
    Component.onCompleted: ids = [...hub.notesModels].sort((a, b) => b.best - a.best).map(m => m.id)
    Layout.fillWidth: true; spacing: 10
    component Strong: Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink }

    Card {
        visible: hub.notesModels.length === 0 || notes.canWrite && !hub.notesModels.some(m => m.installed)
        Detail {
            Layout.bottomMargin: 0
            text: hub.notesModels.length === 0 ? "On this computer, LibreWispr can't run such a model. A server or an API key can write the notes: you can set that up on the Models page."
                : "Your clean-up model writes the notes already. With one of these, they can also be written while it's away."
        }
    }
    Repeater {
        model: root.ids
        Card {
            id: card
            required property string modelData
            readonly property var it: hub.notesModels.find(m => m.id === modelData) ?? ({ label: "", what: "", detail: "", mb: 0, trouble: "", best: false, installed: false })
            readonly property var job: hub.jobs[modelData] ?? null
            readonly property bool busy: job !== null && !job.error
            readonly property string called: it.what + ", " + (it.mb / 1000).toFixed(1) + " GB"  // what it means to somebody. Its name comes after that, in the smaller line
            RowLayout {
                spacing: 14
                ColumnLayout {
                    spacing: 5
                    Flow {
                        Layout.fillWidth: true; spacing: 8
                        Strong { text: card.called; height: 22; verticalAlignment: Text.AlignVCenter }
                        Mark { text: card.it.best ? "Best for this computer" : "" }
                    }
                    Detail { text: card.it.detail + " It's called " + card.it.label + "." }
                    Detail {
                        visible: text !== ""; font.pixelSize: 13; color: card.busy ? Theme.soft : Theme.bad
                        text: card.job && !card.job.error ? (card.job.waits || card.job.stage !== "Downloading" ? card.job.stage : "Downloading, " + Math.floor(card.job.progress * 100) + "%") + ". You can go on meanwhile. After a break it carries on by itself."
                            : card.job && card.job.error || card.it.trouble
                    }
                }
                Text { visible: card.it.installed; text: "Downloaded"; font.family: Theme.sans; font.pixelSize: 14; font.weight: Font.DemiBold; color: Theme.good }
                Btn {
                    visible: !card.it.installed; enabled: card.busy || card.it.trouble === ""; primary: card.it.best && !root.settled
                    text: card.busy ? "Cancel" : card.job && card.job.error ? "Try again" : "Download"; Accessible.name: text + ": " + card.called
                    onClicked: card.busy ? hub.cancelDownload(card.modelData) : hub.alsoDownload(card.modelData)
                }
            }
            Progress { visible: card.busy; value: card.job ? card.job.progress : 0; Layout.fillWidth: true; Layout.topMargin: 4 }
        }
    }
    Detail { visible: root.ids.length > 1; Layout.topMargin: 6; font.pixelSize: 13; text: "Which one is best goes by the memory that is free on this computer, so that hearing and tidying up have their place next to it." }
}
