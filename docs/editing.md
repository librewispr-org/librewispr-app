# Editing by voice

Select some text in any app, hold **Shift and the dictation key** (Shift + Right Ctrl, or Shift + Right Option on a Mac), and say what you want done
with it. When you let go, the result replaces the selection.

> "Make this shorter." "Turn this into bullet points." "Translate this to Spanish." "Rename x to total."
> "Reply saying Thursday works, but not before two."

With nothing selected, it writes at the cursor: "Write a short thank-you note to the team."

- It needs a general language model: one of the two under **Notes** on the Models page, Ollama, LM Studio, your own server or an API key. The small [clean-up models](models.md#clean-up) built into LibreWispr only know how to tidy dictation.
- You can press the two keys in either order. The pill shows a pen while you're talking.
- The names of your [rewrites](#rewrites) work here too: "Friendlier."
- A letter ends with your name, if LibreWispr knows it from the first run. The model isn't told. It leaves a gap, and LibreWispr fills it in.
- Didn't like it? The app's own undo (Ctrl+Z) brings your text back.
- In a terminal the result is typed at the prompt, because a terminal can't replace what's on the screen.
- If you select more than about 4,000 words, LibreWispr asks you to choose less.

Unlike dictation, editing gives the model a free hand, so read the result before you send it.

## Rewrites

What you ask for again and again needs no words. **Rewrites**, a page in LibreWispr's window, has five ways to rewrite a text from the start:

| | |
| --- | --- |
| 1 **Tidy up** | Corrects mistakes and straightens out what is hard to follow. It still sounds like you |
| 2 **Shorter** | Two thirds of the length or less, with every fact, name and date |
| 3 **Friendlier** | Warmer, with the same meaning |
| 4 **More formal** | Whole sentences, without slang and abbreviations |
| 5 **Clear prompt** | Makes one clear request for a coding agent out of loose thoughts: first what is to be done, then the details as a list |

You can change each of them, put them in another order, take them away, and add your own: "Translate it to Spanish. Say tú, not usted."

**Mark some text in any app, hold the dictation key and press R.** When you let go, the first one is done, and the new text takes the place of the old one.

**For another one,** keep the dictation key down. A list comes up at the pill. Press the number, or move with the arrows or with R again, and let go. Or say the name: "Friendlier." **Escape** closes the list.
The app in front keeps the keyboard, and doesn't get these keys.

**Without the key:** right-click the pill and choose **Rewrite what's marked**. On Wayland, put `librewispr rewrite` on a key of your choice. With a name or a number behind it, as in `librewispr rewrite "clear prompt"`, it does that one.

### Talk first, then press R

Hold the dictation key, say what's on your mind, press R, and let go. What you've just said is rewritten, and only the new text is typed. That is made for prompts: think out loud, and the agent gets something it can work with.
This works everywhere, also in a terminal, where a text that has been typed can't be replaced any more. In terminals and AI chats, the list begins with **Clear prompt**.

> "okay so um the settings page, when you change the theme and then go back it's lost, it should just stay, also after a reload. and don't touch the login page please, Jonas is working on that"

If nothing good comes of it, your words are typed as you said them.

### Afterwards

A small card at the pill says what was done. It goes by itself, and as soon as you type or click somewhere else.

- **What changed** shows it: struck out what is gone, underlined what is new.
- **Undo** brings the old text back. So does the undo of the app (Ctrl+Z, or Command+Z on a Mac).
- **Again** makes another version from your old text, in other words.
- **Without the mouse:** Undo and Again are also at the end of the list, one press of the up arrow away. Or run `librewispr rewrite undo` and `librewispr rewrite again`.

In some apps the old text isn't marked any more after its undo. Then **Again** puts the new version on the clipboard. The same goes for **Undo** in terminals and on Wayland.

### Your text is safe

- **Only what was marked is replaced.** If you've clicked, typed or changed the window meanwhile, LibreWispr looks once more. If something else is marked by then, the new text is only copied.
- **What can't be right isn't used.** For the five ready ones, LibreWispr compares the answer with your text. If a link, a file name, a piece of code, a number or a name is gone, or a new one has turned up, if it's in another language, if "Sie" has become "du", if somebody else asks for something now than before, or if the model has answered your text instead of
  rewriting it, it asks once more. If that is no better, your text stays as it was, and the pill says why. For your own instructions, also spoken ones, only the grossest mistakes can be noticed, because "Translate it" may change everything. If a link has gone, the card says so.
- **Links, lists, headings and bold words** of a mail or a document stay, in programs that copy them as such. If there's a picture or a table among what you've marked, LibreWispr leaves it alone, because it would be gone.
- **Program code** is left alone by the five ready ones. A model could change what it does. In a text, code between backticks stays as it is.
- **Nothing is marked?** On GNU/Linux with X11, it's then about what LibreWispr typed last, if that was in the last two minutes, you haven't typed or clicked since, and it's no longer than 500 characters. It highlights its own words again, and only replaces them if every letter is the same.
  Everywhere else, LibreWispr says that nothing is marked.
- **Escape** stops a rewrite that is under way. If it's about what you've just said, your words are typed as you said them.

### The model for it

It takes a model that can follow instructions. If you use one of the two under **Notes** on the Models page, a general model on a server, Ollama, LM Studio or an API key, it's there already. If not, the Rewrites page has a button that downloads **Qwen 3.5 4B** (3.4 GB). While it's loaded, it takes about
4.5 GB of memory, so your computer should have 8 GB, better 16. The models for [clean-up](models.md#clean-up) can't do it: they were trained for dictation only.

We've tried three smaller ones as well, with two to three billion parameters: Qwen 3.5 2B, MiniCPM5 2B and Granite 4.2 3B. They changed nothing, answered the text instead of rewriting it, or mixed up who asks whom: "Have you received my file?" became "I have received your file". So LibreWispr doesn't offer them.
[How to try your own](models.md#how-good-does-the-model-for-rewriting-need-to-be)

- A model on this computer has to be loaded first if it hasn't been used for five minutes. If you keep the key down to choose, LibreWispr begins with that in the meantime.
- **Another letter** instead of R: at the bottom of the Rewrites page. Without a model that can do it, and with **No key**, R belongs to your other apps.
- If you mark more than about 4,000 words, LibreWispr asks you to choose less.

## Correct the last dictation

One word is wrong in what LibreWispr just typed? **Hold the dictation key and press J** (Right Ctrl + J, or Right Option + J on a Mac). A small card opens with the text, and the cursor at its end. Put the word right and press
Enter. Your history has the right version now, and LibreWispr has [learned from it](learning.md).

- **Tab** goes to the words LibreWispr wasn't sure of: unusual ones it hasn't learned yet, and names. Then just type, or hold the dictation key and say it.
- **Enter** saves, **Escape** closes. Shift + Enter makes a new line.
- **Without the key:** right-click the pill, or the icon in the panel, and choose **Correct the last dictation**. On Wayland, put `librewispr fix` on a key of your choice.
- **Another letter** instead of J: **Settings > Keys > Key for correcting the last dictation**.

**What happens to the text you were typing in?** On Linux with X11, LibreWispr puts it right there as well, but only if nothing else can happen: the same window is in front, you haven't typed or clicked since, and what stands
before the cursor is exactly what LibreWispr typed. It replaces the text from the wrong word on. In every other case it leaves your document alone, puts the right version on the clipboard and says so. That's always the case

- in terminals, code editors, spreadsheets, LibreOffice and remote desktops
- when a line break comes after the wrong word
- in text that runs from right to left, and for more than 500 characters
- on Windows, macOS and Wayland, for now

Why J? A shortcut with the right Ctrl key is lost to other apps, so it has to be one nobody misses there. Ctrl + J opens the downloads in a browser and a panel in some editors, and the left Ctrl key still does that. J has a
bump you can feel, and one hand can press both keys. M for "mistake" would be nicer to remember, but it's next to N, and a slip there would start taking notes of the window you're in.
E, F, B, K and L are used all the time, W closes a tab, and Backspace deletes a word.

## Say "press enter"

Turn on **Settings > Writing > Say "press enter" to send** and end a dictation with "press enter" to send it: "Sounds good, see you there, press enter." It's off to begin with,
because it can send something you'd have liked to read first.

## When a window takes no paste

Remote desktops, the consoles of virtual machines and some login windows ignore a paste. Right-click the pill and choose **Type the last one if paste fails**, or run `librewispr type`: LibreWispr then presses a key for every character of your last dictation, about 60 a
second. Escape stops it. A line break becomes the Enter key, so take care in a terminal.
