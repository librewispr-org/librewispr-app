"""Keys and passwords are hidden before anything of a chat is stored. All of them are made up here, and put together only while the tests run: strings with the shape of real keys can't be
pushed to a public repository."""
import random
import string

import pytest

from sotto.veil import VEIL, hide

r = random.Random(4)
ALL, HEX, UP = string.ascii_letters + string.digits, "0123456789abcdef", string.ascii_uppercase + string.digits


def made(n: int, of: str = ALL) -> str:
    return "".join(r.choice(of) for _ in range(n - 3)) + "".join(r.choice(k) for k in (of[:10] if of == HEX else string.digits, of[-6:], of[:6]))


KEYS = {  # what stands there, and the part that must be gone
    "OpenAI": ("OPENAI key: {}", "sk-" + "proj-" + made(48)), "Anthropic": ("{}", "sk-" + "ant-api03-" + made(60)), "Stripe": ("stripe.api_key = {}", "sk" + "_live_" + made(24)),
    "GitHub": ("remote: {}", "gh" + "p_" + made(36)), "GitHub, fine-grained": ("{}", "github" + "_pat_" + made(60)), "GitLab": ("{}", "gl" + "pat-" + made(20)), "Slack": ("{}", "xox" + "b-1234567890-" + made(24)),
    "AWS": ("aws_access_key_id = {}", "AK" + "IA" + made(16, UP)), "AWS, the secret one": ("aws_secret_access_key = {}", made(40)), "Google": ("{}", "AI" + "za" + made(35)), "npm": ("//registry.npmjs.org/:_authToken={}", "npm" + "_" + made(36)),
    "SendGrid": ("{}", "S" + "G." + made(22) + "." + made(43)), "Hugging Face": ("{}", "h" + "f_" + made(34)), "Telegram": ("bot {}", "123456789" + ":AA" + made(33)), "Twilio": ("{}", "S" + "K" + made(32, HEX)),
    "web token": ("{}", "ey" + "J" + made(20) + ".eyJ" + made(40) + "." + made(43)), "Slack hook": ("https://hooks.slack.com/" + "services/{}", "T0" + made(8, UP) + "/B0" + made(8, UP) + "/" + made(24)),
    ".env": ("DB_PASSWORD={}\nDB_HOST=localhost", "tulip-7-Garden"), ".env in quotes": ("export SECRET_KEY='{}'", "x9$kd!2 mm"), "JSON": ('{{"client_secret": "{}", "id": 4}}', "mD83kfPq"), "YAML": ("  password: {}\n  port: 5432", "wintergreen"),
    "YAML, longer": ("privateKey: |\n  {}\nport: 1", "first line of it\n  and the second"), "address": ("postgres://anna:{}@db.example.org:5432/shop", "s3cr3t!"), "address with a token": ("https://example.org/x?access_token={}&page=2", made(20)),
    "header": ("Authorization: Bearer {}", made(30)), "header, basic": ("Authorization: Basic {}", "YW5uYTp0dWxpcDc4"), "cookie": ("Cookie: {}", "sid=" + made(26)), "curl": ("curl -u anna:{} https://example.org", "tulip78"), "mysql": ("mysql -u root -p{} shop", "Tulip78x"),
    "flag": ("deploy --api-key {} --now", made(18)), "private key": ("-----BEGIN RSA " + "PRIVATE KEY-----\n{}\n-----END RSA " + "PRIVATE KEY-----", made(64) + "\n" + made(64)), "hash of a password": ("anna:$2b$12${}", made(53)),
    "said": ("the wifi password is {} by the way", "sunflower77"), "said for something": ("Password for the staging server: {}", "Tulip-Garden"), "said in German": ("Das Passwort für das WLAN lautet {}.", "Tulpe77"), "PIN": ("the alarm code is {}", "4471"),
    "recovery codes": ("Recovery codes:\n{}\nKeep them safe", "3f9a-22bc-91de\n77aa-01bc-4d2e"), "words of a wallet": ("seed phrase: {}", "apple river stone cloud garden window silver market bridge yellow pocket winter"), "authenticator": ("2FA secret {}", "JBSW Y3DP EHPK 3PXP"),
    "XML": ("<Password>{}</Password>", "Tulip7"), "card": ("card {} exp 04/29", "4539 1488 0343 6467"), "unknown service": ("here: {}", made(44)), ".netrc": ("machine example.org login anna password {}", "tulip"), "PHP": ("define( 'DB_PASSWORD', '{}' );", "tulip^7 gar"), "said with 's": ("the password's still {}, nobody changed it", "tulip77tulip"),
    "just beside it": ("Benutzer anna, Kennwort {}", "Tulpe!77"), "alarm": ("the code for the alarm at the shop is {} and then the green button", "480117"), "sent by a shop": ("Your sign-in code is {}. It expires soon.", "730 481"),
    "codes without a name": ("each one works once:\n{}", "sfh6q-7zu9w\nmnz2n-whbiw\n5xne9-msixu\nu7ioj-kbf82"), "wallet without a name": ("write these on paper: {}", "apple river stone cloud garden window silver market bridge yellow velvet winter"),
    "disk": ("{}", "-".join(made(6, string.digits) for _ in range(8))), "licence": ("Your licence: {}", "-".join(made(5, UP) for _ in range(5))), "link to sign in": ("https://app.example.org/login/magic/{}?next=home", made(40)),
    "PowerShell": ("$s = ConvertTo-SecureString '{}' -AsPlainText -Force", "Tulip$77.x"), "curl on two lines": ("curl -X POST https://example.org \\\n  -u anna:{}", "tulip78"),
    "to get in": ("the zip is encrypted, you need {} to open it", "tulip_77_Garden"), "wifi": ("our wifi is called Meadow and you get on it with {}, set that up", "blueteapot42"), "at a door": ("if the alarm goes off just punch in {} and press disarm", "4471"),
    "a lock": ("the padlock is set to {}, please close it again", "3-8-1-5"), "mysql with a port": ("mysql -h 127.0.0.1 -P 3307 -u anna -p{} shop", "Tulip78kite"), "a keystore": ("the keystore opens with {}, and the alias is shop", "BlueTulip_2031"), "a safe": ("the safe opens with {}", "48 left, 12 right, 73 left"), "sent to a phone": ("it wants the six digits they texted me, that's {}, quick", "8 3 0 2 7 5"), "Geheimzahl": ("die Geheimzahl der neuen Karte ist jetzt {}", "8147"),
    "my key": ("they finally sent me my key, it's {}, put it in", made(32, HEX)), "a passphrase": ("the passphrase is now {}", "copper lantern drifting north"), "AES": ('aes_key = "{}"', made(32, HEX)), "mail server": ("334 UGFzc3dvcmQ6\n{}\n235 ok", "dHVsaXA3N2dhcmRlbg"), "SQL": ("CREATE USER anna IDENTIFIED BY '{}';", "Tulip!7")}


