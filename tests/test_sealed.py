"""The formats of sync against docs/sync-vectors.json, and what must never be accepted. server/vectors_test.go reads the same file."""
import importlib.util
import json
import os
from pathlib import Path

import pytest

from sotto import sealed, sync
from sotto.items import agreed, lacks, merge
from sotto.sealed import Broken, H, Item, Words, b64, unb64

V = json.loads((Path(__file__).parents[1] / "docs/sync-vectors.json").read_text(encoding="utf-8"))
ACCOUNT, KEY = unb64(V["account"]), unb64(V["key"])


def test_hashes_keys_and_words():
    for h in V["hash"]:
        assert b64(H(unb64(h["in"]), unb64(h.get("key", "")))) == h["out"]
    for k in V["kdf"]:
        assert b64(sealed.kdf(unb64(k["key"]), k["n"], k["label"].encode())) == k["out"]
    w = V["words"]
    assert sealed.phrase_of(unb64(w["entropy"])) == w["phrase"] and b64(sealed.entropy_of("  " + w["phrase"].upper() + "\n")) == w["entropy"]
    words = Words(w["phrase"])
    assert (b64(words.seed), b64(words.public)) == (w["seed"], w["public"]) and words.open(unb64(w["box"])) == [ACCOUNT, KEY]
    for wrong in V["words_refused"]:
        with pytest.raises(Broken):
            sealed.entropy_of(wrong)
    with pytest.raises(Broken):
        Words(sealed.phrase_of(bytes(16))).open(unb64(w["box"]))
    assert sealed.phrase_of(bytes([0x80] * 16)) == "letter advice cage absurd amount doctor acoustic avoid letter advice cage above", "as BIP 39 has it"


def test_libsodium_agrees_about_the_key_derivation():
    import ctypes
    import ctypes.util
    if not (name := ctypes.util.find_library("sodium")):
        pytest.skip("no libsodium on this computer")
    lib, out = ctypes.CDLL(name), ctypes.create_string_buffer(32)
    lib.crypto_kdf_derive_from_key(out, 32, ctypes.c_uint64(7), b"sottosyn", KEY)
    assert out.raw == sealed.kdf(KEY, 7, b"sottosyn")


def test_envelopes():
    assert [[n, sealed.padded_size(n)] for n, _ in V["padding"]] == V["padding"]
    for e in V["envelopes"]:
        item = sealed.unseal(KEY, ACCOUNT, unb64(e["id"]), unb64(e["envelope"]))
        assert sealed.write_item(item).decode() == e["json"] and b64(sealed.seal(KEY, ACCOUNT, unb64(e["id"]), item, unb64(e["nonce"]))) == e["envelope"]
    for e in V["refused"]:
        with pytest.raises(Broken):
            sealed.unseal(KEY, ACCOUNT, unb64(e["id"]), unb64(e["envelope"]))
    for key, account in ((bytes(32), ACCOUNT), (KEY, bytes(16))):
        with pytest.raises(Broken):
            sealed.unseal(key, account, unb64(V["envelopes"][0]["id"]), unb64(V["envelopes"][0]["envelope"]))


def test_the_server_sees_other_ids_in_each_account():
    for x in V["outer_ids"]:
        assert b64(sealed.outside(unb64(x["key"]), unb64(x["id"]))) == x["outer"] and b64(sealed.inside(unb64(x["key"]), unb64(x["outer"]))) == x["id"]
    assert len({x["outer"] for x in V["outer_ids"]}) == len(V["outer_ids"])
    keys, ids = [os.urandom(32) for _ in range(2)], [n.to_bytes(16, "big") for n in range(500)]
    seen = [[sealed.outside(k, i) for i in ids] for k in keys]
    assert len({*seen[0], *seen[1], *ids}) == 1500 and all(sealed.inside(k, o) == i for k, all_ in zip(keys, seen) for i, o in zip(ids, all_))


def test_short_things_all_have_the_same_size_and_never_the_same_bytes():
    made = [sealed.seal(KEY, ACCOUNT, bytes(16), Item("ignored", {"word": w}, {"abcdefgh": 1})) for w in ("I", "I", "Kubernetes")]
    assert len({len(m) for m in made}) == 1 and len(set(made)) == 3


@pytest.mark.parametrize("x", V["items"], ids=lambda x: x["why"])
def test_the_form_of_an_item(x):
    if x["fine"]:
        assert (got := sealed.read_item(x["json"].encode())) and sealed.read_item(sealed.write_item(got)) == got
    else:
        with pytest.raises(Broken):
            sealed.read_item(x["json"].encode("utf-8", "surrogatepass"))


def test_what_is_not_even_text():
    for raw in (b"\xff\xfe{", b'{"kind":"snippet","gone":true,"seen":{"abcdefgh":1}}\xff', b"[" * 1_900_000, b"\x80" * 1000):
        with pytest.raises(Broken):
            sealed.read_item(raw)


def test_what_nobody_else_would_take_is_not_sent():
    for data in ({"trigger": "a", "text": "\ud800", "formatted": 0}, {"trigger": "a", "text": "b"}, {"trigger": "a", "text": "x" * sealed.BIGGEST, "formatted": 0}, {"trigger": "a", "text": float("nan"), "formatted": 0}):
        with pytest.raises(Broken):
            sealed.seal(KEY, ACCOUNT, bytes(16), Item("snippet", data, {"abcdefgh": 1}))
    empty = len(sealed.write_item(Item("snippet", {"trigger": "a", "text": "", "formatted": 0}, {"abcdefgh": 1})))
    long = Item("snippet", {"trigger": "a", "text": "x" * (sealed.BIGGEST - 1 - empty), "formatted": 0}, {"abcdefgh": 1})
    assert len(sealed.write_item(long)) == sealed.BIGGEST - 1 and sealed.unseal(KEY, ACCOUNT, bytes(16), sealed.seal(KEY, ACCOUNT, bytes(16), long)) == long, "as long as it gets"


