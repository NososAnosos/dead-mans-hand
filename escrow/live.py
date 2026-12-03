"""Phase 2 on a real chain: deploy, judge wallets, and the exit rehearsal.

Everything here talks to the chain through ``escrow.chain.Chain``, which is
either Base Sepolia (84532, asserted before every transaction) or the offline
eth-tester chain used by the test suite. No function in this module can reach
any other network. Nothing here prints, logs or returns a private key.

Chips stay transfer-restricted: this module only calls the faucet
(``register``/``refill``), the escrow-only ``approve``, ``TableEscrow.seat``
and the settler-only ``TableEscrow.settle``. The two chip-transfer calls it
makes are deliberate failure probes that must revert.
"""

from __future__ import annotations

import json
import secrets
import sqlite3
import subprocess
from contextlib import closing
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from eth_account import Account
from web3 import Web3

from escrow.authorize import POLICY_CHAIN, EnvelopeGuard, buy_in_scope
from escrow.chain import (
    BASE_SEPOLIA_CHAIN_ID, MAX_GAS_TOPUP_WEI, Chain, TxFailed, TxRecord, WrongChain, load_env, rpc_host,
    write_private,
)
from escrow.evm import EXIT_DELAY, SOLC_VERSION, compiled

REPO = Path(__file__).resolve().parent.parent
DEPLOYMENTS = REPO / "deployments"
DEPLOYMENT_FILE = DEPLOYMENTS / "base-sepolia.json"
JUDGES_PUBLIC_FILE = DEPLOYMENTS / "base-sepolia-judges.json"
EVIDENCE_DIR = DEPLOYMENTS / "evidence"
JUDGE_SECRETS_FILE = REPO / ".judge-wallets.env"

CANNED_SEED = b"dmh-phase2"


class DeploymentExists(FileExistsError):
    pass


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _json_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(data, indent=2) + "\n")
    tmp.replace(path)


def assert_gitignored(path: Path) -> None:
    """Refuse to write a secret file that git would track."""
    path = Path(path).resolve()
    result = subprocess.run(["git", "-C", str(path.parent), "check-ignore", "-q", str(path)],
                            capture_output=True, text=True)
    if result.returncode != 0:
        raise PermissionError(f"{path.name} is not covered by .gitignore; refusing to write secrets there")


# ---------------------------------------------------------------- deployment

def deploy_contracts(chain: Chain, house: str, *, path: Path = DEPLOYMENT_FILE, force: bool = False) -> dict:
    """Deploy chips + escrow from ``house``, wire them and record the result.

    Refuses to run when ``path`` exists unless ``force``. With ``force`` the old
    record is archived next to the new one only after the new deploy succeeds.
    """
    path = Path(path)
    if path.exists() and not force:
        raise DeploymentExists(f"{path} already exists; pass --force to deploy a new pair and archive it")
    chain.assert_chain()

    chips, chips_tx = chain.deploy("deploy DeadMansHandChips", "DeadMansHandChips", sender=house)
    chain.log(f"     DeadMansHandChips at {chips.address}  {chain.address_url(chips.address) or ''}")
    escrow, escrow_tx = chain.deploy("deploy TableEscrow", "TableEscrow", chips.address, house, EXIT_DELAY, sender=house)
    chain.log(f"     TableEscrow at {escrow.address}  {chain.address_url(escrow.address) or ''}")
    wire_tx = chain.transact("chips.setEscrow(escrow)", chips, "setEscrow", escrow.address, sender=house)

    wiring = verify_wiring(chips, escrow, house)
    chain.log("wiring verified: " + ", ".join(wiring))

    def entry(contract, record: TxRecord, name: str) -> dict:
        bytecode = compiled()[name][1]
        return {"address": contract.address, "url": chain.address_url(contract.address),
                "deploy_tx": record.hash, "deploy_tx_url": record.url, "block": record.block,
                "creation_bytecode_keccak": Web3.to_hex(Web3.keccak(hexstr="0x" + bytecode.removeprefix("0x")))}

    record = {
        "schema": "dmh.deployment/1",
        "network": "base-sepolia" if not chain.local else "local-eth-tester",
        "chain_id": chain.expected_chain_id,
        "rpc_host": rpc_host(getattr(chain.w3.provider, "endpoint_uri", "") or ""),
        "explorer": chain.explorer,
        "deployed_at": _now(),
        "deployer": house,
        "owner": house,
        "settler": house,
        "solc": SOLC_VERSION,
        "contracts": {
            "DeadMansHandChips": entry(chips, chips_tx, "DeadMansHandChips"),
            "TableEscrow": entry(escrow, escrow_tx, "TableEscrow"),
        },
        "wiring": {"setEscrow_tx": wire_tx.hash, "setEscrow_tx_url": wire_tx.url, "checks": wiring},
        "constants": {"decimals": 0, "allotment": chips.functions.ALLOTMENT().call(),
                      "exit_delay_seconds": escrow.functions.exitDelay().call(),
                      "refill_cooldown_seconds": chips.functions.REFILL_COOLDOWN().call()},
        "note": "Play-money testnet chips. NO CASH VALUE. Transfer-restricted; pot settlement through escrow only.",
    }
    if path.exists():
        old = json.loads(path.read_text())
        stamp = old.get("deployed_at", "unknown").replace(":", "")
        archive = path.parent / "archive" / f"{path.stem}-{stamp}.json"
        archive.parent.mkdir(parents=True, exist_ok=True)
        path.replace(archive)
        chain.log(f"archived previous deployment record to {archive}")
    _json_write(path, record)
    abi_dir = path.parent / "abi"
    for name in ("DeadMansHandChips", "TableEscrow"):
        _json_write(abi_dir / f"{name}.json", {"abi": compiled()[name][0]})
    return record


