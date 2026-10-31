"""Shuffle and commit-reveal tests."""

from engine.cards import CANONICAL_DECK
from engine.shuffle import build_deck, commitment, new_seed, verify


def test_same_seed_same_deck():
    seed = b"\x01" * 32
    d1 = build_deck(seed)
    d2 = build_deck(seed)
    assert d1 == d2
    assert sorted(d1) == sorted(CANONICAL_DECK)
    assert d1 != CANONICAL_DECK  # almost surely shuffled


def test_different_seeds_differ():
    a = build_deck(b"\x01" * 32)
    b = build_deck(b"\x02" * 32)
    assert a != b


def test_commitment_verify_round_trip():
    seed = new_seed()
    salt = b"salt-sixteen!!!!"
    deck = build_deck(seed)
    c = commitment(seed, salt)
    assert isinstance(c, str) and len(c) == 64
    assert verify(seed, salt, c, deck) is True


def test_tampered_deck_fails_verify():
    seed = b"\xab" * 32
    salt = b"\xcd" * 16
    deck = build_deck(seed)
    c = commitment(seed, salt)
    tampered = list(deck)
    tampered[0], tampered[1] = tampered[1], tampered[0]
    assert verify(seed, salt, c, tampered) is False


def test_wrong_commitment_fails():
    seed = b"\x11" * 32
    salt = b"\x22" * 16
    deck = build_deck(seed)
    assert verify(seed, salt, "0" * 64, deck) is False


def test_new_seed_length():
    s = new_seed()
    assert isinstance(s, bytes) and len(s) == 32
