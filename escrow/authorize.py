"""DMH-side enforcement around the kbird envelope primitive.

The kbird ``ScopedEnvelopeManager`` is shared code with other consumers, so the
two audit findings against it are closed here, at the Dead Man's Hand adapter
layer, without editing kbird:

* **P1-1.** ``evaluate_policy`` skips the target-contract allowlist when the
  action type is ``x402``/``x402_payment``. ``EnvelopeGuard.authorize`` checks
  the target against the envelope's ``allowed_contracts`` itself, for every
  action type, before it asks the primitive, and denies on a miss whatever the
  primitive says. The allowlist it checks is the one DMH asked for at creation.
  If the primitive reports a different stored allowlist, the envelope is refused.
* **P1-2.** Nothing called ``record_spend``, so the envelope's cumulative cap
  was never enforced. ``authorize`` reserves the amount against a DMH-side
  tally (spent + reserved + amount must fit the cap). ``record_spend`` is
  called only after the on-chain deposit confirms. It commits the reservation
  and forwards the spend to the primitive. If the primitive refuses the spend,
  the buy-in is not complete.

Every denial raises ``EnvelopeDenied``. It subclasses ``ValueError`` so callers
that already treated "the envelope did not authorize the buy-in" as a
``ValueError`` keep working.
"""

from __future__ import annotations

import inspect
import time
from dataclasses import dataclass

from web3 import Web3

POLICY_CHAIN = "base"  # kbird's policy alias; every transaction still goes through the 84532-asserting transport


class EnvelopeDenied(ValueError):
    """The DMH adapter refused an envelope action."""


def _canonical(address) -> str:
    if not isinstance(address, str) or not Web3.is_address(address):
        raise EnvelopeDenied(f"not an EVM address: {address!r}")
    return Web3.to_checksum_address(address)


@dataclass
class EnvelopeScope:
    """What DMH asked the primitive for, plus the DMH-side spend tally."""

    id: str
    wallet: str
    chain: str
    allowed_contracts: frozenset[str]
    max_tx: int
    max_spend: int
    expires_at: int
    spent: int = 0
    reserved: int = 0


@dataclass
class Authorization:
    envelope_id: str
    chain: str
    target: str
    amount: int
    action_type: str
    decision: dict
    state: str = "reserved"  # reserved -> spent | released