def test_what_the_server_is_told():
    """The app writes exactly the bytes that are in the file. That the server takes them is tried in Go."""
    fine = {(r["to"], r["why"]): unb64(r["body"]) for r in V["requests"]}
    item = fine["POST /v3/items", "one item"]
    assert sealed.write_items([(item[:16], 7, item[28:])]) == item
    login = V["login"]
    assert unb64(login["public"]) + unb64(login["challenge"]) + sealed.login_proof(unb64(login["seed"]), unb64(login["challenge"]), login["host"].upper()) == fine["POST /v3/login", "fine"] and fine["POST /v3/login", "fine"][64:] == unb64(login["sig"])
    assert fine["POST /v3/accounts", "without an invitation"] == ACCOUNT + sealed.public(unb64(login["seed"])) + unb64(V["words"]["public"]) + unb64(V["words"]["box"])


@pytest.mark.parametrize("kind,x", [(k, x) for k, all_ in V["answers"].items() for x in all_], ids=lambda x: x if type(x) is str else x["why"])
def test_what_the_server_answers(kind, x):
    read = {"items": lambda raw: sealed.read_items(raw, x["after"]), "taken": lambda raw: sealed.read_taken(raw, x["of"]), "room": sealed.read_notes}[kind]
    if x["fine"]:
        read(unb64(x["body"]))
    else:
        with pytest.raises(Broken):
            read(unb64(x["body"]))


def test_what_is_in_an_answer():
    good = {x["why"]: x for x in V["answers"]["items"]}
    ended, more, rows = sealed.read_items(unb64(good["one item, more to come, and the account has ended"]["body"]), 0)
    assert ended and more and [(b64(i), n, b64(e)) for i, n, e in rows] == [(V["envelopes"][0]["id"], 9, V["envelopes"][0]["envelope"])]
    assert [r[1] for r in sealed.read_items(unb64(good["two"]["body"]), 0)[2]] == [9, 10] and sealed.read_items(unb64(good["nothing new"]["body"]), 9) == (False, False, [])
    assert sealed.read_taken(unb64(V["answers"]["taken"][0]["body"]), 2) == [5, 0] and sealed.read_notes(unb64(V["answers"]["room"][1]["body"])) == {1: bytes(32), 6: b""}


def test_whose_changes_are_in_it():
    for s in V["seen"]:
        assert {(False, False): "the same", (True, False): "newer", (False, True): "older", (True, True): "both"}[lacks(s["here"], s["there"]), lacks(s["there"], s["here"])] == s["is"]


@pytest.mark.parametrize("m", V["merges"], ids=lambda m: m["what"])
def test_two_devices_changed_the_same_thing(m):
    assert merge(m["kind"], agreed(m["base"] or {}), m["here"], m["there"]) == (m["becomes"], m["beside"])


def test_addresses():
    for typed, address in V["addresses"]["good"].items():
        assert sync.check_address(typed) == sync.check_address(address) == address
    for wrong in V["addresses"]["wrong"]:
        with pytest.raises(sync.Trouble):
            sync.check_address(wrong)
    for x in V["login_hosts"]:
        assert sync._host(x["address"]) == sync._host(sync.check_address(x["address"])) == x["host"]


def test_joining():
    j = V["joining"]
    there, new = unb64(j["there"]), unb64(j["new"])
    assert b64(sealed.commitment(new)) == j["commit"] and unb64(j["hands"]) == ACCOUNT + KEY
    for way in ("link", "typed"):
        w = j[way]
        for mine in ("there_secret", "new_secret"):
            got = sealed.joining(unb64(j[mine]), j["code"], there, new, unb64(w["link_key"]))
            assert (b64(got.secret), got.number) == (w["secret"], w["number"]) and b64(got.unlock(True, unb64(w["from_new"]))) == j["device"] and b64(got.unlock(False, unb64(w["from_there"]))) == j["hands"]
        with pytest.raises(Broken):
            got.unlock(False, unb64(w["from_new"]))  # a note sent back to where it came from
    for wrong in (bytes(32), b"short", bytes(33)):  # the first would make the secret zero
        with pytest.raises(Broken):
            sealed.joining(unb64(j["there_secret"]), j["code"], there, wrong)


def test_codes_and_numbers():
    assert [sync.as_code(r["typed"]) for r in V["codes"]] == [r["code"] for r in V["codes"]]
    assert not any(sync.ROOM.fullmatch(r) for r in V["codes_refused"]) and all(sync.ROOM.fullmatch(r["code"]) for r in V["codes"])
    assert sync.read_link(V["links"]["good"])["room"] == "K7QM2XPD"
    for wrong in V["links"]["wrong"]:
        with pytest.raises(sync.Trouble):
            sync.read_link(wrong)
    assert [sealed.Joining(unb64(n["secret"])).number for n in V["numbers"]] == [n["number"] for n in V["numbers"]]


def test_the_file_is_what_this_version_makes():
    spec = importlib.util.spec_from_file_location("vectors", Path(__file__).parent / "tools/vectors.py")
    spec.loader.exec_module(tool := importlib.util.module_from_spec(spec))
    assert json.loads(json.dumps(tool.make())) == V, "the format changed: is that meant? Then run tests/tools/vectors.py, and change the document too"


def test_only_one_way_to_write_bytes():
    assert unb64("AAE") == b"\0\1"
    for wrong in ("AAE=", "AAF", "AA E", "A", "AA+/", None, 5, "é"):
        with pytest.raises(Broken):
            unb64(wrong)
