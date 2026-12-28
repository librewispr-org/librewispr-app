# Installing LibreWispr

Get the file for your computer from the [latest release](https://github.com/librewispr-org/librewispr-app/releases/latest).

| Your computer | File |
| --- | --- |
| Windows 10 or 11 | `LibreWispr-…-setup.exe` |
| Mac with Apple silicon (M1 or newer), macOS 14 or later | `LibreWispr-…-apple-silicon.dmg` |
| Mac with an Intel processor, macOS 14 or later | `LibreWispr-…-intel.dmg` |
| Ubuntu, Debian, Linux Mint, Pop!_OS | `librewispr_…_amd64.deb` |
| Any other Linux | `LibreWispr-…-x86_64.AppImage` |

> [!NOTE]
> LibreWispr [isn't signed yet](code-signing.md), so both systems ask you to confirm the first
> time. You can check a download against `SHA256SUMS.txt` in the release, and every file is built in public by
> [GitHub Actions](https://github.com/librewispr-org/librewispr-app/actions) from the source in this repository.

## Linux and macOS, from the terminal

```sh
curl -fsSL https://raw.githubusercontent.com/librewispr-org/librewispr-app/main/packaging/install.sh | sh
```

This downloads the right file, checks it against `SHA256SUMS.txt`, and installs it in your home folder without root. It offers the `.deb` where there is apt, and to [connect your coding agents](connect.md). Run it again to update, or with
`| sh -s -- --uninstall` to take LibreWispr away. [The script](../packaging/install.sh) is short, if you'd like to read it first.

## The first minutes

1. Choose the language you speak and press **Download**. How much that is depends on your computer. You can start once the first part is here, after 0.5 to 1 GB. If you have a [server](models.md#my-own-server) or an API key, choose **Choose something else** instead.
2. **What will you use it for?** Dictating is always there. Tick what else you'd like: notes of calls, lectures and videos, coding agents (if there are any on your computer), or rewriting texts. LibreWispr asks about it later, on a page or two for each. You can leave all of it out. The download goes on meanwhile.
3. **The key and the microphone.** Hold the dictation key and say something. The window shows whether the key arrives and whether the microphone hears you. If one of them doesn't, it says [why](#something-doesnt-work), if that can be known, and you can choose another one right there. Nothing you say on this page is written down.
4. **Three short tries:** hold the key and talk, tap it twice for hands-free, and just talk and let LibreWispr tidy up. Say what you like. If the part that tidies up has only just arrived, it needs some seconds to get ready. The page says so, and "Just talk" waits for it, up to 40 seconds.
5. **Your name and a few words you use often,** typed and said once, so that they come out right from the first day. You can type them while you wait for the download. Then you see one sentence **in three styles**, and click the one you like for chats, email and the rest. If the part that tidies up isn't here yet by then, both come before the tries, because they don't need it.
6. **What you have ticked:**
   - **Notes:** a model that writes them. What is said is written down without it. LibreWispr recommends one that fits into the memory that is free, and says how large it is. It's downloaded after the ones for dictating, while you go on. The next page asks whether LibreWispr should offer notes when a call starts. On a Mac, that is also where you allow it to hear other apps.
   - **Coding agents:** those on your computer, and which of their files would change. Nothing is written before you press **Connect**, and **Disconnect** puts everything back. It's the same as [`librewispr connect`](connect.md).
   - **Rewriting:** the model for it, which is the same as for notes, and how it's done.
7. **What is kept,** and for how long: the text of your dictations, and the sound of dictations and long recordings. It begins with what holds if you change nothing.
8. At the end you see how fast you talked, in words a minute. One click brings a program to the front that is open, so that you can go on there.

The line at the top says how far you are: Start, Check, Try, Your words, More. Every page can be passed by, **Back** goes back, and **Skip the rest** goes to the end. If LibreWispr is closed in the middle, it goes on where you were. Apart from the download, this takes a few minutes.

**Settings > General > Set up more** opens these pages again at any time. It shows what is set up already, and changes nothing by itself. **Settings > General > Practise** has the three tries.

The number for typing on the last page, 52 words a minute, is the average of [168,000 people who copied sentences](https://userinterfaces.aalto.fi/136Mkeystrokes/) in a typing test on the internet. They took part by choice, so it may be different for others. A word is counted there as five characters. Your
own number is all the words that were heard in the tries, divided by how long the microphone listened, with every pause. It isn't kept.

## New versions

If you let it, LibreWispr looks once a day whether there is a new version, and Home shows **Update available**. [What is sent](privacy.md#new-versions)

**Update now** downloads it, waits until nobody is dictating or recording and nothing in LibreWispr's window is half-written, closes LibreWispr for a moment, and opens the new version. Your settings, words, history and models stay. Nothing is installed without that click. **Not now** puts the card away until
the next version.

| Installed with | What happens |
| --- | --- |
| The Windows setup | The new setup runs in the background, for your account only |
| The DMG, in Applications | `LibreWispr.app` is replaced. The card says whether the permission for your dictation key stays, see [below](#macos) |
| The AppImage | The file is replaced where it is, and keeps its name |
| The `.deb` | Your computer asks for an administrator's password. If it can't, LibreWispr shows a line to copy into a terminal |
| Anything else, such as the source | The card only links to the download page |

Before anything is installed, LibreWispr checks that the file is the one that the project published: its checksum has to be in the release's `SHA256SUMS.txt`, and that list has to be signed with the project's own key. The public half of the key is part of the program.
A version that isn't newer is refused. If something goes wrong, or the new version doesn't start, you keep the version you have, and the card says why. With the `.deb`, the new version is tried from a folder before it's installed, because afterwards
there is no way back. If the power fails while the Windows setup is running, run the setup from the download page.

The button is there only if the release carries that signature. Otherwise the card has **Open the download page**. Get the file there and install it in the same way as the first time, or in a terminal on Linux or macOS, run the line above again.

## Windows

Run the installer. If you see "Windows protected your PC", choose **More info**, then **Run anyway**. It installs
for your account only and doesn't need an administrator.

Windows doesn't let ordinary apps type into programs that run as administrator. To dictate into one of those,
paste the text yourself from LibreWispr's history.

## macOS

1. Open the DMG and drag LibreWispr to Applications.
2. Open it. If macOS says it can't check the app, go to **System Settings > Privacy & Security**, scroll down, and choose
   **Open Anyway**.
3. Let LibreWispr notice your dictation key and paste for you. It asks for this on the page where you try the key, while the download runs, and notices by itself when it's done. Every app with a key that works everywhere needs this permission. It is in
   **System Settings > Privacy & Security**, and its name depends on your macOS:

   | macOS | The permission | What to do |
   | --- | --- | --- |
   | up to 26 | **Accessibility** | Switch LibreWispr on |
   | 27.0 to 27.2 | **Device Control & Data Access** | Switch LibreWispr on |
   | 27.3 and later | **System & App Protection Override** | Press **+**, choose LibreWispr, then **Override System Protections**. Confirm Apple's warnings and enter your password |

   On 27.3 and later, **Choose Apps** isn't enough. LibreWispr then is in the list, but macOS keeps the dictation key from it. The red warning says what an app with this
   permission could do. What LibreWispr does with it is in [Privacy](privacy.md), and its source is public.
4. Allow the **microphone**. macOS asks for it the first time you hold the key.

The dictation key is **Right Option**, because MacBooks have no right Ctrl. [Other keys](#the-dictation-key) can be chosen, such as Fn. LibreWispr lives in the menu bar.

**After an update**, macOS may take the permission from step 3 away. It knows an app by its signature. If both versions are signed with the project's certificate, they are the same app, and the permission stays. Otherwise the new version counts as another one. **That goes for every update from version 0.9.3 or
earlier,** because those had no certificate. For later versions, the card with **Update now** says which it will be.

If the permission is gone, LibreWispr says so in its window. Its entry is still in the list and may look switched on. Select it, remove it with the minus button, then add it again with **+**. Switching it off and on isn't enough.

## Linux

```sh
sudo apt install ./librewispr_*_amd64.deb                          # Debian, Ubuntu, Mint
chmod +x LibreWispr-*.AppImage && ./LibreWispr-*.AppImage                    # anything else
```

### Wayland

Wayland support is new. It has been tested on GNOME, KDE Plasma 6.8 and Sway. If something doesn't work, choose the "Xorg" or "X11" session when you log in, if your system has one, and please
[report](https://github.com/librewispr-org/librewispr-app/issues) it.

- **GNOME 48+:** the first time, your desktop opens a window with the shortcut keys: change them if you like, and press **Add**. After your first dictation, press **Paste for me** on the pill, and your desktop asks once whether
  LibreWispr may press the paste keys. It calls that remote control: turn on **Allow Remote Interaction**, then press **Share**. A single key such as F9 is the easiest to hold.
- **KDE Plasma 6:** the same two questions. In the window with the shortcut keys, press **OK**. After your first dictation, press **Paste for me** on the pill. When KDE asks about remote control, leave the box ticked so that it
  doesn't ask again, and press **Allow**.
  - A single key such as F9 is best. If you let go of Ctrl and Alt before Space, KDE types spaces into your text for as long as you still hold Space.
  - Closed the window, or want other keys? KDE shows it only once. After that, the keys are in **System Settings**, under **Keyboard > Shortcuts > LibreWispr**.
  - Each time LibreWispr starts, KDE says **Remote Control Started**, and an icon for it stays in the system tray. That's how it should be: it means LibreWispr may press the paste keys. If you choose **End** there, LibreWispr copies the text
    instead, and offers **Paste for me** again.
  - Tested with Plasma 6.8.4 and xdg-desktop-portal 1.22.2 on Fedora 45, on a virtual screen: both questions, pasting into a GTK app and into KWrite, and getting back what you had copied. Older versions of Plasma 6, several
    screens and scaled screens haven't been tried.
- **Sway, Hyprland, niri and others:** install `wtype` and `wl-clipboard`, and add two key bindings. For Sway:

  ```
  bindsym --no-repeat F9 exec librewispr press
  bindsym --release F9 exec librewispr release
  ```

- **Any desktop, with the real Right Ctrl key:** if your user may read the keyboard (`sudo usermod -aG input $USER`, then log in again), the dictation key works exactly as it does on X11. Every program you run can then
  read the keyboard too, so decide whether you're comfortable with that.

The AppImage needs `parecord` (from `pulseaudio-utils`, or `libpulse` on Arch) or `pw-record`, which nearly every desktop already has.

## The dictation key

It's **Right Ctrl** on Windows and Linux, and **Right Option** on a Mac. **Settings > Keys > Dictation key** has others: the keys on the right side, F1 to F24, and these:

- **Caps Lock** (Windows, and Linux with X11). While it's the dictation key, it no longer switches to capitals. For capitals, press **Shift + Caps Lock**, and the same again to switch them off.
  To edit by voice, hold Caps Lock first and then Shift. If your keyboard uses Caps Lock to change the language, it can't be the dictation key.
  In Windows programs that run as administrator, LibreWispr doesn't get the key, so there Caps Lock does what it always did.
- **Ctrl + Win**, on Linux **Ctrl + Super** (Windows, and Linux with X11). Hold both, on either side, in any order. The Start menu stays closed. If you press another key within a second, such
  as D for a new desktop, that shortcut works as usual and nothing is dictated.
- **Right Option** (Mac). What you type with it arrives as usual, such as ń, ~, [ or @. So the letters that do something together with the dictation key, such as N for notes, only count once you've held it for a quarter of a second,
  and not at all where you need the character: on a Polish keyboard, Right Option + N is always ń, and on a German or French one it's always ~. The row for that letter in Settings then says so, and you can choose another one.
  If you often type such characters, Right Command or Fn is the better dictation key. The left Option key is never touched.
- **Fn** (Mac). It's also the globe key, which opens the emoji window, changes the input source or starts Apple's dictation. When you choose Fn, LibreWispr sets **Keyboard > Press 🌐 key to** to
  **Do Nothing**, and says so with an **Undo** button. When you choose another dictation key, it goes back to what it was. So do that before you [remove LibreWispr](#removing-librewispr). If pressing Fn twice still
  starts Apple's dictation, change its shortcut under **Keyboard > Dictation**.

On Wayland, the keys are chosen in the desktop's own window, as [described above](#wayland).

### A mouse button

If your mouse has more than two buttons, one of them can do the same as the key: choose **Back**, **Forward** or **Middle** under **Settings > Keys > Mouse button**. Hold it and talk, or press it twice for hands-free. The key goes on working next to it.

- As long as a button is chosen, no other program gets it, so your browser no longer goes back a page with it. The left and the right button can't be chosen.
- If nothing happens, the program that came with your mouse may have given the button another meaning. Set it back to its usual one there, or have it press a key from F13 to F20 and choose that as the dictation key.
- **On Wayland** there is no such setting, because no program can keep a button from the one in front there. KDE Plasma 6 can turn a button into keys by itself: look for the extra buttons in System Settings, on the page for the mouse, and give yours the keys that you dictate with. On Sway and
  Hyprland, have the button run `librewispr press` when it goes down and `librewispr release` when it comes up, as with a key. We haven't tried either yet.

## The pill

The small pill shows that LibreWispr is listening. It is in the middle of the screen's lower edge. If it's in the way there, drag it to another place with the mouse. It stays there, on each screen in its own place, also after a restart or when a screen was unplugged. Clicking it does the same as before.

To put it back, right-click it and choose **Back to its usual place**, or drag it close to there. **Settings > General > Where the pill is** does it for all screens. To see the pill only while you dictate, turn off **Always show the pill** there.

## Something doesn't work

Most of the time it's a permission, the microphone or another program. Where LibreWispr can tell, it says so above the pill, once, with a button that solves it. In the first run, the same stands in the window.

**Nothing happens when I press the key**

- You have to hold it for as long as you talk. Or press it twice, then you can let go.
- On a Mac, LibreWispr needs a permission for it, and an update can take that away. Open LibreWispr's window: it says what to do. [More about it](#macos)
- On a Mac, with F5 or another F-key as the dictation key: it doesn't work in password fields, or as long as **Secure Keyboard Entry** is on in the menu of Terminal or iTerm2. Right Option always does.
- On Windows, a program that runs as administrator is in front, such as the Task Manager. The key does nothing there. Click the pill instead, then paste with Ctrl+V.
- Your keyboard has no right Ctrl, or its F-keys change the volume: choose [another key](#the-dictation-key).

**Another program reacts to the key as well**

- Choose another key in one of the two. VirtualBox, for one, has Right Ctrl as its own key, and other dictation programs that start with the computer may go on listening too.

**On a Mac, the words appear letter by letter**

- macOS doesn't let LibreWispr read what you've copied. It couldn't put that back after a dictation, so it leaves the clipboard alone and types instead. That is slower, and puts everything in one line. Allow it under **System Settings > Privacy & Security > Paste from Other Apps**.

**The microphone is silent, or nobody is heard**

- It's muted, often with a key of the laptop or a switch on the headset. If the system knows about it, the message has a button **Unmute**.
- The system keeps it from LibreWispr. On Windows, the switch is under **Settings > Privacy & security > Microphone** and is called **Let desktop apps access your microphone**. On a Mac, it's in **System Settings > Privacy & Security > Microphone**.
- The laptop is closed. MacBooks switch their own microphone off then.
- It's the wrong one. Right-click the pill and choose **Microphone**.
- On Windows, another program has it to itself. Close that program.

**The words don't arrive**

- LibreWispr says **Copied** if the cursor wasn't in a text box. Click into one and paste, or press **Start a draft** and [go on writing there](recordings.md#drafts).
- The last dictation can be pasted again: press Alt + Shift + Z, on a Mac Control + Command + V, or right-click the pill. If it was cancelled or failed, that brings it back too.
- Remote desktops and virtual machines often take no paste. Right-click the pill and choose **Type the last one if paste fails**.

**The words come out wrong**

- With every "um" in them: the clean-up model isn't running or can't be reached. The **Models** page says why.
- Half in another language: under **Settings > Microphone > Language**, choose **Detect it**. That row is only there if the speech model goes by it.

**It can't be installed, or the download stops**

- "Smart App Control blocked an app that may be unsafe": this part of Windows 11 only lets signed programs run, and has no **Run anyway**. LibreWispr [isn't signed yet](code-signing.md). Don't switch it off just for LibreWispr. It protects you from other programs as well.
- If the network goes away in the middle, the download waits and goes on where it stopped, also after a restart. **Stop**, or **Cancel** on the Models page, ends it.
- The models come from huggingface.co and github.com. Some company networks block them.
- A virus scanner may take away `llama-server`, the program that runs the models. LibreWispr then offers to download it again. Allow it in the scanner first.

### Report a problem

If that isn't it, open **Settings > Report a problem**. LibreWispr puts together what is needed to find the cause: its version, your system and desktop, the models and the graphics chip, the settings you've changed, and what it did last, with times. It also says what is in the way at that moment, such as a muted microphone. Do this soon after it went wrong, and before you quit
LibreWispr, because it remembers the last few minutes only while it runs.

You see the whole text and can change it. It never contains what you said, typed or copied, and no names, files or addresses. LibreWispr itself sends nothing. You choose:

- **Open GitHub** copies the text and opens the form for a new problem in your browser. Paste the text into the last box, and press the green button there. You need an account, and everybody can read what you send.
- **Copy** or **Save**, to send it to somebody in another way.

If LibreWispr doesn't start at all, [write to us](https://github.com/librewispr-org/librewispr-app/issues/new?template=bug.yml) what you see, and which system you have.

## Removing LibreWispr

- **Windows:** **Settings > Apps > Installed apps > LibreWispr > Uninstall**. It asks whether your dictations and recordings, and the models, should be deleted as well, and says how large they are.
- **macOS and GNU/Linux:** this command quits LibreWispr, takes it out of your coding agents and removes it, however you installed it. An AppImage that you've put somewhere yourself is the exception: run `librewispr disconnect` with it, quit it, and delete the file.

  ```sh
  curl -fsSL https://raw.githubusercontent.com/librewispr-org/librewispr-app/main/packaging/install.sh | sh -s -- --uninstall
  ```

  On a Mac, it may also stay in the lists under **System Settings > Privacy & Security**. Take it out there with the minus button.

Your dictations, recordings, words and settings stay, and so do the models, which are several GB. On Windows, tick them in the window that asks. Elsewhere, delete these folders. This can't be undone.

```sh
rm -r ~/Library/Application\ Support/LibreWispr ~/Library/Caches/LibreWispr          # macOS
rm -r ~/.config/librewispr ~/.local/share/librewispr ~/.cache/librewispr               # GNU/Linux
```

If you've used it when it was still called Sotto, the folders are called that. Notes that were saved as files, such as those in Documents, are never deleted.

## From source

```sh
git clone https://github.com/librewispr-org/librewispr-app && cd librewispr-app
uv sync
uv run librewispr
```