def verify_wiring(chips, escrow, house: str) -> list[str]:
    checks = {
        "chips.escrow == escrow": chips.functions.escrow().call() == escrow.address,
        "escrow.chips == chips": escrow.functions.chips().call() == chips.address,
        "escrow.settler == house": escrow.functions.settler().call() == house,
        "chips.owner == house": chips.functions.owner().call() == house,
        "escrow.owner == house": escrow.functions.owner().call() == house,
        "chips.paused == false": chips.functions.paused().call() is False,
        "escrow.paused == false": escrow.functions.paused().call() is False,
    }
    failed = [name for name, ok in checks.items() if not ok]
    if failed:
        raise RuntimeError("contract wiring check failed: " + ", ".join(failed))
    return list(checks)


def load_deployment(chain: Chain, path: Path = DEPLOYMENT_FILE):
    """Open the recorded contracts and confirm they exist on this chain."""
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"{path} not found; run the deploy step first")
    record = json.loads(path.read_text())
    if record.get("chain_id") != chain.expected_chain_id:
        raise WrongChain(f"{path} is for chain {record.get('chain_id')}, connected to {chain.expected_chain_id}")
    contracts = {}
    for name in ("DeadMansHandChips", "TableEscrow"):
        address = Web3.to_checksum_address(record["contracts"][name]["address"])
        if not chain.w3.eth.get_code(address):
            raise RuntimeError(f"no contract code at {name} {address} on chain {chain.expected_chain_id}")
        contracts[name] = chain.w3.eth.contract(address=address, abi=compiled()[name][0])
    return contracts["DeadMansHandChips"], contracts["TableEscrow"], record


# ------------------------------------------------------------- judge wallets

JUDGE_HEADER = """\
# Dead Man's Hand judge wallets. Base Sepolia (chain 84532) TESTNET ONLY.
# SECRET: mode 0600, gitignored. Never commit, print, paste or upload this file.
# Chips have no cash value and cannot be transferred wallet-to-wallet.
"""


def read_judges(path: Path = JUDGE_SECRETS_FILE) -> list[tuple[str, str, str]]:
    """Return (name, address, key) for each judge in the secrets file."""
    path = Path(path)
    if not path.exists():
        return []
    env = load_env(path)
    judges = []
    index = 1
    while f"DMH_JUDGE_{index:02d}_ADDRESS" in env:
        address = Web3.to_checksum_address(env[f"DMH_JUDGE_{index:02d}_ADDRESS"])
        key = env.get(f"DMH_JUDGE_{index:02d}_PRIVATE_KEY", "")
        try:
            derived = Account.from_key(key).address
        except Exception:
            raise ValueError(f"judge {index:02d} key in {path.name} is malformed (value withheld)") from None
        if derived != address:
            raise ValueError(f"judge {index:02d} key in {path.name} does not control its address")
        judges.append((f"judge-{index:02d}", address, key))
        index += 1
    return judges


