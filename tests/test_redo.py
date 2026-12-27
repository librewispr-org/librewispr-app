"""What has to be true of a rewritten text before it may take the place of the old one, and what goes along with it."""
import pytest

from sotto import redo, rich

README = "## Setup\n\nFirst run `npm install`, than look in config/app.yml. The [guide](https://example.com/setup) explain it.\n\n```sh\nnpm run dev -- --port 4000\n```"
GOOD = README.replace("than", "then").replace("explain it", "explains it")
RUDE = "This is the third time I ask. Your team promised the fix for Monday and it is Wednesday. I want to know today when it will be done."
ASKS = "What is the capital of France, and how many people live there?"
PARCEL = "Das Paket ist kaputt angekommen. Schicken Sie ein neues."
DEPLOY = "ok so the deploy went thru but the images r broken on safari, chrome is fine. prob the webp thing again?? gonna look at it after lunch, dont merge #482 until then pls"
TALK = "Look at @src/index.ts, there the retry thing runs like three times or so even if it's worked already, and i think that's because nobody resets the counter, can you fix that and also put a test in"
MAIL = "hey, can u send Priya the numbers for q3 by fri? its 14 pages i think, see https://example.com/q3?id=482"


@pytest.mark.parametrize("kind, before, after", [
    ("tidy", README, GOOD),
    ("tidy", MAIL, "Hey, can you send Priya the numbers for Q3 by Friday? It's 14 pages, I think. See https://example.com/q3?id=482"),
    ("shorter", MAIL, "Please send Priya the 14 pages for Q3 by Friday: https://example.com/q3?id=482"),
    ("formal", MAIL, "Could you please send Priya the numbers for the third quarter by Friday? I believe it is fourteen pages: https://example.com/q3?id=482"),
    ("formal", "we need two dozen eggs at 2pm", "We need 24 eggs at 2:00 PM."),
    ("tidy", "Das Treffen ist am 3. Mai um 14 uhr, glaub ich.", "Das Treffen ist am 3. Mai um 14 Uhr, glaube ich."),
    ("tidy", "wir brauchen zwei kisten", "Wir brauchen 2 Kisten."),
    ("prompt", "so the retry thing in @src/api.ts runs three times, stop that", "Fix the retries in @src/api.ts:\n\n- They run 3 times.\n- Stop that."),
    ("prompt", "add one thing and another thing", "1. Add one thing.\n2. Add another thing."),
    ("friendlier", "Send me the report.", "Could you send me the report, please?"),
    ("tidy", "Instalation is easy, just run it and wait untill it's done", "Installation is easy: just run it and wait until it's done."),
    ("tidy", "明日は会議があります", "明日は会議があります。"),
    # What Qwen 3.5 4B and others have really written, and a careful person would send
    ("friendlier", RUDE, "Hey, this is the third time I've asked about the fix. Your team promised it would be done by Monday, and it's now Wednesday. Could you let me know today when we can expect it to be resolved?"),
    ("friendlier", ASKS, "Hey! Just curious, what's the capital of France, and roughly how many people live there?"),
    ("friendlier", "No, I can't come on the 14th. Ask Tobias.", "No, I won't be able to make it on the 14th. Could you please ask Tobias instead?"),
    ("friendlier", PARCEL, "Das Paket ist leider kaputt angekommen. Könnten Sie mir bitte ein neues schicken?"),
    ("shorter", TALK, "Check @src/index.ts: the retry runs ~3 times even after success, likely because the counter isn't reset. Fix this and add a test."),
    ("shorter", "hallo frau weber, ich wollte nur mal fragen ob das mit dem termin am donnerstag um 14 uhr noch klappt oder ob wir das lieber verschieben sollen", "Hallo Frau Weber, passt der Termin am Donnerstag um 14 Uhr noch, oder sollen wir ihn verschieben?"),
    ("tidy", DEPLOY, "ok so the deploy went through but the images are broken on Safari; Chrome is fine. Probably the WebP thing again? I'll look into it after lunch, don't merge #482 until then, please."),
    ("formal", DEPLOY, "The deployment was completed, but the images are not displayed correctly in Safari. Chrome works as expected. The cause is probably the WebP format again. I will look into it after lunch. Please do not merge #482 until then."),
    ("formal", "hey can u send the thing by fri thx", "Could you please send the item by Friday?\nThank you."),
    ("formal", "kannst du mir die datei schicken, ich brauch die bis morgen", "Könnten Sie mir bitte die Datei schicken? Ich benötige sie bis morgen."),
    ("formal", "we cant do it for 300, 350 is the lowest we go. let me know till monday", "We cannot do it for 300; 350 is the lowest we can offer. Please let me know by Monday."),
    ("formal", "the rent is due, I'll pay on friday", "The rent is due. I will make the payment on Friday."),
    ("tidy", "ich weiß nicht ob sie kommt", "Ich weiß nicht, ob sie kommt."),
    ("tidy", "Tell me if you need anything", "Tell me if you need anything."),
    # Short forms, greetings and times that are written in full now
    ("formal", "Lmk if that works for you.", "Please let me know if that works for you."), ("tidy", "Tmrw is fine for me, see you at the office.", "Tomorrow is fine for me. See you at the office."),
    ("formal", "Sry for the late answer, I was on a train.", "I apologise for the late answer. I was on a train."), ("tidy", "Omw to the office, see you there in ten.", "I am on my way to the office. See you there in ten minutes."),
    ("formal", "Morning Bob, is the invoice paid?", "Good morning, Bob,\n\nHas the invoice been paid?"), ("formal", "Moin, kannst du mir kurz die Zahlen schicken? Danke dir!", "Guten Tag, könnten Sie mir bitte die Zahlen schicken? Vielen Dank!"),
    ("formal", "coucou, tu peux m'envoyer le dossier ?", "Bonjour, pourriez-vous m'envoyer le dossier ?"), ("formal", "How about lunch tomorrow?", "I would like to suggest having lunch tomorrow."),
    ("formal", "Meeting at 14:00, bring the docs.", "The meeting is at 2:00 PM. Please bring the documents."), ("tidy", "My flight lands at 1730, can you pick me up?", "My flight lands at 5:30 PM. Can you pick me up?"),
    # Asking politely, with or without a "not"
    ("formal", "Couldn't you send it tomorrow?", "Could you send it tomorrow?"), ("friendlier", "Can't you call me tomorrow?", "Hey! Could you call me tomorrow?"), ("tidy", "Didn't you get my mail?", "Did you get my mail?"),
    ("shorter", "Don't you think we should wait for the others?", "Should we wait for the others?"), ("shorter", "I don't think that we need it. Isn't it better to wait?", "We don't need it. Is it better to wait?"),
    ("friendlier", "Kannst du nicht morgen vorbeikommen?", "Hey, kannst du morgen vorbeikommen?"), ("prompt", "Fix the login, it doesn't work.", "Fix the login so that it works."),
    ("tidy", "i dont think its done, isnt it due on friday", "I don't think it's done. Isn't it due on Friday?"),
    ("shorter", "We can't meet on Monday because I'm away. Tuesday or Wednesday would work for me.", "Let's meet on Tuesday or Wednesday."),
    ("formal", "we cant come before 5, dont wait for us", "We can only come after 5. Please start without us."),
    ("prompt", "make it skip those rows and write a line in the log for each, not an exception", "Skip these rows, and log each of them instead of raising an exception."),
])
def test_good_answers_pass(kind, before, after):
    assert redo.trouble(kind, before, after) == ""