class EnvelopeGuard:
    """Wraps one envelope manager. Every DMH envelope action goes through here."""

    def __init__(self, manager, *, clock=time.time):
        self.manager = manager
        self.clock = clock
        self.scopes: dict[str, EnvelopeScope] = {}

    # ---- creation ----

    def open(self, label: str, wallet: str, *, cap: int, allowed_contracts: list[str],
             chain: str = POLICY_CHAIN, ttl_seconds: int = 3600) -> EnvelopeScope:
        """Create an agent_yolo envelope locked to ``allowed_contracts`` with a cumulative cap."""
        if cap <= 0:
            raise EnvelopeDenied("envelope cap must be positive")
        requested = [_canonical(a) for a in allowed_contracts]
        if not requested:
            raise EnvelopeDenied("an envelope must name at least one allowed contract")
        envelope = self.manager.create_envelope(
            label=label, mode="agent_yolo", max_tx_usd=cap, max_spend_usd=cap, ttl_seconds=ttl_seconds,
            allowed_chains=[chain], allowed_contracts=requested, block_raw_transfers=True,
            auto_sweep_on_expiry=True, parent_evm_address=wallet,
        )
        stored = envelope.get("allowed_contracts")
        if stored is not None and {_canonical(a) for a in stored} != set(requested):
            raise EnvelopeDenied("the envelope primitive stored a different contract allowlist than DMH requested")
        scope = EnvelopeScope(id=envelope["id"], wallet=wallet, chain=chain, allowed_contracts=frozenset(requested),
                              max_tx=cap, max_spend=cap, expires_at=int(envelope["expires_at"]))
        self.scopes[scope.id] = scope
        return scope

    # ---- authorization ----

    def authorize(self, envelope_id: str, *, chain: str, target: str, amount: int,
                  action_type: str) -> Authorization:
        """Check DMH's own constraints, then the primitive's, and reserve ``amount``.

        The contract allowlist applies to every action type, including the
        x402 types the primitive exempts (audit P1-1).
        """
        scope = self.scopes.get(envelope_id)
        if scope is None:
            raise EnvelopeDenied("envelope was not opened through the DMH guard")
        try:
            canonical_target = _canonical(target)
        except EnvelopeDenied:
            raise EnvelopeDenied(f"{action_type}: target is not a contract address") from None
        if canonical_target not in scope.allowed_contracts:
            raise EnvelopeDenied(f"{action_type}: target {canonical_target} is not in the envelope's allowed_contracts")
        if chain != scope.chain:
            raise EnvelopeDenied(f"{action_type}: chain {chain!r} is not the envelope's chain {scope.chain!r}")
        if self.clock() >= scope.expires_at:
            raise EnvelopeDenied(f"{action_type}: envelope expired")
        if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
            raise EnvelopeDenied(f"{action_type}: amount must be a positive integer")
        if amount > scope.max_tx:
            raise EnvelopeDenied(f"{action_type}: amount {amount} exceeds the per-action cap {scope.max_tx}")
        committed = scope.spent + scope.reserved
        if committed + amount > scope.max_spend:
            raise EnvelopeDenied(f"{action_type}: amount {amount} would take cumulative spend to "
                                 f"{committed + amount}, above the envelope cap {scope.max_spend}")
        decision = self.manager.evaluate_policy(envelope_id, chain, canonical_target, amount, action_type)
        if not decision.get("allowed") or decision.get("requires_human_approval"):
            raise EnvelopeDenied(f"{action_type}: envelope policy denied ({decision.get('reason', 'denied')})")
        scope.reserved += amount
        return Authorization(envelope_id, chain, canonical_target, amount, action_type, decision)

    def release(self, auth: Authorization) -> None:
        """Return a reservation whose on-chain action never happened."""
        if auth.state != "reserved":
            return
        self.scopes[auth.envelope_id].reserved -= auth.amount
        auth.state = "released"

    def record_spend(self, auth: Authorization, *, tx_hash: str) -> None:
        """Commit a confirmed on-chain deposit against the envelope (audit P1-2).

        Call this only after the deposit is confirmed. The DMH tally counts the
        spend first, so a primitive failure fails closed: the chips have moved,
        the cap stays consumed, and this raises so the caller does not treat
        the buy-in as complete.
        """
        if auth.state != "reserved":
            raise EnvelopeDenied(f"authorization is {auth.state}, not reserved; refusing to record it twice")
        scope = self.scopes[auth.envelope_id]
        scope.reserved -= auth.amount
        scope.spent += auth.amount
        auth.state = "spent"
        try:
            result = _forward_record_spend(self.manager, auth, tx_hash)
        except Exception as exc:
            raise RuntimeError(f"deposit {tx_hash} confirmed on-chain but the envelope primitive did not record the "
                               f"spend ({type(exc).__name__}: {exc}); buy-in not complete") from None
        if result is False or (isinstance(result, dict) and (result.get("ok") is False
                                                              or result.get("recorded") is False)):
            raise RuntimeError(f"deposit {tx_hash} confirmed on-chain but the envelope primitive refused the spend; "
                               "buy-in not complete")


def _forward_record_spend(manager, auth: Authorization, tx_hash: str):
    """Call ``manager.record_spend(envelope_id, amount, ...)``, filling any extra parameters by name."""
    fn = getattr(manager, "record_spend", None)
    if fn is None:
        raise AttributeError("envelope manager has no record_spend")
    values = {"chain": auth.chain, "target": auth.target, "tx_hash": tx_hash, "action_type": auth.action_type}
    aliases = {
        "chain": ("chain", "network", "chain_name"),
        "target": ("target", "to", "to_address", "contract", "contract_address", "address"),
        "tx_hash": ("tx_hash", "txhash", "tx", "tx_id", "txid", "transaction_hash", "hash", "reference"),
        "action_type": ("action", "action_type", "kind"),
    }
    try:
        params = list(inspect.signature(fn).parameters.values())
    except (TypeError, ValueError):
        return fn(auth.envelope_id, auth.amount)
    kwargs = {}
    for param in params[2:]:
        if param.kind in (param.VAR_POSITIONAL, param.VAR_KEYWORD):
            continue
        key = next((k for k, names in aliases.items() if param.name.lower() in names), None)
        if key is not None:
            kwargs[param.name] = values[key]
        elif param.default is param.empty:
            raise TypeError(f"record_spend needs an unknown parameter {param.name!r}")
    return fn(auth.envelope_id, auth.amount, **kwargs)


def buy_in_scope(guard: EnvelopeGuard, table: str, wallet: str, chips: int, escrow_address: str) -> EnvelopeScope:
    """The standard DMH buy-in envelope: escrow-only, cap = buy-in, raw transfers blocked."""
    return guard.open(f"dmh-buyin-{table}-{wallet}", wallet, cap=chips, allowed_contracts=[escrow_address])
