"""Keys and passwords in what somebody pasted, hidden before it is stored: "API_KEY=•••".

Three ways to know one: its shape, as services give their keys a beginning of their own; its name, as in "password: ..."; and at last that it's long and looks like nothing
else. None of them finds everything. What only looks like one, such as the number of a commit, stays: people ask for those."""
from __future__ import annotations

import math
import re
from collections import Counter
from functools import cache
from pathlib import Path

from .learn import ordinary

VEIL = "•••"

# --- by shape. Where only a part of it is secret, that part is a group -----------------------------------------

_BEGINNINGS = (  # what comes after them is at least 12 characters of this kind
    r"sk-(?:ant-|proj-|or-v1-|svcacct-|admin-)?|[srp]k_(?:live|test)_|whsec_|gh[pousr]_|github_pat_|gl(?:pat|dt|cbt|rt|soat|ft|agent)-|xox[abeoprs](?:\.xox[bp])?-|xapp-|AIza|ya29\.|1//0|GOCSPX-|SG\.|key-(?=[0-9a-f]{32})|shp(?:at|ca|pa|ss)_|npm_|pypi-|"
    r"hf_|do[opr]_v1_|dckr_(?:pat|oat)_|dp\.(?:pt|st|ct|sa|scim|audit)\.|figd_|lin_(?:api|oauth)_|ntn_|secret_(?=\w{30})|sq0(?:csp|atp|idp)-|EAAA|EAAC|gsk_|r8_|pplx-|nvapi-|tvly-|xai-|fw_|co_|re_(?=\w{8}_)|AGE-SECRET-KEY-1|ATATT3|ATCTT3|ATBB|"
    r"glc_|glsa_|eyJrIjoi|sbp_|sb_secret_|sbs_|rnd_|FlyV1 fm2_|fo1_|PMAK-|dapi(?=[0-9a-f]{32})|tskey-(?:auth|api|client)-|hv[sb]\.|b\.AAAAAQ|CFPAT-|v1\.0-(?=[0-9a-f]{20})|cio[A-Za-z]{0,4}_|rubygems_|oy2(?=[a-z0-9]{43})|NRAK-|NRII-|phc_|phx_|sntry[su]_|"
    r"pscale_(?:tkn|pw|oauth)_|lsv2_(?:pt|sk)_|pat-(?:na|eu)1-|dG9r|bkua_|CCIPAT_|cs_(?:live|test)_|pmak-|ops_|A3-(?=[A-Z0-9]{6}-)|waka_|patch_|vc[piark]_|vercel_|PRIVATE-|T3BlbkFJ|wh_|tk_|mfa\.")
_SHAPES = [re.compile(p, re.S) for p in (
    r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----(.*?)(?:-----END |\Z)",
    r"PuTTY-User-Key-File-\d.*?Private-Lines: \d+\n(.*?)(?:Private-MAC|\Z)",
    rf"(?<![\w./+-])((?:{_BEGINNINGS})[\w.~+/=-]{{12,}})",
    r"(?<![A-Z0-9])((?:AKIA|ASIA|ABIA|ACCA|AROA|AIDA)[A-Z0-9]{16})(?![A-Z0-9])",
    r"(?<![\w.])(eyJ[\w-]{8,}\.[\w-]{8,}(?:\.[\w-]*){1,3})",                        # a web token
    r"(?<!\d)(\d{8,10}:AA[\w-]{32,34})(?![\w-])",                                   # a Telegram bot
    r"(?<![\w.])([MNO][\w-]{22,27}\.[\w-]{6}\.[\w-]{27,40})(?![\w-])",              # a Discord bot
    r"(?<!\w)((?:SK|AC)[0-9a-f]{32})(?!\w)",                                        # Twilio
    r"hooks\.slack\.com/(?:services|workflows|triggers)/([\w/]{20,})", r"discord(?:app)?\.com/api/webhooks/\d+/([\w-]{40,})", r"\.webhook\.office\.com/webhookb2/([\w@/-]{30,})",
    r"\$(?:2[abxy]?|1|5|6|y|7|apr1|argon2\w*|scrypt|pbkdf2[\w-]*)\$([^\s:'\"]{20,})",  # a password as systems store it
    r"[a-z][a-z0-9+.-]*://[^\s/:@'\"<>]*:([^\s/@'\"<>]{2,})@",                       # https://user:password@host
    r"otpauth://\S*?secret=([A-Za-z2-7]+)",
    r"(?<![\w-])(\d{6}(?:-\d{6}){7})(?![\w-])",                                          # a disk that Windows has encrypted
    r"(?<![\w-])((?=[A-Z0-9-]*\d)(?=[A-Z0-9-]*[A-Z])[A-Z0-9]{5}(?:-[A-Z0-9]{5}){3,})(?![\w-])",  # a licence
    r"(?i)https?://[^\s\"'<>]*/(?:login|signin|sign-in|magic|magic-link|reset|password-reset|verify|confirm|invite|invitation|activate|auth|sso|token)/(?:[\w-]{1,20}/)*([\w~.-]{20,})",
    r"(?m)^334 UGFzc3dvcmQ6\s*\n(\S+)", r"(?i)\bAUTH (?:PLAIN|LOGIN|XOAUTH2) ([A-Za-z0-9+/=]{8,})",  # signing in to a mail server
)]