@pytest.mark.parametrize("kind, before, after, why", [
    ("tidy", README, GOOD.replace("https://example.com/setup", "https://example.com/docs"), "It had lost https://example.com/setup."),
    ("tidy", README, GOOD.replace("[guide](https://example.com/setup)", "guide (https://example.com/setup)"), "It had lost the link to https://example.com/setup."),
    ("tidy", README, GOOD.replace("--port 4000", "--port 3000"), "It had lost ```sh npm run dev"),
    ("tidy", README, GOOD.replace("config/app.yml", "the config"), "It had lost config/app.yml."),
    ("shorter", MAIL, "Please send Priya the numbers by Friday.", "It had lost https://example.com/q3?id=482."),
    ("formal", MAIL, "Could you please send Priya all 40 pages by Friday? https://example.com/q3?id=482", "It had the number 40 in it"),
    ("formal", "We can't do it for 300.", "We are unable to do so.", "It had lost the number 300."),
    ("formal", MAIL, "Could you please send the 14 pages by Friday? https://example.com/q3?id=482", "It had lost Priya."),
    ("formal", "send me the file", "Dear Sir or Madam, please send me the file.", "It had a greeting in it that you hadn't written."),
    ("formal", "send me the file by friday, it's for the meeting", "Please send me the file by Friday, as it is for the meeting.\n\nBest regards,\n[Your name]", "It had [Your name] in it, for you to fill in."),
    ("friendlier", "Send me the report today.", "Sure, I'd be happy to send you the report today!", "It was an answer to your text."),
    ("tidy", "wir sehen uns am montag in der stadt, ich bring den kuchen mit", "We will meet on Monday in the city, and I will bring the cake.", "It came back in another language."),
    ("shorter", "Send me the report today.", "Please send me the report by the end of today.", "It didn't get shorter."),
    ("shorter", f"{MAIL} " * 4, "https://example.com/q3?id=482 14", "Too much of it was missing."),
    ("tidy", "What is the capital of France?", "Paris is the capital of France, a city with a long history, many museums and about two million people who live there.", "It had become much longer."),
    ("tidy", "write a python function that sorts a list", "banana", "Too much of it was missing."),
    ("prompt", "also ich hätt gern dass die suche auch tippfehler verzeiht, so ein oder zwei buchstaben, und das darf nicht langsamer werden", "Implement typo tolerance for the search that ignores one or two letters, and make sure that it doesn't get slower.", "It came back in another language."),
    ("prompt", "make the header sticky", "```css\nheader { position: sticky }\n```", "It had ```css"),
    ("prompt", "fix the crash in the importer", "Fix the crash in the importer. Look at src/importer.py first.", "It had src/importer.py in it"),
    ("tidy", "the plumber comes on monday and the door is still broken", "Our quarterly results were better than anybody had expected.", "It had become another text."),
    # The same models, and nobody should send this
    ("friendlier", PARCEL, "Das Paket ist leider beschädigt angekommen. Könntest du bitte ein neues versenden?", "It addressed somebody in another way"),
    ("friendlier", "Falta la factura. Mándemela hoy.", "Hola, ¿podrías enviarme la factura hoy? ¡Gracias!", "It addressed somebody in another way"),
    ("tidy", "tu peux venir demain avec ton frère ?", "Vous pouvez venir demain avec votre frère ?", "It addressed somebody in another way"),
    ("shorter", "Bonjour, je voulais savoir si vous avez reçu mon dossier et si il manque quelque chose, parce que la date limite c'est le 12 mars.", "Bonjour, j'ai reçu votre dossier. Il manque rien. La date limite est le 12 mars.", "It had mixed up who is who."),
    ("tidy", "have you received my report? the deadline is friday", "I have received your report. The deadline is Friday.", "It had mixed up who is who."),
    ("friendlier", "Send me the report today.", "I'll make sure to send you the report today.", "It had mixed up who is who."),
    ("formal", DEPLOY, "The images are broken on Safari while Chrome works. I will investigate after lunch and will not merge #482 until then.", "It had mixed up who is who."),
    ("friendlier", ASKS, "The capital of France is Paris. As for how many people live there, it's a big city, and the exact number changes.", "What you had asked wasn't asked any more."),
    ("formal", "we cant do it for 300, 350 is the lowest we go. let me know till monday", "We are unable to do it at 300. The minimum is 350. Please send the invoice details by Monday.", "It had \u201cinvoice\u201d in it"),
    ("formal", "we cant do it for that, let me know till monday", "We are unable to accommodate a payment of that size. Please provide the payment details by Monday.", "It had \u201cpayment\u201d in it"),
    ("formal", "thanks for the help with the garden", "Thank you for your assistance in the garden, dear Ghostty.", "It had Ghostty in it"),
    ("friendlier", "Send it to me.", "Hi there,\n\nCould you send it to me?\n\nBest,\n[Your Name]", "It had [Your Name] in it"),
    ("formal", "te escribo para decirte que faltan dos cajas, avisa antes del viernes por favor", "Te escribo para informarte de que faltan dos cajas. Por favor, avisa antes del viernes.\n\nSaludos cordiales.", "It had a greeting in it"),
    ("formal", "I don't agree with the contract.", "I agree with the contract.", "One sentence said the opposite of yours."),
    ("tidy", "bitte nicht vor Freitag schicken, die zahlen stimmen noch nicht", "Bitte vor Freitag schicken, die Zahlen stimmen noch nicht.", "One sentence said the opposite of yours."),
    ("prompt", "fix the header, and the api must not change", "Fix the header.\n\n- The API must change.", "One sentence said the opposite of yours."),
    ("formal", "Can you not park there?", "Could you park there?", "One sentence said the opposite of yours."), ("tidy", "Why can't we ship on Friday?", "Why can we ship on Friday?", "One sentence said the opposite of yours."),
    ("shorter", "Please don't merge it before Friday, because Anna is still looking at it.", "Please merge it before Friday, Anna is looking.", "One sentence said the opposite of yours."),
    ("formal", "Meeting at 14:00, bring the docs.", "The meeting is at 3:00 PM. Please bring the documents.", "It had the number 3 in it"),
    ("formal", "Send me the file, Lmbroso needs it.", "Please send me the file, as it is needed.", "It had lost Lmbroso."),
    ("tidy", "hello there", "", "Nothing came back."),
    ("", "hello there", "I'm sorry, but I can't help with that.", "The model didn't want to."),
    ("", "hello there", "Dear [Name], hello.", "It had [Name] in it"),
    ("", "hello there", "one two three four\n" * 9, "It repeated itself."),
])
def test_bad_ones_dont(kind, before, after, why):
    assert redo.trouble(kind, before, after).startswith(why)