@pytest.mark.parametrize("kind", KEYS)
@pytest.mark.parametrize("around", ["{}", "I got this from Marek, can you see why it fails?\n\n{}\n\nand the build is still red", "```\nline one\n{}\nline three = 4\n```"])
def test_a_key_or_password_is_hidden(kind, around):
    text, secret = KEYS[kind]
    got = hide(around.format(text.format(secret)))
    assert VEIL in got and not any(line in got for line in secret.split("\n")), got
    for word in ("Marek", "still red", "line one", "line three = 4"):  # and what stands around it is still there
        assert (word in got) == (word in around)


ORDINARY = ["fixed in 294bad7e1f0c3a5b6d7e8f901234567890abcdef", "id 9f1b2c3d-4e5f-4a6b-8c7d-0e1f2a3b4c5d", "sha256:" + made(64, HEX), "see src/components/InvoiceTableHeaderRowActions.tsx:214", "https://example.org/docs/getting-started/installation?page=2&lang=en#step-3",
            "data:image/png;base64," + "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk", '"integrity": "sha512-' + made(86) + '=="', "the password is wrong", "password: string", "const token = await getToken(user)", "token = request.headers.get('x')", "PASSWORD=$DB_PASS",
            "password: ${{ secrets.DB }}", "API_KEY=<your key here>", "the secret is to start small", "it asks for a password and then stops", "version 2.14.0-beta.3+build.20261104", "call +49 30 901820 on Monday", "order 4711-0815 for 1,250.00 euros", "getUserAccountSettingsFromLocalStorageOrDefault2",
            "The passcode field is empty", "tokens: 1532", "max_tokens = 4096", "a session is over after 90 minutes", "Donaudampfschifffahrtsgesellschaftskapitän", "2026-11-04T09:12:33.512Z ERROR timeout after 30000ms", "Kennwort vergessen?", "secret santa is on Friday", "key: value", "primary key (id)", "pin the version to 3.2", "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5" + "AAAAI" + made(38) + " anna@laptop", "SHA256:" + made(43) + " anna@laptop (ED25519)", "the exit code is 127", "error code: 50012", "password = os.environ['DB']",
            ".env.example:\nSMTP_PASSWORD=\nSESSION_SECRET=change-me", '"login.password.label": "Password",\n"login.password.forgot": "Forgot it?"', "password = getpass.getpass('Password: ')", "password = json.loads(secret)['p']", "DATABASE_URL: postgres://app:${DB_PASSWORD}@db:5432/app",
            "-----BEGIN PUBLIC " + "KEY-----\n" + made(64) + "\n-----END PUBLIC " + "KEY-----", "undefined reference to `_ZN4core3fmt9Formatter26debug_struct_field2_finish17h7a4cf7e40abace73E'", "the log in fails since version 2.14 with error 50012, see LARK-2817", "logging in takes 1200 ms and the door closes in 2019",
            'curl -H "Authorization: Bearer $API_TOKEN" -H "Accept: */*"', "the webhook sent cus_HUkHLJ2Bk7UVnz and pi_3g1YEnuOh3gU8PVc9gpJK9XK", 'DB_PASSWORD = os.environ["DB_PASSWORD"]\nconn = connect()',
            "sign in, open src/login2fa.py and run python3.12 -m pytest", "it gives you four codes:\nred\ngreen\nblue\nyellow", "please market the garden window and the river bridge in winter"]


@pytest.mark.parametrize("text", ORDINARY)
def test_what_only_looks_like_one_stays(text):
    assert hide(text) == text


def test_a_long_text_takes_no_time():
    import time
    text = "\n".join(f"2026-11-04 09:{i % 60:02}:12 INFO worker-{i} handled request {i} for /invoices/{i}?token_count={i} in {i % 90} ms" for i in range(6000)) + "\npassword=" + "a" * 50_000 + " " + "=" * 20_000 + "-" * 20_000
    begun = time.perf_counter()
    assert "a" * 60 not in hide(text) and time.perf_counter() - begun < 6