# --- by name ------------------------------------------------------------------------------------------------------

_NAME = (r"(?:pass(?:word|wd|phrase|code|wort)?|pwd|pw|kennwort|zugangscode|contrase(?:ñ|n)a|mot de passe|secret|token|api[ _-]?key|apikey|access[ _-]?key|account[ _-]?key|private[ _-]?key|secret[ _-]?key|encryption[ _-]?key|signing[ _-]?key|"
         r"shared[ _-]?access[ _-]?(?:key|signature)|master[ _-]?key|license[ _-]?key|auth[ _-]?key|session[ _-]?(?:id|key|token)|sessionid|credentials?|connect\.sid|csrf[ _-]?token|psk|jwt|sig|signature|otp|bearer|(?:aes|des|hmac|rsa|cipher|crypto?|enc|nonce|wep|wpa2?)[_-]?key|(?:logged[_-]in|secure[_-]auth|auth|nonce)[_-](?:key|salt)|salt|(?:private|access)[_-]key[_-]id|appid|passcode)")
# DB_PASSWORD=, "clientSecret": , password: , --password=, access_token=...&
_ASSIGNED = re.compile(rf"""(?ix)(?<![A-Za-z0-9])["']?(?:[A-Za-z0-9]+[_.-])*[A-Za-z0-9]*?{_NAME}(?:[_-]?(?:base|hash|value|prod|dev|live|test|\d))*["']?(?:[ \t]*\([^)\n]{{0,30}}\))?
    [ \t]*(?:=>|:=|[:=])[ \t]*(?:
        "((?:[^"\\\n]|\\.)+)" | '((?:[^'\\\n]|\\.)+)' | `([^`\n]+)`
      | ([^\s"'`,;&<>()\[\]{{}}|]{{3,}}) )""")
