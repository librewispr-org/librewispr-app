# 0.10

LibreWispr types what you say, in any program, and the models for it run on your own computer. The most important changes since 0.9.3:

- **It works on a Mac.** Version 0.9.3 took the keyboard away from the program in front, so your words could go nowhere. Now that program keeps it.
- **The text is there sooner.** LibreWispr listens and tidies up while you are still talking, so a long dictation is ready as quickly as a short one. The first word is no longer cut off.
- **There is less to put right.** Change your mind in the middle of a sentence, and only what you meant is typed. If the clean-up swaps a word, changes a figure or loses a "not", LibreWispr notices.
- **Each dictation arrives once, in its own window,** also when the computer is busy. If a text can't be typed, it's copied, and LibreWispr says so.
- **Better notes of calls.** They have what you said, in every program and also without headphones. They end with the call, and take no pictures of your other tabs.
- **An easier first day.** LibreWispr picks the models that suit your computer, checks the key and the microphone with you, and lets you try the three ways to dictate.
- **It says what is in the way,** such as a muted microphone or a missing permission, and has a button that solves it.
- **Rewrite what you have marked.** Hold the dictation key and press R, and the text gets tidier, shorter, friendlier, or a clear prompt for a coding agent.
- **Snippets with bold words, links and lists,** such as your signature.
- **Drafts.** If there is no text box yet, dictate onto a page of LibreWispr's own.
- **New versions with one click.** If you want, LibreWispr looks for them once a day.

## Download

