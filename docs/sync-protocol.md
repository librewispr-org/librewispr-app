# How sync works inside

For people who want to check it, or write another app that speaks it. If you only want to use it, read [Sync](sync.md) or [Your own server](self-hosting.md).

**This design is new and has not been independently audited.** If you find a hole, please [report it privately](../SECURITY.md).

- An **account** is a random number and one **content key**. The first device makes both. Another device gets them only when somebody lets it in, with a number to compare on both screens.
- Everything that syncs is an **item**: one word, one snippet, one dictation. Each is sealed by itself with the content key. The server stores them and can't read them.
- Every device that has the content key is a **full member**. It may read, change and delete everything.
- **An account is never repaired. It is left behind.** Whoever loses a device begins a new account, with new keys, from what is on the device in their hands. The other devices join it again. The lost one has the keys of an account that nobody uses any more.

## What each party can and can't do

| | Can | Can't |
| --- | --- | --- |
| **The server**, or whoever copies its disk, its backups or the traffic | See how many devices there are, when and from where each one syncs, how many things are stored, when they change, and their size, rounded up. Hold things back, delete them, or show an older state | Read or change anything, or put anything in |
| **A device in the account**, also a stolen one that is unlocked. **Whoever has the 12 words** | Everything: read, change, delete, fill the account, let others in, replace the 12 words, use the names of your other devices, delete the account on the server | Stop you from starting over. Read what is written after that, or put anything in |
| **Somebody on the network** | See that you sync, and how much. Without HTTPS also use for a day what they see of a login: delete the account on the server, or put another box in the place of the one for the 12 words | Read or change anything, or put anything in |

**What can't be noticed:** that the server hides one device's news from another. To your phone, that laptop looks like one that is switched off. "Last synced" is a hint, and a member can make it up. Whoever comes back with only the 12 words can't tell whether the server shows everything.

**What a member did before you start over comes along.** If a thief changed a snippet, a dictation or a recording, the new account has it as the thief left it, and no device has the text from before: a change by a thief looks like a correction by its owner, and older versions aren't kept. What a thief deleted is still on your devices for up to 30 days. And until a device has joined again, a server that helps the thief can keep the old account going for the two of them: the thief reads what is written on that device, and it gets what the thief makes. That device brings it along: what is new is added, and what differs is asked.

## Keys