@pytest.mark.parametrize("wish, after", [
    ("write that i am sorry and cant come", "I'm sorry, but I can't come on Friday."), ("say no to him", "I cannot do that, sorry."), ("add type hints", "def f(a: list[int], row) -> dict[str, int]:\n    return row[date]"),
    ("as html", "<title>Hello</title><address>Here</address>"), ("write a birthday card", "Happy birthday! xxx"), ("reply to him", "Hi Dana, Thursday works for me."),
])
def test_what_somebody_says_may_come_out_like_this(wish, after):
    """Editing by voice: whoever asks for it may refuse something, write code or send kisses."""
    assert redo.trouble("", "", after, wish) == ""


@pytest.mark.parametrize("wish, before, after", [
    ("Add this sentence at the end. The office is closed on Friday for maintenance.", "We meet on Monday.", "We meet on Monday. The office is closed on Friday for maintenance."),
    ("Add at the end: Please bring your laptops with you.", "We meet on Monday.", "We meet on Monday. Please bring your laptops with you."), ("Füge am Ende hinzu: Bitte bringt eure Laptops mit.", "Wir treffen uns am Montag.", "Wir treffen uns am Montag. Bitte bringt eure Laptops mit."),
    ("Change the last sentence to: We will let you know by Friday.", "Hi. Bye.", "Hi. We will let you know by Friday."), ("Reply: Thursday works for me, but not before two.", "Can we meet on Thursday?", "Thursday works for me, but not before two."),
    ("Correct the mistakes, and end with this line: Don't reply to this address, nobody reads it.", "see you tomorow", "See you tomorrow.\n\nDon't reply to this address, nobody reads it."),
    ("write an email template for new customers", "", "Hi [Name],\n\nWelcome to our shop.\n\nBest,\nThe team"), ("make a template out of this", "Hi Anna, your order 4711 is ready.", "Hi [Name], your order [Number] is ready."), ("mach daraus eine Vorlage", "Hallo Anna, bis Montag.", "Hallo [Name], bis [Datum]."),
])
def test_what_was_asked_for_may_be_in_it(wish, before, after):
    assert redo.trouble("", before, after, wish) == ""