**[All files of the newest version](https://github.com/librewispr-org/librewispr-app/releases/latest)**

Windows and macOS show a warning when you open LibreWispr for the first time, because neither Microsoft nor Apple vouches for this project. The [guide](https://github.com/librewispr-org/librewispr-app/blob/main/docs/install.md) says how to go on, how to check your download, and how to install it from a terminal on macOS and GNU/Linux.

## If you come from 0.9.3

Install the new file over the old version. Your settings, history, words and models stay. Then look at these:

- **On a Mac, you have to allow LibreWispr once more.** Until you do, the dictation key does nothing, because macOS takes the new version for another app. LibreWispr's window names the list in **System Settings > Privacy & Security**. Select LibreWispr there, remove it with the minus button, and add it again with **+**. Switching it off and on isn't enough. [Step by step](https://github.com/librewispr-org/librewispr-app/blob/main/docs/install.md#macos)
- **If you sync with version 0.9, update all your devices.** The section about sync says why.
- **The microphone stays open for a moment after a dictation:** two minutes on GNU/Linux, half a minute on Windows and macOS. Your system shows it as in use for that long. The next dictation then has its first word. Nothing of it is kept, and a wireless microphone is closed at once. To switch this off, use **Settings > Microphone > Keep the microphone ready**.
- **A copied screenshot is no longer pasted before your words by itself.** It's still on the clipboard afterwards. If you liked it as it was, turn on **Settings > Writing > Paste a new screenshot before my words**.
- **With the history off, no word of a dictation is kept.** Until now, unusual words were noted all the same, and came into the dictionary after three times. What was noted is deleted at the first start. Your dictionary stays, so if your history is off, look through it once. [What learning keeps](https://github.com/librewispr-org/librewispr-app/blob/main/docs/privacy.md)
- **The number of words on Home may be lower.** It now counts only what is in your history, and no longer what you've deleted.

## The first day

- **The best models for your computer.** LibreWispr looks at the processor, the memory and the graphics chip, and picks the speech and clean-up models that suit them. Then it measures how long they take, and says so if another one would be clearly faster. While a large one is being downloaded, you can already dictate with a small one. [How it chooses](https://github.com/librewispr-org/librewispr-app/blob/main/docs/models.md)
- **The key, the microphone and three short tries.** You try both while the models are being downloaded, and choose others right there if they don't work. The tries are: hold the key and talk, tap it twice for hands-free, and just talk and let LibreWispr tidy up. All of it can be skipped. **Settings > General > Practise** has the tries for those who used LibreWispr before. [Step by step](https://github.com/librewispr-org/librewispr-app/blob/main/docs/install.md#the-first-minutes)
- **It asks what you want to use it for.** Tick notes of calls, coding agents or rewriting, and LibreWispr sets that up with you, one question at a time. If you only want to dictate, tick nothing. Everybody also chooses a writing style, from one sentence in three styles, and what is kept and for how long. If you've had LibreWispr for a while, **Settings > General > Set up more** has the same pages and leaves your settings as they are.
- **One more download is one, and not four.** Notes, rewriting and answers use the same model. Each page says so, and whether it is on its way.
- **The model for notes has to fit.** LibreWispr recommends the larger of the two only if there is room for it in the memory that is free, next to the models for dictating. It says before the download if the disk is too full.
- **Your name and your words.** Type a few words that you use often and say them once. LibreWispr then knows how it mishears them. The Dictionary page has this too.
- **More than one language.** Choose that in the list of languages, and each sentence is written in the language that you say it in. Until now, a few words in another language could come out half translated.
- **What is in the way** is named above the pill, once: a microphone that is muted, not allowed, under a closed lid or used by another program; a dictation key that macOS or another program holds back; a clean-up that isn't running; a language that isn't the one you speak. If you record a lecture and the microphone gives nothing, you know after ten seconds. [What to do](https://github.com/librewispr-org/librewispr-app/blob/main/docs/install.md#something-doesnt-work)
- **The settings are in seven groups:** general, keys, microphone, writing, memory, privacy and devices. None is gone, and the guides say which group each one is in.
- **Home shows one card at a time,** the most important one first, so that your own words are in view. Only a new version also stands below something that doesn't work, because it may repair it.
- **In a small window,** a long message, name or question no longer pushes the buttons out of sight.
- **Report a problem** in Settings puts together what is needed to find the cause, without your words, names, files or addresses. You read it and send it yourself. LibreWispr sends nothing.
- **New versions.** If you say yes, LibreWispr asks GitHub once a day which version is the newest. **Update now** installs it, and nothing is installed without that click. [What is sent](https://github.com/librewispr-org/librewispr-app/blob/main/docs/privacy.md#new-versions)
- **Removing LibreWispr.** On Windows, the uninstaller asks whether your dictations, recordings and models should go too, and takes LibreWispr out of your coding agents. For the other systems, the guide says how. [Removing it](https://github.com/librewispr-org/librewispr-app/blob/main/docs/install.md#removing-librewispr)

## The text is there sooner

- **Long dictations end as quickly as short ones.** What you say is heard and tidied up in pieces while you go on talking, so only the last few words are left when you let go of the key.
- **What is right already is typed as it is.** Only sentences that need it go through the clean-up model. In the recordings that we tested, three of four pieces didn't, and fewer words were wrong than before.
- **Several dictations in a row come out evenly,** in the order in which you said them. Until now, the first of several quick ones could wait for ten seconds.
- **A fan or a noisy room no longer holds you up.** LibreWispr couldn't tell the end of a sentence from the hum of a computer, and listened to nearly every dictation twice.
- **A busy computer holds you up less.** If the large speech model wouldn't be done in time, a small one hears the end of the dictation.
- **A server that is away costs no time.** If you use a speech server at home and dictate somewhere else, the model on your laptop listens at once. Until now, every dictation waited, and up to a minute if the server didn't answer. A server that is only slow gets the time that it needs, and LibreWispr says so once if a model on your computer would be clearly faster.
- **The first dictations after a start are quicker.** Right after logging in, they could take five to seven seconds. Now a small model listens until the large one is loaded.

## There is less to put right

- **You can change your mind.** "Let's order pizza. You know what? Let's order tacos." is typed as "Let's order tacos." LibreWispr now also understands "on second thought", "forget that" and similar words, longer corrections, and those in other languages, such as "ach ne", "je veux dire" or "mejor dicho". This needs a clean-up model.
- **The clean-up is checked.** If it puts another word in the place of yours, leaves out a figure, loses a "not", answers your question or does what you dictated as an order, LibreWispr keeps to what was heard.
- **No words that nobody said.** Pressing the key without speaking could write "Oh" or "Yeah", and a silent end could add a few words. LibreWispr now checks whether there is a voice. Quiet and whispered speech still counts.
- **Words fit into a sentence that is there already (macOS and Windows).** In the middle of a sentence, they get no capital and no full stop of their own. LibreWispr looks at the text around the cursor for that, in programs that show it. Browsers don't. The text is neither saved nor sent, and Settings can switch it off. [What it looks at](https://github.com/librewispr-org/librewispr-app/blob/main/docs/privacy.md)
- **Two short dictations read as two sentences.** In chats and terminals, the full stop between them was missing. If the first one broke off in the middle of a sentence, the second one goes on there.
- **Addresses, file names and prices** are written as such when you say them. Emails get their greeting and closing on lines of their own, and long texts get paragraphs.
- **Names in the title of the window,** such as the person you are writing to, are spelled right in that dictation.
- **Commands and code stay as they are.** The end of one sentence and the beginning of the next no longer become a file name, and everyday words such as "is valid" are left alone in projects that have an `is_valid`.
- **Other languages.** Names in Russian, Ukrainian, Bulgarian and Greek are learned from your corrections, as in English. The German words "er" and "um" are no longer taken for hesitation. "Äh", "ähm" and "euh" are left out also without a clean-up model.

## The dictionary and your history

- **The dictionary asks when it makes sense.** If you put "Sara" right to "Sarah", LibreWispr now asks whether to add it. It no longer asks when you only changed your mind. On macOS and Windows, you can also double-click the wrong word and type the right one, in programs that show their text.
- **The dictionary changes only what it should.** With "Noé" in it, "no" stays "no", and with "C++", a C stays a C. It has a search field, and entries can be changed.
- **What you've begun to type in LibreWispr's window stays** when you look at another page: a snippet, a word, a rewrite. No update closes LibreWispr before you've saved it or said that you don't need it.
- **Undo after deleting** a dictation, a word or a snippet. A shorter time to keep things says first what would go. What is deleted is also gone from the database's files.
- **Hear a dictation again.** With **Settings > Privacy > Keep the sound of dictations**, each one in the history can be played, and recognized once more in another language or with another model. It's off at first. The sound stays on this computer. [How it works](https://github.com/librewispr-org/librewispr-app/blob/main/docs/history.md#hear-it-again)
- **Your own numbers.** Click the number of words on Home: words a day, how fast you talk, what that saves compared with typing, and which words LibreWispr puts right most often. It's worked out on this computer when you look, and nothing is sent. [How it works](https://github.com/librewispr-org/librewispr-app/blob/main/docs/history.md#your-numbers)
- **The search on Home also looks in recordings,** and opens them where the words were said. It finds a word whether or not it begins with a capital, also with letters such as Ä, É or П.

## Nothing gets lost

- **The right text in the right window.** When the computer was busy, texts could get lost or change places, or what you had copied before was pasted in their place. Chrome and programs like it left out dictations that came right after one another. LibreWispr now waits until the program in front has taken each text.
- **A cancelled dictation can come back.** The keys for pasting the last one again bring it back until you dictate something else. It is only kept in memory.
- **Nothing hangs for good.** A dictation that gets no further is given up after a while. What you said is in your history, and one click tries it again. If the clean-up model no longer answers, for example after the computer was asleep, it's started anew.
- **A download survives a break.** If the lid is closed or the Wi-Fi drops while the models are on their way, LibreWispr goes on where it stopped, also after a restart.
- **Damaged files no longer stop LibreWispr.** Settings come from their second copy, and of a damaged history everything that can still be read is kept.
- **A setting that is saved while you talk no longer ends the dictation.** On Windows, a download that had just ended was enough.
- **Two copies never type the same text.** Starting LibreWispr again only opens its window.

## Snippets, drafts and rewrites

- **Rewrites.** Mark text in any app, hold the dictation key and press R, and it's tidied up without changing how it sounds. Keep the key down for a list: shorter, friendlier, more formal, a clear prompt, or a way of your own. Afterwards you can see what changed and take it back. Links, code and numbers stay, and if something in the new text can't be right, yours is left alone.
  It needs a larger model than the one for clean-up. One click on the new page **Rewrites** downloads it. [How it works](https://github.com/librewispr-org/librewispr-app/blob/main/docs/editing.md#rewrites)
- **Think out loud, and send a clear prompt.** Hold the dictation key, talk, and press R before you let go. What you've just said is rewritten, and only that is typed, in terminals too.
- **Formatted snippets.** Paste your signature out of a mail, or format it on the Snippets page. Mail and documents show it formatted, plain text boxes get it without the signs, and terminals and code editors get Markdown. The snippets you already have arrive as before, letter for letter. If one of them has Markdown in it, you can switch the formatting on. Snippets out of Text Blaze and Beeftext stay formatted. [How it works](https://github.com/librewispr-org/librewispr-app/blob/main/docs/snippets.md)
- **Start a draft.** When your words have nowhere to go, this button is in the message. It opens a page in LibreWispr's window with your words in it. Dictate more, type, change parts of it by voice, and copy it when it's done. Drafts are saved as you write, stay on this computer, and agents don't get them. [How it works](https://github.com/librewispr-org/librewispr-app/blob/main/docs/recordings.md#drafts)
- **LibreWispr's own text boxes** take your words directly, without the clipboard. If none of them has the cursor, LibreWispr says so.
- **Editing by voice asks twice.** If the model refuses, repeats itself or leaves a gap such as "[Recipient]", LibreWispr asks once more before it types anything. Letters end with your name.

## Calls, lectures and files

- **Your own voice is in the notes of every call.** Some calls in a browser were taken for a lecture, such as Zoom or a Jitsi server with a name of its own, and half of the call was missing. LibreWispr now goes by whether another program uses the microphone. If you join only after the notes have begun, the pill asks once whether to take in your voice too. And if you choose **Meeting** while notes are running, your voice is switched on.
- **`librewispr capture --meeting` stays a meeting** if several windows fit and you have to click the one you mean. So do `--lecture` and `--to`.
- **Notes of a call end with the call,** also in a browser. They pause first, and one click goes on without a gap. Until now, they went on with whatever was opened next. What you dictate during a call is no longer in its notes. After the first call, LibreWispr asks once whether to offer notes for every call.
- **A call without slides has no pictures of faces.** If nobody shared anything, the notes were full of pictures of whoever was talking. Now pictures begin with the first slide, document or program that is shown. Only somebody in front of a bright background with lettering can still get in. For the recordings that you have already, **Delete them** takes all pictures out with one click, also from the file and the folder next to it.
- **The gold outline leaves the card and the pill free** on GNU/Linux. It ran across the words on them. And in pick mode, the name of a window is always followed by what to do, also if it's long or in Chinese.
- **Your mail in another tab stays out of the notes.** A picture of it was kept among the slides. Now LibreWispr stops taking pictures until you're back, and the outline and the notes say so. The sound goes on, and so do the pictures if a playlist begins the next video by itself. If LibreWispr isn't sure, one click on the outline goes on. [How it works](https://github.com/librewispr-org/librewispr-app/blob/main/docs/recordings.md#take-notes-of-a-window)
- **What you say without headphones is in the notes.** The microphone of a laptop hears the others too, and LibreWispr took a short answer such as "Yes, I'll send it by Friday" for a part of that. Only what you say while the others are talking can still get lost, so headphones remain the better way. [More about it](https://github.com/librewispr-org/librewispr-app/blob/main/docs/recordings.md#whose-sound)
- **Long files are read to the end.** If you closed LibreWispr meanwhile, the rest was missing. Now it goes on at the next start.
- **No paragraph is missing from the file of a call.** If everybody paused at the same moment, one could be missing from the Markdown file, though it was in LibreWispr.
- **The folder for new files** also finds Zoom's recordings, which are in a folder for each meeting.
- **A lecture that goes on past midnight** is found as a whole when you ask about that day.

## The key, the pill and the microphone

- **More keys to choose from.** Caps Lock and Ctrl + Win (Ctrl + Super) work on Windows and on GNU/Linux with X11, and so does a mouse button: back, forward or middle. The mouse button works on macOS, too. [How to set them](https://github.com/librewispr-org/librewispr-app/blob/main/docs/install.md#the-dictation-key)
- **F5, Menu and other keys that do something by themselves** no longer do that while they are the dictation key, on Windows, macOS and GNU/Linux with X11. F5 doesn't load a page anew, for example. On a Mac, Fn no longer opens the emoji window.
- **Several microphones, in your order.** Say in Settings what to use when the first one isn't connected. If the headset is unplugged or its battery runs out while you talk, the next one goes on, and the pill says which one that is. One that is connected later is found without a restart.
- **Mute other sounds while you dictate.** A new switch in Settings, off at first. Calls are never muted.
- **News waits for its turn.** Notes that are ready or an update no longer appear in the middle of a dictation, and no longer take the place of **Undo** or **Try again**.
- **Move the pill.** Drag it to where it's in nobody's way. It stays there, on each screen in its own place. To put it back, right-click it and choose **Back to its usual place**.
- **Your voice in the pill** has finer lines, which follow it twice as quickly. A whisper can be seen, and an empty room stays flat.

## Terminals and coding agents

- **Find something in a long chat with Claude Code.** Hold the dictation key, press **?** and ask "Where was the log with the timeout?" The terminal goes there, or a card shows up to three places to choose from. For that, LibreWispr keeps what you write and paste there and what Claude answers, for 30 days, on this computer only, and hides keys and passwords as far as it can tell them. It's off until you switch it on under **Settings > Memory**, where you can also connect Claude Code. In Herdr the terminal moves by itself, elsewhere you type `/there`. [How it works](https://github.com/librewispr-org/librewispr-app/blob/main/docs/agents.md#find-something-in-a-long-chat)
- **Tag files by voice.** Say "look at tag index dot ts" to Claude Code or another coding agent, and it gets `look at @src/index.ts`, if only one file can be meant. [How it works](https://github.com/librewispr-org/librewispr-app/blob/main/docs/agents.md#dictate-into-a-terminal)
- **Coding agents stay connected after an update.** The first start of 0.9.3 deleted settings that `librewispr connect` had made for Codex, Copilot, Gemini, Grok and Antigravity, and cards, names and tools stopped without a word. They come back by themselves. If something is still missing, run `librewispr connect` again.
- **Cards say who asks and for what,** and can be switched off with **Settings > General > Show what agents ask as a card**. A silent program can no longer hold up the dictation key.
- **A card has a button that says no.** It refuses, and the × only sets the card aside. With the keyboard, it's 0 while you hold the two keys. Where a spoken yes is enough, there is a **Yes** as well.
- **"Give to an agent" begins with a plan.** The button was called "Start working on this". After a call, the agent gets your own to-dos and not those of the others. It first tells you what it could do, and waits for your go.
- **Long dictations are shown in full** in more terminals, also on Windows and macOS.
- **A folder from somebody else can't start a program.** For the names in a project, LibreWispr asks Git, and Git goes by the settings in that folder. In one that was unpacked from an archive, they could name a program, which ran when you dictated in a terminal there. Now it isn't started.
- **Commands wait for LibreWispr when it's busy.** `librewispr press` could say that it isn't running while it was, and a dictation was lost.

## macOS

- **What LibreWispr shows leaves the keyboard alone.** That goes for the pill, its cards and the start after an update. When a card or the window closes, the program behind it has the keyboard again without a click. And should macOS bring LibreWispr to the front without any window, it goes back by itself.
- **Characters that are typed with Right Option arrive,** such as the Polish ń, the German ~, or [ and @ on many keyboards. Until now, ń and ~ began to take notes. The keys for asking and for notes follow your keyboard layout. The letters that do something together with the dictation key count once you've held it for a quarter of a second, and not where your keyboard needs them. [More about it](https://github.com/librewispr-org/librewispr-app/blob/main/docs/install.md#the-dictation-key)
- **Quicker on a busy Mac if LibreWispr starts when you log in.** macOS took it for work in the background, so a video call could hold it up.
- **If you take LibreWispr's permission away while it runs,** the keyboard no longer hangs. It goes on by itself when you allow it again.
- **What you've copied stays,** also if you don't let LibreWispr read it, and dictated text no longer fills the history of clipboard programs.
- **Opening LibreWispr shows its window** when it's running already. A click on its icon in the menu bar only opens the menu.

## Windows

- **The dictation key works again after the computer was asleep.**
- **In German, and in some other languages,** the clean-up model no longer stops working from the second start on.
- **Commands and agents get every letter right,** also those that aren't in English.
- **The window** no longer opens behind the others. **Paste the last dictation again** and **Type the last one if paste fails** in the icon's menu go to the program you used before.

## GNU/Linux

- **Space and the letters never stop working (X11).** They could, if the dictation key was let go of a moment before the key pressed with it.
- **A copied picture is still there after a dictation on Sway, Hyprland and niri.** Until now, only text came back.

## Sync is safer

**If you sync with version 0.9, update LibreWispr on all your devices.** A review of the encryption found 12 mistakes, and all of them are corrected. Nobody could read your things by copying the server's disk or by listening on the network. But somebody who had taken over your server, or who had one of your devices, could do more than [the documentation](https://github.com/librewispr-org/librewispr-app/blob/main/docs/sync-protocol.md) promised:

- **A server could slip a command of its own** into the line that LibreWispr shows for connecting another computer, and could get at what a new device sent.
- **A stolen device could leave a way back** into the account that survived its removal and a new recovery phrase. Every way into the account is now shown under **Settings > Devices** and can be removed.
- **A server could hide a change** from one of your devices, or bring back a device that you had removed. Your devices notice both now, and warnings stay until you have confirmed them.

After the update, open **Settings > Devices**. If there is something that you don't know, remove it, and make a new recovery phrase. The review was made for the project with the help of AI. Nobody outside the project has examined the encryption yet.

## Your own server

- **One command, or one file.** The server that keeps your devices the same starts with a single `docker run`, or as one file that runs on every GNU/Linux system and needs nothing else. It prints a link to paste into LibreWispr. [How to start it](https://github.com/librewispr-org/librewispr-app/blob/main/docs/self-hosting.md)
- **HTTPS without anything in front.** With a domain name, it gets its certificate itself and renews it.
- **It can start with the computer:** `sudo ./librewispr-server install`.
- **People on the same server are kept apart more strictly.** Somebody who had once been let into your account could have locked your devices out by listing their public keys in an account of their own. They couldn't have read anything.
- **If you run the server of version 0.9,** make a backup of it, stop it, start the new one, and [restore the backup](https://github.com/librewispr-org/librewispr-app/blob/main/docs/self-hosting-upkeep.md#backups). With the same name in front, your devices notice nothing. In the old folder:

  ```sh
  docker compose exec -T sync sotto-server backup - > ~/librewispr.db
  docker compose down
  ```

# 0.9.3

This version corrects errors in 0.9.1 and adds three features. Everybody who uses 0.9.1 should update. There is no public version 0.9.2.

## Corrected

- **Words of one dictation could appear at the beginning of the next.** This happened with the larger speech model, mostly with several short dictations in a row.
- **A word could be written twice** in a long dictation with that model.
- **The space between two dictations was missing** after scrolling with the mouse wheel or clicking into a terminal, or after a pause of more than two minutes.
- **macOS: dictated words did not arrive in Terminal** and possibly in other programs by Apple. This is corrected.
- **Copied pictures on Windows and macOS** are put back after a dictation in every form that they had. Before, some programs could no longer paste them.

## New in 0.9.3

- **The dictionary learns while you type.** When LibreWispr writes "kira" and you change it to "Kyra", it asks whether to add the word. This works in every program. It follows the keys only while you change its own last text, and stores nothing unless you confirm. [Learning](https://github.com/librewispr-org/librewispr-app/blob/main/docs/learning.md)
- **A new screenshot is pasted before your words** when a coding agent is in front, and is on the clipboard again afterwards. [Terminals and agents](https://github.com/librewispr-org/librewispr-app/blob/main/docs/agents.md#dictate-into-a-terminal)
- **The pill can be put away.** Hold the dictation key and press H, and the pill drops out of sight until you dictate. One tap on the key gets it back.

# 0.9

The first version of LibreWispr under its new name. It takes notes of calls and lectures, answers questions about your own words, keeps several computers in step, and is faster than before.

## Updating from Sotto

LibreWispr was called Sotto until version 0.6. An update replaces it. Your settings, history, vocabulary and models are kept, and the command `sotto` still works.

- **macOS:** delete `Sotto` from the Applications folder after the update. macOS may ask again for the Accessibility and microphone permissions.
- **AppImage:** [the install script](https://github.com/librewispr-org/librewispr-app/blob/main/docs/install.md#linux-and-macos-from-the-terminal) replaces the old file. Otherwise, delete it yourself.

## New

- **Notes of a window.** Hold the dictation key and press N during a call, a lecture or a video. LibreWispr transcribes the sound, keeps each slide once, and writes a summary with the decisions, tasks and open questions. An outline marks the window for as long as notes are being taken. [Recordings](https://github.com/librewispr-org/librewispr-app/blob/main/docs/recordings.md)
- **Speakers are told apart.** You assign their names once in each recording. Voices are not stored.
- **Questions about your own words.** Hold the key, press **?**, and ask. The answer is shown with the passage it is based on. The search runs on your computer. [Memory](https://github.com/librewispr-org/librewispr-app/blob/main/docs/memory.md)
- **Coding agents.** `librewispr connect` connects Claude Code, Codex, OpenCode, Pi and others. You answer their questions by voice from any window, and in Claude Code the pill is shown under the prompt. `librewispr disconnect` restores your settings. [Agents](https://github.com/librewispr-org/librewispr-app/blob/main/docs/agents.md)
- **Several computers.** Vocabulary, snippets, styles and, if you want, the history are synchronized through a server that you run yourself. The server cannot read them. [Synchronization](https://github.com/librewispr-org/librewispr-app/blob/main/docs/sync.md)
- **Correcting the last dictation.** Hold the key and press J. LibreWispr learns the corrected word.
- **Private recordings** are never given to an agent.

## Improved

- **Speed.** Speech is transcribed while you talk. In our test on a laptop with integrated graphics, the text of a dictation of 412 words was complete 0.45 seconds after the key was released.
- **A larger speech model,** Cohere Transcribe in its full size, with 5.3% word errors instead of 5.7%.
- **Notes** are more complete with the larger of the two notes models, Qwen 3.5 9B, for computers with 16 GB of memory or more.
- **Long recordings** contain both sides of a call on Windows and macOS as well.
- **Clean-up** keeps words that are said twice on purpose, and no longer changes amounts because of an earlier correction.
- **Memory.** The clean-up engine no longer keeps earlier texts in memory.

## Known limitations

- **Wayland:** LibreWispr can hear a window there but not see it, so notes contain no slides. The key for answering agents does not work; use the button on the card.
- **Answers can be wrong.** In a test with 118 questions, that was about one in ten with the smaller model, and one with the larger model. Check the passage that is shown.
- **Synchronization is new,** and nobody outside the project has reviewed the encryption yet. [The design is documented](https://github.com/librewispr-org/librewispr-app/blob/main/docs/sync-protocol.md)
- **Windows and macOS** are tested automatically for each release, but there is little experience yet with daily use. Please [report problems](https://github.com/librewispr-org/librewispr-app/issues).
- There are no applications for phones or tablets.