All cryptography is [libsodium](https://doc.libsodium.org)'s. `H` is BLAKE2b with 32 bytes of output. `kdf(key, n, label)` is `crypto_kdf_derive_from_key`, with 32 bytes of output. `lock(key, text, bound)` is a random nonce of 24 bytes ‖ XChaCha20-Poly1305 of the text, with `bound` as additional data. `‖` joins bytes. `u32` and `u64` are numbers in 4 and 8 bytes, highest first. Labels that start with "sotto " end with a zero byte.

```
account        16 random bytes
content key    32 random bytes
device         an Ed25519 pair, new for each account, only for logging in to the server
12 words       16 random bytes, written as in BIP 39 (English)
               master  = H("sotto recovery 1" ‖ 16 bytes)
               pair    = Ed25519 from the seed kdf(master, 1, "sottorec"), for logging in like a device
               box     = lock(kdf(master, 3, "sottorec"), account ‖ content key, "sotto words 3" ‖ public key of the pair)
```

The words are shown once and stored nowhere. The server keeps the box. New words replace it, and then the old ones open nothing, unless the server is set back to a backup from before. The device that replaced them notices that and asks for new ones. And whoever has used the old ones has the content key, and that takes starting over.

## Items

```
envelope = 0x03 ‖ lock(kdf(content key, 1, "sottosyn"), padded, "sotto item 3" ‖ account ‖ outer id)
padded   = JSON ‖ 0x80 ‖ zero bytes, up to 512 bytes or the next size of Padmé (at most 12% more)
JSON     = {"kind": …, "data": {…}, "seen": {…}}, or for something deleted {"kind": …, "gone": true, "seen": {…}}
```

The **id** is 16 random bytes and stays with a thing for as long as it exists, also in a new account. The server only sees the **outer id**, which is another one in each account:

```
outer id = b₄ ‖ a₄    with a₀ ‖ b₀ = id, aₙ = bₙ₋₁ and bₙ = aₙ₋₁ xor the first 8 bytes of H(key = kdf(content key, 2, "sottosyn"); n ‖ bₙ₋₁)
```

That is a Feistel cipher with four rounds, n being one byte. The same steps with n from 4 to 1 lead back. So a server and somebody who has the keys of the old account can't tell by the id what has changed in the new one. They can still compare sizes, and long things stand out. A device sends its items in the order of the outer ids, or the order would tell. JSON ‖ 0x80 has at most 2,000,000 bytes.

A device takes an item only if it has **exactly this form**: these fields and no others, and none twice. *Text* is valid Unicode without the character 0, *line* is text without a line break and not empty, *count* a whole number from 0 to 2⁵², *time* seconds since 1970 up to 32·10⁹, *seconds* a number between -10⁹ and 10⁹, *id* 1 to 64 of `A–Z a–z 0–9 _ -`, *yes* 0 or 1. A list of texts and what is in {} has at most 1,000 entries.

| Kind | `data` | The same thing if |
| --- | --- | --- |
| `word` | `word` (line), `sounds` (text: what it gets misheard as, with commas), `source` (`you`, `fixed`, `notes` or `used`), `uses` (count), `near` ({text: count}) | `word` |
| `heard` | `heard` (line), `typed` (text), `n` (count, or below zero if the correction was undone) | `heard`, `typed` |
| `ignored` | `word` (text): deleted by the user, so don't learn it again | `word` |
| `habit` | `said` (line), `typed` (text), `kinds` (list of texts), `fixed` (count) | `said`, `typed` |
| `unwanted` | `said` (line), `typed` (text): a habit that the user deleted | `said`, `typed` |
| `snippet` | `trigger`, `text` (texts), `formatted` (1: mail and documents show what the signs in it mean. 0: they are only letters. null: nobody was asked, and they are letters) | `trigger` |
| `style` | `category` (line), `style`, `note` (texts) | `category` |
| `history` | `ts` (time), `raw`, `text`, `app`, `folder` (texts), `words`, `latency_ms` (counts), `speech_s` (seconds), `polished` (yes), `device` (id of where it was said) | `ts`, `raw` |
| `note` | A recording: `started` (time), `title`, `kind`, `written` (texts), `seconds` (seconds), `private` (yes: never for agents), `parts` (list of [count, seconds, raw text, text, time]), `slides` (list of [count, seconds, text, time]), both with rising counts, `device` (id) | `started` |
| `speakers` | `started` (time), `voices` (list of [count of the part, text], rising), `names` ({text: text}), `device` (id) | `started` |
| `device` | `id` (id), `name` (line, at most 60 letters), `at` (time when it last synced, noted once an hour. 0 if it isn't in this account) | `id` |

An app leaves an item alone if it doesn't know the kind (1 to 20 letters from a to z) or the category of a style. Something new needs a new kind, because a field that an app doesn't know makes the item invalid.

**What isn't sent:** a dictation without text, a recording that is still running or has no parts, such as a draft, sound, and pictures. If only `uses` and `near` have changed, words wait up to an hour and go together, or the server could count which words you use.

## Newer, older, or both

`seen` counts, for each device, how many of its changes are in an item: `{"rJfFDzvT": 2, "qAjb-1Fo": 1}`. A name is the first 8 letters of the device's id. There are 1 to 100 names, with numbers from 1 to 2³²-1. Whoever changes or deletes something, or merges two changes, adds one to its own number, and never uses a number twice for the same thing.

| What comes in has, compared with what is here | |
| --- | --- |
| some higher numbers, none lower | It's newer, and it counts. Changes that weren't sent yet are merged with it |
| some lower numbers, none higher | It's older. The device sends its own again |
| both, or the same numbers and another content | Neither knew of the other. They're merged, and the higher of each number is kept |

It doesn't matter what the server says about the order. If something doesn't open or doesn't have the right form, a device that has the thing sends its own again.

**Merging** goes field by field, compared with what both sides had last. If one side changed a field, that change counts. If both did, or if they never agreed on anything:

| | |
| --- | --- |
| `sounds` | Both lists, the first in front. "The first" is what reached the server first |
| `uses`, `n` | What each side has added is added up. If they never agreed, the one further from zero |
| `near` | The larger count for each word, and of these the 30 largest. Nothing if one side has emptied it, because its history was deleted |
| `kinds`, `fixed`, `source`, `private`, `at` | All kinds; the higher number; the one worth more (`you`, `fixed`, `notes`, `used`); private if one says so; the later time |
| `formatted` | The first's, if somebody was asked there |
| Text of a snippet or a dictation | The first keeps its place. The other one is kept beside it: `sig (Laptop)`, or a dictation at the next free 0.001 seconds later |
| `note` of a style, `written` | Both, with an empty line between them, or the longer one if it has the other in it |
| `title` | Both, with a slash |
| `parts`, `slides`, `voices`, `names` | Those of both, and the first's if both have the same one |
| Everything else | The first's |
| Deleted here, changed there | What a person changed stays. Counts don't bring a word back, and nothing brings back a habit |

If something was deleted and made again, it has a new id. So of all that comes in at once, deletions are taken first, then what is known here, then what is new. If the same thing has two ids otherwise, the lower one stays (not the outer one), and the other is deleted. If two kinds of things have the same id, which only a member can bring about, the one that is here gets a new one.

**What another device has deleted is put aside.** It goes from every list and every search at once, and stays on this device for up to 30 days, where somebody can bring it back. A device does nothing else with a deletion: whatever the kind, however much it is, and for whatever reason. By hand, by age, by a thief, in this account or in one that it joins. After 30 days it's gone, or when the user says so, or when it gets older than this device keeps such things. Each version of a thing has a place of its own there, so nobody can put something else over it and delete that as well. If it's more than 300 MB, later versions go first, and then what came to the device last. So nobody can push out what was there before. Only habits, the names of devices, and what is often said beside a word (`near`) aren't put aside.

Nothing else depends on how much was deleted. If it was a lot at once, Home says so. Somebody who changes things isn't noticed.

What is brought back is a change of this device, and goes to the others as well. The same if somebody has changed something here that another device has deleted. Neither takes over the numbers of the deletion: there may be changes in them that this device has never seen, and on a third device they would be written over. If a device had marked a recording as private, given a voice a name, or noted how a word is misheard, before that was deleted elsewhere, all of it stays when another device brings back an earlier version. That earlier version may have another id, if it comes from a device that had stopped: dictations and recordings are also known by the moment when they were said (`ts`, `started`). If it was said on another device, it belongs to this one from then on, or the other one would delete it again when it's too old there.

## Starting over

The device in your hands

1. fetches all that the old account has and this device doesn't: what is new, and what it doesn't show, because that is switched off here or was too old to keep. If that doesn't work, it says so, and the user tries again or goes on without it. Nothing that the server says can keep somebody in the old account,
2. makes a new account number, content key, device pair and 12 words, and registers them. If it can log in to the old account, it needs no invitation. The server then marks the old account as ended: it takes no items any more, and is deleted after 30 days, or when the user says that all devices have joined,
3. sends everything that is on it, and what it has fetched in the first step. Ids stay. What was deleted comes along, as an id without content. `seen` begins again.

After that, it reads nothing from the old account any more. Whoever has the old keys could go on writing there.

Nothing in this depends on what the old account holds, or on what another device or the server says about it. The others hear from the server that their account has ended. **That is only a hint.** It changes nothing on them. To join, they need the code from the device in the user's hands and the number on both screens.

**Joining, with things on it.** A device sends everything that it has before it lets another one in. The new one looks at all of that before it sends anything:

- What the account doesn't have is added, also what was deleted. What is the same on both is one thing.
- If a text differs (`text`, `written`, `title`, `trigger`, `word`, `note`, `style`, `names`, `parts`, `slides`), the account's counts. The device's own stays on it, and is shown once next to the other, with "Use this one". `names` only differ if the same voice has two. The rest is merged as above, so a recording that is private on one side is private.
- What was deleted in the account is put aside here, also if this device had changed it.
- What is switched off on it keeps its id, and is looked at in the same way when it's switched on, however much later. So what was deleted meanwhile doesn't come back as something new.

A device that stops before it has seen all of the account stops without looking at the rest, or that would take the place of what is on it. And it only stops when nothing waits to be chosen any more. After that it knows no ids: if it joins again, everything on it is new.

Setting up, starting over, joining, and getting in with the 12 words are the same step on the device: it has an account and a key, and looks at everything in it. After the 12 words, history and recordings are switched on if the account has any. An account from version 0.9 is left behind in the same way. Nothing in it is read.

## Letting a device in

The server passes notes between two devices in a **room**, for 10 minutes. Its code is 8 characters out of `0123456789ABCDEFGHJKMNPQRSTVWXYZ`, made by the device that is in, and shown as `K7QM-2XPD`. However somebody types it, small letters, dashes and spaces don't matter, O is 0, and I and L are 1. A is the device that is in, B the new one.

```
1  B → A   H("sotto join commit 1" ‖ b_public)            a, b: X25519 pairs, made for this only
2  A → B   a_public
3  B → A   b_public                                       A checks it against note 1
   both    s = H(key = link key or none; "sotto join 1" ‖ code ‖ a_public ‖ b_public ‖ X25519(a, b))
           number = first 8 bytes of kdf(s, 1, "sottojoi") mod 1,000,000, always with six digits
   people  compare the number, and say on both that it's the same
4  B → A   lock(kdf(s, 2, "sottojoi"), device key of B, "sotto join message 3")
   A       tells the server that this key may log in
5  A → B   lock(kdf(s, 3, "sottojoi"), account ‖ content key, "sotto join message 3")
6          empty, from either: stop
```

Because of note 1, somebody in between has one chance in a million, and a failed try shows as different numbers. A QR code or link also carries a random **link key** of 32 bytes, which never goes through the server. Then nobody gets in between, even if people don't compare. The link is `sotto:join?server=…&room=…&key=…`, with each of the three exactly once.

## Requests

HTTPS, or `http://` for addresses that can't be on the internet: `localhost`, names that end in `.localhost` or `.local`, 127.0.0.0/8, ::1, 10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 169.254.0.0/16, fc00::/7, fe80::/10 and 100.64.0.0/10 (Tailscale). Those are never asked through a proxy.

What is sent and answered are the bytes in this table and nothing else. The number after a name is its length. Whatever is longer, shorter or out of range is refused as a whole. So is an answer with a `Content-Encoding`: a few bytes could unpack to gigabytes. Requests with a star need `Authorization: Bearer` with the token as base64url, without padding.

| | Send | Get |
| --- | --- | --- |
| `POST /v3/challenge` | | challenge 32 |
| `POST /v3/login` | public key 32 ‖ challenge 32 ‖ signature 64 | token 56 ‖ run 8 ‖ account 16 |
| `POST /v3/accounts` | account 16 ‖ public key 32 ‖ the words' public key 32 ‖ box 88 ‖ invitation (nothing, or its 20 characters, like those of a code). With the token of the account that is left, if there is one | |
| `GET /v3/items?after=N` * | | ended 1 ‖ more 1 ‖ newest u64, then for each item: id 16 ‖ number u64 ‖ length u32 ‖ envelope |
| `POST /v3/items` * | for each item: id 16 ‖ over u64 ‖ length u32 ‖ envelope. At most 500 items and 9,000,000 bytes | for each item u64: its new number, 0 if something else is there now, or 2⁶⁴-1 if there's no room for it |
| `POST /v3/devices` * | public key 32: this one may log in too | |
| `GET /v3/words` * | | box 88 |
| `POST /v3/words` * | the words' public key 32 ‖ box 88, in the place of the ones before | |
| `POST /v3/rooms` * | code 8 | |
| `POST /v3/room` | code 8 ‖ which 1 (1 to 6) ‖ note (at most 100). Each once, or the same again | |
| `GET /v3/room?code=…` | | for each note: which 1 ‖ length 1 ‖ note |
| `DELETE /v3/account` * | | |

- **Logging in:** the signature is over `"sotto login 1" ‖ challenge ‖ host`, where host is the name in the `Host` header, in lower case and without the port. So one server can't use your login at another. The device checks that the account in the answer is its own. A token works for a day. A public key belongs to one account only.
- **Numbers:** the server counts every change in an account from 1, and an item has the number of its last change. `over` is the number of what a change replaces, 0 if there is nothing. If something else is there now, the device fetches that, merges, and tries again. The numbers in an answer rise, are higher than `after`, and at most `newest`. With `more`, there is at least one item, and the device asks again after the last one.
- **`run`** is random, and new each time the server starts. If it has changed, a backup may have been restored. The device looks at everything again, sends what the server has lost or has in an older state, and tells the user about it.
- **`ended`** is 1 if somebody has started over or deleted the account.
- **New accounts:** an invitation works once. There may be 5 accounts at the same time that go back to one invitation. After that, starting over needs a new one. If the answer got lost, the same request once more is fine.

A refusal has another status than 200, and `{"error": …}`: `log in` (get a new token), `unknown` (this key isn't in any account), `signature` (the server doesn't go by that name), `invitation`, `ended` (this account takes nothing any more), `no words` (it has no box), `too many` (it has 100 devices), `room` (no such code), `taken`, `too big`, `slow down`, `busy`, `not understood`, `no such thing` (also what an older server says to all of this), `server trouble`. What the server writes is never shown to people.

**One round:** log in if there is no token, fetch everything after the last number, merge, then send what the server doesn't have. The server keeps account numbers, public keys, items, the box, hashes of invitations, and when an account has ended. Nothing else.

## Choices, and why

- **Starting over, not removing.** Two earlier designs tried to take a device out of an account that goes on. Then the devices have to agree on who belongs, on what the removed one did until when, and on what a server may be hiding, and the thief is a member of all of that. Leaving depends on nothing that a thief or a server says.
- **Items aren't signed.** Whoever has the content key may write. That's your own devices.
- **Joining compares numbers** and doesn't use a password protocol (PAKE), because libsodium has none and this needs only X25519 and a hash.
- **Bytes and not JSON around the envelopes,** because two programs that read JSON don't always read the same.
- **Not Signal's or MLS's protocol.** They also protect old messages if a key leaks later. A new device here has to read everything old.

[sync-vectors.json](sync-vectors.json) has fixed keys and results for every step, items and requests that are fine, and many that must be refused. `tests/test_sealed.py` checks the app against it, and `server/vectors_test.go` the server. An app in another language should pass the same file.
