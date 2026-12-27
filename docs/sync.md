# The same LibreWispr on all your devices

LibreWispr can keep your words, snippets and styles the same on every device you use, and your history too if you want. Dictate on one, and pick up on the other.

It goes through a server that you run yourself, for example on a Raspberry Pi. [Your own server](self-hosting.md) shows how, in about five minutes. Without a server, nothing changes: LibreWispr works as it always did.

**Sync is new, and nobody outside the project has audited it yet.** The design is [written down](sync-protocol.md), so that anyone can check it.

**A device was stolen?** [Do this now](#a-device-is-lost-or-stolen)

## What syncs

| | |
| --- | --- |
| Your dictionary, and what LibreWispr has learned | Always |
| Snippets | Always |
| Formal or casual, and your own wishes for each kind of app and for notes | Always |
| History | Only if you switch it on |
| Recordings: text, notes and who said what | Only if you switch it on |
| Sound, and pictures of slides | Never. They stay where they were recorded |
| API keys, server addresses for models, the microphone, the dictation key and other settings | Never |

History and recordings have a switch on each device. A dictation goes from one device to another only if both have it on.

## Who can read it

Your devices lock everything before they send it, and only your devices have the key. The server can't open it, and neither can someone who steals the server or its backups.

The server does see how many devices you have, when they sync and from which address, how many things you've stored, and roughly how big they are. From that it can guess some of what they are, for example that something long is a recording. [The full list](sync-protocol.md#what-each-party-can-and-cant-do)

**Every device that you let in can do everything:** read, change and delete. That goes for a stolen one too, if somebody can unlock it. It stays in until you [start over](#a-device-is-lost-or-stolen).

## Set it up

You need a server and an invitation from it. On your own server, [this command](self-hosting-upkeep.md#more-people) makes one. If someone else runs the server, ask them.

1. Open **Settings**, find **Devices** and choose **Set up**. Paste the invitation.
2. LibreWispr shows 12 words. **Write them down on paper** and keep them somewhere safe. If you ever lose all your devices, they're the only way back. Nobody can reset them, and whoever has them can read everything.
3. That's it. LibreWispr now syncs by itself, a few seconds after something changes, and looks for news every minute.

## Add another device

1. On the device that already syncs, choose **Connect another device**. It shows a QR code and a link.
2. On the new one, choose **Join my other devices** and paste the link. If you can't copy the link, choose **Type a code instead** and type in what you see. The QR code is for phones, and there's no LibreWispr for phones yet.
3. Both devices now show a number. If it's the same, say so on both. If it isn't, choose **No**: someone may be in between.

What was already on the new device stays, and is added to the rest. If something is on both with different words, the version of your other devices counts. The one from the new device is kept and shown once, with **Use this one** next to it.

## A device is lost or stolen

Do this on any other device of yours, as soon as you can:

1. Open **Settings > Devices** and choose **Remove a device or start over**, then **Start over now**. This device begins a new account with new keys, and everything that is on it goes there. **From that moment, the stolen device gets nothing new and can change nothing,** whatever it or the server does.
2. Write down the 12 new words. The old ones only open the old account.
3. Your other devices say that their account has ended. Choose **Connect another device** on the first one and **Join again** on each of them. It takes half a minute each, and nothing on them is lost.
4. When all have joined, choose **All have joined**. That deletes the old account on the server. Otherwise the server does it after 30 days.

What was already on the stolen device is still on it. LibreWispr can't delete that from a distance. A screen lock and disk encryption are what protect it.

If somebody has used the device before you started over, look through your snippets and styles. What they changed came along. If they deleted a lot at once, your other devices haven't deleted it, but ask you first.

**The server wants an invitation?** Somebody may have used up what your account may do. Whoever runs the server can make one, and you paste it in the same place.

**All your devices are gone?** Install LibreWispr on a new one, choose **Use the 12 words**, and enter your server's address and the words. Then start over, as above.

**Sold it, or gave it away?** Choose **Stop on this device** there before. If you forgot, start over.

## Pick up where you left off

With history switched on, your last dictations from other devices are in the list, marked with the device's name. You can search, copy and correct them like your own.

It also works for a project. Say you talked to a coding agent on your laptop and now sit at your desktop. In the project's folder there, run:

```sh
claude "$(librewispr recap)"
```

You get everything you said in the last session, also when that was on the laptop. LibreWispr recognises the project by the name of its folder, so the folder has to be called the same on both. Files don't sync, so use git for those.

## Good to know

- **Offline** everything works as usual. LibreWispr catches up when it can.
- **Deleting** something deletes it on all devices that sync it. **Delete history** too. The server drops it as well, but backups of the server still have the sealed copy.
- **If more than 20 things and a tenth of all vanish at once** because of another device, LibreWispr asks before it deletes them here.
- **"Keep for"** counts for what you dictate on that device. After that time it's deleted everywhere. What came from other devices then goes from this device only.
- **If you change the same thing on two devices** while one is offline, nothing is lost quietly. Two different texts for one snippet both stay, one with the device's name behind it. [All the rules](sync-protocol.md#newer-older-or-both)
- **Deleted here, changed there:** if you changed it by hand, it stays.
- **"Last synced"** next to a device is what that device says of itself, about once an hour.
- A recording syncs up to about 15 hours of talking. A longer one stays on its device, and LibreWispr says so.
- A recording that you marked private stays private on all your devices, so LibreWispr doesn't hand it to agents there either.
- **Lost the paper with the 12 words?** **More > New 12 words.** If somebody may have used them, start over instead.

## If you used sync with version 0.9

Sync works in a new way since 0.10, and your account from before has to begin once more. Nothing is lost, because everything is on your devices.

1. If you run the server, [update it](self-hosting-upkeep.md#updates).
2. Update LibreWispr on one device. Under **Settings > Devices**, choose **Start over here**, and write down the new 12 words.
3. Update the others and join them to the first one. What they had changed meanwhile comes along.

If all your devices are gone and you only have the 12 words from version 0.9, get back in with version 0.9 and its server first, and update then.

## Stop

**Settings > Devices > More > Stop on this device.** What's on the device stays. To delete everything from the server too, choose **Delete everything on the server**. Your other devices then stop syncing and keep what they have.

## In the terminal

`librewispr sync` shows how things stand. Everything above works there too:

```sh
librewispr sync setup 'sotto:setup?server=…&invite=…'   # the link from your server
librewispr sync connect                                 # shows a QR code and a link for the other device
librewispr sync join                                    # on the other device. It asks for the link
librewispr sync history on
librewispr sync startover                               # a device was stolen
```

`librewispr sync help` lists the rest.

## If something is wrong

| LibreWispr says | What it means |
| --- | --- |
| Can't reach the server | It's off, or this device has no internet. LibreWispr keeps trying |
| One of your devices has started over | [Join it again](#a-device-is-lost-or-stolen). If none of yours did that, start over on this one |
| The server doesn't know this computer any more | The server was set up again, your account was deleted, or a backup from before this device joined was restored. Join another device that still syncs. If there is none, start over here |
| The server went back to an older state | Normal after restoring a backup: your devices put back what's missing. If nobody restored one, ask whoever runs the server |
| … on the server were damaged | Something there isn't as your devices sent it. What this device has of that, it sends again. If it keeps happening, check the server's disk, or start over |
| There's no room left on the server | Everything that fits goes on syncing. Delete something, or ask for more room |
| The server is older than this LibreWispr | [Update the server](self-hosting-upkeep.md#updates) |