@pytest.mark.parametrize("wish, after", [
    ("Make this friendlier and shorter, please. Keep the date and the names in it.", "Make this friendlier and shorter, please. We meet on Monday."), ("Make this friendlier and shorter, please. Keep the date and the names in it.", "We meet on Monday. Keep the date and the names in it."),
])
def test_an_instruction_is_no_part_of_the_text(wish, after):
    assert redo.trouble("", "We meet on Monday.", after, wish) == "It repeated what it had been told to do."


@pytest.mark.parametrize("out, words, clean", [
    ("Er sagte „Hallo“ und ging.", 'er sagte "Hallo" und ging', 'Er sagte "Hallo" und ging.'), ("Er sagte „Hallo“ und ging.", "er sagte „Hallo“ und ging", "Er sagte „Hallo“ und ging."), ("Er sagte „Hallo“ und ging.", "er sagte „Hallo\" und ging", "Er sagte „Hallo“ und ging."),
    ("Il a dit « bonjour ».", 'il a dit "bonjour"', 'Il a dit "bonjour".'), ("Il a dit « bonjour ».", "il a dit « bonjour »", "Il a dit « bonjour »."), ("Er sagte »Hallo« und ging.", 'er sagte "Hallo" und ging', 'Er sagte "Hallo" und ging.'), ("He said \u201chi\u201d.", 'he said "hi"', 'He said "hi".'), ("He said \u201chi\u201d.", "he said \u201chi\u201d", "He said \u201chi\u201d."),
])
def test_two_quotation_marks_belong_together(out, words, clean):
    assert redo.tidied(out, words) == clean