_DEFINED = re.compile(rf"""(?i)\(\s*["'](?:\w+[_.-])*\w*?{_NAME}\w*["'][ \t]*,[ \t]*(?:"([^"\n]{{3,}})"|'([^'\n]{{3,}})')|ConvertTo-SecureString\s+(?:-String\s+)?(?:"([^"\n]+)"|'([^'\n]+)')""")  # define('DB_PASSWORD', '...')
_BLOCK = re.compile(rf"(?im)^([ \t]*)[\w.-]*{_NAME}[\w.-]*[ \t]*:[ \t]*[|>][+-]?[ \t]*\n((?:\1[ \t]+\S.*\n?)+)")  # a longer one in YAML
_XML = re.compile(rf"(?is)<([\w:.-]*{_NAME}[\w:.-]*)(?:\s[^>]*)?>([^<\n]{{3,}})</\1>")
_HEADER = re.compile(r"(?im)\b(?:proxy-)?authorization[\"']?\s*[:=](?!\s*[\"']?(?:[\w-]+\s+)?[$<{%])\s*[\"']?(?:(?:bearer|basic|token|digest|apikey|negotiate|aws4-hmac-sha256)\s+)?([^\"'\n]+)|\b(?:set-)?cookie[\"']?\s*:\s*[\"']?([^\"'\n]+)|\b(?:x-[\w-]*(?:key|token|secret|auth)[\w-]*)[\"']?\s*[:=]\s*[\"']?([^\s\"']+)")
_BEARER = re.compile(r"(?i)\bbearer\s+([\w.~+/=-]{12,})")
_FLAG = re.compile(rf"(?i)(?<!\S)--?[\w-]*(?:{_NAME})[ =]+(?:\"([^\"\n]+)\"|'([^'\n]+)'|([^\s\"'-]\S{{2,}}))|\b(?:sshpass|mysql|mysqldump|mariadb|docker login|htpasswd)\b[^\n|;]*?\s(?-i:-p) ?(?:\"([^\"\n]+)\"|'([^'\n]+)'|([^\s\"'-]\S{{2,}}))|\bcurl\b(?:[^\n|;]|\\\n)*?\s(?:-u|--user)[ =]?[\"']?[^\s:\"']+:([^\s\"']+)")
_LOGIN = re.compile(r"(?im)\blogin\s+\S+\s+password\s+(\S+)|^\S+:(?:\d{2,5}|\*):[^\s:]+:[^\s:]+:(\S+)$|\bIDENTIFIED (?:WITH \S+ )?BY\s+'([^'\n]+)'|\b(?:WITH|SET)\s+PASSWORD\s+'([^'\n]+)'")
# "the wifi password is sunflower7", "das Passwort fürs WLAN lautet ..."
_SAID = re.compile(r"""(?ix)\b(?:pass(?:word|phrase|code|wort)|pw|kennwort|zugangscode|pin(?:\s?(?:code|number|nummer))?|(?:sign[ -]?in|log[ -]?in|verification|confirmation|bestätigungs|zutritts)[ -]?code|(?:door|gate|alarm|entry|access|security|unlock|tür)[ -]?code|code\s(?:for|to|of|vom|für)\s(?:the\s|our\s|die\s|das\s|den\s)?(?:\w+\s)?(?:alarm|door|gate|lock|safe|garage|shed|key\s?box|tür|tor|tresor|schloss|alarmanlage))\b
    (?:['’]s\b)?(?:\s+(?!is\b|was\b|ist\b|war\b|lautet\b)[^\s.!?:=]+){0,7}?\s*(?:(?<=['’]s)\s+(?:still|now|always)?|\b(?:is|was|ist|war|lautet|to|auf)\b(?:\s*(?:now|still|jetzt|noch|again|:|=))*|:|->|→)\s*
    (?:"([^"\n]+)"|'([^'\n]+)'|“([^”\n]+)”|„([^“\n]+)“|`([^`\n]+)`|([^\s"'`“„,;()\[\]]{3,})(?![(\[]))""")
# "Kennwort Blaubeere!1971": without a word between, it has to look like one
_BARE = re.compile(r"(?i)\b(?:pass(?:word|phrase|code|wort)|pw|pwd|kennwort|zugangscode)\s+(?=\S*[^\W\d_])(?=\S*(?:\d|[!$%&#@+*?=~^]\S))([^\s\"'`,;:()<>]{5,})")
_NUMBER = re.compile(r"(?i)(?<!error )(?<!status )(?<!exit )(?<!return )(?<!zip )(?<!postal )(?<!post )(?<!area )(?<!country )(?<!http )(?<!response )\bcode(?:\s+(?!is\b|ist\b)\w+){0,6}?\s*(?:\b(?:is|ist|lautet)\b|:)\s*(\d{3}[ -]?\d{3}|\d{5,8})(?![\w-])")  # that somebody was sent
_LINES = re.compile(r"(?m)(?:^[ \t]*(?:[-*•]|\d{1,2}[.):])?[ \t]*[A-Za-z0-9]{4,8}(?:-[A-Za-z0-9]{4,8}){1,3}[ \t]*(?:\n|\Z)){4,}")  # recovery codes, whatever stands above them
_PHRASE = re.compile(r"(?i)\b(?:seed|recovery|mnemonic|secret|wallet)[ -]?(?:phrase|words|mnemonic)\b[^\n:]{0,60}[:\n]\s*((?:(?:\d+[.)]\s*)?[a-z]{3,8}(?:[ \t,]+|\s*\n\s*(?=\d+[.)]))){11,}(?:\d+[.)]\s*)?[a-z]{3,8})")
_CODES = re.compile(r"(?im)\b(?:(?:recovery|backup|emergency|scratch|one[- ]time|2fa|mfa|two[- ]factor|wiederherstellungs|ersatz)[ -]?(?:codes?|keys?)|codes? (?:for|to) (?:2fa|two[- ]factor))\b[^\n]{0,120}((?:\n+[ \t]*(?:[-*•]|\d+[.):])?[ \t]*(?:[A-Za-z0-9]{3,12}(?:[- ][A-Za-z0-9]{3,12}){0,7})(?=[ \t]*(?:\n|\Z)))+|(?:[:,]?\s+[A-Za-z0-9]*\d[A-Za-z0-9]*(?:-[A-Za-z0-9]{3,12})+)+)")
_TOTP = re.compile(r"(?i)\b(?:totp|authenticator|2fa|mfa)\b[^\n]{0,60}?\b((?:[A-Z2-7]{4}[ -]?){4,16})(?![\w])")
_TOLD = [re.compile(p) for p in (r"(?i)\bkey\b\W+(?:is|it['’]s|its|ist|lautet|das ist)?:?\s*([0-9a-f]{24,})(?![\w-])", r"(?i)\bpassphrase\s+(?:is|ist|was)(?:\s+now|\s+jetzt)?\s+((?:[a-z]{3,12}[ -]){2,7}[a-z]{3,12})\b",
                                  r"(?i)\b(?:i['’]?ll|let me|ich)\s+(?:spell|buchstabiere)\s+(?:it|es)\b[,:]?\s*([^\n.]{8,200})", r"(?i)(\d{1,2}\s+(?:left|right|links|rechts)(?:\W+(?:then\s+|dann\s+)?\d{1,2}\s+(?:left|right|links|rechts)){1,5})")]
