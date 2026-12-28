import QtQuick
import QtQuick.Layouts
import QtQuick.Window
import Sotto

Page {
    id: page
    readonly property var s: hub.settings
    unsaved: sync.unsaved ? "what you typed under Devices" : ""
    readonly property string rewriting: s.rewrite_key || "-"  // the letter that the Rewrites page has
    function back() { return keeping.back() }
    Component.onCompleted: { hub.findMicrophones(); asking.findVoice() }

    // One group at a time. The window remembers which, because this page goes as soon as another one is opened.
    readonly property var groups: [general, keys, microphone, writing, memory, privacy, synced]
    readonly property string group: Window.window ? Window.window.settingsGroup : ""
    onGroupChanged: { contentY = 0; keeping.keep = -1 }  // a question that can't be seen any more is no question
    function look() { show("Devices") }  // that is where something may be left that isn't saved
    function show(name) {  // a group, or a setting by its title
        const has = c => c.title === name || Array.from(c.children).some(has), to = groups.find(g => g.name.toLowerCase() === name.toLowerCase() || has(g))
        if (to) Window.window.settingsGroup = to.name
    }
    component Group: ColumnLayout {
        property string name
        readonly property Item end: Array.from(children).filter(c => c.visible && c.title).pop() ?? null
        onEndChanged: if (end) Array.from(children).forEach(c => { if (c.title) c.last = c === end })  // no line below that one
        visible: page.group === name; Layout.fillWidth: true; spacing: 0
    }
    component Letter: Dropdown { property var taken; width: 120; model: "ABCDEFGHIJKLMNOPQRSTUVWXYZ".split("").map(l => ({ value: l.toLowerCase(), label: l })).filter(l => !taken.includes(l.value)) }  // two things can't share a letter
    // Whoever chooses a particular one can say which comes next. It ends with the system's default, because that is always there.
    component Mic: SettingRow {
        id: mic
        required property int at
        readonly property var before: hub.micOrder.slice(0, at)
        readonly property var others: at ? hub.mics.filter(m => !before.includes(m.value)) : hub.mics
        visible: !at || before.length === at && others.length > 1
        Dropdown { model: mic.others; value: hub.micOrder[mic.at] || ""; onPicked: v => hub.placeMic(mic.at, v) }
    }

    RowLayout {
        Layout.fillWidth: true
        Text { text: "Settings"; Layout.fillWidth: true; font.family: Theme.serif; font.pixelSize: 40; color: Theme.ink }
        Btn { text: "Report a problem"; onClicked: page.Window.window.report() }
    }
    Tabs { Layout.fillWidth: true; Layout.topMargin: 18; Layout.bottomMargin: 10; options: page.groups.map(g => ({ value: g.name, label: g.name })); value: page.group; onPicked: v => page.show(v) }
    Group {
        id: general; name: "General"
        SettingRow { title: "Set up more"; detail: "Notes of calls, coding agents, rewriting, your writing style and what is kept, one question at a time. It shows what is set up already, and changes nothing by itself."; Btn { text: "Open"; onClicked: page.Window.window.setUp() } }
        SettingRow { title: "Practise"; detail: "Holding the key, two taps for hands-free, and just talking: three short tries in this window."; Btn { text: "Start"; enabled: hub.server.ok; onClicked: page.Window.window.practise() } }
        SettingRow { title: "Appearance"; Segments { value: page.s.theme; options: [{ value: "system", label: "Match my system" }, { value: "light", label: "Light" }, { value: "dark", label: "Dark" }]; onPicked: v => hub.set("theme", v) } }
        SettingRow { title: "Sound"; detail: "When recording starts and stops. Choose one to hear it."; Dropdown { width: 200; model: hub.sounds; value: page.s.sound; onPicked: v => { hub.set("sound", v); hub.hear(v) } } }
        SettingRow { title: "Always show the pill"; detail: engine.hiddenUntil ? "Hidden until " + engine.hiddenUntil + ", except while you dictate." : "Off keeps it out of sight until you dictate. " + (engine.hideLabel ? engine.hideLabel + " does the same. " : "") + "You can drag the pill to another place."; Toggle { checked: page.s.idle_pill && !engine.hiddenUntil; onClicked: hub.set("idle_pill", checked) } }
        SettingRow { visible: Object.keys(page.s.pill_at).length > 0; title: "Where the pill is"; detail: "It stays where you've dragged it, on each screen."; Btn { text: "Back to its usual place"; onClicked: hub.bringPillBack() } }
        SettingRow { id: cards; visible: hub.hasAgents(); title: "Show what agents ask as a card"; detail: "At the pill, when a connected agent has a question or needs your permission. Off leaves that to the agent's own terminal."; Toggle { checked: page.s.agent_cards; onClicked: hub.set("agent_cards", checked) } }
        SettingRow { title: "Start when I log in"; Toggle { checked: page.s.autostart; onClicked: hub.set("autostart", checked) } }
        SettingRow { title: "Look for a new version once a day"; detail: "Asks GitHub which version is the newest, and shows it on Home. Nothing is installed without your click."; Toggle { checked: page.s.updates === "yes"; onClicked: hub.set("updates", checked ? "yes" : "no") } }
    }
    Group {
        id: keys; name: "Keys"
        SettingRow { title: "Dictation key"; detail: "Hold to talk, double-tap for hands-free. With Space it starts a long recording, and with Shift it edits the text you've selected."; Dropdown { model: hub.hotkeys; value: page.s.hotkey; onPicked: v => hub.set("hotkey", v) } }
        SettingRow { visible: hub.buttons.length > 0; title: "Mouse button"; detail: "Does the same as the dictation key: hold it and talk, or press it twice for hands-free. The app in front no longer gets it."; Dropdown { width: 200; model: hub.buttons; value: page.s.mouse; onPicked: v => hub.set("mouse", v) } }
        SettingRow { visible: engine.lastLabel !== ""; title: "Key for correcting the last dictation"; detail: "Hold the dictation key and press this one. What you said last opens on a small card: put a word right, press Enter, and LibreWispr remembers it." + (engine.typedInstead[page.s.fix_key] || ""); Letter { taken: [page.s.notes_key, page.s.ask_key, page.s.hide_key, page.rewriting]; value: page.s.fix_key; onPicked: v => hub.set("fix_key", v) } }
        SettingRow { visible: capture.canSee; title: "Key for taking notes"; detail: "Hold the dictation key and press this one to take notes of the window in front, with Shift to choose one. The same again to stop." + (engine.typedInstead[page.s.notes_key] || ""); Letter { taken: [page.s.fix_key, page.s.ask_key, page.s.hide_key, page.rewriting]; value: page.s.notes_key; onPicked: v => hub.set("notes_key", v) } }
        SettingRow { visible: engine.lastLabel !== ""; title: "Key for hiding the pill"; detail: "Hold the dictation key and press this one, and the pill drops out of sight. The same again, or one tap on the dictation key, gets it back." + (engine.typedInstead[page.s.hide_key] || ""); Letter { taken: [page.s.fix_key, page.s.notes_key, page.s.ask_key, page.rewriting]; value: page.s.hide_key; onPicked: v => hub.set("hide_key", v) } }
        SettingRow { visible: engine.lastLabel !== ""; title: "Paste the last dictation again"; detail: engine.lastLabel + ", in any app. If the last dictation failed or was cancelled, LibreWispr brings it back first."; Toggle { checked: page.s.paste_key; onClicked: hub.set("paste_key", checked) } }
    }
    Group {
        id: microphone; name: "Microphone"
        Mic { at: 0; title: "Microphone" }
        Mic { at: 1; title: "When that isn't connected" }
        Mic { at: 2; title: "And when that isn't either" }
        SettingRow { visible: engine.keepsMicrophone; title: "Keep the microphone ready"; detail: "It stays open for " + engine.keptFor + " after a dictation, so that the next one starts at once and no first word is cut off. Your system shows it as in use. What it hears in between isn't saved and goes nowhere."; Toggle { checked: page.s.mic_ready; onClicked: hub.set("mic_ready", checked) } }
        SettingRow {
            visible: hub.hearsLanguage; title: "Language"; detail: "If you speak more than one, leave it at \"Detect it\": each sentence is written in the language that you say it in. If it's always the same one, choosing it helps with single words." + (page.s.stt_source === "builtin" ? "" : " Not every server goes by it.")
            Dropdown { model: [["", "Detect it"], ["en", "English"], ["ar", "Arabic"], ["zh", "Chinese"], ["nl", "Dutch"], ["fr", "French"], ["de", "German"], ["el", "Greek"], ["it", "Italian"], ["ja", "Japanese"], ["ko", "Korean"], ["pl", "Polish"], ["pt", "Portuguese"], ["es", "Spanish"], ["vi", "Vietnamese"]].map(l => ({ value: l[0], label: l[1] })); value: page.s.language; onPicked: v => hub.set("language", v) }
        }
        SettingRow { title: "Mute other sounds while I dictate"; detail: "Music and videos are silent until you've finished. Calls are never muted."; Toggle { checked: page.s.hush; onClicked: hub.set("hush", checked) } }
    }
    Group {
        id: writing; name: "Writing"
        SettingRow { title: "Say \"press enter\" to send"; detail: "At the end of a dictation, it presses Enter instead of typing the words."; Toggle { checked: page.s.press_enter; onClicked: hub.set("press_enter", checked) } }
        SettingRow { visible: engine.looksAround; title: "Fit my words into the text"; detail: "In the middle of a sentence they get no capital and no full stop. For that, LibreWispr looks at the text around the cursor when you let go of the key. It isn't saved or sent."; Toggle { checked: page.s.fit; onClicked: hub.set("fit", checked) } }
        SettingRow { visible: engine.handsPictures; title: "Paste a new screenshot before my words"; detail: "When you've just copied a picture and talk to a coding agent in a terminal. Otherwise the picture stays on the clipboard, and you paste it yourself."; Toggle { checked: page.s.picture_along; onClicked: hub.set("picture_along", checked) } }
        SettingRow { title: "Type long recordings too"; detail: "When one ends, its text goes into the window you started it in, if that's still in front. Always saved to Recordings as well."; Toggle { checked: page.s.paste_long; onClicked: hub.set("paste_long", checked) } }
        SettingRow { title: "Know my project's names"; detail: "In a terminal, file and function names come out the way the open project spells them. Names stay on this computer."; Toggle { checked: page.s.project_names; onClicked: hub.set("project_names", checked) } }
        SettingRow { title: "Know the names of common tools"; detail: "In terminals, editors and AI chats, \"cube control\" becomes kubectl and \"git hub\" becomes GitHub. In English."; Toggle { checked: page.s.tool_names; onClicked: hub.set("tool_names", checked) } }
        SettingRow { title: "Learn the words I use"; detail: "From finished dictations and your corrections in the history."; Toggle { checked: page.s.learn; onClicked: hub.set("learn", checked) } }
        SettingRow { title: "Notice words I put right"; detail: "When you delete and retype a word just after a dictation, LibreWispr offers it for your dictionary. It follows the keys only while you change that text, keeps nothing without asking, and never looks at anything else you type."; opacity: page.s.learn ? 1 : 0.4; Toggle { checked: page.s.notice_fixes && page.s.learn; onClicked: hub.set("notice_fixes", checked) } }
        SettingRow { title: "Learn overnight"; detail: "While the computer is plugged in and nobody uses it, LibreWispr goes over your corrections and learns how you like things written. New things are only kept if they help. Needs your history. Early version."; Toggle { checked: page.s.overnight; onClicked: hub.set("overnight", checked) } }
        SettingRow {
            title: "Forget what you've learned"; detail: "Keeps only the dictionary words you added yourself."
            SureBtn { danger: true; what: "Forget"; ask: "Really forget"; onConfirmed: hub.forgetLearned() }
        }
    }
    Group {
        id: memory; name: "Memory"
        SettingRow {
            title: "Ask about what you've said"; detail: (engine.askLabel ? "Hold " + engine.askLabel.split(" + ").slice(0, -1).join(" + ") + " for a moment and tap " + engine.askLabel.split(" + ").pop() + ", ask, and let go. " : "") + "Or type a question into the search box on Home. " + asking.searched + (engine.typedInstead[page.s.ask_key] || "")
            Dropdown { width: 200; model: [{ value: "?", label: "With the ? key" }, { value: "m", label: "With M" }, { value: "a", label: "With A" }, { value: "", label: "No key" }].filter(k => ![page.s.notes_key, page.s.fix_key, page.s.hide_key, page.rewriting].includes(k.value)); value: page.s.ask_key; onPicked: v => hub.set("ask_key", v) }
        }
        SettingRow { title: "Search my dictations"; detail: "What is off isn't in the index at all. Your history stays as it is."; Toggle { checked: page.s.memory_dictations; onClicked: hub.set("memory_dictations", checked) } }
        SettingRow { title: "Search my recordings"; detail: "Transcripts, slides and written notes."; Toggle { checked: page.s.memory_recordings; onClicked: hub.set("memory_recordings", checked) } }
        SettingRow { title: "Search my work with agents"; detail: "What you've said to coding agents and in terminals."; Toggle { checked: page.s.memory_agents; onClicked: hub.set("memory_agents", checked) } }
        Connections { target: asking; function onForgot(done) { hub.toast(done ? "Your chats are forgotten" : "That didn't work. Try again in a moment") } }
        SettingRow {
            id: chats
            property bool leaves  // it was switched off, and what is there may go too
            readonly property string lack: hub.chatsLack
            visible: hub.hasAgents() || hub.knowsAgents || page.s.chats; title: "Find things in my chats with Claude Code"; opacity: page.s.history ? 1 : 0.4
            detail: "Ask \"where was the log I pasted?\" in front of a chat, and the terminal goes there. For that, LibreWispr keeps what you write and paste there and what Claude answers, but not what commands print. After " + (page.s.keep_days > 0 && page.s.keep_days < 30 ? page.s.keep_days + (page.s.keep_days === 1 ? " day" : " days") : "30 days") + " it's deleted. Keys and passwords are hidden as far as they can be told." + (page.s.history ? "" : " It needs \"Save what I dictate\", under Privacy.")
            Toggle { enabled: page.s.history && (chats.lack !== "gone" || page.s.chats); checked: page.s.chats && page.s.history; onClicked: { hub.set("chats", checked); chats.leaves = !checked && asking.keepsChats() } }
        }
        SettingRow {
            id: claude
            readonly property var plugs: hub.plugs
            readonly property var it: plugs.agents.find(a => a.id === "claude") ?? ({ changes: [], trouble: "", early: "" })
            readonly property var said: pressed ? plugs.said.claude ?? null : null
            readonly property bool can: !it.early && it.changes.length > 0 && chats.lack !== "" && chats.lack !== "gone"
            readonly property bool wants: visible && (chats.lack === "apart" || chats.lack === "old")
            property bool pressed
            onWantsChanged: if (wants) { pressed = false; hub.lookForPlugs() }  // only now, because each agent is asked for its version
            visible: chats.visible && (chats.lack !== "" || pressed)
            title: chats.lack === "" ? "Claude Code is connected" : chats.lack === "gone" ? "LibreWispr can't find Claude Code on this computer" : it.early ? "Claude Code is too old for this" : chats.lack === "old" ? "LibreWispr's plugin in Claude Code is too old for this" : "Claude Code isn't connected yet"
            detail: said ? said.text : chats.lack === "" ? "" : chats.lack === "gone" ? "This only works with Claude Code so far. If it is installed, type librewispr connect claude in a terminal."
                    : plugs.busy === "looking" ? "Looking what connecting would change" : it.early ? it.early + " Update it first." : !can ? (it.trouble || "Type librewispr connect claude in a terminal.")
                    : it.changes.join("\n") + "\n" + (chats.lack === "old" ? "What you've changed there yourself is replaced. Nothing happens before you press Connect."
                                                : "Nothing is changed before you press Connect, and under General, Set up more, you can disconnect it again. A connected agent can also read your dictations and recordings, and passes what it reads to its own model. Recordings that you hide from agents are left out.")
            Btn { visible: claude.can; primary: enabled; enabled: claude.plugs.busy === ""; text: claude.plugs.busy === "connecting" ? "Connecting" : "Connect"; onClicked: { claude.pressed = true; hub.connectAgents(["claude"]) } }
            Timer { running: chats.visible && chats.lack !== ""; interval: 2000; repeat: true; onTriggered: hub.lookAtChats() }
        }
        SettingRow {
            visible: chats.leaves && !page.s.chats; title: "Delete what is kept of them too?"; detail: "Otherwise it goes by itself, day by day. The chats in Claude Code stay as they are."
            Row {
                spacing: 8
                Btn { text: "Leave it"; onClicked: chats.leaves = false }
                Btn { danger: true; text: "Delete"; onClicked: { asking.forgetChats(); chats.leaves = false } }
            }
        }
        SettingRow {
            visible: chats.visible && page.s.chats && page.s.history; title: "Forget my chats"; detail: "Deletes all that LibreWispr keeps of them. The chats in Claude Code stay as they are."
            SureBtn { danger: true; what: "Forget"; ask: "Really forget"; onConfirmed: asking.forgetChats() }
        }
        SettingRow { title: "Write an answer"; detail: asking.canWrite ? asking.writer : answers.needs + " Without it, you see the passages themselves."; Toggle { visible: asking.canWrite; checked: page.s.memory_write; onClicked: hub.set("memory_write", checked) } BigModel { id: answers; visible: !asking.canWrite } }
        SettingRow { visible: asking.canSpeak; title: "Read answers aloud"; detail: "When you asked out loud. Uses the voice that came with your system."; Toggle { checked: page.s.read_aloud; onClicked: hub.set("read_aloud", checked) } }
    }
    Group {
        id: privacy; name: "Privacy"
        Keeping { id: keeping }
        SettingRow {
            title: "Delete history"; detail: "Removes every dictation. Long recordings stay."
            SureBtn { danger: true; what: "Delete history"; ask: "Really delete everything"; onConfirmed: hub.clearHistory() }
        }
    }
    Group {
        id: synced; name: "Devices"
        SyncSection { id: sync; Layout.topMargin: 14 }  // as far below the groups as the first row of the others
    }
    Text { Layout.topMargin: 26; text: "LibreWispr " + hub.version + ", free software under the GNU GPL"; font.family: Theme.sans; font.pixelSize: 13; color: Theme.faint }
}
