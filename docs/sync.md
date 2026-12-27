# The same LibreWispr on all your devices

LibreWispr can keep your words, snippets and styles the same on every device you use, and your history too if you want. It goes through a server that you run yourself, for example on a Raspberry Pi. [Your own server](self-hosting.md) shows how, in about five minutes. Without a server, nothing changes.

**Sync is new, and nobody outside the project has audited it yet.** The design is [written down](sync-protocol.md), so that anyone can check it.

**A device was stolen?** [Do this now](#a-device-is-lost-or-stolen)

## What syncs

| | |
| --- | --- |
| Your dictionary, and what LibreWispr has learned | Always |
| Snippets | Always |
| Formal or casual, and your own wishes for each kind of app and for notes | Always |
| History | Only between devices that both have it switched on |
| Recordings: text, notes and who said what | Only between devices that both have them switched on |
| Sound, and pictures of slides | Never. They stay where they were recorded |
| API keys, server addresses for models, the microphone, the dictation key and other settings | Never |

## Who can read it

Your devices lock everything before they send it, and only your devices have the key. The server can't open it, and neither can someone who steals the server or its backups. The server does see how many devices you have, when they sync and from which address, how many things you've stored, and roughly how big they are. [The full list](sync-protocol.md#what-each-party-can-and-cant-do)

**Every device that you let in can do everything:** read, change and delete. That goes for a stolen one too, if somebody can unlock it. It stays in until you [start over](#a-device-is-lost-or-stolen).

## Set it up

You need a server and an invitation from it. On your own server, [this command](self-hosting-upkeep.md#more-people) makes one. If someone else runs the server, ask them.

1. Open **Settings**, find **Devices** and choose **Set up**. Paste the invitation.
2. LibreWispr shows 12 words. **Write them down on paper** and keep them somewhere safe. If you ever lose all your devices, they're the only way back. Nobody can reset them, and whoever has them can read everything.

LibreWispr now syncs by itself, a few seconds after something changes, and looks for news every minute.

## Add another device

1. On the device that already syncs, choose **Connect another device**. It shows a QR code and a link.
2. On the new one, choose **Join my other devices** and paste the link. If you can't copy the link, choose **Type a code instead** and type in what you see. The QR code is for phones, and there's no LibreWispr for phones yet.
3. Both devices now show a number. If it's the same, say so on both. If it isn't, choose **No**: someone may be in between.

What was already on the new device stays, and is added to the rest. If something is on both with different words, the version of your other devices counts. The one from the new device is kept and shown once, with **Use this one** next to it.

## A device is lost or stolen

Do this on any other device of yours, as soon as you can:

1. Open **Settings > Devices** and choose **Remove a device or start over**, then **Start over now**. This device begins a new account with new keys, and everything that is on it goes there. **From that moment, the stolen device gets nothing new from this one and can change nothing on it,** whatever it or the server does.
2. Write down the 12 new words. The old ones only open the old account.
3. Your other devices say that their account has ended. Choose **Connect another device** on the first one and **Join again** on each of them. It takes half a minute each, and nothing on them is lost. Do it soon: until a device has joined again, it still uses the old keys. If whoever has the stolen device also controls the server, they could go on reading what you dictate there.
4. When all have joined, choose **All have joined**. That deletes the old account on the server. Otherwise the server does it after 30 days. What wasn't on this device, such as a history that is switched off here, has gone along into the new one.

What was already on the stolen device is still on it. LibreWispr can't delete that from a distance. A screen lock and disk encryption are what protect it.

If somebody has used the device before you started over, two things are different:

- **What they deleted** is still on your other devices, for up to 30 days. Choose **Bring back** under **Deleted on your other devices**.
- **What they wrote over is gone.** Whoever had the device could change everything that syncs: words, snippets and styles, and also the text of your dictations and recordings if those sync. Your other devices took that over, as they take over what you correct yourself, and none of them keeps the text from before. LibreWispr can't bring it back. So look through what matters to you.

- **"The newest changes … may be missing"?** LibreWispr fetches everything from the old account before it leaves it, and that didn't work. Try again. If it still doesn't, choose **Start over without them**. What only the old account has is lost then after 30 days, unless one of your other devices has it.
- **The server wants an invitation?** Whoever runs it can make one, and you paste it in the same place.
- **All your devices are gone?** Install LibreWispr on a new one, choose **Use the 12 words**, and enter your server's address and the words. Everything comes back, also your history and your recordings if you had switched them on. Then start over, as above.
- **You give a device away?** Choose **Stop on this device** there before. If you forgot, start over.

## Good to know

- **Offline** everything works as usual. LibreWispr catches up when it can.
- **Deleting** something deletes it on this device for good, and takes it out of the lists and searches of all others and from the server. Backups of the server still have the sealed copy. **The others keep it for up to 30 days,** in case it wasn't you. **Settings > Devices** shows how much that is. You can bring it back there, day by day, or delete it for good at once. If it's a lot, Home says so.
- **"Keep for"** counts for what you dictate on that device. After that time it goes from all of them, and the others keep it for up to 30 more days, out of sight. What came from other devices goes from this device only. If you want something to be gone everywhere after a week, choose a week on all of them: what a device puts aside doesn't get older than that either.
- **If you change the same thing on two devices** while one is offline, no text is lost. Two different texts for one snippet or dictation both stay, a snippet with the device's name behind it. If one of them deletes what the other changes by hand, it stays. Of small things only one counts: the name of a speaker, formal or casual, and how a word is spelled. [All the rules](sync-protocol.md#newer-older-or-both)
- **"Last synced"** is what a device says of itself, about once an hour.
- **Forget what you've learned** works on all devices, but each goes on counting what it hears. So choose it on every one of them, or a word is learned again the next time you say it there.
- **A recording** syncs up to about 15 hours of talking. One that you marked private stays private on all your devices, so LibreWispr doesn't hand it to agents there either.
- **Lost the paper with the 12 words?** Choose **More > New 12 words**. If somebody may have used them, start over instead.
- **A project on another computer:** with history switched on, `claude "$(librewispr recap)"` in a project's folder gives a coding agent what you said in the last session there, also if that was on another device. The folder has to be called the same on both. Files don't sync, so use git for those.
- **To stop,** choose **More > Stop on this device**. What's on it stays. If it joins again later, all of that is added to the rest, also what you've deleted on the others meanwhile. **Delete everything on the server** also ends sync on your other devices, and they keep what they have.

## If you used sync with version 0.9

Sync works in a new way since 0.10, and your account from before has to begin once more. Nothing is lost, because everything is on your devices.

1. If you run the server, [update it](self-hosting-upkeep.md#updates).
2. Update LibreWispr on one device. Under **Settings > Devices**, choose **Start over here**, and write down the new 12 words.
3. Update the others and join them to the first one. What they had changed meanwhile comes along.

If all your devices are gone and you only have the 12 words from version 0.9, get back in with version 0.9 and its server first, and update then.

## In the terminal

`librewispr sync` shows how things stand, and `librewispr sync help` lists what else there is:

```sh
librewispr sync setup 'sotto:setup?server=…&invite=…'   # the link from your server
librewispr sync connect                                 # shows a QR code and a link for the other device
librewispr sync join                                    # on the other device. It asks for the link
librewispr sync startover                               # a device was stolen
```

## If something is wrong

| LibreWispr says | What it means |
| --- | --- |
| Can't reach the server | It's off, or this device has no internet. LibreWispr keeps trying |
| The server's certificate isn't valid | It has run out, or the clock of this device is wrong. [How the server gets one](self-hosting-https.md) |
| Nothing has synced for more than a week | **Settings > Devices** says why. Often the server has a new address, or is off |
| This account has ended | One of your devices has started over, or deleted everything on the server. [Join it again](#a-device-is-lost-or-stolen). If none of yours did that, start over on this one |
| The server doesn't know this computer any more | The server was set up again, your account was deleted, or a backup from before this device joined was restored. Join another device that still syncs. If there is none, start over here |
| The server went back to an older state | Normal after restoring a backup: your devices put back what's missing. If nobody restored one, ask whoever runs the server |
| … on the server were damaged | Something there isn't as your devices sent it. What this device has of that, it sends again. If it keeps happening, check the server's disk, or start over |
| There's no room left on the server | Everything that fits goes on syncing. Delete long recordings, or ask for more room. What was left out is sent as soon as there is some. Deleting short dictations doesn't help, because the server also has to remember that they're gone |
| The server is older than this LibreWispr | [Update the server](self-hosting-upkeep.md#updates) |