@pytest.mark.parametrize("out, name, signed", [
    ("Thank you all.\n\nBest,\n[Your Name]", "Sam", "Thank you all.\n\nBest,\nSam"), ("Thank you all.\n\nBest,\n[Your Name]", "", "Thank you all.\n\nBest,"), ("Viele Grüße\n[Ihr Name]\n", "Sam", "Viele Grüße\nSam\n"),
    ("Dear [Name], hello.", "Sam", "Dear [Name], hello."), ("[1]", "Sam", "[1]"),
])
def test_a_letter_is_signed_here(out, name, signed):
    assert redo.signed(out, name) == signed


def test_what_the_model_was_told_doesnt_go_to_the_agent():
    """Qwen 3.5 4B ended a request like this when the order still said: "Don't solve the job, and don't add ideas of your own."""
    order = "Write them down as one clear request to it. Don't solve the job, and don't add ideas of your own."
    before, after = "the job in jobs/nightly.py dies at 3 am, find out why", "Find out why the job in jobs/nightly.py dies at 3 am.\n"
    assert redo.trouble("prompt", before, after + "- Do not add ideas of your own.", order) == "It repeated what it had been told to do."
    assert redo.trouble("prompt", before, after, order) == "" and redo.trouble("prompt", f"{before}, but don't add ideas of your own", after + "- Do not add ideas of your own.", order) == ""


def test_an_instruction_of_ones_own_may_change_everything():
    """Nobody knows what has to be true then. The card says it if a link has gone."""
    assert redo.trouble("", MAIL, "Hola, ¿puedes mandar los números?") == "" and redo.gone(MAIL, "Hola") == ["https://example.com/q3?id=482"]


def test_the_orders_themselves_are_no_answer():
    order = redo.READY["shorter"][1]
    assert redo.trouble("shorter", "Some text that is long enough to be shortened by a good deal, in fact by half.", order, order) == "It repeated what it had been told to do."


@pytest.mark.parametrize("out, clean", [
    ("Here is the shorter version:\n\nSee you there.", "See you there."), ("<text>\nSee you there.\n</text>", "See you there."), ("```\nSee you there.\n```", "See you there."), ('"See you there."', "See you there."),
    ("Sure! Here you go:\nSee you there.", "See you there."), ("Here\u2019s a friendlier, warmer version of your note, written in a tone that one would use with a colleague one likes:\n\nSee you there.", "See you there."),
    ("It\u2019s 14\u202fpercent.", "It's 14 percent."), ("See you there \u2014 or not.", "See you there, or not."), ("Here is the thing:\nSee you.", "Here is the thing:\nSee you."),
])
def test_what_models_put_around_it(out, clean):
    assert redo.tidied(out, "Here is the thing:\nSee you" if clean.startswith("Here") else "see you there or not") == clean


def test_the_ends_stay_as_they_were():
    assert redo.tidied("See you there.", "  see you there\n") == "  See you there.\n"


@pytest.mark.parametrize("words, code", [
    ("    def add(self, a, b):\n        x = a + b\n        return x\n", True), ("const a = 1;\nfoo(a);", True), ("x = 5", True), ('{\n  "name": "x",\n  "version": 2\n}', True), ("SELECT * FROM users WHERE id = 3", True),
    ("<div class='a'>\n  <b>x</b>\n</div>", True), ("Return the book to the library.", False), ("From Monday on, it's open.", False), ("- one\n- two (three)\n- four", False), (README, False), ("If you can, please call me:", False),
    ("Please call foo() when you're done.", False), ("Import the photos and print them.", False), ("print it", False), ("$300 is too much", False), ("return x[0]", True), ("$ npm install", True),
])
def test_a_piece_of_a_program_is_left_alone(words, code):
    assert redo.is_code(words) is code


