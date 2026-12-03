import pytest


def _bare_bridge(cooldown=15.0, cap=3):
    """A bridge with only the rate-limit state, no chain connection."""
    import threading
    from escrow.lobby_chain import BaseSepoliaLobbyBridge

    bridge = object.__new__(BaseSepoliaLobbyBridge)
    bridge._lock = threading.Lock()
    bridge.escrow_cooldown = cooldown
    bridge.escrow_hourly_cap = cap
    bridge._escrow_stamps = []
    bridge._last_escrow_at = -1e9
    return bridge


def test_escrow_slots_hit_the_hourly_cap_and_ignore_old_stamps():
    bridge = _bare_bridge(cooldown=0.0, cap=3)
    for t in (0.0, 10.0, 20.0):
        bridge._claim_escrow_slot(now=t)
    with pytest.raises(RuntimeError, match="hourly cap"):
        bridge._claim_escrow_slot(now=30.0)
    # an hour later the oldest stamp has aged out, so a slot is free again
    bridge._claim_escrow_slot(now=3601.0)
    assert bridge._escrow_stamps[-1] == 3601.0
    assert 0.0 not in bridge._escrow_stamps          # the t=0 slot expired
    assert len(bridge._escrow_stamps) == 3


def test_escrow_slot_respects_the_cooldown():
    bridge = _bare_bridge(cooldown=15.0, cap=10)
    bridge._claim_escrow_slot(now=100.0)
    with pytest.raises(RuntimeError, match="cooldown"):
        bridge._claim_escrow_slot(now=110.0)
    bridge._claim_escrow_slot(now=116.0)
