"""The DMH envelope guard against the real kbird ScopedEnvelopeManager.

Skipped unless the kbird-wallet checkout is importable. The runbook's preflight
runs it with PYTHONPATH pointing at kbird. It checks the two audit fixes against
the real primitive rather than a fake: the escrow allowlist holds for x402
action types (P1-1), and a recorded spend reaches the primitive and consumes
its cumulative cap (P1-2). No chain, no network, no keys.
"""

import secrets

import pytest
from web3 import Web3

envelopes = pytest.importorskip("core.envelopes", reason="kbird-wallet not on PYTHONPATH")

from escrow.authorize import EnvelopeDenied, EnvelopeGuard, buy_in_scope  # noqa: E402

ESCROW = "0x" + "ec" * 20
ROGUE = "0x" + "0d" * 20
WALLET = "0x" + "11" * 20


@pytest.fixture
def manager(tmp_path):
    return envelopes.ScopedEnvelopeManager(storage_path=str(tmp_path / "envelopes.json"),
                                           key_material=secrets.token_bytes(32))


def test_real_primitive_x402_actions_cannot_leave_the_escrow_allowlist(manager):
    guard = EnvelopeGuard(manager)
    scope = buy_in_scope(guard, "t", WALLET, 100, ESCROW)
    for action in ("x402", "x402_payment"):
        with pytest.raises(EnvelopeDenied, match="allowed_contracts"):
            guard.authorize(scope.id, chain="base", target=ROGUE, amount=100, action_type=action)
    assert guard.authorize(scope.id, chain="base", target=ESCROW, amount=100, action_type="buy_in")


def test_real_primitive_records_the_spend_and_enforces_its_cumulative_cap(manager):
    guard = EnvelopeGuard(manager)
    scope = buy_in_scope(guard, "session", WALLET, 100, ESCROW)
    auth = guard.authorize(scope.id, chain="base", target=ESCROW, amount=60, action_type="buy_in")
    guard.record_spend(auth, tx_hash="0x" + "ab" * 32)  # raises if kbird's record_spend refuses the call

    with pytest.raises(EnvelopeDenied, match="cumulative"):
        guard.authorize(scope.id, chain="base", target=ESCROW, amount=60, action_type="buy_in")
    decision = manager.evaluate_policy(scope.id, "base", Web3.to_checksum_address(ESCROW), 60, "buy_in")
    assert not decision["allowed"], "after record_spend the wallet layer's own cap must deny 60 + 60 > 100"
