# Snippets

A snippet is a text that you type again and again: a link, an address, a signature, a prompt. Give it a short name on the **Snippets** page. Say that name while you dictate, and the text stands there in its place.

"See my calendar link for a time" becomes "See https://cal.example.com/sam for a time".

## Bold words, links and lists

A signature can have a bold name and a link, and a checklist can be a list. There are two ways to write that:

- **Paste it.** Copy your signature out of a mail and paste it into the box. Bold and slanted words, links and lists stay what they are. Colours, fonts, pictures and tables don't come along.
- **Write it there.** Mark a word and press the button for bold (or Ctrl+B, on a Mac Command+B), for a link or for a list. If an address is on the clipboard, the link button takes it. Pasting an address over marked words makes a link of them too.

The box shows the signs that stand for this, in a faint colour: `**Sam**` is bold, `*Sam*` is slanted, and `[our page](https://example.com)` is a link. This is Markdown, and you can also type it yourself. In the list below the box, you see how the snippet will arrive.

As soon as there are such signs, there's a switch below the box. Switch it off if they are only letters, for example in a command such as `del *old* *tmp*`. The snippet then arrives letter for letter everywhere.

**Snippets from before version 0.10 stay as they were,** letter for letter, whatever signs they have. To have one formatted, open it with the pen, turn that switch on and save it.

What arrives depends on the program:

| Where you dictate | What you get |
| --- | --- |
| Mail, documents, and everything else that can show it | The formatted text |
| Programs that only have plain text, such as Notepad or a form on a web page | The same words. Bold ones lose their signs, and a link has its address behind it: "our page (https://example.com)". Single stars stay, because `*Sam*` is bold in WhatsApp and Slack |
| Terminals, code editors, AI assistants, and chats that know Markdown, such as Discord | The text with its signs, as it stands in the box |

Good to know:

- Only what can't mean anything else counts as formatting. `*.py`, `2 * 3` and a line that begins with a hash sign stay as they are, and so does a snippet that is a piece of code between two lines of three backticks.
- On GNU/Linux with Wayland, LibreWispr doesn't know which program is in front. Terminals still get the signs, and all others get the formatted or the plain text.
- In Word, the text may come in the font that Word uses for pasted web pages. LibreOffice Writer makes a space of a tab if the snippet is formatted.
- **Several lines and tabs** arrive as they are. The Tab key goes to the next button, as everywhere. To write a tab, press the button for it or Ctrl+Tab.
- The cursor always stands behind the text afterwards. A place in the middle isn't possible: LibreWispr would have to press the left arrow key once for each letter. Programs count list items, links and line breaks differently, so your next words would sometimes land in the middle of others.

## Snippets from other programs

**Bring a list** on the Dictionary page reads snippets out of many files, also those that Wispr Flow imports. If the file says that a text is formatted, as the JSON files of Text Blaze and Beeftext do, it stays formatted. In all other files, the signs stay letters. **Save mine** saves them in one file that LibreWispr can read again, with everything.

On several devices, [sync](sync.md) keeps snippets the same. Before version 0.10, LibreWispr can't format them. There, a snippet with bold words or links is typed with its signs. If you change it there, it stays formatted on the devices that have it already.
