import QtQuick
import QtQuick.Controls.Basic
import QtQuick.Layouts
import QtQuick.Window
import Sotto

// The first run, in place of Home. While the models are downloaded: what else LibreWispr is wanted for, the key and the microphone. Then three short tries, the user's own words and
// their style, a page or two for each thing they have ticked, what is kept, and out into other programs. Each page asks one thing and can be passed by.
// Opened again from the settings, it's only the tries, or all but the tries. The buttons stay at the bottom of the window, however long a page is.
Item {
    id: root
    property bool again: false
    property bool whole: true  // and not only the tries
    property int at: 0
    property bool open: false
    property bool moved: false  // they have gone to a page, or were taken back to it
    property bool skipped: false
    // What there is besides dictating. A line here is all that something new needs: what to tick, whether it's set up already, and the files with its pages, one question in each.
    readonly property var extras: [
        { id: "notes", title: "Notes of calls, lectures and videos", detail: "LibreWispr writes down what is said in a window, and can write notes from it.", there: () => notes.canWrite, pages: ["FirstNotes", "FirstCalls"] },
        ...(hub.knowsAgents ? [{ id: "agents", title: "Coding agents", detail: "Talk to those on this computer, and answer their questions from any window.", there: () => hub.agentsConnected, pages: ["FirstAgents"] }] : []),
        { id: "rewrites", title: "Rewriting texts", detail: "Mark a text in any program, and have it made shorter, friendlier or tidier.", there: () => rewrites.model.there, pages: ["FirstRewrites"] }
        // Several computers: here, with SyncSection.qml in a page of its own, once it's settled that they come with this version.
    ]
    property var uses: []  // what they have ticked of it
    readonly property var chosen: extras.filter(e => uses.includes(e.id)).reduce((all, e) => [...all, ...e.pages], [])  // Qt has no flatMap
    property bool wordsFirst: false  // the part that tidies up is still on its way. Their own words don't need it, and the tries do
    readonly property var steps: {
        const tries = ["hold", "free", "talk"], own = again ? ["style"] : ["words", "style"]
        return !whole ? [...tries, "end"] : ["uses", "check", ...(again ? own : wordsFirst ? [...own, ...tries] : [...tries, ...own]), ...chosen, "kept", "end"]
    }
    readonly property string step: steps[Math.min(at, steps.length - 1)]
    // The parts of it, for the line at the top.
    function part(step) { return ({ uses: "Start", check: "Check", hold: "Try", free: "Try", talk: "Try", words: "Your words", style: "Your words" })[step] ?? "More" }
    readonly property var parts: steps.map(part).filter((p, i, all) => p !== all[i - 1])
    function named(p, i, now) {  // so that nobody wonders how much there is to come
        const pages = steps.filter(s => part(s) === p)
        return pages.length < 2 ? p : i === now ? p + ", " + (pages.indexOf(step) + 1) + " of " + pages.length : p === "More" ? p + ", " + pages.length + " pages" : p
    }
    readonly property string where: {
        const here = part(step), pages = steps.filter(s => part(s) === here)
        return "Step " + (parts.indexOf(here) + 1) + " of " + parts.length + ", " + here + (pages.length > 1 ? ", page " + (pages.indexOf(step) + 1) + " of " + pages.length : "")
    }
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
    readonly property bool begun: ready || busy || pressed || again  // before that, there's one thing to do: Download
    readonly property bool hello: !begun && ["uses", "check"].includes(step)
    onBusyChanged: { since = busy ? Date.now() : 0; before = download.share; goOn() }  // share may still be the old one
    onReadyChanged: goOn()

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
        page.follow = impatient = false; tail.tall = 0; moved = true; at = Math.max(0, Math.min(steps.length - 1, n)); page.contentY = 0
        if (!again) hub.cameTo(step, uses, wordsFirst)
        if (step === "end") hub.tries.look(); else if (step === "words") asked = true
        if (step === "check") check.forceActiveFocus(); else if (!trying && step !== "words") next.forceActiveFocus()
        root.Accessible.announce((whole ? where + ". " : "") + page.title + ". " + page.subtitle)
    }
    function tick(id, on) { uses = on ? [...uses, id] : uses.filter(u => u !== id); if (!again) hub.cameTo(step, uses, wordsFirst) }
    function goOn() {  // to where they were before they looked at another page, or before LibreWispr was closed
        const was = hub.settings.setup_at
        if (!open || moved || again || !was.step || !(ready || busy)) return
        uses = Array.from(was.uses); wordsFirst = was.words_first
        if (ready) hub.prepare()
        if (steps.includes(was.step)) turn(steps.indexOf(was.step))
    }
    onFrontChanged: if (front && step === "end") hub.tries.look()  // something may have been opened meanwhile
    function leave() { Window.window.practising = Window.window.settingUp = false }
    function back() { if (keeping.item && keeping.item.back()) return true; if (at > 0) { turn(at - 1); return true } if (again) { leave(); return true } return false }
    function find() { return false }
    function finish() {
        if (again) return leave()
        if (early.typed && !asked) { hub.teach.prepare(early.name, early.others); hub.teach.save() }  // typed while they waited, and then they skipped the step
        hub.set("updates", news.on ? "yes" : "no")
        hub.finishSetUp(autostart.on)
    }
    Component.onCompleted: {
        again = hub.settings.setup_done; whole = !again || Window.window.settingUp; hub.findMicrophones()
        open = true; goOn()
        if (moved) return
        if (ready) hub.prepare()
        hub.tries.begin(); if (whole && begun) next.forceActiveFocus()
    }
    Component.onDestruction: hub.tries.page = ""
    // At first the key only tries itself and the microphone, also if the model came meanwhile.
    Binding { target: hub.tries; property: "page"; value: !root.front || !root.visible ? "" : ["uses", "check"].includes(root.step) ? "check" : root.trying ? "try" : ""; restoreMode: Binding.RestoreNone }
    Timer { running: root.visible && !root.again; interval: 3000; repeat: true; triggeredOnStart: true; onTriggered: hub.lookForRival() }
    Timer { running: root.visible && hub.permission !== ""; interval: 1500; repeat: true; onTriggered: hub.lookAtPermission() }

    Page {
        id: page
        anchors { left: parent.left; right: parent.right; top: parent.top; bottom: foot.top }
        title: root.hello ? "Welcome to LibreWispr" : extra.item ? extra.item.title : ({ uses: "What will you use it for?", check: "The key and the microphone", hold: "Hold the key and talk", free: "Two taps for hands-free", talk: "Just talk",
                  words: "Your own words", style: "How your words are written", kept: "What is kept", end: "That's all there is to it" })[root.step] ?? ""
        subtitle: root.hello ? "Hold a key, talk, and let go. Your words land where your cursor is." : extra.item ? extra.item.subtitle : ({
                     uses: root.again ? "Tick what you'd like to set up or change. What is set up stays as it is until you change it."
                         : "Dictating works in any case. Tick what else you'd like, and LibreWispr sets it up with you after the first tries." + (root.ready ? "" : " The download goes on meanwhile."),
                     check: "Both can be tried in one go." + (root.ready ? "" : " The download goes on meanwhile."),
                     hold: "Let go, and the words are typed where the cursor is. It works like this in every program. The small dark pill at the edge of the screen shows when it hears you.",
                     free: "For longer texts. Tap the key twice, take your hand away and talk. One more tap ends it.",
                     talk: root.untidy || hub.tidiesSoon ? "Say it as it comes. For now, only the ums go. What you take back goes too, once the part that tidies up is " + (root.untidy ? "here." : "ready.")
                         : "Say it as it comes, and change your mind on the way. LibreWispr leaves out the ums and what you take back.",
                     words: "Names are easily misheard. Type yours and a few words you use often, then say them once. LibreWispr compares what it heard with what you typed, and puts it right from then on.",
                     style: "One sentence in three styles. Click the one you like, for each kind of program.",
                     kept: "LibreWispr stores this on your computer. You can change it in Settings at any time.",
                     end: "Click where you want to write, hold " + engine.hotkeyLabel + " and talk. Or tap it twice." + (root.skipped && !root.again ? " What you've skipped is in Settings, under Set up more." : "") })[root.step] ?? ""
        // What was heard makes the page longer: bring it into view.
        property bool follow: false
        onContentHeightChanged: if (follow) settle()
        function bring() { follow = true; settle() }  // at once as well: the page may have grown before it is told that there's something to read
        function settle() {  // what came of it at the top, and no field above it cut in half. If all of it is in view anyway, nothing moves
            const at = lesson.active ? lesson : attempt, reach = at.item ? at.y + at.item.below : 0
            const own = contentHeight - tail.tall, over = own > height
            tail.tall = over ? Math.max(0, reach + 18 + height - own) : 0
            contentY = over ? reach + 18 : 0  // 10 below the edge, which is less than there is between the box and the field above it
        }
        onMovementStarted: follow = false
        component Strong: Text { textFormat: Text.PlainText; Layout.fillWidth: true; wrapMode: Text.Wrap; font.family: Theme.sans; font.pixelSize: 15; font.weight: Font.DemiBold; color: Theme.ink }

        Rectangle {
            visible: hub.permission !== "" && root.begun && !["uses", "end"].includes(root.step); Layout.fillWidth: true; Layout.bottomMargin: 14; implicitHeight: ask.implicitHeight + 32; radius: 16; color: Theme.accent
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
            visible: !root.busy && !root.again && (["uses", "check"].includes(root.step) && !root.ready || root.more && (["uses", "check", "style"].includes(root.step) || root.trying)); Layout.bottomMargin: 14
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
                Btn { primary: true; text: root.download.trouble ? "Try again" : "Download"; onClicked: { root.pressed = true; hub.setUp(); if (["uses", "check"].includes(root.step)) root.turn(root.at) } }
            }
            RowLayout {
                visible: !root.ready; spacing: 12
                Text { text: "I speak"; font.family: Theme.sans; font.pixelSize: 15; color: Theme.ink }
                Dropdown { implicitWidth: 180; label: "The language I speak"; model: hub.languages; value: hub.spoken; onPicked: v => hub.speak(v) }
                Detail { Layout.bottomMargin: 0; font.pixelSize: 13; text: hub.spoken === "more" ? "Each sentence is written in the language that you say it in." : hub.spoken ? "" : "LibreWispr can't understand it on this computer yet. A server or an API key may know it." }
            }
            LinkText { visible: !root.ready; text: "Have a server or an API key? <a href='models'>Choose something else</a>"; label: "Use a server or an API key"; onFollowed: hub.openPage("models") }
        }

        ColumnLayout {
            visible: root.step === "uses" && root.begun; Layout.fillWidth: true; Layout.bottomMargin: 14; spacing: 10
            Repeater {
                model: root.extras.length
                Tick { required property int index; readonly property var it: root.extras[index]; text: it.title; detail: it.detail; standing: it.there() ? "Set up" : ""; checked: root.uses.includes(it.id); onClicked: root.tick(it.id, checked) }
            }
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

        Loader { id: attempt; active: root.trying; visible: active; Layout.fillWidth: true; Layout.bottomMargin: 14; sourceComponent: Try { how: root.trying ? root.step : "talk"; untidy: root.untidy; onAnswered: page.bring() } }
        Loader { id: lesson; active: root.step === "words"; visible: active; Layout.fillWidth: true; Layout.bottomMargin: 14; sourceComponent: SayWords { before: early; onAnswered: page.bring() } }
        Loader { active: root.step === "style"; visible: active; Layout.fillWidth: true; Layout.bottomMargin: 14; sourceComponent: StyleChoice { spoken: true; later: root.untidy ? "The part that tidies up is still on its way. Until it's here, all three come out the same." : "" } }
        Loader { id: extra; active: root.chosen.includes(root.step); visible: active; Layout.fillWidth: true; Layout.bottomMargin: 14; source: active ? root.step + ".qml" : "" }
        Loader { id: keeping; active: root.step === "kept"; visible: active; Layout.fillWidth: true; Layout.bottomMargin: 14; sourceComponent: Keeping { last: true } }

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
            Detail {
                readonly property var it: hub.notesModels.find(m => hub.jobs[m.id] && !hub.jobs[m.id].error) ?? null
                visible: it !== null; font.pixelSize: 13; text: it ? "The model for notes is still on its way, " + Math.floor((hub.jobs[it.id] ?? { progress: 0 }).progress * 100) + "%. It goes on when this window is closed." : ""
            }
            ColumnLayout {
                visible: hub.tries.places.length > 0; spacing: 10
                Strong { text: "Try it now in a program that is open" }
                Flow {
                    Layout.fillWidth: true; spacing: 10
                    Repeater { model: hub.tries.places; Btn { required property var modelData; text: modelData.label; onClicked: { const w = root.Window.window; hub.tries.go(modelData.id); root.finish(); w.close() } } }
                }
            }
        }
        Item { id: tail; property real tall: 0; Layout.fillWidth: true; implicitHeight: tall }  // room to scroll in, see settle()
    }

    // How far they are, by name. It stands in the strip with the window's buttons, so that it takes no room from the page.
    Row {
        id: line
        readonly property int now: root.parts.indexOf(root.part(root.step))
        visible: root.whole && !root.hello; x: (parent.width - Math.min(parent.width - 80, 780)) / 2; y: -29; spacing: 20
        Accessible.role: Accessible.StaticText; Accessible.name: root.where
        Repeater {
            model: root.parts
            Item {
                id: one
                required property string modelData
                required property int index
                implicitWidth: said.width; implicitHeight: 24
                Row {
                    id: said
                    spacing: 5
                    Icon { visible: one.index < line.now; anchors.verticalCenter: parent.verticalCenter; name: "check"; size: 12; stroke: 2.6; color: Theme.soft }
                    Text { text: root.named(one.modelData, one.index, line.now); Accessible.ignored: true; font.family: Theme.sans; font.pixelSize: 13; font.weight: one.index === line.now ? Font.Bold : Font.Medium; color: one.index === line.now ? Theme.ink : one.index < line.now ? Theme.soft : Theme.faint }
                }
                Rectangle { visible: one.index === line.now; y: 20; width: parent.width; height: 2; radius: 1; color: Theme.ink }
            }
        }
    }

    Item {
        id: foot
        anchors { left: parent.left; right: parent.right; bottom: parent.bottom } height: visible ? 66 : 0
        visible: !root.hello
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
            Row {  // how far they are, where there's no line at the top
                visible: !root.whole && !root.busy && !root.settling; spacing: 6; Layout.rightMargin: 8
                Accessible.role: Accessible.StaticText; Accessible.name: "Step " + (root.at + 1) + " of " + root.steps.length
                Repeater { model: root.steps.length; Rectangle { required property int index; width: 6; height: 6; radius: 3; color: index === root.at ? Theme.ink : Theme.line } }
            }
            Btn { visible: (root.ready || root.again) && root.step !== "end"; text: "Skip the rest"; onClicked: { root.skipped = true; root.turn(root.steps.length - 1) } }
            Btn {
                id: next
                readonly property var own: root.step === "words" ? lesson.item : null
                readonly property bool waits: root.trying && ["recording", "processing"].includes(engine.state)  // or the words would land on the next page
                enabled: (root.ready || root.again || root.step !== "check" && !root.trying) && !waits && !root.settling && !(keeping.item && keeping.item.asks)  // that question is for a yes or a no
                primary: own ? own.said : extra.item ? extra.item.settled : root.step === "check" ? check.done : root.trying ? attempt.item !== null && attempt.item.done : true
                text: root.step === "end" ? (root.again ? "Done" : "Start using LibreWispr") : own && !own.said && own.typed ? "Add them without saying them" : "Next"
                onClicked: {
                    if (root.step === "end") return root.finish()
                    if (own && own.typed && !own.said) hub.teach.save()
                    if (root.step === "check") root.wordsFirst = root.untidy
                    root.turn(root.at + 1)
                }
            }
        }
    }
}