_CARD = re.compile(r"(?<![\d.-])(\d(?:[ -]?\d){12,18})(?![\d.-]*\d)")
# What stands there when it is no password: another name for it, a type, or something in a program's text.
_NONE = re.compile(r"""(?ix)\$[\w{(].*|%\w+%|\{\{?.*|<.*|\[.*|\*+|•+|x{3,}|\.{2,}|(?:process\.env|os\.environ|env|config|settings|secrets|vars?|self|this|args|opts|options|props|req|request|data|user|ctx|state|import\.meta)[.\[(].*|
    (?:your|my|the|our|dein|mein)[\w -]*|change[_-]?me.*|placeholder|example|redacted|hidden|none|null|nil|undefined|true|false|yes|no|str(?:ing)?|int|number|bool(?:ean)?|bytes|any|text|varchar.*|optional.*|required.*|required|missing|invalid|expired|empty|
    await|async|new|function|lambda|return|let|const|wrong|incorrect|correct|not|too|in|on|at|for|and|or|only|also|set|reset|stored|saved|kept|gone|the|a|an|that|there|here|this|falsch|richtig|nicht|weg|hier|dort|noch|leer|abgelaufen|\w+\(.*|[/~]\S*|\w+\.(?:py|js|ts|env|json|ya?ml|txt|md)""")

# --- by its looks --------------------------------------------------------------------------------------------------

_LONG = re.compile(r"(?i:(?<!sha256:)(?<!public key: )(?<!publickey = )(?<!public_key=))(?<![\w/+=.-])[A-Za-z0-9_+/=~-]{24,}(?![\w/+=-])")
_PICTURE = re.compile(r"AAAA[BCE][23A-Z]|iVBORw0KGgo|/9j/|R0lGOD|UklGR|PHN2Zy|AAABAA|Qk0|d09G|T1RUT|sha(?:1|256|384|512)-|h1:")
_PUBLIC = re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*(?:PUBLIC KEY|CERTIFICATE|SIGNATURE|MESSAGE)(?: BLOCK| REQUEST)?-----.*?(?:-----END |\Z)", re.S)
_WORDY = re.compile(r"[A-Z]?[a-z]{3,}|[A-Z]{3,}")


@cache
def _wallet_words() -> frozenset[str]:
    return frozenset((Path(__file__).parent / "data/bip39-en.txt").read_text(encoding="utf-8").split())