def _render_judges(judges: list[tuple[str, str, str]]) -> str:
    lines = [JUDGE_HEADER]
    for i, (_, address, key) in enumerate(judges, start=1):
        lines.append(f"DMH_JUDGE_{i:02d}_ADDRESS={address}\nDMH_JUDGE_{i:02d}_PRIVATE_KEY={key}\n")
    return "\n".join(lines)


def ensure_judges(chain: Chain, house: str, chips, *, count: int, gas_wei: int,
                  secrets_path: Path = JUDGE_SECRETS_FILE, public_path: Path = JUDGES_PUBLIC_FILE,
                  reserve_wei: int = Web3.to_wei(0.002, "ether"), check_ignored=assert_gitignored) -> list[dict]:
    """Create judge wallets up to ``count``, top up gas, and claim their faucet allotment.

    Existing judge keys are never replaced. New keys are written to the 0600,
    gitignored secrets file before any funding transaction is sent.
    """
    if count < 1:
        raise ValueError("count must be at least 1")
    if not 0 < gas_wei <= MAX_GAS_TOPUP_WEI:
        raise ValueError("per-judge gas must be above 0 and at most 0.01 ETH")
    secrets_path = Path(secrets_path)
    check_ignored(secrets_path)
    judges = read_judges(secrets_path)
    if len(judges) < count:
        for index in range(len(judges) + 1, count + 1):
            account = Account.create()
            judges.append((f"judge-{index:02d}", account.address, Web3.to_hex(account.key)))
        write_private(secrets_path, _render_judges(judges))
        chain.log(f"wrote {len(judges)} judge wallets to {secrets_path.name} (mode 0600, gitignored); keys are not printed")

    selected = judges[:count]
    for _, _, key in selected:
        chain.add_signer(key)

    topups = {address: gas_wei - chain.balance(address) for _, address, _ in selected
              if chain.balance(address) < gas_wei // 2}
    needed = sum(topups.values()) + reserve_wei
    house_balance = chain.balance(house)
    if house_balance < needed:
        raise RuntimeError(f"house wallet holds {Web3.from_wei(house_balance, 'ether')} ETH, needs "
                           f"{Web3.from_wei(needed, 'ether')} ETH for judge gas plus reserve")

    previous = {}
    if Path(public_path).exists():
        previous = {row["address"]: row for row in json.loads(Path(public_path).read_text()).get("judges", [])}
    rows = []
    for name, address, _ in selected:
        txs = list(previous.get(address, {}).get("txs", []))
        if address in topups:
            record = chain.send_gas(f"gas: house -> {name}", sender=house, to=address, wei=topups[address])
            txs.append({"step": "gas", "tx": record.hash, "url": record.url, "chips_contract": chips.address})
        if not chips.functions.registered(address).call():
            record = chain.transact(f"faucet: {name} register()", chips, "register", sender=address)
            txs.append({"step": "faucet-register", "tx": record.hash, "url": record.url,
                        "chips_contract": chips.address})
        rows.append({"name": name, "address": address, "url": chain.address_url(address),
                     "eth": str(Web3.from_wei(chain.balance(address), "ether")),
                     "chips": chips.functions.balanceOf(address).call(), "txs": txs})
        chain.log(f"{name} {address}  eth {rows[-1]['eth']}  chips {rows[-1]['chips']}")
    _json_write(Path(public_path), {
        "schema": "dmh.judge-wallets/1", "chain_id": chain.expected_chain_id, "updated_at": _now(),
        "chips_contract": chips.address, "secrets_file": secrets_path.name,
        "note": "Addresses only. Keys live in the gitignored secrets file and are handed to judges privately.",
        "judges": rows,
    })
    return rows


# ------------------------------------------------------------ exit rehearsal

@dataclass
class Clause:
    name: str
    title: str
    status: str = "FAIL"
    detail: str = "not reached"
    txs: list = field(default_factory=list)


CLAUSES = [
    ("faucet", "scripted seat faucets (free registration allotment)"),
    ("envelope-buy-in", "envelope buy-in locked to the escrow, confirmed on-chain"),
    ("canned-hand", "Phase 1 engine plays the canned hand"),
    ("pot-settlement", "pot settlement received on-chain, matching engine awards"),
    ("transfer-blocked", "wallet-to-wallet chip transfer fails on-chain"),
    ("faucet-refill", "faucet refill after bust, no payment"),
    ("judge-path", "judge wallet path exercised end-to-end"),
    ("explorer-links", "explorer link for every on-chain step"),
]


def fresh_seats(chain: Chain, count: int = 2) -> list[tuple[str, str]]:
    """Throwaway seat wallets. Keys stay in memory and are never written."""
    seats = []
    for i in range(count):
        account = Account.create()
        seats.append((f"seat-{i}", chain.add_signer(Web3.to_hex(account.key))))
    return seats


def pick_judge_seats(chain: Chain, chips, judges: list[tuple[str, str, str]], buy_in: int) -> list[tuple[str, str]]:
    """Two registered judges, preferring ones holding exactly the buy-in so the loser busts."""
    rows = []
    for name, address, key in judges:
        if not chips.functions.registered(address).call():
            continue
        rows.append((chips.functions.balanceOf(address).call() != buy_in, name, address, key))
    rows = [row for row in rows if chips.functions.balanceOf(row[2]).call() >= buy_in]
    rows.sort(key=lambda row: (row[0], row[1]))
    if len(rows) < 2:
        raise RuntimeError("need two registered judge wallets holding at least the buy-in; run the judge step")
    chosen = rows[:2]
    for _, _, _, key in chosen:
        chain.add_signer(key)
    return [(name, address) for _, name, address, _ in chosen]


def live_buy_in(chain: Chain, guard: EnvelopeGuard, chips, escrow, table_id: bytes, buy, *, name: str,
                action_type: str = "buy_in") -> TxRecord:
    """One on-chain buy-in through an envelope: authorize, approve + seat, confirm, record the spend.

    The guard checks the escrow allowlist for every action type (P1-1) and
    reserves ``buy.chips`` against the envelope's cumulative cap. The spend
    is recorded against the envelope (P1-2) only after both transactions
    confirm and the escrow shows the deposit. A failure before the deposit
    lands releases the reservation. A failure to record a confirmed deposit
    raises, so the buy-in is never treated as complete.
    """
    auth = guard.authorize(buy.envelope, chain=POLICY_CHAIN, target=escrow.address, amount=buy.chips,
                           action_type=action_type)
    before = escrow.functions.buyIn(table_id, buy.wallet).call()
    try:
        chain.transact(f"buy-in: {name} approve(escrow, {buy.chips})", chips, "approve",
                       auth.target, buy.chips, sender=buy.wallet)
        record = chain.transact(f"buy-in: {name} escrow.seat({buy.chips})", escrow, "seat",
                                table_id, buy.chips, sender=buy.wallet)
    except TxFailed as exc:
        # TxFailed covers would-revert, rejected and reverted-on-chain: no
        # deposit landed. A broadcast with no receipt is ambiguous, so its
        # reservation stays held (fail closed).
        if exc.record is None or exc.record.status == 0:
            guard.release(auth)
        raise
    deposited = escrow.functions.buyIn(table_id, buy.wallet).call() - before
    if record.status != 1 or record.to != auth.target or deposited != buy.chips:
        raise RuntimeError(f"{name}: seat() confirmed but the escrow shows a deposit of {deposited}, "
                           f"not {buy.chips}; spend held, buy-in not complete")
    guard.record_spend(auth, tx_hash=record.hash)
    return record


def exit_rehearsal(chain: Chain, chips, escrow, house: str, manager, seats: list[tuple[str, str]], *,
                   mode: str, seat_gas_wei: int = 0, evidence_dir: Path | None = EVIDENCE_DIR,
                   run_id: str | None = None) -> dict:
    """Run the Phase 2 exit criterion and return a report with one verdict per clause."""
    from engine.actions import AllIn, Call
    from escrow.ledger import BuyIn, Escrow

    run_id = run_id or datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + secrets.token_hex(3)
    table_label, hand_label = f"dmh-live-{run_id}", f"dmh-live-{run_id}-hand-1"
    table_id, hand_id = Web3.keccak(text=table_label), Web3.keccak(text=hand_label)
    clauses = {name: Clause(name, title) for name, title in CLAUSES}
    first_record = len(chain.records)
    state: dict = {"seats": [{"name": n, "address": a, "url": chain.address_url(a)} for n, a in seats]}
    names = {address: name for name, address in seats}
    addresses = [address for _, address in seats]

    def links(start: int) -> list[dict]:
        return [{"label": r.label, "tx": r.hash, "url": r.url, "status": r.status, "mined": r.mined}
                for r in chain.records[start:]]

    chain.log(f"== Dead Man's Hand · Phase 2 exit rehearsal · chain {chain.expected_chain_id} · run {run_id} ==")
    chain.log(f"mode {mode} · chips {chips.address} · escrow {escrow.address} · seats "
              + ", ".join(f"{n} {a}" for n, a in seats))

    with closing(sqlite3.connect(":memory:")) as db:
        ledger = Escrow(db)
        try:
            chain.assert_chain()
            wiring = verify_wiring(chips, escrow, house)
            state["wiring"] = wiring
            buy_in = chips.functions.ALLOTMENT().call()
            cooldown = chips.functions.REFILL_COOLDOWN().call()
            for name, address in seats:
                if seat_gas_wei and chain.balance(address) < seat_gas_wei // 2:
                    chain.send_gas(f"gas: house -> {name}", sender=house, to=address,
                                   wei=seat_gas_wei - chain.balance(address))

            # 1. Faucet
            clause, start = clauses["faucet"], len(chain.records)
            details = []
            for name, address in seats:
                if not chips.functions.registered(address).call():
                    chain.transact(f"faucet: {name} register()", chips, "register", sender=address)
                    details.append(f"{name} registered now")
                else:
                    details.append(f"{name} registered earlier")
            balances = {a: chips.functions.balanceOf(a).call() for a in addresses}
            state["balances_after_faucet"] = balances
            fresh_ok = all(balances[a] == buy_in for a in addresses) if mode == "fresh" else True
            if fresh_ok and all(balances[a] >= buy_in for a in addresses):
                clause.status = "PASS"
            clause.detail = "; ".join(details) + "; chips " + ", ".join(f"{names[a]}={balances[a]}" for a in addresses)
            clause.txs = links(start)
            if clause.status != "PASS":
                raise RuntimeError("seats do not hold the buy-in after the faucet step")

            # 2. Envelope buy-in
            clause, start = clauses["envelope-buy-in"], len(chain.records)
            guard = EnvelopeGuard(manager)
            buys = []
            for name, address in seats:
                ledger.register(address)
                scope = buy_in_scope(guard, table_label, address, buy_in, escrow.address)
                buys.append(BuyIn(table_label, address, scope.id, buy_in, scope.expires_at))
            raw = manager.evaluate_policy(buys[0].envelope, POLICY_CHAIN, addresses[1], 1, "raw_transfer")
            if raw.get("allowed"):
                raise RuntimeError("the buy-in envelope allowed a raw wallet transfer")
            seat_records = [
                live_buy_in(chain, guard, chips, escrow, table_id, buy, name=name)
                for (name, _), buy in zip(seats, buys)
            ]
            confirmed = (all(r.to == escrow.address for r in seat_records)
                         and all(escrow.functions.buyIn(table_id, a).call() == buy_in for a in addresses)
                         and all(escrow.functions.isSeated(a).call() for a in addresses)
                         and escrow.functions.pot(table_id).call() == buy_in * len(seats)
                         and all(guard.scopes[b.envelope].spent == buy_in for b in buys))
            if not confirmed:
                raise RuntimeError("on-chain buy-in state does not match the envelopes")
            clause.status = "PASS"
            clause.detail = (f"{len(buys)} envelopes (agent_yolo, chains=[base], contracts=[escrow], "
                             f"cap={buy_in}, block_raw_transfers) authorized escrow.seat; escrow allowlist checked "
                             f"by DMH for every action type; spend recorded after each confirmed deposit; raw "
                             f"transfer denied by policy ({raw.get('reason', 'denied')}); pot "
                             f"{buy_in * len(seats)} confirmed on-chain")
            clause.txs = links(start)
            state["envelopes"] = [b.envelope for b in buys]

            # 3. Canned hand (Phase 1 engine, unchanged)
            clause = clauses["canned-hand"]
            receipt = ledger.play_hand(hand_label, table_label, buys, [AllIn(), Call()], seed=CANNED_SEED)
            payouts = [s["payout"] for s in receipt["seats"]]
            players = [Web3.to_checksum_address(s["wallet"]) for s in receipt["seats"]]
            if players != addresses or sum(payouts) != buy_in * len(seats):
                raise RuntimeError("engine receipt does not match the seated wallets and pot")
            clause.status = "PASS"
            clause.detail = f"ruleset {receipt['ruleset']}; payouts " + ", ".join(
                f"{names[a]}={p}" for a, p in zip(players, payouts))
            state["receipt"] = receipt

            # 4. Pot settlement
            clause, start = clauses["pot-settlement"], len(chain.records)
            chain.transact("settle: escrow.settle(hand, table, seats, payouts)", escrow, "settle",
                           hand_id, table_id, players, payouts, sender=house)
            after = {a: chips.functions.balanceOf(a).call() for a in addresses}
            expected = {a: balances[a] - buy_in + p for a, p in zip(players, payouts)}
            settled = (after == expected and escrow.functions.settledHands(hand_id).call()
                       and escrow.functions.pot(table_id).call() == 0
                       and not any(escrow.functions.isSeated(a).call() for a in addresses))
            if not settled:
                raise RuntimeError(f"on-chain balances {after} differ from engine payouts {expected}")
            clause.status = "PASS"
            clause.detail = "chips " + ", ".join(f"{names[a]}={after[a]}" for a in addresses) + \
                "; hand marked settled, pot 0, seats released"
            clause.txs = links(start)
            state["balances_after_settlement"] = after

            # 5. Wallet-to-wallet transfer must fail on-chain
            clause, start = clauses["transfer-blocked"], len(chain.records)
            winner = max(addresses, key=lambda a: after[a])
            other = next(a for a in addresses if a != winner)
            direct = chain.expect_revert(f"probe: {names[winner]} chips.transfer({names[other]}, 1)",
                                         chips, "transfer", other, 1, sender=winner)
            delegated = chain.expect_revert(f"probe: {names[other]} chips.transferFrom({names[winner]}, self, 1)",
                                            chips, "transferFrom", winner, other, 1, sender=other)
            unchanged = {a: chips.functions.balanceOf(a).call() for a in addresses} == after
            probes = [direct, delegated]
            on_chain = all(p.mined and p.status == 0 for p in probes) if not chain.local else all(
                (p.mined and p.status == 0) or not p.mined for p in probes)
            reasons_ok = ("pot settlement" in (direct.reason or "")) and ("escrow only" in (delegated.reason or ""))
            if on_chain and reasons_ok and unchanged:
                clause.status = "PASS"
            clause.detail = (f"transfer reverted: '{direct.reason}' (mined={direct.mined}, status={direct.status}); "
                             f"transferFrom reverted: '{delegated.reason}' (mined={delegated.mined}, "
                             f"status={delegated.status}); balances unchanged={unchanged}")
            clause.txs = links(start)
            if clause.status != "PASS":
                raise RuntimeError("the transfer probe did not fail on-chain as required")

            # 6. Faucet refill after bust, no payment
            clause, start = clauses["faucet-refill"], len(chain.records)
            busted = next((a for a in addresses if after[a] == 0), None)
            if busted is None:
                raise RuntimeError("no seat busted; the losing seat must buy in with its whole balance")
            ready = chips.functions.lastRefill(busted).call() + cooldown + 2
            wait = max(0, ready - chain.latest_timestamp())
            if wait:
                chain.log(f"waiting ~{wait}s for the {cooldown}s faucet cooldown on {names[busted]}")
            chain.advance_to(ready)
            refill_abi = next(e for e in chips.abi if e.get("name") == "refill")
            record = chain.transact(f"faucet: {names[busted]} refill()", chips, "refill", sender=busted)
            refilled = chips.functions.balanceOf(busted).call()
            if refilled == buy_in and record.value_wei == 0 and refill_abi["stateMutability"] == "nonpayable":
                clause.status = "PASS"
            clause.detail = (f"{names[busted]} 0 -> {refilled} chips; tx value 0 wei; refill() is "
                             f"{refill_abi['stateMutability']}")
            clause.txs = links(start)
        except Exception as exc:  # report, then fall through to the verdicts
            failed = next((c for c in clauses.values() if c.status != "PASS"), None)
            if failed is not None:
                prior = "" if failed.detail == "not reached" else f" | {failed.detail}"
                failed.status = "FAIL"
                failed.detail = f"{type(exc).__name__}: {exc}{prior}"
                failed.txs = failed.txs or links(first_record)
            state["error"] = f"{type(exc).__name__}: {exc}"

    # 7. Judge path
    clause = clauses["judge-path"]
    core = [clauses[n] for n, _ in CLAUSES[:6]]
    if mode != "judge":
        clause.status, clause.detail = "SKIP", "fresh throwaway seats; run again with --judge-wallets"
    elif all(c.status == "PASS" for c in core):
        clause.status = "PASS"
        clause.detail = "seats were judge wallets from the gitignored judge file: " + ", ".join(n for n, _ in seats)
    else:
        clause.detail = "judge wallets were seated but an earlier clause failed"

    # 8. Explorer links
    clause = clauses["explorer-links"]
    run_records = chain.records[first_record:]
    if chain.explorer is None:
        clause.status, clause.detail = "SKIP", "local chain: no explorer"
    elif run_records and all(r.mined and r.url and r.url.startswith(chain.explorer + "/tx/") for r in run_records):
        clause.status, clause.detail = "PASS", f"{len(run_records)} on-chain steps, each with a BaseScan link"
    else:
        missing = [r.label for r in run_records if not (r.mined and r.url)]
        clause.detail = f"steps without a mined explorer link: {missing or 'none recorded'}"

    verdicts = list(clauses.values())
    passed = all(c.status != "FAIL" for c in verdicts)
    report = {
        "schema": "dmh.phase2-exit/1", "run_id": run_id, "mode": mode, "chain_id": chain.expected_chain_id,
        "explorer": chain.explorer, "finished_at": _now(), "result": "PASS" if passed else "FAIL",
        "contracts": {"DeadMansHandChips": chips.address, "TableEscrow": escrow.address},
        "table": {"label": table_label, "id": Web3.to_hex(table_id)},
        "hand": {"label": hand_label, "id": Web3.to_hex(hand_id), "seed": CANNED_SEED.decode()},
        "clauses": [vars(c) for c in verdicts],
        "transactions": [r.as_dict() for r in run_records],
        **state,
    }
    chain.log("")
    for c in verdicts:
        chain.log(f"{c.status:<4}  {c.name:<16} {c.title}")
        chain.log(f"      {c.detail}")
        for tx in c.txs:
            chain.log(f"      - {tx['label']}: {tx['url'] or tx['tx'] or 'not mined'}")
    scored = [c for c in verdicts if c.status != "SKIP"]
    chain.log(f"RESULT: {report['result']} ({sum(c.status == 'PASS' for c in scored)}/{len(scored)} clauses passed"
              f"{', ' + str(len(verdicts) - len(scored)) + ' skipped' if len(scored) < len(verdicts) else ''})")
    if evidence_dir is not None:
        out = Path(evidence_dir) / f"phase2-exit-{mode}-{run_id}.json"
        _json_write(out, report)
        report["evidence_file"] = str(out)
        chain.log(f"evidence: {out}")
    return report


def connect_house(env_path: Path):
    """Base Sepolia transport with the house signer registered. Returns (chain, house_address)."""
    from escrow.chain import house_config

    config = house_config(env_path)
    chain = Chain.base_sepolia(config.rpc_url)
    if chain.expected_chain_id != BASE_SEPOLIA_CHAIN_ID or chain.local:
        raise WrongChain("refusing to sign outside Base Sepolia")
    house = chain.add_signer(config.private_key)
    return chain, house
