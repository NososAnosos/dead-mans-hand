"""Tests for gateway/live_stats.py.

Covers:
  - Two different addresses get separate entries.
  - Demo hands land only in the aggregate entry (never create a per-player entry).
  - prune_stats removes a 91-day-old entry and keeps an 89-day-old one.
  - delete_address_stats removes one address and leaves the other untouched.
"""

import time
from unittest.mock import patch

import pytest

import gateway.live_stats as ls


ADDR_A = "0xAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
ADDR_B = "0xBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"
DEMO_ADDR = "0xC264eB236a7F251cb386FEacE6e4fBE6bb504063"  # from project .env


@pytest.fixture(autouse=True)
def reset(tmp_path, monkeypatch):
    """Isolate every test: clear the in-memory store, redirect disk writes to
    a temp directory, and patch the demo address to a known value."""
    ls._clear_for_test()
    monkeypatch.setattr(ls, "STATS_FILE", tmp_path / "live-stats.json")
    monkeypatch.setattr(ls, "_DEMO_ADDRESS", DEMO_ADDR)
    yield
    ls._clear_for_test()


# ---------------------------------------------------------------------------
# Separate entries for different addresses
# ---------------------------------------------------------------------------

def test_two_addresses_get_separate_entries():
    ls.record_hand(ADDR_A, is_demo=False, chips_delta=50, won=True)
    ls.record_hand(ADDR_B, is_demo=False, chips_delta=-30, won=False)

    stats = ls.get_stats()
    entries_by_addr = {e["address"]: e for e in stats["entries"]}

    assert ADDR_A in entries_by_addr
    assert ADDR_B in entries_by_addr
    assert entries_by_addr[ADDR_A]["hands_played"] == 1
    assert entries_by_addr[ADDR_A]["hands_won"] == 1
    assert entries_by_addr[ADDR_A]["net_chips"] == 50
    assert entries_by_addr[ADDR_B]["hands_played"] == 1
    assert entries_by_addr[ADDR_B]["hands_won"] == 0
    assert entries_by_addr[ADDR_B]["net_chips"] == -30
    # entries must be independent: different address keys
    assert ADDR_A != ADDR_B


def test_multiple_hands_accumulate_per_address():
    ls.record_hand(ADDR_A, is_demo=False, chips_delta=100, won=True)
    ls.record_hand(ADDR_A, is_demo=False, chips_delta=-20, won=False)

    stats = ls.get_stats()
    entry = {e["address"]: e for e in stats["entries"]}[ADDR_A]
    assert entry["hands_played"] == 2
    assert entry["hands_won"] == 1
    assert entry["net_chips"] == 80


# ---------------------------------------------------------------------------
# Demo hands land only in the aggregate entry
# ---------------------------------------------------------------------------

def test_demo_hand_goes_to_demo_aggregate_not_caller():
    """A demo hand called with a player address must NOT create a per-player entry."""
    ls.record_hand(ADDR_A, is_demo=True, chips_delta=10, won=True)

    stats = ls.get_stats()
    entries_by_addr = {e["address"]: e for e in stats["entries"]}

    # The caller's address must NOT appear
    assert ADDR_A not in entries_by_addr, (
        "demo hand must never create a per-player entry"
    )
    # The demo aggregate address MUST appear
    assert DEMO_ADDR in entries_by_addr
    agg = entries_by_addr[DEMO_ADDR]
    assert agg["is_demo_aggregate"] is True
    assert agg["hands_played"] == 1
    assert agg["hands_won"] == 1
    assert agg["net_chips"] == 10


def test_demo_aggregate_accumulates():
    ls.record_hand(ADDR_A, is_demo=True, chips_delta=20, won=True)
    ls.record_hand(ADDR_B, is_demo=True, chips_delta=-5, won=False)

    stats = ls.get_stats()
    agg = {e["address"]: e for e in stats["entries"]}[DEMO_ADDR]
    # Both demo hands go to the same bucket regardless of caller address
    assert agg["hands_played"] == 2
    assert agg["hands_won"] == 1
    assert agg["net_chips"] == 15


def test_demo_and_wallet_coexist_independently():
    ls.record_hand(ADDR_A, is_demo=False, chips_delta=50, won=True)
    ls.record_hand(ADDR_B, is_demo=True, chips_delta=-10, won=False)

    stats = ls.get_stats()
    by_addr = {e["address"]: e for e in stats["entries"]}

    assert ADDR_A in by_addr
    assert DEMO_ADDR in by_addr
    assert ADDR_B not in by_addr


# ---------------------------------------------------------------------------
# Pruning
# ---------------------------------------------------------------------------

def test_prune_removes_91_day_old_keeps_89_day_old():
    now = time.time()
    days_91_ago = now - (91 * 86_400.0)
    days_89_ago = now - (89 * 86_400.0)

    ls.record_hand(ADDR_A, is_demo=False, chips_delta=0, won=False)
    ls.record_hand(ADDR_B, is_demo=False, chips_delta=0, won=False)

    # Manually backdate the timestamps to simulate old entries
    with ls._lock:
        ls._entries[ADDR_A]["last_played"] = days_91_ago
        ls._entries[ADDR_B]["last_played"] = days_89_ago

    removed = ls.prune_stats()

    assert removed == 1
    stats = ls.get_stats()
    by_addr = {e["address"]: e for e in stats["entries"]}
    assert ADDR_A not in by_addr, "91-day-old entry must be pruned"
    assert ADDR_B in by_addr, "89-day-old entry must be kept"


def test_prune_returns_zero_when_nothing_stale():
    ls.record_hand(ADDR_A, is_demo=False, chips_delta=10, won=True)
    removed = ls.prune_stats()
    assert removed == 0


def test_retention_constant_is_90_days():
    assert ls.RETENTION_DAYS == 90


# ---------------------------------------------------------------------------
# Deletion
# ---------------------------------------------------------------------------

def test_delete_removes_target_leaves_other():
    ls.record_hand(ADDR_A, is_demo=False, chips_delta=10, won=True)
    ls.record_hand(ADDR_B, is_demo=False, chips_delta=20, won=True)

    result = ls.delete_address_stats(ADDR_A)
    assert result is True

    stats = ls.get_stats()
    by_addr = {e["address"]: e for e in stats["entries"]}
    assert ADDR_A not in by_addr, "deleted address must be gone"
    assert ADDR_B in by_addr, "other address must be untouched"
    assert by_addr[ADDR_B]["hands_played"] == 1


def test_delete_returns_false_for_unknown_address():
    result = ls.delete_address_stats(ADDR_A)
    assert result is False


def test_delete_idempotent_on_missing():
    ls.record_hand(ADDR_A, is_demo=False, chips_delta=5, won=False)
    ls.delete_address_stats(ADDR_A)
    result = ls.delete_address_stats(ADDR_A)
    assert result is False


# ---------------------------------------------------------------------------
# Persistence round-trip
# ---------------------------------------------------------------------------

def test_persistence_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(ls, "STATS_FILE", tmp_path / "live-stats.json")
    ls._clear_for_test()

    ls.record_hand(ADDR_A, is_demo=False, chips_delta=99, won=True)
    # Reload from disk into a fresh store
    ls._clear_for_test()
    ls._load()

    stats = ls.get_stats()
    by_addr = {e["address"]: e for e in stats["entries"]}
    assert ADDR_A in by_addr
    assert by_addr[ADDR_A]["net_chips"] == 99
