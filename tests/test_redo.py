"""What has to be true of a rewritten text before it may take the place of the old one, and what goes along with it."""
import pytest

from sotto import redo, rich

README = "## Setup\n\nFirst run `npm install`, than look in config/app.yml. The [guide](https://example.com/setup) explain it.\n\n```sh\nnpm run dev -- --port 4000\n```"
GOOD = README.replace("than", "then").replace("explain it", "explains it")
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
    ("prompt", "make the header sticky", "```css\nheader { position: sticky }\n```", "It had ```css"),
    ("prompt", "fix the crash in the importer", "Fix the crash in the importer. Look at src/importer.py first.", "It had src/importer.py in it"),
    ("tidy", "the plumber comes on monday and the door is still broken", "Our quarterly results were better than anybody had expected.", "It had become another text."),
    ("tidy", "hello there", "", "Nothing came back."),
    ("", "hello there", "I'm sorry, but I can't help with that.", "The model didn't want to."),
    ("", "hello there", "Dear [Name], hello.", "It had [Name] in it"),
    ("", "hello there", "one two three four\n" * 9, "It repeated itself."),
])
def test_bad_ones_dont(kind, before, after, why):
    assert redo.trouble(kind, before, after).startswith(why)


def test_an_instruction_of_ones_own_may_change_everything():
    """Nobody knows what has to be true then. The card says it if a link has gone."""
    assert redo.trouble("", MAIL, "Hola, ¿puedes mandar los números?") == "" and redo.gone(MAIL, "Hola") == ["https://example.com/q3?id=482"]


def test_the_orders_themselves_are_no_answer():
    order = redo.READY["shorter"][1]
    assert redo.trouble("shorter", "Some text that is long enough to be shortened by a good deal, in fact by half.", order, order) == "It repeated what it had been told to do."


@pytest.mark.parametrize("out, clean", [
    ("Here is the shorter version:\n\nSee you there.", "See you there."), ("<text>\nSee you there.\n</text>", "See you there."), ("```\nSee you there.\n```", "See you there."), ('"See you there."', "See you there."),
    ("Sure! Here you go:\nSee you there.", "See you there."), ("See you there \u2014 or not.", "See you there, or not."), ("Here is the thing:\nSee you.", "Here is the thing:\nSee you."),
])
def test_what_models_put_around_it(out, clean):
    assert redo.tidied(out, "Here is the thing:\nSee you" if clean.startswith("Here") else "see you there or not") == clean


def test_the_ends_stay_as_they_were():
    assert redo.tidied("See you there.", "  see you there\n") == "  See you there.\n"


@pytest.mark.parametrize("words, code", [
    ("    def add(self, a, b):\n        x = a + b\n        return x\n", True), ("const a = 1;\nfoo(a);", True), ("x = 5", True), ('{\n  "name": "x",\n  "version": 2\n}', True), ("SELECT * FROM users WHERE id = 3", True),
    ("<div class='a'>\n  <b>x</b>\n</div>", True), ("Return the book to the library.", False), ("From Monday on, it's open.", False), ("- one\n- two (three)\n- four", False), (README, False), ("If you can, please call me:", False),
    ("Please call foo() when you're done.", False), ("Import the photos and print them.", False),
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
