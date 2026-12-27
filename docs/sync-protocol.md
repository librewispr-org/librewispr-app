# How sync works inside

For people who want to check it, or write another app that speaks it. If you only want to use it, read [Sync](sync.md) or [Your own server](self-hosting.md).

**This design is new and has not been independently audited.** If you find a hole, please [report it privately](../SECURITY.md).

## In short

- Every device has its own keys. The first device makes the account's **content key**. Devices pass it to each other, locked for one device at a time. The server never gets it.
- Everything that syncs is an **item**: one word, one snippet, one dictation. Each is sealed by itself in an **envelope** and gets a random id.
- Who belongs to the account is written in a **register**: numbered pages, each signed by a device that was on the page before. The server stores them and can't write one.
- Removing a device writes a page with a new content key that the removed device doesn't get.
- Devices sign short **receipts** of what they have seen, so they can tell when a server shows them different things.
- All cryptography is [libsodium](https://doc.libsodium.org)'s. Nothing here is a new cipher, only a way of putting known ones together. That is also where mistakes are most likely.

## What each party can and can't get

| | Can | Can't |
| --- | --- | --- |
| **A curious server**, or someone who copies its disk or backups | See what is listed below | Read or change any item, or find out names of devices. It isn't told what kind of thing an item is, but size and time often give it away |
| **A hacked or hostile server** | All of that, and refuse, delete, delay, or hide new things from some of your devices (see "What can't be noticed"), or tell a device that it was removed when it wasn't (see [Requests](#requests)) | Read items, make up items, swap or mix them, bring back an old version of something a device has seen, add a device, or keep a removed device's key in use on a device that knows about the removal |
| **Someone on the network** | With HTTPS: see that you use this server, when, and how much. Without: also what the server sees, disturb it, and use a login to delete the account on the server | Read or change items. Take over the joining of a device, if you compare the numbers |
| **A stolen laptop, unlocked or without disk encryption** | Everything on it, as with every app, and everything that syncs until you remove it | Read anything written after it was removed, once your other devices know of it, and you have also removed what it let in. Get the recovery phrase: it isn't stored on any device. But it can put a new one in its place, and your other devices tell you |
| **A lost phone, locked** | Nothing, as long as the phone's own encryption holds | |
| **Someone with your recovery phrase and your server's address** | Everything. It's a spare key | Anything written after you made a new phrase |

**What the server sees:** a random account number; how many devices, their public keys, and when one joined or left; how many items, their ids, how often each one changes, which device changes it, and their size, rounded up; when each device talks to it, from which network address, and which version of the app it has. Someone who watches for long can guess when you
work and how much you dictate, and often what an item is: a recording is long, a word is short, and the counts of your words come once an hour, all together. The server program doesn't write times or addresses down, but whoever runs it could.

**Not protected:** a device with malware on it, what a device keeps in its own files (LibreWispr's database and keys are readable by your user account), and the moment a text leaves LibreWispr. A device that was removed keeps what it already had.

## Keys

| Key | Made by | Kept | For |
| --- | --- | --- | --- |
| Device: Ed25519 and X25519 pairs | Each device | On that device only | Signing pages and receipts, logging in; receiving the content key |
| Content key, numbered 1, 2, 3… (32 random bytes). The number is called the **epoch** | The device that sets up, or that removes another | On every device | Sealing items |
| Recovery phrase: 16 random bytes, as 12 words ([BIP 39](https://github.com/bitcoin/bips/blob/master/bip-0039.mediawiki), English) | The device that sets up | On paper only | An Ed25519 and an X25519 pair worked out from it. It acts as a device that is never switched on |

The server recognises devices by their public Ed25519 key. From that, nobody can work out a private key, and signing keys and content keys have nothing to do with each other.

Notation: `H` is BLAKE2b with 32 bytes of output (`crypto_generichash`). `kdf(key, n, label)` is `crypto_kdf_derive_from_key` with 32 bytes of output and an 8-letter label. `u64` is 8 bytes, highest first. `‖` joins bytes. Labels in quotes that start with "sotto " end with a zero byte.
In JSON, bytes are base64url without padding, and anything that isn't written exactly that way is refused. Versions, epochs and the like are whole numbers below 2⁵². Signatures are always over the bytes as sent, so nobody has to agree on how to write JSON.

```
phrase:   master = H("sotto recovery 1" ‖ 16 bytes)
          Ed25519 pair from seed kdf(master, 1, "sottorec")    (crypto_sign_seed_keypair)
          X25519 pair from seed  kdf(master, 2, "sottorec")    (crypto_box_seed_keypair)
content:  item key = kdf(content key, 1, "sottosyn")
          past key = kdf(content key, 2, "sottosyn")
```

## Items and envelopes

An item is JSON: `{"kind": "snippet", "data": {"trigger": "…", "text": "…"}, "seen": {"rJfFDzvT": 2}}`, or `{"kind": "snippet", "gone": true, "seen": …}` once deleted. [`seen`](#whose-changes-are-in-it) says whose changes are in it. The JSON is padded (a byte `0x80`, then zeros) to 256 bytes, or, when longer, to the next [Padmé](https://lbarman.ch/blog/padme/) size, which adds at most 12%. The `0x80` counts, so 255 bytes of JSON still fit into the smallest size. With it, an item may have 2,000,000 bytes before the zeros.

An item counts as [damaged](#noticing-a-server-that-misbehaves), even if it opens, when `seen` is missing or has something else in it than whole numbers from 0 up, or when its kind or one of the kind's fields is missing.

```
envelope = 0x01 ‖ nonce ‖ XChaCha20-Poly1305(item key, nonce, padded JSON, bound)
nonce    = 24 random bytes
bound    = "sotto item 1" ‖ account (16 bytes) ‖ id (16 bytes) ‖ version (u64) ‖ epoch (u64)
mark     = H(envelope)
```

The server gets `id`, `version`, `epoch` and the envelope. An envelope under another id, version, epoch or account doesn't open. The kind is inside, so it's bound too, and the server doesn't learn it. Ids are random. Two devices that add the same word at the same moment
make two items, and the devices tidy that up: the one with the lower id stays, with what was in both, and the other one is deleted. An item that was never sent just takes the id of the one that is on the server. (Ids worked out from the word would avoid this, but would let a removed device and the server test guesses together.)

| Kind | `data` | The same thing if |
| --- | --- | --- |
| `word` | `word`, `sounds` (what it gets misheard as, with commas), `source` (`you`, `fixed`, `notes` or `used`), `uses`, `near` (`{word: count}`) | `word` |
| `heard` | `heard`, `typed`, `n`: this was heard, that was meant, so often. Below zero: the correction was undone | `heard` and `typed` |
| `ignored` | `word`, in lower case: deleted by the user, so don't learn it again | `word` |
| `habit` | What this person writes instead of what they say: `said` and `typed` (`<1>` stands for any number, the same one on both sides), `kinds` (of text it belongs to, as in `style`), `fixed` (in how many corrections it was seen) | `said` and `typed` |
| `unwanted` | `said`, `typed`: a habit that the user deleted, so don't learn it again. `(earlier dictations)` and an empty `typed`: don't show earlier corrections to the clean-up model | `said` and `typed` |
| `snippet` | `trigger`, `text`, and `formatted` if the text has Markdown in it and somebody was asked: 1 if mail and documents show what its signs mean, 0 if they are only letters. Without it, they are letters | `trigger` |
| `style` | `category` (`chat`, `work`, `email`, `prompts`, `other`, or `notes` for written notes), `style` (`formal`, `casual`…), `note` (the user's own wishes). No item means that nothing was changed from the default | `category` |
| `history` | `ts` (seconds since 1970), `raw` (as heard), `text`, `app`, `words`, `speech_s`, `latency_ms`, `polished` (0 or 1), `folder` (of the project, or empty), `device` (where it was said) | `ts` and `raw` |
| `note` | A recording: `started`, `title`, `seconds`, `kind` (`lecture`, `meeting`, `talk`), `written` (Markdown), `private` (1: never for agents), `parts` (`[number, second, raw, text, clock]`), `slides` (`[number, second, text, clock]`), `device`. `clock` is when it was said, in seconds since 1970, or 0 | `started` |
| `speakers` | Who speaks in a recording: `started` (the recording's), `voices` (`[number of the part, who]`, with `you`, `call`, or `s1`, `s2`… for voices that were told apart), `names` (`{"s1": "Priya"}`, as typed by the user), `device`. In `written`, they are always "Speaker 1", and apps fill in the names. It can arrive before its recording | `started` |
| `device` | `id` (its public signing key), `name` | `id` |

`ts` and `started` tell things apart, so they have to keep every digit: they are 64-bit floating point numbers, and an app writes them so that exactly the same number is read again.

An app leaves kinds alone that it doesn't know. It would lose fields that it doesn't know as soon as it changes the item, so something new needs a new kind. The one exception is `formatted`: if it's missing in a change, a device that knows the snippet keeps what it has.

**What isn't sent:**

- A dictation without `text`, because it couldn't be transcribed yet. A recording without `parts`. `speakers` with fewer than two different voices.
- A recording that is still running, and who speaks in it. Both go when it's done.
- The sound, and the pictures of slides. A slide without text stays out of `slides`.
- **`uses` and `near`, more often than once an hour.** They change with every dictation, and the server could count how many of your words you just used. So if nothing else has changed in words that the server already has, all of them wait and go together. When something else changes in a word, its counts go along.

**Things that are too old for one device.** If someone keeps dictations or recordings only for some days, what was made on that device is deleted everywhere after that time. What came from others is only put away there: nothing is sent, the device still remembers its version, mark and `seen`, and doesn't show newer versions either.

A change names the version that it replaces (`over`), which is the one that the server has now. Its own version is one higher than that, or than the highest that this device has ever seen of the item, if that's more. The two differ after a backup was restored: if the device has seen version 7, and the server has 2 again, the change is version 8 and replaces 2.
The server refuses a change if `over` isn't what it has, and the device then fetches the other change and [merges](#when-two-devices-change-the-same-thing). The epoch has to be the current one.

## The register

```
body  = {"v": 1, "account": …, "n": 3, "before": H(body of page 2), "epoch": 2,
         "devices": [{"sign": …, "box": …, "key": …}, …],
         "ways": [{"kind": "phrase", "sign": …, "box": …, "key": …}],
         "past": …, "seq": 812, "inventory": …}
page  = {"body": …, "by": who signed, "sig": Ed25519("sotto page 1" ‖ body), "proofs": {way: Ed25519("sotto way 1" ‖ body)}}
```

- `key` is the current content key, locked for that one device with `crypto_box_seal`.
- `ways` are other ways in. Today that's the phrase. An app keeps kinds that it doesn't know, locks new keys for them too, and shows them in the list of devices, where they can be removed. The same goes for a second phrase next to the first. When the user makes a new phrase, every other way in goes, known or not.
- `past` holds the earlier content keys, locked with the current one: `nonce ‖ XChaCha20-Poly1305(past key, nonce, JSON list, "sotto past 1" ‖ account ‖ epoch (u64))`. The list has them as base64url, the oldest first. So a new device can read everything, and a removed one gains nothing. In epoch 1 there are none, and `past` is empty.
- `seq` is the number of the newest change on the server at that moment.
- `inventory` is the hash of the list of everything on the server at that moment: `id ‖ version (u64) ‖ mark` for each item, sorted by id. The list goes to the server along with the page. It holds nothing that the server doesn't know.
- Page 1 has epoch 1 and `seq` 0, `before` and `past` are empty, and `inventory` is the hash of an empty list, `H` of nothing.
- A page has room for 100 devices and ways together, and its body for 100,000 bytes.

A device accepts the next page only if all of this is true:

1. It's signed by a device or a way in on the page before.
2. Account, number and `before` fit, and the epoch is the same or one higher.
3. If a device or a way in is gone, the epoch is one higher. A device that stays keeps its `box`, and a way in that stays keeps its `box` and `kind`. Otherwise somebody could put their own key in the place of the phrase's, get every new content key, and make the words worthless.
4. Each new way in has signed too (`proofs`).
5. Nobody is on it again who was removed on an earlier page. A device that joins again has new keys, so this only happens if somebody tries something.

**Who was removed stays removed.** A device remembers the public keys of everyone who was ever on a page that it had and isn't any more, and a hash of each content key that one of them knows. It keeps both when it takes over another register (see below), because the server may show a list from before the removal. Whenever the key in use is one that somebody knows who is gone, or somebody who is gone is on the newest page, the device writes a page without them and with a new content key, before it seals anything else. This also covers a device that leaves by itself: it writes the page without itself and so makes the key for the others, and the first of them that reads the page makes another one.

Where the first page comes from: the first device made it. A joining device gets the hash of the newest page from the device that lets it in. Someone with the phrase trusts the page that carries a proof by that phrase, and checks every page after it.

**Two next pages.** When a backup of the server is restored, its register is shorter than what some devices have. A device that logs in compares: if the server only forgot the newest pages, the device puts them back. If another device has written a different page there first,
that one counts, as long as whoever signed it is still trusted by this device. The device takes over the server's register, and does its own changes once more in a new page on top of it, before it sends anything else: it removes again everyone who was removed, with a new key, and lets in again whom it had let in. It also takes a new key if that register goes on with one that a removed device knows, even if that device isn't on it.
A new phrase can't be put back that way, because that needs the words. The one that it replaced is taken away all the same, and the device asks for a new one. If the other page was signed by a device or a phrase that this one had taken away, that may be a thief: then sync stops, and has to be set up again.

**A new phrase** is shown to the user first. Only when they say that they've written it down does the app write the page that puts it in the place of the old one. If the server's answer gets lost, or the app is closed just then, nobody knows which of the two works until the register can be read again.
So the app remembers the new phrase's public key, never the words, and tells the user as soon as it knows. The other way round, a lost answer would leave them with an old phrase that no longer works and a new one that nobody has seen.

**Items under an older key** are accepted only if they are on the newest page's inventory with the same version and mark. Otherwise a removed device and a hostile server could write "old" items together. A joining device also checks that nothing on the inventory is missing, and says so if the server shows another list than the one that the page has the hash of, or none.
A device that reads a new page looks for everything it has under an old key that isn't on the inventory. That happens when a server was restored from a backup, or held back a page for a while. What the device made itself, it seals again with the new key and sends. For that, it remembers of each item whether the last change was its own. Counting (`uses`, `near`) and sending the same content once more don't make a change its own, and if another device sends exactly its content again, it stays its own.
What came from another device isn't passed on, because the removed device has the old key too, and nobody can tell which of them made it. If the inventory has an earlier version, that one is fetched again and counts. If the item isn't on the inventory at all, it stays on the device, but isn't sent anywhere until its author sends it again or the user changes it there. The device tells the user about both. So nothing is lost, and nothing that a removed device made gets a new key.
The same goes for a device that takes over another register after a restored backup: on the inventory of its new page there is only what was on the last one, or what it knows itself.

## Noticing a server that misbehaves

Each device remembers the highest version and the mark of every item, also of deleted ones.

- **An older version comes back**, or items vanish: refused. The device puts back what it knows and tells you, because a restored backup looks the same. If the server no longer has the last receipt that a device left, or has an older register, it has gone back too, and the device looks at everything again. It does the same if it was closed after sending something and before it could sign for it.
- **A damaged or invented envelope**: doesn't open, so it's ignored, reported, and replaced if the device has the item. If that was an older state of it, a device with a newer one notices by [`seen`](#whose-changes-are-in-it).
- **Different things for different devices**: after syncing, a device leaves a receipt, `{"v": 1, "account", "device", "page", "page_hash", "seq", "inventory", "at", "made"}`, signed with "sotto receipt 1". It leaves one when something changed, and otherwise every hour. `at` is in seconds since 1970, and `inventory` is the hash of the same kind of list as on a page, with everything that the device has seen from the server: also what is deleted, put away, or of a kind that it doesn't know or has switched off. A device that is at the same point compares. If the inventories differ, it fetches everything again. If they still differ, or the page hashes do, it says so.
  A receipt that mentions something newer than what the server says it has gives the server away too.
- **Hidden changes**: `made` is the number of its own changes that the device has in everything it knows, added up from [`seen`](#whose-changes-are-in-it). Another device adds up the numbers of that device in what it has itself. If that's less, something is held back, whatever the server says about its own numbers. The device then fetches everything again, and if it's still less, it says so. A receipt without `made` comes from an app before version 0.10, and says nothing about this. One from before the present content key doesn't count either, because its device still has to send again what it made with the old key.

- **A new device, a new way in, a new phrase, or none any more**, signed by one of yours but not by you: every other device tells you when it hears of it. It writes the warning down together with the page, and shows it until you confirm it. When you remove a device, the app names those that it had let in, and those that they had let in, because a thief may have added some. It doesn't remove them by itself: your first device has let in all the others.

**What can't be noticed:**

- That the server *holds back* all news of a device, its receipts too. To your phone, that laptop looks like one that is switched off. "Last synced" next to each device comes from its signed receipt, so an old time there is the sign to look for. If the server lets a newer receipt through, it can't hide the changes that were made before it. With a device before version 0.10, it can.
- For the same reason: a server working together with a thief can hide from your other devices that you removed the stolen one. They'd go on using the old key until they hear of it. Look at the list of devices on each device after removing one.
- With only the phrase, that the server shows an account as it was some time ago, with an older page as the newest one. If something is missing from the inventory of the newest page that it shows, or is older than it says there, the app tells the user. A joining device knows how things stood when it was let in.
- That a server keeps old envelopes that you asked it to replace or delete.

## Letting a device in

The server passes notes between the two devices in a **room**, which is gone after 10 minutes. Its code is 8 characters out of `0123456789ABCDEFGHJKMNPQRSTVWXYZ`, and people see it with a dash: `K7QM-2XPD`. However someone types it, small letters, dashes and spaces don't matter, O is read as 0, and I and L as 1.
What goes to the server and into `s` is the code in capitals, without the dash. An app takes nothing else for a code, neither from a person nor from the server: exactly these 8 characters. The code ends up in links and in commands that people copy, and the server could put something else there. The device that's already in is A, the new one is B.

```
B → A   commit = H("sotto join commit 1" ‖ b_public)          b, a: X25519 pairs made for this only
A → B   a_public
B → A   b_public                                              A checks it against commit
both    s      = H(key = link key or none; "sotto join 1" ‖ room ‖ a_public ‖ b_public ‖ X25519(a, b))
        number = first 8 bytes of kdf(s, 1, "sottojoi"), highest first, mod 1 000 000
people  compare the number on both screens and say on both that it matches
B → A   name, system and public keys of the new device        locked with kdf(s, 2, "sottojoi")
A       adds a page to the register
A → B   account, page number and page hash                    locked with kdf(s, 3, "sottojoi")
```

The number always has six digits, such as `006001`. The last two notes are `nonce ‖ XChaCha20-Poly1305` with "sotto join message 1" bound to them. Inside is JSON: `{"name", "system", "sign", "box"}`, where `system` is `linux`, `windows`, `macos` or `android`, and then `{"account", "page", "page_hash"}`. Because of the commitment, someone in between has one chance in a million per try, and a failed try shows as different numbers.

With the QR code or link there's also a random **link key** of 32 bytes, which goes from screen to camera and not through the server. A server in between then can't get in even if nobody looks at the numbers. The device that shows the code decides which of the two ways is used, so the server can't
choose the weaker one. The link has `server`, `room` and `key`, each exactly once. An app refuses a link in which one is missing or there twice, because otherwise somebody else's key could count.

## Logging in

The server sends 32 random bytes. The device signs `"sotto login 1" ‖ those bytes ‖ the server's host name`, and gets a token that works for a day. The host name stops one server from using your login at another. The server checks that the device is on the newest page.

A device that knows its account number sends it as `account`, and then only that account counts. It checks that the answer names the same one, and throws the token away if it doesn't. With only the phrase, nobody knows the number. So the server also refuses a page with a public key that is known in another account, removed or not. Everyone who was ever in an account knows the public keys of the others, and could otherwise put them on a list of their own and get their logins.

The host name is the one in the `Host` header of the request, in lower case, without the port and without the brackets of an IPv6 address. A name with other letters than a to z is there in its `xn--` form (IDNA 2008, where `ß` isn't `ss`): for `https://müller.example:8443` the device signs `xn--mller-kva.example`.

**Addresses** start with `https://`. An app takes `http://` only for what can't be on the internet, and uses it by itself if somebody types one of those without either: `localhost` and names that end in `.localhost` or `.local`, this computer (127.0.0.0/8, ::1), private networks (10.0.0.0/8, 172.16.0.0/12, 192.168.0.0/16, 169.254.0.0/16, fc00::/7 and fe80::/10), 100.64.0.0/10, which Tailscale uses, and nothing else. Such a server is asked directly, and never through a proxy.

## Requests

JSON in both directions. A `POST` always has an object as its body, if only `{}`. A request may have 9 MB. Only `POST /v1/pages` may have 40 MB, because the inventory comes along: that's enough for 500,000 things. A new account may have 160 KB, and everything else 60 KB. Everything except the first three needs `Authorization: Bearer <token>`. A refusal has another status than 200 and `{"error": …}`.

The server works on 8 requests of one account at a time, and on 2 of them with a whole inventory. It also counts requests per minute, by account or by network address, where all addresses of one IPv6 network (`/64`) count as one. Beyond that it answers 429 with `slow down`. An app then tries again later, by itself.

| | Send | Get |
| --- | --- | --- |
| `POST /v1/accounts` | `invitation`, `page` (the first) | |
| `POST /v1/challenge` | `{}` | `challenge` |
| `POST /v1/login` | `device`, `challenge`, `sig`, `account` (if it's known) | `token`, `account` |
| `GET /v1/items?after=N` | | `items` (`id`, `version`, `epoch`, `seq`, `envelope`) in order of `seq`, at most 500, `more` (true: ask again after the last one), and how things stand: `seq`, `page`, `receipts` |
| `POST /v1/items` | `items` (`id`, `version`, `over`, `epoch`, `envelope`), at most 500, with at most 2,100,000 bytes in an envelope. `over` is the version it replaces, 0 for none | `done` (`id`, `seq`), `behind` (`id`, `version`: what the server has instead), `seq` |
| `GET /v1/pages?after=N` | | `pages`, at most 200 and often fewer, and the number of the newest: `page`. Ask again after the last one until you have that one |
| `POST /v1/pages` | `page`, `list` (the inventory), `seq` (has to be the newest that the server has, or it answers `changed`). `list` is null if you don't have it, as when you put back a page that isn't the newest | |
| `GET /v1/inventory` | | `page`, `list`: of the newest page. 0 and empty if the server has no list for it |
| `POST /v1/receipt` | `body`, `sig` | |
| `POST /v1/rooms` | `{}` | `room` |
| `GET /v1/room?room=…`, `POST /v1/room` | `room`, `name`, `note`. Names: `commit`, `there` (A's key), `new` (B's key), `hello`, `welcome`, `no` (stop, an empty note). Notes are base64url, and each name can be used once. Needs no token | `notes` (`{name: note}`) |
| `DELETE /v1/account` | | |

Deleting the account needs no signature of its own, only the login. A signature wouldn't help: a stolen device that is still on the list could make it too, and could do as much harm by removing everybody else. What is on the devices stays in any case.

`error` is one of: `log in` (get a new token), `unknown` or `removed` (this device), `signature` (with the host name that the server compared, as `host`), `invitation`, `changed` (someone else wrote a page, so look again), `page` (the epoch isn't the current one), `full` (with the limit for each account in MB, as `mb`, see below), `too big`, `room`, `taken`, `slow down`, `busy`, `not understood`, `server trouble`.

**`full` can also be the answer to a page.** The register has a limit of its own, so that nobody can fill the server with pages. A page that takes a device away is always accepted. Others still go through a few times when the limit is reached, and after that once an hour. If a new phrase is refused, the old one goes on working, and the app says so.

**`signature` also comes when the server knows its own name, and the device used another one,** when logging in and when making an account. The invitation stays valid then. `host` is then the name that the device used.

**`removed` and `unknown` are only the server's word.** Nothing signed comes with them, so a server that lies can stop a device from syncing, which it could anyway. An app must not delete anything because of them. If it offers to take away what came from the other devices, it asks first. The desktop app leaves everything where it is.

One round: ask for items after the last `seq` you have. If `page` is higher than yours, read the pages first, and the inventory. Open and apply the items, send your own, and sign a receipt if something changed. Links look like `sotto:setup?server=…&invite=…` and `sotto:join?server=…&room=…&key=…`.

## Whose changes are in it

The version only gives changes an order. It doesn't say what a device knew when it made one: after a backup was restored, or if the server held something back, a device can go on from an older state, and its version is higher all the same.
So each item says what is in it: `seen` counts, for each device that ever changed it, how many of its changes went into this content. A device is named by the first 8 characters of its public signing key. Whoever changes or deletes something, or merges two changes, adds one to its own number.
Sending the same content once more, because the server lost it or there's a new key, adds nothing.
A number is never used for two different contents. If the server didn't take a change, or its answer got lost, and the user changes the same thing again before it was sent, the second one gets the next number. The server may have kept the first one, and shows it to somebody later.

A device that gets another envelope compares the numbers in it with those it has. A name that's missing counts as 0.

| | |
| --- | --- |
| None is lower | It knows everything that is here, so it counts. Changes that weren't sent yet are merged with it |
| Some are lower, none is higher | An older state. The device keeps its own, and sends that again |
| Some are lower, some are higher | Neither knew of the other. They are merged, and the highest of each number is kept |

The version doesn't matter here: after a restored backup, an envelope with a lower version may have a change that the device doesn't know. Then that is merged in as well, before the device puts its own back.

This works whatever the server does, because it can't change what is in an envelope.

## When two devices change the same thing

Items are compared field by field with what both devices last had. If only one side changed a field, that change counts. Two devices that never agreed on anything, because both added the same word, or because [neither knew of the other's change](#whose-changes-are-in-it), have nothing to compare with. Then every field counts as changed on both sides.

If both changed a field, it depends. "The first" is the one that reached the server first, so for a device that merges it's always what comes from the server.

| | |
| --- | --- |
| Words: how they get misheard | Both lists together, the first's in front |
| Counts: `uses` of a word, `n` of a correction | Added up: what each side has added since they last agreed. If they never did, the one that is further from zero |
| `near` | The larger count for each word, and of these only the 30 largest |
| Habits: `kinds`, the kinds of text one belongs to, and `fixed`, how often it was seen | All the kinds together, and the higher number |
| Where a word came from: `source` | The one that is worth more: `you`, then `fixed`, `notes`, `used` |
| A snippet's text | The first keeps its place. The other is kept next to it, with the device's name behind its trigger: `sig (Laptop)` |
| A corrected dictation | The first keeps its place. The other is kept as one of its own, with a `ts` that is 0.001 higher |
| Your own wishes for a style, written notes of a recording | Both, the first on top, with an empty line between them. If one contains the other, only the longer one |
| A recording's title | Both, the first in front, with a slash |
| Whether a recording is private | Private, if one of them says so |
| `parts` and `slides` of a recording, `voices` of its speakers | Those of both, in the order of their numbers. If both have the same number, the first's |
| The names of its speakers | Those of both. If both named the same speaker, the first's |
| Formal or casual, and every other field | The first's |
| Deleted here, changed there | A change made by a person stays, and a recording that stays keeps who said what. Changed counts (`uses`, `near`) don't bring a word back, and nothing brings back a habit, because only LibreWispr itself changes those |

## Choices, and why

- **XChaCha20-Poly1305** has nonces long enough to be random without counting, on every device, for ever.
- **One content key, not one per item.** Everyone in the account may read everything, so more keys would add work and no safety.
- **Items aren't signed by device.** Whoever has the current content key can write. That's your own devices.
- **BLAKE2b, not SHA-2**, because libsodium's own functions are built on it.
- **Joining compares numbers** instead of using a password protocol (PAKE), because libsodium has none and this needs only X25519 and a hash.
- **Not Signal's or MLS's protocol.** They also protect old messages if a key leaks later. A new device here has to read everything old, so that protection would be given up at once.

## Test vectors

[sync-vectors.json](sync-vectors.json) has fixed keys, nonces and results for every step above, examples of two devices changing the same thing, of codes and addresses as people type them, and things that must be refused. `tests/test_sealed.py` checks this app against it. An app in another language should pass the same file.

## Later: accounts

Nothing here is built or planned for a date. It only shows that the format leaves room, so that it doesn't have to change for it.

- **Signing in with a password**, the way password managers do it. The content key stays random. The app would add a second way in, `{"kind": "password", …}`, whose random 16 bytes are kept on the server, locked with a key made from the password by Argon2id. Its settings and salt are stored next to it, so they can be
  raised later. The result is split with `kdf`: one part unlocks, the other proves to the server that you know the password. The server stores only a slow hash of the proof, and neither part can be worked out from the other. Apps from today would keep that way in without understanding it, show it as one that they don't know, and give it each new key until a new phrase is made.
- **What that costs.** With pairing, the server's data is useless without a device or a 128-bit phrase. With a password, whoever holds the server's data can try passwords for as long as they like. Argon2id makes each guess slow, but doesn't save a weak password. So it must be a choice, never something that's switched on for you, and
  taking it away has to change the content key, like removing a device.
- **Many accounts on one server.** Already so: everything the server stores belongs to an account number, a login is for one account, and size limits count per account.
- **Deleting an account** removes its rows and overwrites them in the file. Backups made earlier still have the sealed copies until they are thrown away, and whoever runs a server has to say for how long that is.
- **Export.** Every device has everything in readable form, and `GET /v1/items` and `/v1/pages` give any device all that the server has. So nobody can be locked in.
- **No single server or user in the format.** No item, page or receipt names a server or a person. Moving to another server changes an address, nothing else.
