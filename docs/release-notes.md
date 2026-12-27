# 0.10

This version was tested by programs that dictate at random, with slow disks, busy computers, damaged files and programs that stand still. 126 mistakes were found that way, and nearly all of them are corrected here.

## New

- **The best model for each computer.** LibreWispr looks at the processor, the memory and the graphics chip, and picks the speech and clean-up models that suit them. It then measures how long they take, and says so if another one would be clearly faster. While a larger model is being downloaded, you can already dictate with a small one.
- **The first ten minutes.** While the models are being downloaded, you try the key and the microphone, and choose others right there if they don't work. Then come three short tries: hold the key and talk, tap it twice for hands-free, and just talk and let LibreWispr tidy up. At the end you see how many words a minute you spoke, and one click takes you to a program that is open. All of it can be skipped, and **Settings > Practise** has the tries again. If you have used LibreWispr before, you don't see this. [Step by step](https://github.com/librewispr-org/librewispr-app/blob/main/docs/install.md#the-first-minutes)
- **Your name and your words.** After the first tries, LibreWispr asks for your name and a few words that you use often. Say them once, and it knows how it mishears them. The same can be done later on the Dictionary page.
- **Tag files by voice.** Say "look at tag index dot ts" to Claude Code or another coding agent, and it gets `look at @src/index.ts`. LibreWispr tags a file only if exactly one can be meant. Otherwise your words stay as they are. [How it works](https://github.com/librewispr-org/librewispr-app/blob/main/docs/agents.md#dictate-into-a-terminal)
- **Report a problem.** If something doesn't work, press **Report a problem** in Settings. LibreWispr puts together what is needed to find the cause, and nothing personal: no words, names, files or addresses. You read it, change it if you like, and copy it, save it or open the form on GitHub. LibreWispr itself sends nothing. [How it works](https://github.com/librewispr-org/librewispr-app/blob/main/docs/install.md#something-doesnt-work)
- **A mouse button as the dictation key.** If your mouse has more than two buttons, choose back, forward or middle under **Settings > Mouse button**. Hold it and talk, or press it twice for hands-free. The key works as before, and the app in front no longer gets the button. This works on Windows, macOS and GNU/Linux with X11. [More about it](https://github.com/librewispr-org/librewispr-app/blob/main/docs/install.md#a-mouse-button)
- **Move the pill.** Drag it with the mouse to where it's in nobody's way. It stays there, on each screen in its own place, also after a restart. Its messages and cards go where there's room. To put it back, right-click it and choose **Back to its usual place**, or drag it close to there.
- **Your voice in the pill.** More and finer lines, which begin in the middle and run outwards, in the shape of the logo. They follow you twice as quickly, a whisper can be seen, and an empty room stays flat. While the text is being tidied up, they gather into the logo. If your computer is set to less movement, they stand still, and get brighter when a voice is heard.
- **Several microphones, in your order.** Choose one in Settings, and a new row asks what to use when it isn't connected: a webcam after the headset, for example. LibreWispr always takes the first one that is there. If the headset is unplugged or its battery is empty while you talk, the next one goes on, and the pill says which one that is. In the pill's menu, you can choose another one for the time being. With only one microphone, nothing changes.
- **More than one language.** The first page now has **More than one** in its list of languages. Then each sentence is written in the language that you say it in, and there is nothing to switch. Until now, whoever chose a language there was tied to it, and a few words in another one could come out half translated.
- **Rewrites.** Mark some text in any app, hold the dictation key and press R, and it's tidied up without changing how it sounds. Keep the key down, and a small list lets you choose another way by number, arrow or name: shorter, friendlier, more formal, a clear prompt for a coding agent, or one of your own.
  Afterwards you can see what changed, take it back, or ask for another version. Links, lists, code and numbers stay, and if something in the new text can't be right, yours is left alone. The new page **Rewrites** has the list. It needs a larger model than the one for clean-up, which one click there downloads. [How it works](https://github.com/librewispr-org/librewispr-app/blob/main/docs/editing.md#rewrites)
- **Think out loud, and send a clear prompt.** Hold the dictation key, talk, and press R before you let go. What you've just said is rewritten, and only that is typed. This works in terminals too.
- **Snippets with bold words, links and lists.** Paste your signature out of a mail, or format it on the Snippets page. Mail and documents show it formatted, plain text boxes get it without the signs, and terminals and code editors get Markdown. A snippet that already had Markdown in it is now shown formatted as well, where that's possible. Snippets out of Text Blaze and Beeftext stay formatted. [How it works](https://github.com/librewispr-org/librewispr-app/blob/main/docs/snippets.md)
- **A draft, if there is no text box yet.** When your words have nowhere to go, the message has a new button, **Start a draft**. It opens a page in LibreWispr's window with your words in it. Dictate more, type, change parts of it by voice, and copy it when it's done, with or without formatting. Drafts are saved as you write. They are under Recordings, stay on this computer, and agents don't get them. [How it works](https://github.com/librewispr-org/librewispr-app/blob/main/docs/recordings.md#drafts)
- **The keys of other programs.** Caps Lock and Ctrl + Win (Ctrl + Super) can be chosen as the dictation key on Windows and GNU/Linux with X11. On a Mac, Fn no longer opens the emoji window.
- **New versions.** If you want, LibreWispr looks once a day whether there is a new version, and says so. Nothing about you is sent.
- **Mute other sounds while you dictate.** A new switch in Settings. Music and videos are silent until you've finished, which also helps the speech model if you use speakers. Calls are never muted. It is off at first.
- **Notes of a call end with the call,** also in a browser. Until now they went on until the window was closed, with whatever was opened next. They pause first, and one click goes on. What you dictate during a call is no longer in its notes. After the first call, LibreWispr asks once whether to offer notes for every call.
- **A cancelled dictation can come back.** The keys for pasting the last one again bring it back until you dictate something else, also when the message with **Undo** is gone. It is only kept in memory.
- **Hear a dictation again.** If you turn on **Keep the sound of dictations** in Settings, each one in the history can be played, and recognized once more in another language or with another model. It's off at first. The sound stays on this computer, and is deleted with the dictation or after the time you choose. A dictation that failed can be played without that. [How it works](https://github.com/librewispr-org/librewispr-app/blob/main/docs/history.md#hear-it-again)
- **Your own numbers.** Click the number of words on Home: words a day, how fast you talk, what that saves compared with typing, which programs your words go into, and which words LibreWispr puts right most often. It's worked out from your history on this computer whenever you look, and nothing of it is stored or sent. [How it works](https://github.com/librewispr-org/librewispr-app/blob/main/docs/history.md#your-numbers)
- **The number of words on Home counts what is in your history,** so it can be lower than before. Until now, LibreWispr also counted what you had deleted, and went on counting with the history off. It no longer does, and what it had counted that way is deleted.
- **With the history off, no word of a dictation is kept.** Until now, unusual words were noted all the same, to learn them, and after three times they were in the dictionary. Now nothing is noted, and what earlier versions had noted is deleted at the first start.
  Your dictionary stays as it is: if your history is off, look through it once, because there may be words in it that LibreWispr picked up. If you delete a dictation, the words noted from it go too. [What learning keeps](https://github.com/librewispr-org/librewispr-app/blob/main/docs/privacy.md)
- **The search on Home also looks in recordings,** and opens them at the place where the words were said.
- **A lecture that goes on past midnight** is found as a whole when you ask about that day, also if you imported it late in the evening. Until now, the rest of it counted as the next day.
- **Undo after deleting** a dictation, a word or a snippet. The dictionary has a search field, and entries can be changed.
- **Editing by voice asks twice.** If the model refuses, repeats itself or leaves a gap such as "[Recipient]", LibreWispr asks once more before it types anything. Letters end with your name instead of "[Your Name]". And it no longer says that a model on a server isn't available when clean-up is switched off.

## The text is there sooner

- **The first word is complete.** After a dictation the microphone stays open for a while: two minutes on GNU/Linux, half a minute on macOS and Windows, and not at all if it is a wireless one. The next dictation then has the sound from the moment the key goes down, and a little from before it. Until now, up to a seventh of a second was missing. It can be turned off in Settings.
- **Less to wait for.** The speech model starts at the shortest pause, and as soon as the key goes up. What is out of date is broken off. Sentences that are right already are typed as they are, without the clean-up model, and so are those that only had an "um" in them. In the recordings that were tested, that was three of four pieces, and fewer words were wrong than before. For little things, such as a comma, nobody waits longer than a moment. A change of mind ("no wait, Thursday") is always worked out.
- **Long dictations end as quickly as short ones.** What you say is heard and cleaned up in shorter pieces while you go on talking, so only the last few words are left when you let go.
- **A fan or a noisy room no longer holds you up.** LibreWispr couldn't tell the end of a sentence from the hum of a computer, so it listened to nearly every dictation twice. Now it goes by the range in which voices are, and by how much the room itself goes up and down.
- **Several dictations in a row come out evenly.** Each is typed as soon as the key is up, in the order in which they were said. Until now, the first of several quick ones could wait for ten seconds, and a short one could overtake a long one.
- **A busy computer holds you up less.** LibreWispr knows how quick the large speech model is at the moment. If it wouldn't be done in time, the small one hears the end of a dictation. A slow disk, a clean-up server that sleeps and a large project no longer hold anything up.
- **A server that is away costs no time.** If you use a speech server at home and dictate somewhere else, the model on your laptop listens at once, and LibreWispr looks in the background whether the server is back. Until now, every dictation waited about two seconds, and up to a minute if the server didn't answer. A server that is only slow gets the time that it needs. If a model on your computer would be clearly faster, LibreWispr says so once. If your clean-up server no longer has the model that you chose, LibreWispr says so, and the laptop tidies up.
- **What was heard in a pause is not written anew.** The large speech model listens at every pause, each time from the beginning. Now it guesses the words that it has just heard and only checks them.
- **Letting go of the key no longer starts the listening anew.** If you had paused for a moment after more than six seconds, what LibreWispr was just recognizing was thrown away, and it heard all of it once more. A large speech model that has already begun to write is no longer given up either.
- **A moment without sound does no harm.** Some microphones send nothing for a moment while they wake up, and a busy computer can lose a little sound. After that, LibreWispr no longer noticed your pauses, so it only began to listen when you had finished.
- **Your own words cost no time.** The clean-up model reads what comes before the words, such as your dictionary, while you are still talking, and goes on from there. Until now, it read all of it again whenever one of your words had been said, and that took about half a second.
- **The first dictations after a start are as quick as the others.** With two speech models, the small one is loaded first and listens until the large one is there. Whoever dictated right after logging in waited five to seven seconds. A graphics chip is slow at everything that it does for the first time, so the clean-up model practises for some seconds when it's loaded, also while you talk. Until that is over, a text waits for it 0.7 seconds at the most, and is then tidied by simple rules. Only if you changed your mind in it ("on Friday, no wait, on Thursday"), it waits up to 2.5 seconds, because without the model it would be wrong. Before, the first two texts took two to five seconds, whatever was in them. In the first run, the page says so, and "Just talk" waits until it's over. If the graphics chip failed once, it's tried again later.

## The right words

- **You can change your mind.** "Let's order pizza. You know what? Let's order tacos." is typed as "Let's order tacos." Until now, LibreWispr understood "no wait" and "scratch that". Now it also understands "you know what", "on second thought", "forget that", "I changed my mind" and similar words, also after a pause. A sentence that you didn't take back stays. This needs a clean-up model.
- **The clean-up can't exchange words.** If it puts a word in the place of another one that sounds different, LibreWispr keeps what was heard. Half a text, or an answer to it, is never typed.
- **Figures stay what they are.** If the clean-up leaves out a figure or writes another one, "40 units" as "units" or "zwölf" as 20, what was heard is typed. Until now, that was checked only in English, and not for a figure that was gone.
- **A dictated question stays a question.** Some models from Ollama or a server answered it, and the answer was typed. LibreWispr notices that, and also if a model carries out an order such as "translate this".
- **You can change your mind in other languages, too.** Longer corrections with words such as "ach ne", "besser gesagt", "je veux dire", "mejor dicho" or "anzi" are now understood, and "äh", "ähm" and "euh" are left out even without a clean-up model.
- **Russian, Ukrainian, Bulgarian and Greek.** Names are now learned from your corrections and recognized by their sound, as in English, and the dash that stands for "is" is no longer turned into a comma. The search on Home finds a word whether or not it begins with a capital, also with letters such as Ä, É or П.
- **A "not" can't get lost.** Now and then the clean-up left one out, or put one in, and the sentence said the opposite. LibreWispr notices that now, in English, German, French, Spanish, Italian, Portuguese, Dutch, Polish, Russian and Ukrainian, and then only tidies up what was heard. The same goes for texts that you have rewritten.
- **No made-up words at the end or in the middle.** A silent end of a dictation is no longer given to the speech model.
- **The dictionary changes only what it should.** With "Noé" in it, "no" stays "no", and with "C++", a C stays a C. A word that is used every day no longer swallows its neighbours, and every word is there once. Lists from Excel and Notepad keep their letters.
- **The dictionary asks about common names, too.** If you put "Sara" right to "Sarah" in the history or with the J key, LibreWispr now asks whether to add it. Until now it learned nothing from that, and didn't say so.
- **The dictionary asks when it makes sense:** wherever the word stands and however it is corrected, but not when you only changed your mind. On macOS and Windows, too, you can now double-click the wrong word and type the right one, in programs that show their text.
- **Commands and code stay as they are.** The end of one sentence and the beginning of the next no longer become a file name, packages get the names they have in a terminal, and everyday words such as "is valid" are left alone in projects that have an `is_valid`.
- **"The file index dot ts" is two things.** It became "the fileIndex.ts", also with other names.
- **Text needs less fixing.** Spoken addresses, file names and prices are written as such. "You know" and "like" between commas are left out. Emails get their greeting and closing on lines of their own, and long texts get paragraphs.
- **Two short dictations read as two sentences.** In chats and terminals the full stop between them was missing. If you delete the first one and say it again, there's nothing in front. And if the first one broke off in the middle of a sentence, the second one goes on there, without a capital.
- **Words fit into a sentence that is there already (macOS and Windows).** In the middle of a sentence they get no capital and no full stop of their own, and the spaces are right. LibreWispr looks at the text around the cursor for that, in programs that show it, such as TextEdit and Notepad. Browsers, and programs that are built like them, don't. The text is neither saved nor sent, and this can be turned off. [What it looks at](https://github.com/librewispr-org/librewispr-app/blob/main/docs/privacy.md)
- **Names from the title of the window**, such as the person you are writing to, are spelled right in that dictation.
- **Other languages.** German "er" and "um" are no longer taken for hesitation, and the checks of the clean-up also work for Japanese, Chinese, Korean, Arabic, Greek and Russian.

## Nothing gets lost

- **Each dictation arrives once, in its own window,** also when a program stands still, the window changes or something is copied at that moment. If a text can't be typed, it's copied, and LibreWispr says so. What you had copied before comes back.
- **What LibreWispr shows at the pill leaves the keyboard alone on a Mac.** It took it away from the program in front, so the next words could go nowhere. The same goes for a click on the pill or on one of its cards, and for the start after an update. When a card or the window of LibreWispr closes, the program behind it has the keyboard again, without a click. And the pill opens under the mouse whichever program is in front. Programs that need more than three seconds to take the first text now get the next one as well, not that one twice.
- **In LibreWispr's own window, words go straight into the box,** without the clipboard. That also works on Wayland before you've allowed LibreWispr to paste. If no box has the cursor, LibreWispr says so at once.
- **Nothing is typed twice because two copies are running.** Starting LibreWispr again, however quickly, only opens its window.
- **A download survives a break.** If the lid is closed or the Wi-Fi drops while the models are on their way, LibreWispr says that it waits for the network, and goes on where it stopped, also after a restart. Until now the download ended there, and on smaller computers the clean-up model could be missing for good.
- **Nothing hangs for good.** A dictation that gets no further for half a minute, and as long again as you talked, is given up. What you said is in your history, and one click tries it again. With the history off, it stays in memory until you dictate something else, and the keys for pasting the last one try it again. If the clean-up model runs but no longer answers, for example after the computer was asleep, it's started anew. If that doesn't help, LibreWispr says so.
- **If something fails while you talk,** the error is shown when you have finished, and what you said waits in the history. So does a dictation that was not understood. The last of the 20 minutes is announced.
- **Damaged files no longer stop LibreWispr.** Settings come from their second copy, and of a damaged history everything that can still be read is kept. If LibreWispr can't start, it says why.
- **Another tab no longer gets into the notes.** If you looked at your mail in another tab during a call or a lecture in the browser, a picture of it was kept among the slides. Now LibreWispr takes no pictures until you're back, and the outline says so. The sound goes on. [How it works](https://github.com/librewispr-org/librewispr-app/blob/main/docs/recordings.md#take-notes-of-a-window)
- **A long file is read to the end.** If you closed LibreWispr while it was transcribing a recording or a video, the rest was missing, and nothing said so. Now it goes on at the next start.
- **No paragraph is missing from the file of a call.** If you and the others paused at the same moment, one of the two paragraphs could be missing from the Markdown file, though it was in LibreWispr.
- **The folder that is watched for new files** also finds Zoom's recordings, which are in a folder for each meeting. A file on a slow network or cloud drive no longer holds up the pill and the dictation key.
- **What you say in a call without headphones is in the notes.** On a laptop with its own speakers, the microphone hears the others too. LibreWispr took a short answer such as "Yes, I'll send it by Friday" for a part of that and left it out, or wrote down the others' words as yours. Now it goes by moments and keeps those in which you talk. Only what you say while the others are talking can still get lost. Headphones remain the better way. [More about it](https://github.com/librewispr-org/librewispr-app/blob/main/docs/recordings.md#whose-sound)
- **Deleting for good needs a clear yes.** A shorter time to keep things first says what would go. What is deleted is also gone from the database's files.
- **Space and the letters never stop working.** On GNU/Linux with X11 they could, if the dictation key was let go of a moment before the key pressed with it.
- **It says what is in the way.** Most of what goes wrong on the first day is a permission, the microphone or another program. LibreWispr now names it above the pill, once, and with a button that solves it: a microphone that is muted, not allowed, under a closed lid, taken by another program or not there at all; a dictation key
  that macOS or another program holds back; a clean-up that isn't running; a language that isn't the one you speak; and on a Mac, a copy that was never moved to Applications. If you record a lecture and the microphone gives nothing, you know after ten seconds and not after an hour. [What to do when something doesn't work](https://github.com/librewispr-org/librewispr-app/blob/main/docs/install.md#something-doesnt-work)
- **Taking LibreWispr's permission away on a Mac no longer gets in the way of the keyboard.** If that happened while it ran, every key and click of the computer could wait for an answer from LibreWispr that macOS no longer took. Now it lets go of the keyboard, and goes on by itself when you allow it again.
- **Microphones.** One that is connected later is found without a restart. If a microphone is silent, wakes up late or stops in the middle, LibreWispr says so and names it. A capture goes on when the sound system hiccups.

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

## Systems and agents

- **Coding agents** show long dictations in more terminals, also on Windows and macOS. Cards always say who asks and for what. A silent program can no longer hold up the dictation key.
- **A folder from somebody else can't start a program.** For the names of a project, LibreWispr asks Git, and Git goes by the settings in that folder. In one that was unpacked from an archive, they could name a program, which then ran when you dictated in a terminal there. Now it isn't started.
- **Coding agents stay connected after an update.** The first start of a new version deleted the settings files that `librewispr connect` had made for Codex, Copilot, Gemini, Grok and Antigravity, such as `~/.codex/hooks.json`, and cards, names and tools stopped without a word. What the update to 0.9.3 deleted that way comes back by itself. If something is still missing, `librewispr connect` shows it and puts it back.
- **Cards can be turned off.** Whoever has connected Claude Code or Codex sees a card at the pill when the agent asks something or needs permission. **Settings > Show what agents ask as a card** leaves that to the agent's terminal.
- **"Start working on this" begins with a plan.** The agent gets your own to-dos from the notes of a call, and not those of the others. It first tells you what it could do, and waits for your go.
- **Windows:** the dictation key works again after the computer was asleep, and keys such as Menu and F13 no longer do anything in the program in front. Commands and agents get every letter right.
- **Windows in German, and in some other languages:** the clean-up model no longer stops working from the second start on. If a model can't start for another reason, LibreWispr says so, and the dictation goes on without it.
- **macOS:** dictated text no longer fills the history of clipboard programs, the keys for asking and notes follow the keyboard layout, and the explanation of the permission fits macOS 27. `librewispr serve` no longer takes up to half a minute to start.
- **Characters that are typed with Right Option on a Mac arrive,** such as the Polish ń, the German ~, or [ and @ on many keyboards. Until now, ń and ~ began to take notes, and a space after a quick [ began a long recording. The letters that do something together with the dictation key now count once you've held it for a quarter of a second, and not where your keyboard needs them. Settings then says so, and you can choose another one. [More about it](https://github.com/librewispr-org/librewispr-app/blob/main/docs/install.md#the-dictation-key)
- **Quicker on a busy Mac if LibreWispr starts when you log in.** macOS took it for work in the background then, so a video call or another busy program could hold up LibreWispr and its models.
- **Opening LibreWispr shows its window,** also if it's running already. On a Mac nothing happened, and on Windows the window could stay behind the others. A click on its icon in a Mac's menu bar now only opens the menu.
- **What you've copied on a Mac stays, also if you don't let LibreWispr read it.** After each dictation the clipboard was empty then. Now it isn't touched, and the words are typed key by key.
- **A copied picture is still there after a dictation on Sway, Hyprland and niri.** Until now only text came back.
- **F5, Menu and other keys that do something by themselves** are kept from the app in front while they are the dictation key, now also on macOS and on GNU/Linux with X11. F5 no longer loads a page anew.
- **A setting that is saved while you talk no longer ends the dictation.** On Windows, a download that had just ended was enough.
- **Removing LibreWispr leaves nothing behind that you don't want.** On Windows, the uninstaller asks whether your dictations, recordings and models should be deleted too, and takes LibreWispr out of your coding agents. For the other systems, the guide says how. [Removing it](https://github.com/librewispr-org/librewispr-app/blob/main/docs/install.md#removing-librewispr)
- **Small things about the window:** it comes back maximised if it was, **Needs permission** leads to where you can give it, and the menu of the icon shows the keys as you've set them. On Windows, **Paste my last dictation** and **Type it out** in that menu are about the program you used before.
- **Commands wait for LibreWispr when it's busy.** `librewispr press`, `quit` and the others could say that it isn't running while it was. With `press` on a key of your desktop, that was a lost dictation. Now they try for a second, and then say what is the matter.
- **Models never outlive LibreWispr.** If the program is ended by force, its models are removed from memory too.

# 0.9.4

- **Texts could get lost or mixed up when the computer was busy.** The next text went on the clipboard before the program in front had fetched the one before. LibreWispr now waits until it has, also with a long text that is pasted in parts. A program that doesn't answer at all gets nothing, and the words stay copied.
- **Chrome and programs like it dropped dictations that came right after one another.** They need a moment to put a text in, and now get it. "Press enter" waits for that as well.
- **Words that nobody said.** Pressing or holding the dictation key without speaking could write "Oh", "Yeah" or "Woo". LibreWispr now checks whether there is a voice in the recording at all. Quiet and whispered speech is still recognized.
- **What had been copied before could be pasted instead of the words.** This happened in programs that take longer than 0.8 seconds to paste, for example because they are busy, in versions 0.9.1 to 0.9.3. It is corrected.
- **A copied screenshot stays yours to paste.** LibreWispr no longer pastes a new screenshot before your words by itself. The picture is still on the clipboard after a dictation, and you paste it where you want it.
- Those who prefer the behaviour of 0.9.3 can turn on **Paste a new screenshot before my words** in Settings.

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

## Download

| Your computer | File |
| --- | --- |
| Windows 10 or 11 | `LibreWispr-0.9.3-setup.exe` |
| Mac with Apple silicon, macOS 14 or later | `LibreWispr-0.9.3-apple-silicon.dmg` |
| Mac with an Intel processor, macOS 14 or later | `LibreWispr-0.9.3-intel.dmg` |
| Ubuntu, Debian, Linux Mint, Pop!_OS | `librewispr_0.9.3_amd64.deb` |
| Other GNU/Linux systems | `LibreWispr-0.9.3-x86_64.AppImage` |

Windows and macOS show a warning at first launch, because the installers are not signed with a commercial certificate. The [installation guide](https://github.com/librewispr-org/librewispr-app/blob/main/docs/install.md) explains how to proceed and how to verify your download.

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
