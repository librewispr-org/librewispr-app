import QtQuick
import QtQuick.Layouts
import QtQuick.Window
import Sotto

// Settings > Devices: the same words, snippets and styles on all of someone's devices. devices.py does the work.
ColumnLayout {
    id: root
    Layout.fillWidth: true; spacing: 0
    readonly property var s: devices.state
    readonly property bool unsaved: form !== "" && first.text + second.text + own.text + invitation.text !== "" || more && moved.text.trim() !== ""
    property string form: ""       // what is being filled in: setup, join or recover. Or over: about to start over
    property bool more: false      // the settings that are seldom needed
    readonly property string guide: "https://github.com/librewispr-org/librewispr-app/blob/main/docs/"
    readonly property var forms: ({
        setup: { text: "Your server gives out an invitation. Paste its link here, or type its address and the code.", first: "Link or address", second: "Invitation", go: "Set up" },
        join: { text: "On a device that already syncs, open Settings and choose \"Connect another device\". Paste the link it shows here, or type the address and the code. What is on this computer stays, and is added to the rest.", first: "Link or address", second: "Code", go: "Join" },
        recover: { text: "For when all your other devices are gone. You need the address of your server and the 12 words that you wrote down.", first: "Address", second: "The 12 words", go: "Get back in" }
    })
    readonly property var losses: ({
        ended: { title: "Join your other devices again", text: "This account has ended, because one of your devices has started over or deleted it. Nothing on this computer is lost.\n\nIf a device has started over, open Settings there and choose \"Connect another device\", then join it here. What only this computer has is added.\n\nIf none of your devices did that, somebody else may have one of them. Then start over here.", first: "join", go: "Join again", other: "Start over here" },
        unknown: { title: "The server doesn't know this computer any more", text: "It may have been set up again, or your account was deleted. Nothing on this computer is lost.\n\nIf another of your devices still syncs, join it. If not, start over here: everything on this computer goes into a new account.", first: "join", go: "Join another device", other: "Start over here" },
        old: { title: "Sync has to begin once more", text: "Since version 0.10 it works in a new way, and your account from before can't be used any more. Nothing is lost, because everything is on your computers.\n\nStart over on one of them, and join the others to it. If you run the server, update that first.", first: "over", go: "Start over here", other: "Join a computer that has done it" }
    })
    readonly property var loss: losses[s.lost]
    property string was: ""        // so that a form closes when what it was for has happened, and not when something else has changed
    onSChanged: {
        const now = [s.on, s.lost, s.stage, s.server].join()
        if (now !== was && form !== "") { form = ""; first.clear(); second.clear(); invitation.clear() }
        if (now !== was && s.stage !== "") opened.restart()
        was = now
    }
    // What has opened may be out of view, above the button that opened it. And Home leads here when sync needs somebody.
    onFormChanged: if (form !== "") opened.restart()
    Timer {
        id: opened
        interval: 50; running: true  // everything has its place by then
        onTriggered: {
            const win = root.Window.window, item = root.s.stage === "phrase" ? words : root.s.stage !== "" ? meeting : root.form === "over" ? over : root.form !== "" ? filling : win.toDevices ? root : null
            win.toDevices = false
            if (!item) return
            let page = root.parent
            while (page.contentY === undefined) page = page.parent
            const top = item.mapToItem(page.contentItem, 0, 0).y - 20
            if (top < page.contentY || top + item.height + 40 > page.contentY + page.height) page.contentY = Math.max(0, Math.min(page.contentHeight - page.height, top))
        }
    }

    component Body: Text { textFormat: Text.PlainText; font.family: Theme.sans; font.pixelSize: 14; lineHeight: 1.3; color: Theme.soft; wrapMode: Text.Wrap; Layout.fillWidth: true }
    component Link: Text {
        property string to
        font.family: Theme.sans; font.pixelSize: 14; font.underline: true; color: Theme.ink
        Accessible.role: Accessible.Link; Accessible.name: text
        TapHandler { onTapped: Qt.openUrlExternally(root.guide + parent.to) }
        HoverHandler { cursorShape: Qt.PointingHandCursor }
    }
    component Box: Rectangle {
        default property alias inside: column.data
        Layout.fillWidth: true; Layout.topMargin: 14; implicitHeight: column.implicitHeight + 40; radius: 16; color: Theme.raised; border.color: Theme.line
        ColumnLayout { id: column; anchors { left: parent.left; right: parent.right; margins: 20; verticalCenter: parent.verticalCenter } spacing: 12 }
    }

    component Heading: Text { textFormat: Text.PlainText; font.family: Theme.serif; font.pixelSize: 23; color: Theme.ink; wrapMode: Text.Wrap; Layout.fillWidth: true }

    Text { text: "Devices"; font.family: Theme.serif; font.pixelSize: 27; color: Theme.ink; Layout.topMargin: 30; Layout.bottomMargin: 6 }

    Repeater {
        model: root.s.notices
        Rectangle {
            required property string modelData
            Layout.fillWidth: true; Layout.topMargin: 6; Layout.bottomMargin: 8; implicitHeight: Math.max(note.implicitHeight, 32) + 28; radius: 14; color: Theme.accent
            Btn { id: ok; anchors { right: parent.right; rightMargin: 14; verticalCenter: parent.verticalCenter } text: "OK"; implicitHeight: 32; onClicked: devices.noticed() }
            Text { textFormat: Text.PlainText; id: note; anchors { left: parent.left; right: ok.left; margins: 16; verticalCenter: parent.verticalCenter } text: parent.modelData; wrapMode: Text.Wrap; lineHeight: 1.3; font.family: Theme.sans; font.pixelSize: 14; color: Theme.accentInk }
        }
    }
    Text { textFormat: Text.PlainText; visible: root.s.error !== ""; text: root.s.error; Layout.fillWidth: true; Layout.topMargin: 2; Layout.bottomMargin: 10; wrapMode: Text.Wrap; lineHeight: 1.3; font.family: Theme.sans; font.pixelSize: 14; color: Theme.bad; Accessible.role: Accessible.AlertMessage }

    // --- others have deleted something, or something was different when this device joined
    // What was put aside here, by day: at the top if it was a lot at once, and otherwise further down.
    component Aside: ColumnLayout {
        id: list
        property bool open: false
        Layout.fillWidth: true; spacing: 0
        SettingRow {
            title: "Deleted on your other devices"; detail: root.s.deleted + ". Out of your lists and searches, but this computer keeps it for up to 30 days, in case it wasn't you." + (hub.settings.keep_days ? " Dictations and recordings never longer than you chose under Keep for." : ""); last: !(list.open || root.s.lot)
            Btn { visible: !root.s.lot; text: list.open ? "Less" : "Show"; onClicked: list.open = !list.open }
        }
        Repeater {
            model: list.open || root.s.lot ? root.s.aside : []
            SettingRow { id: day; required property var modelData; title: modelData.day; detail: modelData.what; Btn { text: "Bring back"; enabled: !root.s.busy; onClicked: devices.bringBack(day.modelData.first, day.modelData.last) } }
        }
        SettingRow { visible: list.open || root.s.lot; last: true; title: "Don't wait for 30 days"; detail: "All of this goes from this computer now."; SureBtn { danger: true; what: "Delete for good"; ask: "Really delete for good"; enabled: !root.s.busy; onConfirmed: devices.forgetAside() } }
    }
    Rectangle {
        visible: root.s.lot && root.s.aside.length > 0 && root.s.stage === ""
        Layout.fillWidth: true; Layout.topMargin: 6; Layout.bottomMargin: 8; implicitHeight: Math.max(lot.implicitHeight, 32) + 28; radius: 14; color: Theme.accent
        Btn { id: seen; anchors { right: parent.right; rightMargin: 14; verticalCenter: parent.verticalCenter } text: "OK"; implicitHeight: 32; enabled: !root.s.busy; onClicked: devices.lotSeen() }
        Text { textFormat: Text.PlainText; id: lot; anchors { left: parent.left; right: seen.left; margins: 16; verticalCenter: parent.verticalCenter } text: "Another of your devices has deleted a lot at once. If that wasn't you, bring it back here. And if somebody else may have one of your devices, start over below."; wrapMode: Text.Wrap; lineHeight: 1.3; font.family: Theme.sans; font.pixelSize: 14; color: Theme.accentInk }
    }
    Aside { visible: root.s.lot && root.s.aside.length > 0 && root.s.stage === ""; Layout.bottomMargin: 18 }
    Box {
        id: differ
        visible: root.s.differ.length > 0 && root.s.stage === ""; Layout.bottomMargin: 18
        Heading { text: root.s.differ.length === 1 ? "One thing differs on this computer" : root.s.differ.length + " things differ on this computer" }
        Body { text: "When it joined, your other devices had another version. Theirs counts until you choose." }
        Repeater {
            model: root.s.differ.slice(0, 50)
            ColumnLayout {
                id: thing
                required property var modelData
                Layout.fillWidth: true; spacing: 4
                RowLayout {
                    Layout.fillWidth: true; spacing: 12
                    Body { text: thing.modelData.mine; color: Theme.ink }
                    Btn { text: "Use this one"; implicitHeight: 32; enabled: !root.s.busy; onClicked: devices.choose(thing.modelData.n, true) }
                }
                Body { font.pixelSize: 13; text: "Your other devices: " + thing.modelData.theirs }
                Rectangle { Layout.fillWidth: true; Layout.topMargin: 8; Layout.bottomMargin: 4; height: 1; color: Theme.line }
            }
        }
        SureBtn { what: "Leave the others as they are"; ask: "Really give up what is only here"; about: root.s.differ.length; enabled: !root.s.busy; onConfirmed: devices.choose(0, false) }
    }

    // --- the account is gone
    Box {
        visible: root.loss !== undefined && root.s.stage === ""; Layout.bottomMargin: 6
        Heading { text: root.loss ? root.loss.title : "" }
        Body { text: root.loss ? root.loss.text : "" }
        Flow {
            Layout.fillWidth: true; spacing: 8
            Btn { primary: true; text: root.loss ? root.loss.go : ""; onClicked: root.form = root.loss.first }
            Btn { text: root.loss ? root.loss.other : ""; onClicked: root.form = root.loss.first === "over" ? "join" : "over" }
            Btn { visible: root.s.lost === "ended" || root.s.lost === "unknown"; text: "Use the 12 words"; onClicked: root.form = "recover" }
            SureBtn { what: "Stop syncing"; ask: "Really stop on this computer"; about: root.s.lost; enabled: !root.s.busy; onConfirmed: devices.stop(false) }
        }
    }

    // --- off
    ColumnLayout {
        visible: !root.s.on && !root.loss && root.s.stage === ""; Layout.fillWidth: true; spacing: 10
        Body { text: "Use the same words, snippets and styles on all your devices, through a server of your own. Everything is locked before it leaves this device, and the server can't open it. Sync is new and hasn't been independently audited." }
        RowLayout { spacing: 18; Link { text: "What syncs"; to: "sync.md" } Link { text: "How to run a server"; to: "self-hosting.md" } }
        Flow {
            Layout.fillWidth: true; Layout.topMargin: 6; spacing: 8
            Btn { text: "Set up"; primary: true; onClicked: root.form = root.form === "setup" ? "" : "setup" }
            Btn { text: "Join my other devices"; onClicked: root.form = root.form === "join" ? "" : "join" }
            Btn { text: "Use the 12 words"; onClicked: root.form = root.form === "recover" ? "" : "recover" }
        }
    }
    Box {
        id: filling
        visible: root.form in root.forms && root.s.stage === ""; Layout.bottomMargin: 6
        Body { text: root.form in root.forms ? root.forms[root.form].text : "" }
        Field { id: first; Layout.fillWidth: true; placeholderText: root.form in root.forms ? root.forms[root.form].first : ""; onAccepted: go.clicked() }
        Field { id: second; visible: !first.text.trim().startsWith("sotto:"); Layout.fillWidth: true; placeholderText: root.form in root.forms ? root.forms[root.form].second : ""; onAccepted: go.clicked() }
        Field { id: own; visible: root.s.server === ""; Layout.fillWidth: true; placeholderText: "Name of this device: " + devices.ownName; label: "Name of this device"; onAccepted: go.clicked() }
        Flow {
            Layout.fillWidth: true; spacing: 8
            Btn {
                id: go
                primary: true; enabled: !root.s.busy && first.text.trim() !== "" && (!second.visible || second.text.trim() !== ""); text: root.s.busy ? "One moment" : root.form in root.forms ? root.forms[root.form].go : ""
                onClicked: if (enabled) { const f = root.form; f === "setup" ? devices.setUp(first.text, second.text, own.text) : f === "join" ? devices.join(first.text, second.text, own.text) : devices.recover(first.text, second.text, own.text) }
            }
            Btn { text: "Not now"; onClicked: root.form = "" }
        }
    }

    // --- leaving everything behind that somebody else may have the keys of
    Box {
        id: over
        visible: root.form === "over" && root.s.stage === ""; Layout.bottomMargin: 18
        Heading { text: root.loss ? "Start over on this computer" : "Start over, without the device that is gone" }
        Body { text: "1.  This computer begins a new account with new keys. Everything that is on it goes there." }
        Body { text: "2.  All your other devices are out. You join yours again, one after the other. That takes half a minute each, and nothing on them is lost." }
        Body { text: "3.  A device that you don't join again is out for good. It gets nothing new and can't change anything here, whoever has it. What is on it already stays on it." }
        Body { visible: !root.s.history || !root.s.recordings; font.pixelSize: 13; text: (root.s.history ? "Recordings are" : root.s.recordings ? "History is" : "History and recordings are") + " switched off on this computer. What your account has of that goes along to the new one, but doesn't show up here." }
        Body { visible: root.s.invite; color: Theme.ink; text: "The server wants an invitation for the new account. Whoever runs it can make one, with \"librewispr-server invite\"." }
        Field { id: invitation; visible: root.s.invite; Layout.fillWidth: true; placeholderText: "Invitation, or its link"; onAccepted: overNow.clicked() }
        Flow {
            Layout.fillWidth: true; Layout.topMargin: 4; spacing: 8
            Btn { id: overNow; primary: true; enabled: !root.s.busy && (!root.s.invite || invitation.text.trim() !== ""); text: root.s.busy ? "One moment" : root.s.without ? "Start over without them" : "Start over now"; onClicked: if (enabled) devices.startOver(invitation.text) }
            Btn { text: "Not now"; onClicked: root.form = "" }
        }
    }

    // --- the 12 words, once
    Box {
        id: words
        visible: root.s.stage === "phrase"
        Heading { text: "Write these 12 words down" }
        Body { text: "On paper, and somewhere safe. They're the only way back if you lose all your devices, and they give access to everything. They won't be shown again, and nobody can reset them for you." + (root.s.replaces && !root.s.unwritten ? " Until you say that you have them, the old ones work." : root.s.before && !root.s.replaces ? " Your old words only open the old account. Throw them away once your other devices have joined." : "") }
        GridLayout {
            columns: 4; columnSpacing: 22; rowSpacing: 10; Layout.topMargin: 4; Layout.bottomMargin: 4
            Repeater {
                model: root.s.words ? root.s.words.split(" ") : []
                Row {
                    required property int index
                    required property string modelData
                    spacing: 7
                    Text { width: 20; horizontalAlignment: Text.AlignRight; text: parent.index + 1; font.family: Theme.sans; font.pixelSize: 15; color: Theme.faint }
                    Text { text: parent.modelData; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink }
                }
            }
        }
        Flow {
            Layout.fillWidth: true; spacing: 8
            Btn { primary: true; enabled: !root.s.busy; text: root.s.busy ? "One moment" : "I've written them down"; onClicked: devices.wordsWritten() }
            Btn { visible: root.s.replaces; enabled: !root.s.busy; text: root.s.unwritten ? "Not now" : "Keep the old ones"; onClicked: devices.dropWords() }
        }
    }

    // --- letting a device in, on both sides
    Box {
        id: meeting
        visible: ["waiting", "check", "finishing"].includes(root.s.stage)
        RowLayout {
            visible: root.s.stage === "waiting" && !root.s.guest; Layout.fillWidth: true; spacing: 22
            Image { visible: root.s.qr !== ""; source: root.s.qr; sourceSize.width: 200; Layout.preferredWidth: 200; Layout.preferredHeight: 200; Accessible.name: "QR code for joining" }
            ColumnLayout {
                Layout.fillWidth: true; spacing: 12
                Body { text: root.s.link ? "On the other computer, choose \"Join my other devices\" and paste the link. The picture is the same link, for a phone's camera." : "On the other device, choose \"Join my other devices\" and type this in:" }
                Text { textFormat: Text.PlainText; visible: root.s.code !== ""; text: root.s.server + "\n" + root.s.code; lineHeight: 1.4; font.family: Theme.sans; font.pixelSize: 19; font.weight: Font.DemiBold; color: Theme.ink; wrapMode: Text.Wrap; Layout.fillWidth: true }
                Body { text: "Works for 10 minutes. The link is a key to your account until then, so don't send it to anyone."; visible: root.s.link !== "" }
                Flow {
                    Layout.fillWidth: true; spacing: 8
                    Btn { visible: root.s.link !== ""; text: "Copy the link"; onClicked: hub.copy(root.s.link) }
                    Btn { text: root.s.link ? "Type a code instead" : "Show a QR code instead"; onClicked: devices.connectDevice(!root.s.link) }
                    Btn { text: "Cancel"; onClicked: devices.answer(false) }
                }
            }
        }
        Body { visible: root.s.stage === "waiting" && root.s.guest === true; text: "Looking for the other device" }
        ColumnLayout {
            visible: root.s.stage === "check" && !root.s.agreed; Layout.fillWidth: true; spacing: 12
            Body { text: "Do both devices show this number?" }
            Text { text: root.s.number; font.family: Theme.serif; font.pixelSize: 44; color: Theme.ink; Accessible.name: "Number: " + text }
            Flow {
                Layout.fillWidth: true; spacing: 8
                Btn { primary: true; text: "Yes, the same"; onClicked: devices.answer(true) }
                Btn { danger: true; text: "No"; onClicked: devices.answer(false) }
            }
        }
        Body { visible: root.s.stage === "finishing" || (root.s.stage === "check" && root.s.agreed === true); text: "Now say yes on the other device" }
        Btn { visible: root.s.stage === "finishing" || (root.s.stage === "check" && root.s.agreed === true) || (root.s.stage === "waiting" && root.s.guest === true); text: "Cancel"; onClicked: devices.answer(false) }
    }

    // --- on
    ColumnLayout {
        visible: root.s.on && !root.loss && root.s.stage === ""; Layout.fillWidth: true; spacing: 0
        Rectangle {
            visible: root.s.unwritten
            Layout.fillWidth: true; Layout.topMargin: 6; Layout.bottomMargin: 8; implicitHeight: Math.max(reminder.implicitHeight, 32) + 28; radius: 14; color: Theme.accent
            Btn { id: again; anchors { right: parent.right; rightMargin: 14; verticalCenter: parent.verticalCenter } text: "Show me new ones"; implicitHeight: 32; enabled: !root.s.busy; onClicked: devices.newPhrase() }
            Text { textFormat: Text.PlainText; id: reminder; anchors { left: parent.left; right: again.left; margins: 16; verticalCenter: parent.verticalCenter } text: root.s.back ? "The server went back to a backup, and with it your earlier 12 words count again. Whoever has that paper can read everything, and the one that you have now opens nothing." : "You haven't written down your 12 words yet. Without them, nobody can get your things back if you lose your devices."; wrapMode: Text.Wrap; lineHeight: 1.3; font.family: Theme.sans; font.pixelSize: 14; color: Theme.accentInk }
        }
        Box {
            visible: root.s.before; Layout.topMargin: 6; Layout.bottomMargin: 8
            Heading { text: "Now join your other devices again" }
            Body { text: "Choose \"Connect another device\" here, and \"Join again\" on each of them. Leave out the one that is gone.\n\nYour old account stays on the server until all have joined, for 30 days at most, in case something is only there. Whoever has the old keys can read what was in it, and nothing since." }
            Flow {
                Layout.fillWidth: true; spacing: 8
                Btn { primary: true; text: "Connect another device"; enabled: !root.s.busy; onClicked: devices.connectDevice(true) }
                SureBtn { what: "All have joined"; ask: "Really delete the old account"; enabled: !root.s.busy; onConfirmed: devices.allJoined() }
            }
        }
        Repeater {
            model: root.s.devices
            SettingRow {
                id: row
                required property var modelData
                title: modelData.name + (modelData.here ? " (this one)" : "")
                detail: modelData.here ? (root.s.last ? "Last synced: " + root.s.last : "Hasn't synced yet") : "Last synced: " + modelData.seen
                Btn { visible: row.modelData.here; text: "Sync now"; enabled: !root.s.busy; onClicked: devices.syncNow() }
            }
        }
        SettingRow { visible: !root.s.before; title: "Another device"; detail: "You'll compare a number on both."; Btn { text: "Connect another device"; enabled: !root.s.busy; onClicked: devices.connectDevice(true) } }
        SettingRow {
            title: "A lost or stolen device"; detail: "Or one that isn't yours any more. Whoever has it can read and change everything here until you do this."
            Btn { danger: true; text: "Remove a device or start over"; onClicked: root.form = "over" }
        }
        SettingRow { title: "Words, snippets and styles"; detail: "With what LibreWispr has learned. Keys, microphones and other settings never leave this device."; Text { text: "Always"; font.family: Theme.sans; font.pixelSize: 14; color: Theme.soft } }
        SettingRow { title: "History"; detail: "What you dictate here goes to your devices that have this on too. What you delete goes from all of them. The others keep it for up to 30 days, out of sight."; Toggle { checked: root.s.history; onClicked: { devices.switch("history", checked); checked = Qt.binding(() => root.s.history) } } }
        SettingRow { title: "Recordings"; detail: "Text and notes. The sound and the pictures of slides stay on the device that recorded them."; Toggle { checked: root.s.recordings; onClicked: { devices.switch("recordings", checked); checked = Qt.binding(() => root.s.recordings) } } }
        SettingRow {
            title: "Server"; detail: root.s.server; last: !root.more
            Btn { text: root.more ? "Less" : "More"; onClicked: root.more = !root.more }
        }
        ColumnLayout {
            visible: root.more; Layout.fillWidth: true; spacing: 0
            SettingRow {
                title: "The server has moved"; detail: "Your account has to be on the new one already."
                Row { spacing: 8; Field { id: moved; width: 210; placeholderText: "New address" } Btn { text: "Change"; enabled: !root.s.busy && moved.text.trim() !== ""; onClicked: devices.move(moved.text) } }
            }
            SettingRow { title: "New 12 words"; detail: "If you've lost the paper. The old ones stop working. If somebody may have used them already, start over instead."; SureBtn { what: "Make new ones"; ask: "Really make new ones"; enabled: !root.s.busy; onConfirmed: devices.newPhrase() } }
            SettingRow { title: "Join another account"; detail: "If you have started over on two devices, for example. Everything on this one is added there."; Btn { text: "Join"; enabled: !root.s.busy; onClicked: root.form = "join" } }
            SettingRow { title: "Stop on this device"; detail: "What's here stays here. Your other devices go on."; SureBtn { danger: true; what: "Stop"; ask: "Really stop"; enabled: !root.s.busy; onConfirmed: devices.stop(false) } }
            SettingRow { last: true; title: "Delete everything on the server"; detail: "Sync ends on all your devices, and each keeps what it has. To remove a device, start over instead."; SureBtn { danger: true; what: "Delete"; ask: "Really delete"; enabled: !root.s.busy; onConfirmed: devices.stop(true) } }
        }
        Body { Layout.topMargin: 14; font.pixelSize: 13; color: Theme.faint; text: "Sync is new and hasn't been independently audited. It's locked on your devices, and the server can see when and roughly how much, but not what." }
    }
    Aside { visible: !root.s.lot && root.s.aside.length > 0 && root.s.stage === ""; Layout.topMargin: 10 }
}
