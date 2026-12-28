# Privacy

LibreWispr has no account, no analytics and no server of its own. What leaves your computer depends only on the models you choose, on whether you use [sync](#sync), and on whether you let it [look for new versions](#new-versions).

| You choose | What is sent, and where |
| --- | --- |
| Built-in speech and clean-up models | Nothing |
| Ollama or LM Studio | Nothing |
| Your own server | Audio or text, to that address only |
| An API key (OpenAI, Groq, Anthropic, OpenRouter) | Speech: your audio. Clean-up: the transcript, the kind of app you're typing in (such as "an email"), and up to 40 words from your dictionary |

The built-in models, and the engine for clean-up, are downloaded once, from Hugging Face and GitHub. If such a download is cut off, LibreWispr goes on with it at the next start, until it's complete or you stop it.

LibreWispr's own window fetches nothing from the internet. If written notes or a title contain a link to a picture, for example because it was on a slide that somebody shared, the picture isn't loaded.

**On your computer** LibreWispr keeps your settings (with any API keys) and one database with your history, recordings, [drafts](recordings.md#drafts), dictionary and snippets. Drafts are never sent to your other devices, and agents never get them.
The number of words on Home, and [the page behind it](history.md#your-numbers), are worked out from this history each time you look. They aren't stored, and with the history off, nothing is counted.
If that database was ever damaged, the old file is kept beside the new one until you delete your history.
With **Learn overnight** on, that database also holds the replacements learned from your corrections, and with each dictation the clean-up model may see how you corrected three earlier ones. That only happens with a model on this computer or in your home network, never with an API key. Both can be read only by your user account. They aren't encrypted, so use disk encryption if others can get at the computer. API
keys can be kept elsewhere: enter `$VARIABLE` or `!command` instead of the key.

**What learning keeps.** To [learn your words](learning.md), LibreWispr notes in the same database which unusual words you have said, and how often. After three times such a word goes into your dictionary. For each word in the dictionary it also keeps how often you use it, which everyday words you say near it, and
what it was heard as when it was misheard. If you've said no to a word, that is kept as well, so that you aren't asked again.

- **With the history off,** none of this is written down. LibreWispr only counts how often the words that are in your dictionary were used, and picks up no new ones. What you add or correct yourself still goes into the dictionary. Switching the history off also deletes what was noted until then.
- **When you delete a dictation or a recording,** or it's deleted because of its age, the words noted from it go too. Deleting the whole history deletes all of them.
- **What is in your dictionary stays** until you delete it there. A word that you've deleted there is remembered in a list of its own, so that it isn't learned again. **Settings > Writing > Forget what you've learned** empties that list too, and leaves only the words that you've added yourself.

If you drag the pill to another place, the settings also keep where that is on each screen. In place of the screen's name there is a short code, which is made from its model and serial number and tells neither.

| | Settings | Database |
| --- | --- | --- |
| Linux | `~/.config/librewispr` | `~/.local/share/librewispr` |
| macOS | `~/Library/Application Support/LibreWispr` | the same folder |
| Windows | `%APPDATA%\LibreWispr` | `%LOCALAPPDATA%\LibreWispr` |

If you've used it when it was still called Sotto, these folders are called `sotto` or `Sotto`. Sound that is kept and the models are in the folder of the database. They stay when you [remove LibreWispr](install.md#removing-librewispr), unless you delete them too.

**Coding agents.** The first run and **Settings > General > Set up more** look at which of the agents that LibreWispr knows are installed, and once you've ticked coding agents there, at their versions and their settings files, to say what would change. Nothing is written before you press **Connect**. If you add LibreWispr to an agent, that agent can read your dictations and recordings and passes what it reads to its own model. Nothing is shared until you add one. An agent connected with `librewispr connect`
also tells LibreWispr which folder it works in, so that names from the project are spelled right. That stays in memory. Its questions come to LibreWispr on your computer, and only your answer goes back. LibreWispr never reads an agent's
screen. To see when you've answered in the terminal, it looks for the result in the session's log. What LibreWispr is doing (ready, listening or tidying up), whether it may follow your chats, and nothing about what you say, is in one small file in its cache folder,
for the mark in your terminal. See [terminals and agents](agents.md).

**Your chats with Claude Code.** LibreWispr doesn't read them, unless you switch on **Settings > Memory > Find things in my chats with Claude Code**. Then its plugin there hands over what you write and paste, and what Claude answers. What commands print is left out, and so are the files that Claude reads, though Claude's answers can quote from both.

- **It stays on this computer,** in a file of its own, `chats.db`, next to the database, together with an index of the words and a few numbers for what each piece is about. It is never sent to a server, not even one of your own, doesn't take part in sync, and no agent can ask for it.
- **For 30 days,** or as long as you keep your history if that is shorter. **Forget my chats**, in the same place, deletes all of it at once and overwrites the words. If you switch it off, LibreWispr asks whether what is there should go too.
- **Keys and passwords are hidden before anything is stored.** LibreWispr knows them by their form and by what stands next to them. It can't know them all. In our tests, with made-up ones that it had never seen, it hid 98 of 100 that were pasted, but only two of three that somebody had put in their own words, such as "just type bluebird there".
  So the file can hold a password. Other people who use this computer can't read it, but programs that you start can.

**The project in your terminal.** While you dictate into a terminal or an editor, LibreWispr looks at which folder is open there. It reads the names of the files, and the names of functions and classes in files that were changed recently, so that they are spelled right and
files can be [tagged by voice](agents.md#dictate-into-a-terminal). For tagging, only the names of files and folders are looked at, never what is in them. All of it stays in memory, on this computer. Settings has a switch for it.

**Asking what you've said.** For this, LibreWispr keeps an index of the words in your history and recordings, in the same database. Searching it happens on your computer. To write an answer, your question and up to ten passages at a time go to the general model you
use: the one on this computer, your own server, or the service whose API key you entered. LibreWispr says which, next to every answer and in Settings, and there's a switch to do without. Three more switches keep dictations, recordings or work with agents out of the index.
What you delete can be got back for six seconds, in case it was a slip. After that, or when you close the window, it's gone from the index and overwritten in the file. Questions aren't stored. An agent that asks gets an answer and the passages behind it. See [Ask what you've said](memory.md).

**Text that you mark.** When you [edit by voice](editing.md) or [rewrite](editing.md#rewrites) something, LibreWispr reads the text that is marked in the app in front. It goes to the general model that you use, together with the instruction: the one on this computer, your own server, or the service whose API key you entered.
If you've typed or clicked before the new text is there, and when you want another version, LibreWispr reads once more what is marked, to be sure that it replaces the right text. The old text stays in memory for the card with **What changed** and **Undo**, until the next text is typed. The history keeps the name of the rewrite or your instruction, and the new text, but not the old one.
While the list of rewrites is open, the microphone is too, so that you can say a name. If you do, or if somebody else talks at that moment, it's recognized like a dictation and compared with the names in the list. It isn't kept.

**The keyboard.** To notice your dictation key, LibreWispr gets told about every key press, as any app with a global shortcut does. It checks whether
the key is the dictation key, Space, Escape, one of the letters that do something together with the dictation key, or, after the one for rewriting, a digit or an arrow, and otherwise notes only that *something* was pressed. Which key it was is never
stored, logged or sent. The code is in [`sotto/desktop`](../sotto/desktop).
If you choose a [mouse button](install.md#a-mouse-button) for dictating, LibreWispr gets told about the buttons of the mouse as well, and on Windows also about its movements. It checks whether it is that button, and keeps nothing of the rest.
There is one case in which it follows what you type: when you delete and retype something right after a dictation, it does the same on a copy of the text it has just typed, in memory, to see which word you put right and offer it for your
dictionary. It begins only with a key that moves in that text or deletes, and ends with the first key that means anything else, with Enter, with a click, or once you've typed five words in a row. On Linux with X11 it also sees which word of that text you highlight with the mouse. The code is in [`sotto/retouch.py`](../sotto/retouch.py), and
**Settings > Writing > Notice words I put right** switches it off.

**Sound.** While you talk, a copy of the sound is kept next to the database, and deleted the moment it has become text. If a dictation fails, or the computer
stops halfway, that copy stays so you can try again from the history, until you do or delete it. With history off, dictations are never written to disk. Long recordings are saved piece by piece and each piece is deleted once it's text, unless you choose to keep them. While a file of yours is being transcribed, LibreWispr remembers where the file is and how far it has got, so that it can go on after a restart.

**The sound of dictations, if you want it.** With **Settings > Privacy > Keep the sound of dictations**, which is off unless you turn it on, you can [hear in the history](history.md#hear-it-again) what you said. Each dictation is then a small file in the folder `said` next to the database, which only your user account can read. It isn't
encrypted, like the database itself. It's deleted together with the dictation, and at the latest after the time that you chose: 1, 7 or 30 days. LibreWispr looks for that once an hour while it runs, and when it starts. If you choose a shorter time, or none, what is older is deleted at once. The sound never syncs, no agent gets it, and it isn't in a report.
It leaves your computer only if you have a dictation recognized again, and only if speech is recognized on a server or through an API key, as with the dictation itself.
Keep in mind that a microphone also hears others in the room. Nothing is kept with the history off. A browser window that says in its title that it's private ("Private Browsing", "Incognito", "InPrivate") is left out too. Not every browser says it there, and then LibreWispr can't know. The code is in [`sotto/replay.py`](../sotto/replay.py).

**The microphone** is opened when you press the dictation key. It stays open for two minutes after a dictation on GNU/Linux, and for half a minute on macOS and Windows, so that the next one starts at once and its first word is complete. Your system shows it as in use during that time. In between, LibreWispr keeps only the last second of sound in memory, overwrites it all the time, and uses a fifth of a second of it when you press the key again. It isn't saved, recognized or sent. To close the microphone after every dictation, turn off **Keep the microphone ready** in Settings. With Bluetooth headphones it is always closed at once.

If nothing comes from the microphone, LibreWispr asks the system why: whether it's allowed, whether there is one, whether it's muted, and on GNU/Linux and macOS whether the laptop is closed. It doesn't do that as long as the microphone works.

**What can be in the way.** On a Mac, LibreWispr looks every two seconds whether macOS still gives it the dictation key, and, if that is an F-key, whether another program keeps the keyboard to itself. If so, it looks whether Terminal, iTerm2 or Ghostty is in front, to say where it can be switched off.
On Windows, if nothing took the words after a paste, it asks whether the program in front runs as administrator. If a language is set, it checks by the little words of a dictation, such as "the" and "und", whether that was the one you spoke. All of this stays in memory, on this computer.

**The programs that run.** During the first run, LibreWispr looks at the names of the running programs to see whether Wispr Flow is one of them, and asks you to quit it. On the last page of the first run, and of **Settings > General > Practise**, it looks once at which programs have a window, and offers up to four in which
people write, so that you can go on there. It only asks what the programs are called, not what is written on their windows. Neither list is kept.

**The first tries.** While you check the key and the microphone in the first run, what you say is neither transcribed nor kept. The three tries after that are ordinary dictations and stand in your history. How fast you talked is worked out on this computer for the last page, and forgotten when you leave it.

**Your own words, said once.** In the first run, or on the Dictionary page, you can say your name and a few words. LibreWispr compares what the speech model wrote with what you typed, and keeps only that: the word, and what was heard for it. The sound is deleted
as soon as it has become text, and doesn't go into your history. The name is suggested from the account on your computer, and isn't kept unless you go on with it.

**The text at the cursor.** On macOS and Windows, LibreWispr looks at up to 200 characters before the cursor and 80 after it when you let go of the dictation key, so that the words fit into a sentence that is there already. This happens in memory, on this computer. The text isn't saved, and it isn't sent
to anybody, not even to a clean-up server that you have set up. It looks once more when you mark a word soon after a dictation, to see whether it's one of the words it typed there. If you then type the right one, it can offer that for the dictionary. Password fields are left out, and so are terminals and browsers. To turn it off, use **Settings > Writing > Fit my words into the text**. The code is in `around()` in [`sotto/desktop`](../sotto/desktop).

**The text it typed.** When you [correct the last dictation](editing.md#correct-the-last-dictation), LibreWispr highlights its own words again, compares them with what it typed, and replaces them. It reads nothing else there: if the last character isn't its own, it stops.

**Other windows.** LibreWispr looks at another window only while you take notes of it or keep its slides, and only at that one. A gold outline is around it for that time, on every system, and the pill shows that notes are being taken, also while you're on another workspace. Before each picture, LibreWispr reads the window's title. If that is no longer the page you chose, but your mail in another tab for example, it takes no picture, and the title isn't kept. To tell the next video from another tab, it also asks the system for how many seconds nobody has used the mouse or the keyboard, but not what was pressed, and looks for a break in the sound. In a call, pictures are only kept of what is shown there, such as slides, documents and programs, and not of the people in it. Whether a picture comes from a camera is worked out on your computer from its colours, edges and movement, without recognising anybody. That can be wrong now and then. You can [delete all pictures of a recording](recordings.md#which-pictures) at once. Pictures of slides are kept with the recording and
go only to the model that writes your notes. Nothing starts by itself. If you turn on the offer for calls, LibreWispr checks the titles of your windows every few seconds for a call; it doesn't keep them or look inside. If one looks like a call, it also asks whether another program is using the microphone.

**Who uses the microphone.** To tell a call from a lecture, LibreWispr asks the system whether another program is using a microphone: when you start notes of a window, every few seconds while they run, and when the offer for calls is on and a title looks like a call. It learns only whether one does, and keeps nothing of that. If your notes began as those of a lecture, it takes in your voice only after you've clicked **Yes**.
When you dictate into a chat or an email, unusual names in the title of that window are used to spell them right in this one dictation. They are neither kept nor sent, see [names in the title of a chat](learning.md#names-in-the-title-of-a-chat).

**Voices.** To [tell speakers apart](recordings.md#who-said-what) in a recording, LibreWispr compares the voices in it with each other, on this computer. What it needs for that stays in memory while the recording runs, and is gone afterwards.
It never stores a voice print and never recognises anyone from one recording to the next: that would be biometric data about people who didn't ask for it. What is kept is only the text, "Speaker 1", and the names you type in. They belong to that recording and are deleted with it. If you sync recordings, they go along to your other devices, encrypted like everything else.

**The clipboard.** LibreWispr pastes your text through the clipboard, then puts back what you had there. The entry is marked so that clipboard
managers skip it. In its own window, LibreWispr puts the words into the box directly, without the clipboard. A [formatted snippet](snippets.md) also goes there as HTML, for programs that can show it. In the box for a snippet, the button for a link looks whether an address is on the clipboard when you press it, and what you paste there keeps its formatting. Nothing of that is stored unless you save the snippet.

If you turn on **Paste a new screenshot before my words**, a picture that you have just copied is pasted before your words when you dictate to a coding agent in a terminal. It goes nowhere else, nothing is sent until you press Enter, and it happens only once for each picture. For as long as a new picture is on the clipboard, LibreWispr notices when you press Ctrl+V, so that it doesn't paste the picture a second time. This is off unless you turn it on.

**Reporting a problem.** While LibreWispr runs, it keeps the last 300 things it did in memory: that the dictation key went down or up, that it listened or typed, how long each step took, how many words it was, and what went wrong. It keeps no words, no names, no titles, and nothing about
what else you type. None of it is written to disk, and it is gone when you quit. **Settings > Report a problem** shows it to you, together with the kind of computer you have, the models, the settings you've changed, and what is in the way at that moment, such as a muted microphone. Of a setting that can contain something personal, such as a
folder, a server or a microphone, it only says that it is set. LibreWispr sends none of this. If you press **Open GitHub**, the browser opens a form there. Its address contains what you wrote about the problem and the first lines about your version, system and models, and you paste the rest yourself. The code is in
[`sotto/report.py`](../sotto/report.py).

## New versions

In the first run, **Tell me about new versions** is a switch that is on, and nothing is asked before you've gone past it. If you had LibreWispr before there was this switch, it asks you once, and until you say yes, it doesn't look.
Then it asks GitHub once a day which version is the newest, at
[this address](https://api.github.com/repos/librewispr-org/librewispr-app/releases/latest). The question contains the name "LibreWispr", and neither your version nor anything about you or your computer. GitHub sees your internet address, as every website does.
Without internet, nothing happens. You can change your answer under **Settings > General > Look for a new version once a day**.

If there is a new version, the pill says so once, and Home shows what is new. Nothing is downloaded until you click **Update now**. Then LibreWispr fetches three files of that release from GitHub: the one for your system, the list of
checksums, and its signature. From the names of these files GitHub can tell which system you use, as with a download in the browser. Nothing else is sent. The files are kept in LibreWispr's cache folder until the update is done, and then deleted.
The code is in [`sotto/updates.py`](../sotto/updates.py). [How an update is checked](install.md#new-versions)

## Sync

Sync is off until you set it up, with a server that you or someone you know runs. Then this is true:

- **Your devices lock everything before it's sent**, each word, snippet and dictation by itself. Only your devices have the key. It's made on your first device and never goes to the server.
- **What is sent:** your dictionary and what LibreWispr learned, snippets, styles and your wishes for them, and the names of your devices. History, and the text and notes of recordings, only if you switch them on. Sound, pictures of slides, API keys and other settings are
  never sent.
- **What the server can see:** that an account exists, how many devices it has, when each one syncs and from which network address, how many things are stored, when they change, and their size, rounded up. The server program doesn't write down addresses or times, but whoever runs it could.
- **On each device** the keys are in `sync.json`, next to the database, readable only by your user account and not encrypted, like the database itself. The recovery phrase is shown once and not stored.
- **Deleting** something deletes it on all your devices and on the server. A backup of the server keeps the sealed copy until the backup is thrown away.

This is new and hasn't been independently audited. [How it works, and what it doesn't protect](sync-protocol.md)