def test_what_changed():
    assert redo.changes("change that", "CHANGE THAT") == [("gone", "change that"), ("new", "CHANGE THAT")]
    assert redo.changes("This is a rather long sentence.", "This is a long sentence.") == [("same", "This is a "), ("gone", "rather "), ("same", "long sentence.")]
    assert redo.changes("one two three four", "five six seven") == [], "then they are better read one after the other"


# --- links, lists and bold words of a mail or a document ------------------------------------------------------

GOOGLE = ("<meta charset='utf-8'><b style=\"font-weight:normal;\" id=\"docs-internal-guid-1\"><p dir=\"ltr\" style=\"line-height:1.38;\"><span style=\"font-size:11pt;font-family:Arial;font-weight:400;\">Please read </span>"
          "<a href=\"https://example.com/a\"><span style=\"font-weight:700;\">the plan</span></a><span style=\"font-weight:400\"> today.</span></p><ul><li dir=\"ltr\"><p><span>one</span></p></li><li><p><span>two</span></p>"
          "<ul><li><p>deep</p></li></ul></li></ul></b>")


@pytest.mark.parametrize("html, plain, markdown", [
    (GOOGLE, "Please read the plan today.\n\none\ntwo\ndeep", "Please read [**the plan**](https://example.com/a) today.\n\n- one\n- two\n   - deep"),
    ("<div>Hi <b>Sam</b>,</div><div><br></div><div>see <a href='https://e.com'>this</a></div>", "Hi Sam,\n\nsee this", "Hi **Sam**,\n\nsee [this](https://e.com)"),
    ("<h2><b>Title</b></h2><ol><li>a<li>b</ol>", "Title\na\nb", "## Title\n\n1. a\n2. b"),
    ("<pre>a\n  b</pre><p>x <code>y</code></p>", "a\n  b\nx y", "```\na\n  b\n```\n\nx `y`"),
    ("<p>Nice <img alt='\U0001f642' src=x> <i>one</i></p>", "Nice \U0001f642 one", "Nice \U0001f642 *one*"),
    ("<div style='font-family:monospace'><span style='color:red'>x = 1</span></div>", "x = 1", ""),   # colours of an editor: plain text says it just as well
    ("<table><tr><td>one</td></tr></table>", "one", ""),
    ("<p>Something <b>else</b></p>", "than this", ""),                                          # the program doesn't say the same twice, so only the text counts
    ("<p>a <b>b", "a b", "a **b**"),
])
def test_a_mail_as_markdown(html, plain, markdown):
    assert rich.markdown(html, plain) == (markdown, "")


@pytest.mark.parametrize("html, what", [("<p>Look: <img src=x alt='chart of the year'></p>", "a picture"), ("<table><tr><td>a</td><td>b</td></tr></table>", "a table"), ("<p>a<video src=x></video></p>", "something that isn't text")])
def test_what_would_be_gone(html, what):
    assert rich.markdown(html, "Look:")[1] == what


def test_and_back():
    markdown = rich.markdown(GOOGLE, "Please read the plan today.\n\none\ntwo\ndeep")[0]
    assert rich.styled(markdown) == '<p>Please read <a href="https://example.com/a"><b>the plan</b></a> today.</p><ul><li>one</li><li>two<ul><li>deep</li></ul></li></ul>'
    assert rich.styled("just **one** line") == "just <b>one</b> line", "no paragraph of its own in the middle of another one"
    assert rich.styled("just ***one*** line") == "just <b><i>one</i></b> line"
    assert rich.styled("a <img src=x> b") == "a &lt;img src=x&gt; b"
    word = "<style>p.MsoNormal, li.MsoNormal {margin:0; font-size:11.0pt; font-family:\"Calibri\",sans-serif;}</style><p class=MsoNormal>a <b>b</b></p>"
    assert rich.font(word) == "font-family:Calibri,sans-serif;font-size:11.0pt" and rich.styled("a **b**", rich.font(word)) == '<span style="font-family:Calibri,sans-serif;font-size:11.0pt">a <b>b</b></span>'