def _random(s: str) -> bool:
    """Is this a key rather than a name, a path or a hash? Those are made of words, or of nothing but hexadecimal digits."""
    bare = re.sub(r"[-_=+/~]", "", s)
    if len(bare) < 22 or s.startswith(("_ZN", "_R", "?")) or re.match(r"(?:cus|pi|ch|in|sub|evt|prod|price|pm|req|txn|acct|seti|si|re)_[A-Za-z0-9]+$", s) or re.fullmatch(r"[0-9a-fA-F]+|\d+", bare) or _PICTURE.match(s) or not (re.search(r"\d", bare) and re.search(r"[a-z]", bare) and re.search(r"[A-Z]", bare)):
        return False
    if sum(len(w) for w in _WORDY.findall(s) if len(w) > 3 and ordinary(w.lower())) > 0.35 * len(bare):
        return False
    seen, n = Counter(bare), len(bare)
    return -sum(c / n * math.log2(c / n) for c in seen.values()) > (3.6 if n < 32 else 3.9)


def _card(digits: str) -> bool:
    d = [int(c) for c in digits if c.isdigit()]
    return d[0] in (3, 4, 5, 6) and len(set(d)) > 3 and sum(x if i % 2 == 0 else x * 2 - 9 * (x > 4) for i, x in enumerate(reversed(d))) % 10 == 0


# In a sentence about getting in somewhere, what looks like a password or a code most likely is one: "just punch in 4471 and press disarm", "the zip opens with tulip_77_garden".
_GETTING_IN = re.compile(r"""(?ix)\b(?:pass(?:es|word\w*|phrase|code|wort)?|pw|wi-?fi|wlan|wpa2?|log(?:ged|ging|s)?[ -]?in|log[ -]?on|sign(?:ed|ing|s)?[ -]?in|sudo|unlock\w*|encrypt\w*|decrypt\w*|router|credentials?|kennwort|zugang\w*|anmeld\w*|einloggen|
    api[ -]?key|key|schlüssel|get(?:ting)?\s(?:in|into|on\sit)|open\sit|opens?\swith|keystore)\b""")
_DOORS = re.compile(r"""(?ix)\b(?:doors?|gate|alarm|disarm|padlock|lock|safe|vault|locker|key[ ]?box|building|garage|shed|combination|pin|codes?|(?:four|five|six|eight)\s(?:digits?|numbers?)|digits|texted|unlocks?|voicemail|card|personal\sidentification\snumber|
    geheimzahl|haustür|tür|tor|tresor|schloss|alarmanlage|raute|karte|wlan|wi-?fi|schlüssel)\b""")
_NO_CODE = re.compile(r"(?i)(?:\b(?:error|status|exit|return|http|port|line|row|page|pr|issue|ticket|order|invoice|version|build|commit|step|zip|postal|area|country|year|ending|ends|room|house|id|size|width|height|limit|timeout|call|dial|phone|tel)\W{0,3}(?:in\W{0,2}|code\W{0,3})?|[#$€£.:/])$")
_UNIT = re.compile(r"(?i)\s?(?:ms|s|sec\w*|min\w*|h|hours?|days?|px|%|kb|mb|gb|euros?|dollars?|€|items?|rows?|lines?|times?|tests?|files?|people|users?|years?|[:/.]\d)\b")
_MIXED = re.compile(r"(?<![\w@/.:$=-])(?=\S*[A-Za-z])(?=\S*(?:\d|[!$%^&*?#+]\S))[A-Za-z0-9][\w!$%^&*?#+~.-]{5,40}[\w!$%^&*?#+~](?![\w@/(=\[])")
# What has a number in it and is no password: a file, a version, a ticket, a constant, a hash, the name of something technical.
_TECHNICAL = re.compile(r"v?\d[\w.-]*|[\w-]+\.[A-Za-z]{2,5}|(?i:sha|utf|md|aes|rsa|ed|base|http|ipv|x|win|py|python|node|php|h|mp|wpa|cp|iso|rfc|oauth|tls|ssl|qa|user|test|admin|id|step|version|port|line)[-_]?\d+[\w.-]*|[0-9a-f]{7,40}|[A-Z0-9_]+|[A-Z]{2,10}-\d+\S*")
_DIGITS = re.compile(r"(?<![\w.,:/#+-])(\d(?:[ -]\d){3,7}|\d{4}(?:[ -]\d{4}){2,7}|\d{3}[ -]\d{3}|\d{4,8})(?![\w:/%]|[.,-]\d)")


