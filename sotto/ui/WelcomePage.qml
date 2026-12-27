import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window
import Sotto

// The first run, in place of Home. While the models are downloaded: the key and the microphone. Then three short tries, the user's own words, and out into other programs.
// Opened again from the settings, it's only the tries. The buttons stay at the bottom of the window, however long a page is.
Item {
    id: root
    property bool again: false
    property int at: 0
    property bool wordsFirst: false  // the part that tidies up is still on its way. Their own words don't need it, and the tries do
    readonly property var steps: again ? ["hold", "free", "talk", "end"] : wordsFirst ? ["check", "words", "hold", "free", "talk", "end"] : ["check", "hold", "free", "talk", "words", "end"]
    readonly property string step: steps[at]
    readonly property bool trying: ["hold", "free", "talk"].includes(step)
    readonly property bool ready: hub.server.ok
    readonly property string unsaved: !again && (lesson.item ? lesson.item.unsaved : early.typed && !asked) ? "your words" : ""  // see Page.qml
    readonly property bool front: Window.active
    readonly property var download: hub.setup
    readonly property bool busy: download.busy
    property bool asked: false          // they came by the step with their own words
    readonly property bool more: ready && !again && hub.server.clean === "none" && download.gb > 0  // LibreWispr was closed before the part that tidies up was here, or that failed
    readonly property bool untidy: busy && hub.server.clean === "none"  // it's still being downloaded
    // The first sentence should come out as quickly as the tenth. A graphics chip is slow at everything that it does for the first time, so that has to be over: some seconds, and never for long.
    // "Just talk" waits for the part that tidies up in the same way, if it has come meanwhile: that's what this page is about.
    readonly property bool settling: !impatient && (hub.gettingReady && steps[at + 1] === "hold" || hub.tidiesSoon && steps[at + 1] === "talk")
    property bool impatient: false
    Timer { interval: 40000; running: root.ready && root.settling; onTriggered: root.impatient = true }
    property bool pressed: false
    readonly property bool begun: ready || busy || pressed  // before that, there's one thing to do: Download
    onBusyChanged: { since = busy ? Date.now() : 0; before = download.share }  // share may still be the old one

    readonly property real share: download.share
    property real since: 0        // when the download began, and how far along it was then
    property real before: 0
    function until(target) {
        const passed = (Date.now() - since) / 1000, done = share - before
        if (!since || passed < 4 || done <= 0) return ""
        const minutes = Math.ceil(passed * (target - share) / done / 60)
        return minutes < 2 ? " in about a minute" : " in about " + minutes + " minutes"
    }

    function turn(n) {
        page.follow = impatient = false; at = Math.max(0, Math.min(steps.length - 1, n)); page.contentY = 0
        if (!again) Window.window.reached = at
        if (step === "end") { hub.tries.look(); next.forceActiveFocus() } else if (step === "check") check.forceActiveFocus(); else if (step === "words") asked = true
        root.Accessible.announce(page.title + ". " + page.subtitle)
    }
    onFrontChanged: if (front && step === "end") hub.tries.look()  // something may have been opened meanwhile
    function back() { if (at > 0) { turn(at - 1); return true } if (again) { Window.window.practising = false; return true } return false }
    function find() { return false }
    function finish() {
        if (again) { Window.window.practising = false; return }
        if (early.typed && !asked) { hub.teach.prepare(early.name, early.others); hub.teach.save() }  // typed while they waited, and then they skipped the step
        hub.set("updates", news.on ? "yes" : "no")
        hub.finishSetUp(autostart.on)
    }
    Component.onCompleted: {
        again = hub.settings.setup_done; hub.findMicrophones()
        if (!again && ready && Window.window.reached > 0) { wordsFirst = Window.window.wordsFirst; return turn(Window.window.reached) }
        if (ready) hub.prepare()
        hub.tries.begin(); if (!again) check.forceActiveFocus()
    }
    Component.onDestruction: hub.tries.page = ""
    // On the first page the key only tries itself and the microphone, also if the model came meanwhile.
    Binding { target: hub.tries; property: "page"; value: !root.front || !root.visible ? "" : root.step === "check" ? "check" : root.trying ? "try" : ""; restoreMode: Binding.RestoreNone }
    Timer { running: root.visible && !root.again; interval: 3000; repeat: true; triggeredOnStart: true; onTriggered: hub.lookForRival() }
    Timer { running: root.visible && hub.permission !== ""; interval: 1500; repeat: true; onTriggered: hub.lookAtPermission() }

    Page {
        id: page
        anchors { left: parent.left; right: parent.right; top: parent.top; bottom: foot.top }
        title: ({ check: root.begun ? "The key and the microphone" : "Welcome to LibreWispr", hold: "Hold the key and talk", free: "Two taps for hands-free", talk: "Just talk",
                  words: "Your own words", end: "That's all there is to it" })[root.step]
        subtitle: ({ check: root.begun ? "Both can be tried in one go." + (root.ready ? "" : " The download goes on meanwhile.") : "Hold a key, talk, and let go. Your words land where your cursor is.",
                     hold: "Let go, and the words are typed where the cursor is. It works like this in every program.",
                     free: "For longer texts. Tap the key twice, take your hand away and talk. One more tap ends it.",
                     talk: root.untidy || hub.tidiesSoon ? "Say it as it comes. For now, only the ums go. What you take back goes too, once the part that tidies up is " + (root.untidy ? "here." : "ready.")
                         : "Say it as it comes, and change your mind on the way. LibreWispr leaves out the ums and what you take back.",
                     words: "Names are easily misheard. Type yours and a few words you use often, then say them once. LibreWispr compares what it heard with what you typed, and puts it right from then on.",
                     end: "Click where you want to write, hold " + engine.hotkeyLabel + " and talk. Or tap it twice." })[root.step]
        // What was heard makes the page longer: bring it into view.
        property bool follow: false
        property real reach: 0
        onContentHeightChanged: if (follow) contentY = Math.max(0, Math.min(contentHeight - height, reach))
        onMovementStarted: follow = false
        component Strong: Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink }

        Rectangle {
            visible: hub.permission !== "" && root.begun && root.step !== "end"; Layout.fillWidth: true; Layout.bottomMargin: 14; implicitHeight: ask.implicitHeight + 32; radius: 16; color: Theme.accent
            RowLayout {
                id: ask
                anchors { left: parent.left; right: parent.right; margins: 20; verticalCenter: parent.verticalCenter } spacing: 16
                Text { text: hub.permission; Layout.fillWidth: true; wrapMode: Text.Wrap; lineHeight: 1.3; font.family: Theme.sans; font.pixelSize: 14; color: Theme.accentInk }
                Btn { visible: hub.canAsk; text: Qt.platform.os === "osx" ? "Open settings" : "Allow"; onClicked: hub.askPermission() }
            }
        }
        Card {
            visible: hub.rivalProgram !== "" && root.step !== "end"; Layout.bottomMargin: 14
            ColumnLayout {
                spacing: 5
                Strong { text: "Quit " + hub.rivalProgram + " while you try this" }
                Detail { text: "Two programs that listen to the same key get in each other's way. This message goes when it has ended." }
            }
        }

        Card {
            visible: !root.busy && (root.step === "check" && !root.ready || root.more && (root.step === "check" || root.trying)); Layout.bottomMargin: 14
            RowLayout {
                spacing: 14
                ColumnLayout {
                    spacing: 5
                    Strong { text: (root.more ? "One more download, " : "One download first, ") + root.download.gb.toFixed(1) + " GB" }
                    Detail {
                        color: root.download.trouble ? Theme.bad : Theme.soft
                        text: root.download.trouble || (root.more ? "It takes out the ums and applies your corrections, on this computer." : (root.download.first ? "You can start after the first " + root.download.first.toFixed(1) + " GB. " : "") + "It runs on this computer, so nothing you say leaves it.")
                    }
                }
                Btn { primary: true; text: root.download.trouble ? "Try again" : "Download"; onClicked: { root.pressed = true; hub.setUp(); if (root.step === "check") check.forceActiveFocus() } }
            }
            RowLayout {
                visible: !root.ready; spacing: 12
                Text { text: "I speak"; font.family: Theme.sans; font.pixelSize: 15; color: Theme.ink }
                Dropdown { implicitWidth: 180; label: "The language I speak"; model: hub.languages; value: hub.spoken; onPicked: v => hub.speak(v) }
                Detail { Layout.bottomMargin: 0; font.pixelSize: 13; text: hub.spoken === "more" ? "Each sentence is written in the language that you say it in." : hub.spoken ? "" : "LibreWispr can't understand it on this computer yet. A server or an API key may know it." }
            }
            LinkText { visible: !root.ready; text: "Have a server or an API key? <a href='models'>Choose something else</a>"; label: "Use a server or an API key"; onFollowed: hub.openPage("models") }
        }

        CheckKeys { id: check; visible: root.step === "check" && root.begun; Layout.bottomMargin: 14 }
        Card {
            property bool offered: false  // and then it stays, whatever comes meanwhile
            readonly property bool now: check.done && !root.ready
            onNowChanged: if (now) offered = true
            visible: root.step === "check" && offered; Layout.bottomMargin: 14
            ColumnLayout {
                spacing: 5
                Strong { text: "While you wait" }
                Detail { text: "Names are easily misheard. Type yours and a few words you use often. Or do something else: LibreWispr tells you when it's ready." }
            }
            WordFields { id: early; Layout.topMargin: 2 }
        }

        Loader { id: attempt; active: root.trying; visible: active; Layout.fillWidth: true; Layout.bottomMargin: 14; sourceComponent: Try { how: root.trying ? root.step : "talk"; untidy: root.untidy; onAnswered: { page.reach = attempt.y + below; page.follow = true } } }
        Loader { id: lesson; active: root.step === "words"; visible: active; Layout.fillWidth: true; Layout.bottomMargin: 14; sourceComponent: SayWords { before: early; onAnswered: { page.reach = lesson.y + below; page.follow = true } } }

        ColumnLayout {
            visible: root.step === "end"; Layout.fillWidth: true; Layout.bottomMargin: 18; spacing: page.height < 460 ? 14 : 22
            Card {
                visible: hub.tries.speed > 0
                component Number: ColumnLayout {
                    property int of
                    property alias shade: number.color
                    property alias what: what.text
                    Layout.fillWidth: true; Layout.preferredWidth: 1; Layout.alignment: Qt.AlignTop; spacing: 3
                    Text { id: number; text: parent.of; font.family: Theme.serif; font.pixelSize: page.height < 460 ? 40 : 48; lineHeight: 0.9; color: Theme.ink }
                    Text { id: what; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.Medium; color: Theme.ink }
                }
                RowLayout {
                    spacing: 24
                    Number { of: hub.tries.speed; what: "words a minute, just now"; Detail { font.pixelSize: 13; text: hub.tries.words + " words in " + hub.tries.seconds + " seconds" } }
                    Number {
                        of: 52; shade: Theme.faint; what: "words a minute, typing"
                        LinkText {
                            Layout.fillWidth: true; font.pixelSize: 13; linkColor: Theme.soft; text: "The average of <a href='study'>168,000 people</a>"; label: "The study with 168,000 people"
                            onFollowed: Qt.openUrlExternally("https://userinterfaces.aalto.fi/136Mkeystrokes/")
                        }
                    }
                }
            }
            // Before the way out, so that nobody leaves without having seen them, in a small window either.
            component Choice: RowLayout {
                property alias label: title.text
                property alias detail: detail.text
                property alias on: toggle.checked
                Layout.fillWidth: true; spacing: 16
                ColumnLayout {
                    spacing: 5
                    Text { id: title; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.Medium; color: Theme.ink }
                    Detail { id: detail; font.pixelSize: 13 }
                }
                Toggle { id: toggle; label: title.text; checked: true }
            }
            Choice { id: autostart; visible: !root.again; label: "Start LibreWispr when I log in"; detail: "So that the key still works after a restart" }
            Choice { id: news; visible: !root.again; label: "Tell me about new versions"; detail: "Once a day, LibreWispr asks GitHub which version is the newest. Nothing but that question is sent." }
            ColumnLayout {
                visible: hub.tries.places.length > 0; spacing: 10
                Strong { text: "Try it now in a program that is open" }
                Flow {
                    Layout.fillWidth: true; spacing: 10
                    Repeater { model: hub.tries.places; Btn { required property var modelData; text: modelData.label; onClicked: { const w = root.Window.window; hub.tries.go(modelData.id); root.finish(); w.close() } } }
                }
            }
        }
    }

    Item {
        id: foot
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom } height: visible ? 66 : 0
        visible: root.begun
        Rectangle { height: 1; color: Theme.line; anchors { left: parent.left; right: parent.right; top: parent.top } }
        RowLayout {
            width: Math.min(parent.width - 80, 780); anchors.centerIn: parent; spacing: 10
            Btn { visible: root.at > 0; text: "Back"; onClicked: root.back() }
            ColumnLayout {  // what is still coming
                visible: root.busy || root.ready && root.settling; spacing: 7; Layout.fillWidth: true; Layout.rightMargin: 6
                Detail {
                    Layout.bottomMargin: 0; font.pixelSize: 13; elide: Text.ElideRight; maximumLineCount: 2
                    text: root.ready && root.settling ? hub.tidiesSoon ? "The part that tidies up is getting ready" : "Getting ready, a few seconds" : root.download.waits ? root.download.waits : !root.ready ? "Downloading. You can start" + (root.until(root.download.start) || " soon")
                        : (hub.server.clean === "none" ? "The part that tidies up comes" : "A more accurate model comes") + (root.until(hub.server.clean === "none" ? root.download.tidy : 1) || " soon")
                }
                Progress { visible: root.settling ? hub.tidiesSoon : root.busy && (foot.width > 640 || root.step === "check"); value: root.settling ? hub.learned : root.share; Layout.fillWidth: true }
            }
            Btn { visible: root.busy && !root.ready; text: "Stop"; onClicked: { root.pressed = false; hub.stopSetUp() } }
            Item { visible: !root.busy && !root.settling; Layout.fillWidth: true; implicitHeight: 1 }
            Row {  // how far they are
                visible: !root.busy && !root.settling; spacing: 6; Layout.rightMargin: 8
                Accessible.role: Accessible.StaticText; Accessible.name: "Step " + (root.at + 1) + " of " + root.steps.length
                Repeater { model: root.steps.length; Rectangle { required property int index; width: 6; height: 6; radius: 3; color: index === root.at ? Theme.ink : Theme.line } }
            }
            Btn { visible: root.ready && root.step !== "end"; text: "Skip the rest"; onClicked: root.turn(root.steps.length - 1) }
            Btn {
                id: next
                readonly property var own: root.step === "words" ? lesson.item : null
                readonly property bool waits: root.trying && ["recording", "processing"].includes(engine.state)  // or the words would land on the next page
                enabled: root.ready && !waits && !root.settling
                primary: root.step === "end" || (own ? own.said : root.step === "check" ? check.done : attempt.item !== null && attempt.item.done)
                text: root.step === "end" ? (root.again ? "Done" : "Start using LibreWispr") : own && !own.said && own.typed ? "Add them without saying them" : "Next"
                onClicked: {
                    if (root.step === "end") return root.finish()
                    if (own && own.typed && !own.said) hub.teach.save()
                    if (root.at === 0) root.wordsFirst = Window.window.wordsFirst = root.untidy
                    root.turn(root.at + 1)
                }
            }
        }
    }
}