def _spoken(text: str) -> list[tuple[int, int]]:
    out = []
    for m in re.finditer(r"[^\n]+?(?:[.!?](?=\s)|$|(?=\n))", text):
        if not (into := bool(_GETTING_IN.search(m[0]))) and not _DOORS.search(m[0]) or len(m[0]) > 600:
            continue
        if into:
            for w in _MIXED.finditer(m[0]):
                digits, marks = len(re.findall(r"\d", w[0])), len(re.findall(r"[!$%^&*?#+=](?=\w)", w[0]))
                letters = re.findall(r"[A-Za-z]+", w[0])
                if (digits >= 2 or marks or re.search(r"[a-z]\d[a-zA-Z]{2}", w[0]) and len(w[0]) > 7) and max(map(len, letters)) >= 3 and not _TECHNICAL.fullmatch(w[0]):
                    out.append((m.start() + w.start(), m.start() + w.end()))
        if _DOORS.search(m[0]):
            for w in _DIGITS.finditer(m[0]):
                if not _NO_CODE.search(m[0][:w.start()]) and not _UNIT.match(m[0][w.end():]) and not re.fullmatch(r"(?:19|20)\d\d", w[0]):
                    out.append((m.start() + w.start(1), m.start() + w.end(1)))
    return out


def _wallets(text: str) -> list[tuple[int, int]]:
    """Twelve words or more in a row from the list that wallets take theirs from. In a sentence there is always one that isn't in it."""
    out, run = [], []
    for m in [*re.finditer(r"[A-Za-z]+", text), None]:
        mine = bool(m) and m[0].lower() in _wallet_words()
        if mine and (not run or re.fullmatch(r"[\s,.)\d]{1,8}", text[run[-1].end():m.start()])):
            run.append(m)
            continue
        if len(run) >= 12:
            out.append((run[0].start(), run[-1].end()))
        run = [m] if mine else []
    return out


def hide(text: str) -> str:
    """The text without the keys and passwords in it, as far as they can be told."""
    gone: list[tuple[int, int]] = []

    def take(pattern: re.Pattern, sure: bool = True) -> None:
        for m in pattern.finditer(text):
            for g in range(1, (m.re.groups or 0) + 1):
                if m[g] and (pattern is not _XML or g > 1) and (pattern is not _BLOCK or g > 1) and m[g].strip() and (sure or not _none(m, g)):
                    gone.append(m.span(g))

    def _none(m: re.Match, g: int) -> bool:
        word, bare = m[g].strip(), m.re is _SAID and g == m.re.groups or m.re is _ASSIGNED and g == 4
        word = word.rstrip(".,;:!?)") if bare else word
        if not word or _NONE.fullmatch(word) or bare and text[m.end(g):m.end(g) + 1] in tuple("([") or m.re is _SAID and re.match(r"(?i)pin\b.*\s(?:to|auf)\s", m[0]):
            return True
        # "The password is wrong" says nothing, "the password is sunflower" does. Nobody can tell for all words, so the everyday ones stay.
        return bare and m.re is _SAID and word.isalpha() and word.islower() and ordinary(word)
    for shape in _SHAPES:
        gone += [m.span(1) for m in shape.finditer(text) if m[1] and m[1].strip() and not re.fullmatch(r"\$\{?\w+(?::?-[^}]*)?\}?|<[^>]*>|\{\{?.*|%\w+%?|\*+|x{3,}", m[1])]
    take(_BEARER, sure=False)
    for named in (_HEADER, _LOGIN, _PHRASE, _CODES, _TOTP, _BLOCK):
        take(named)
    for named in (_BARE, _NUMBER, *_TOLD):
        take(named)
    for named in (_ASSIGNED, _DEFINED, _XML, _FLAG, _SAID):
        take(named, sure=False)
    gone += [m.span() for m in _LINES.finditer(text) if len(re.findall(r"(?m)^.*\d.*$", m[0])) >= m[0].strip().count("\n") // 2 + 1]
    gone += _wallets(text) + _spoken(text)
    gone += [m.span(1) for m in _CARD.finditer(text) if _card(m[1])]
    public = [m.span() for m in _PUBLIC.finditer(text)]
    gone += [m.span() for m in _LONG.finditer(text) if _random(m[0]) and not any(a <= m.start() < b for a, b in public)]
    out, at = [], 0
    for a, b in sorted(gone):
        if b <= at:
            continue
        if a >= at:
            out += [text[at:a], VEIL]
        at = b
    return "".join([*out, text[at:]])
