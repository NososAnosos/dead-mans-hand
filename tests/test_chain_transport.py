"""Offline tests for the Base Sepolia transport, deploy, judge wallets and exit rehearsal.

Nothing here touches a network. The RPC path is exercised against a mocked
JSON-RPC provider; the full flow runs on eth-tester through the same signing
transport the live run uses.
"""

import json
import os
import time

import pytest
import rlp
from eth_account import Account
from web3 import Web3
from web3.providers.base import BaseProvider

from escrow.authorize import EnvelopeDenied, EnvelopeGuard, buy_in_scope
from escrow.chain import (
    BASE_SEPOLIA_CHAIN_ID, CALL_GAS_CAP, DEPLOY_GAS_CAP, PROBE_GAS, Chain, TxFailed, WrongChain, check_rpc_url,
    house_config, load_env,
)
from escrow.ledger import BuyIn
from escrow.live import (
    DeploymentExists, assert_gitignored, deploy_contracts, ensure_judges, exit_rehearsal, fresh_seats,
    live_buy_in, load_deployment, pick_judge_seats, read_judges,
)

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
quiet = dict(log=lambda message: None)


class FakeRPC(BaseProvider):
    """Answers just enough JSON-RPC to build, sign and 'mine' a transaction."""

    def __init__(self, chain_id):
        super().__init__()
        self.chain_id = chain_id
        self.calls = []
        self.raw = []

    def make_request(self, method, params):
        self.calls.append(method)
        zero32 = "0x" + "00" * 32
        results = {
            "eth_chainId": hex(self.chain_id),
            "eth_getTransactionCount": "0x0",
            "eth_maxPriorityFeePerGas": hex(1_000_000),
            "eth_getBlockByNumber": {
                "number": "0x10", "timestamp": "0x6745d000", "baseFeePerGas": hex(5_000_000),
                "hash": zero32, "parentHash": zero32, "gasLimit": "0x1c9c380", "gasUsed": "0x0",
                "transactions": [],
            },
        }
        if method == "eth_sendRawTransaction":
            self.raw.append(bytes.fromhex(params[0].removeprefix("0x")))
            result = Web3.to_hex(Web3.keccak(self.raw[-1]))
        elif method == "eth_getTransactionReceipt":
            result = {
                "transactionHash": params[0], "blockHash": zero32, "blockNumber": "0x11",
                "transactionIndex": "0x0", "status": "0x1", "gasUsed": "0x5208",
                "cumulativeGasUsed": "0x5208", "effectiveGasPrice": hex(6_000_000), "contractAddress": None,
                "logs": [], "logsBloom": "0x" + "00" * 256, "type": "0x2",
                "from": "0x" + "00" * 20, "to": "0x" + "00" * 20,
            }
        elif method in results:
            result = results[method]
        else:
            raise AssertionError(f"unexpected RPC method {method}")
        return {"jsonrpc": "2.0", "id": 1, "result": result}


def fund(chain, address, ether=10):
    w3 = chain.w3
    tx = w3.eth.send_transaction({"from": w3.eth.accounts[0], "to": address, "value": Web3.to_wei(ether, "ether")})
    w3.eth.wait_for_transaction_receipt(tx)


def local_house(**kwargs):
    chain = Chain.local_tester(**{**quiet, **kwargs})
    house = chain.add_signer(Web3.to_hex(Account.create().key))
    fund(chain, house)
    return chain, house


class FakeEnvelopes:
    """Mirrors the kbird ScopedEnvelopeManager calls the rehearsal makes.

    ``record_spend`` and the cumulative-cap check mirror kbird's intended
    behaviour: the live buy-in path now records each confirmed deposit (P1-2).
    """

    def __init__(self):
        self.envelopes = {}
        self.spends = []

    def create_envelope(self, **kwargs):
        envelope_id = f"env-{len(self.envelopes)}"
        self.envelopes[envelope_id] = {**kwargs, "spent_usd": 0}
        return {"id": envelope_id, "expires_at": int(time.time()) + kwargs["ttl_seconds"], **kwargs}

    def evaluate_policy(self, envelope_id, chain, target, amount, action):
        env = self.envelopes[envelope_id]
        if action == "raw_transfer" and env["block_raw_transfers"]:
            return {"allowed": False, "requires_human_approval": False, "reason": "raw transfers blocked"}
        allowed = (env["mode"] == "agent_yolo" and chain in env["allowed_chains"]
                   and target in env["allowed_contracts"] and amount <= env["max_tx_usd"]
                   and env["spent_usd"] + amount <= env["max_spend_usd"])
        return {"allowed": allowed, "requires_human_approval": False, "reason": "ok" if allowed else "denied"}

    def record_spend(self, envelope_id, amount_usd):
        self.envelopes[envelope_id]["spent_usd"] += amount_usd
        self.spends.append((envelope_id, amount_usd))


class X402BypassEnvelopes(FakeEnvelopes):
    """Reproduces audit P1-1: x402 action types skip the contract allowlist and the caps."""

    def evaluate_policy(self, envelope_id, chain, target, amount, action):
        if action in ("x402", "x402_payment"):
            return {"allowed": True, "requires_human_approval": False, "reason": "x402 payment"}
        return super().evaluate_policy(envelope_id, chain, target, amount, action)


class NoCapEnvelopes(FakeEnvelopes):
    """A primitive whose policy never looks at spent_usd (the P1-2 failure mode)."""

    def evaluate_policy(self, envelope_id, chain, target, amount, action):
        env = self.envelopes[envelope_id]
        allowed = target in env["allowed_contracts"] and amount <= env["max_tx_usd"]
        return {"allowed": allowed, "requires_human_approval": False, "reason": "ok" if allowed else "denied"}


# ---------------------------------------------------------------- chain guards

def test_rpc_transport_asserts_base_sepolia_before_building_any_transaction():
    rpc = FakeRPC(BASE_SEPOLIA_CHAIN_ID)
    chain = Chain(Web3(rpc), BASE_SEPOLIA_CHAIN_ID, **quiet)
    house = chain.add_signer(Web3.to_hex(Account.create().key))

    for wrong in (8453, 1, 11155111):  # Base mainnet, Ethereum mainnet, Ethereum Sepolia
        rpc.chain_id = wrong
        rpc.calls.clear()
        with pytest.raises(WrongChain):
            chain.send_gas("gas", sender=house, to="0x" + "11" * 20, wei=1)
        assert rpc.calls == ["eth_chainId"], "nothing may be built after a wrong chain ID"
    assert rpc.raw == []


def test_rpc_transport_signs_for_chain_84532_and_links_basescan():
    rpc = FakeRPC(BASE_SEPOLIA_CHAIN_ID)
    chain = Chain(Web3(rpc), BASE_SEPOLIA_CHAIN_ID, explorer="https://sepolia.basescan.org", **quiet)
    house = chain.add_signer(Web3.to_hex(Account.create().key))
    record = chain.send_gas("gas", sender=house, to="0x" + "11" * 20, wei=1234)

    raw, = rpc.raw
    assert raw[0] == 2  # EIP-1559 typed transaction
    assert int.from_bytes(rlp.decode(raw[1:])[0], "big") == BASE_SEPOLIA_CHAIN_ID
    assert Account.recover_transaction(raw) == house
    assert record.status == 1 and record.value_wei == 1234
    assert record.url == f"https://sepolia.basescan.org/tx/{record.hash}"
    assert rpc.calls.index("eth_chainId") < rpc.calls.index("eth_sendRawTransaction")


class EstimatingRPC(FakeRPC):
    """FakeRPC plus eth_getBalance/eth_estimateGas, recording each estimate request."""

    def __init__(self, chain_id, *, balance, estimate):
        super().__init__(chain_id)
        self.balance, self.estimate, self.estimates = balance, estimate, []

    def make_request(self, method, params):
        if method == "eth_getBalance":
            self.calls.append(method)
            return {"jsonrpc": "2.0", "id": 1, "result": hex(self.balance)}
        if method == "eth_estimateGas":
            self.calls.append(method)
            self.estimates.append(params[0])
            return {"jsonrpc": "2.0", "id": 1, "result": hex(self.estimate)}
        return super().make_request(method, params)


def rpc_chips(w3):
    from escrow.evm import compiled

    return w3.eth.contract(address=Web3.to_checksum_address("0x" + "c1" * 20),
                           abi=compiled()["DeadMansHandChips"][0])


def test_rpc_gas_estimate_is_bounded_and_the_limit_stays_sane():
    judge_balance = Web3.to_wei(0.002, "ether")
    rpc = EstimatingRPC(BASE_SEPOLIA_CHAIN_ID, balance=judge_balance, estimate=70_000)
    chain = Chain(Web3(rpc), BASE_SEPOLIA_CHAIN_ID, **quiet)
    judge = chain.add_signer(Web3.to_hex(Account.create().key))
    chain.transact("faucet: judge register()", rpc_chips(chain.w3), "register", sender=judge)

    probe, = rpc.estimates
    max_fee = int(probe["maxFeePerGas"], 16)
    assert int(probe["gas"], 16) <= CALL_GAS_CAP, "the estimate must carry a bounded search ceiling"
    assert int(probe["gas"], 16) * max_fee <= judge_balance
    raw, = rpc.raw
    fields = rlp.decode(raw[1:])
    gas_limit = int.from_bytes(fields[4], "big")
    assert gas_limit == int(70_000 * 1.25) + 10_000
    assert gas_limit * int.from_bytes(fields[3], "big") * 100 <= judge_balance, "0.002 ETH covers register 100x"


class RevertingRPC(EstimatingRPC):
    """EstimatingRPC whose eth_call reverts with a contract reason and whose receipts show status 0."""

    def __init__(self, chain_id, *, balance, reason):
        super().__init__(chain_id, balance=balance, estimate=70_000)
        self.reason, self.eth_calls = reason, []

    def make_request(self, method, params):
        if method == "eth_call":
            self.calls.append(method)
            self.eth_calls.append(params[0])
            return {"jsonrpc": "2.0", "id": 1,
                    "error": {"code": 3, "message": f"execution reverted: {self.reason}", "data": None}}
        response = super().make_request(method, params)
        if method == "eth_getTransactionReceipt":
            response["result"]["status"] = "0x0"
        return response


def test_rpc_probe_is_simulated_and_mined_at_the_fixed_probe_gas_never_estimated():
    seat_balance = Web3.to_wei(0.001, "ether")
    rpc = RevertingRPC(BASE_SEPOLIA_CHAIN_ID, balance=seat_balance, reason="chips move only through pot settlement")
    chain = Chain(Web3(rpc), BASE_SEPOLIA_CHAIN_ID, explorer="https://sepolia.basescan.org", **quiet)
    seat = chain.add_signer(Web3.to_hex(Account.create().key))
    record = chain.expect_revert("probe", rpc_chips(chain.w3), "transfer", "0x" + "22" * 20, 1, sender=seat)

    assert "eth_estimateGas" not in rpc.calls, "a reverting probe must never go through estimation"
    call, = rpc.eth_calls
    assert int(call["gas"], 16) == PROBE_GAS and "maxFeePerGas" in call, "the simulation carries the probe's gas"
    raw, = rpc.raw
    fields = rlp.decode(raw[1:])
    assert int.from_bytes(fields[4], "big") == PROBE_GAS
    assert int.from_bytes(fields[3], "big") == int(call["maxFeePerGas"], 16)
    assert PROBE_GAS * int(call["maxFeePerGas"], 16) <= seat_balance
    assert record.mined and record.status == 0 and record.reason == "chips move only through pot settlement"
    assert record.url == f"https://sepolia.basescan.org/tx/{record.hash}"


def test_rpc_block_scale_estimate_is_refused_before_signing():
    rpc = EstimatingRPC(BASE_SEPOLIA_CHAIN_ID, balance=Web3.to_wei(0.002, "ether"), estimate=29_999_828)
    chain = Chain(Web3(rpc), BASE_SEPOLIA_CHAIN_ID, **quiet)
    judge = chain.add_signer(Web3.to_hex(Account.create().key))
    with pytest.raises(TxFailed, match="ceiling"):
        chain.transact("faucet: judge register()", rpc_chips(chain.w3), "register", sender=judge)
    assert rpc.raw == []


def test_mainnet_and_non_testnet_configurations_are_refused():
    with pytest.raises(WrongChain, match="mainnet"):
        Chain(Web3(FakeRPC(8453)), BASE_SEPOLIA_CHAIN_ID, **quiet)
    with pytest.raises(WrongChain, match="only Base Sepolia"):
        Chain(Web3(FakeRPC(8453)), 8453, **quiet)
    with pytest.raises(WrongChain, match="eth-tester"):
        Chain(Web3(FakeRPC(BASE_SEPOLIA_CHAIN_ID)), BASE_SEPOLIA_CHAIN_ID, local=True, **quiet)
    for url in ("https://mainnet.base.org", "https://base-mainnet.g.alchemy.com/v2/x", "http://sepolia.base.org", ""):
        with pytest.raises(WrongChain):
            check_rpc_url(url)
    check_rpc_url("https://sepolia.base.org")


def test_gas_topups_are_capped():
    chain, house = local_house()
    with pytest.raises(ValueError):
        chain.send_gas("too much", sender=house, to="0x" + "11" * 20, wei=Web3.to_wei(1, "ether"))
    assert chain.records == []


# ------------------------------------------------------------- secret handling

def test_house_config_requires_a_private_env_and_never_echoes_the_key(tmp_path):
    account = Account.create()
    key = Web3.to_hex(account.key)
    env = tmp_path / ".env"

    def write(address=account.address, chain_id="84532", private_key=key, rpc="https://sepolia.base.org"):
        env.write_text(f"DMH_HOUSE_ADDRESS={address}\nDMH_HOUSE_PRIVATE_KEY={private_key}\n"
                       f"BASE_SEPOLIA_RPC_URL={rpc}\nBASE_SEPOLIA_CHAIN_ID={chain_id}\n")

    write()
    env.chmod(0o644)
    with pytest.raises(PermissionError):
        load_env(env)
    env.chmod(0o600)
    config = house_config(env)
    assert config.address == account.address and key not in repr(config)

    for kwargs, error in ((dict(address="0x" + "22" * 20), ValueError), (dict(private_key="0xnope"), ValueError),
                          (dict(chain_id="8453"), WrongChain), (dict(rpc="https://mainnet.base.org"), WrongChain)):
        write(**kwargs)
        with pytest.raises(error) as caught:
            house_config(env)
        assert key not in str(caught.value) and key[2:] not in str(caught.value)


def test_secret_files_must_be_gitignored(tmp_path):
    assert_gitignored(os.path.join(REPO, ".judge-wallets.env"))
    assert_gitignored(os.path.join(REPO, ".env"))
    with pytest.raises(PermissionError):
        assert_gitignored(os.path.join(REPO, "escrow", "judge-keys.txt"))


# ------------------------------------------------------------------- deploy

def test_deploy_records_wired_contracts_and_refuses_silent_redeploy(tmp_path):
    chain, house = local_house()
    path = tmp_path / "base-sepolia.json"
    record = deploy_contracts(chain, house, path=path)
    saved = json.loads(path.read_text())
    assert saved == record and saved["chain_id"] == chain.expected_chain_id
    assert "chips.escrow == escrow" in saved["wiring"]["checks"]
    assert (tmp_path / "abi" / "TableEscrow.json").exists()
    chips, escrow, _ = load_deployment(chain, path)
    assert chips.functions.escrow().call() == escrow.address
    assert escrow.functions.settler().call() == house

    with pytest.raises(DeploymentExists):
        deploy_contracts(chain, house, path=path)
    renewed = deploy_contracts(chain, house, path=path, force=True)
    assert renewed["contracts"]["TableEscrow"]["address"] != record["contracts"]["TableEscrow"]["address"]
    assert len(list((tmp_path / "archive").glob("base-sepolia-*.json"))) == 1


def test_deploy_cli_refuses_existing_record_before_touching_the_network(tmp_path):
    from scripts.deploy_testnet import main

    existing = tmp_path / "base-sepolia.json"
    existing.write_text("{}")
    with pytest.raises(SystemExit) as caught:
        main(["--deployment", str(existing), "--env", str(tmp_path / "missing.env")])
    assert caught.value.code == 2


# ------------------------------------------------------------ judge wallets

def test_judge_wallets_are_private_funded_registered_and_never_printed(tmp_path, capsys):
    chain, house = local_house(log=print)
    deploy_contracts(chain, house, path=tmp_path / "d.json")
    chips, _, _ = load_deployment(chain, tmp_path / "d.json")
    secrets_path, public = tmp_path / ".judge-wallets.env", tmp_path / "judges.json"
    gas = Web3.to_wei(0.002, "ether")

    rows = ensure_judges(chain, house, chips, count=2, gas_wei=gas, secrets_path=secrets_path,
                         public_path=public, check_ignored=lambda path: None)
    assert oct(secrets_path.stat().st_mode & 0o777) == "0o600"
    judges = read_judges(secrets_path)
    assert [address for _, address, _ in judges] == [row["address"] for row in rows]
    assert all(row["chips"] == 100 for row in rows)
    assert all(chips.functions.registered(row["address"]).call() for row in rows)

    rows = ensure_judges(chain, house, chips, count=3, gas_wei=gas, secrets_path=secrets_path,
                         public_path=public, check_ignored=lambda path: None)
    grown = read_judges(secrets_path)
    assert grown[:2] == judges and len(grown) == 3, "existing judge keys are never replaced"

    printed = capsys.readouterr().out + public.read_text()
    for _, _, key in grown:
        assert key not in printed and key.removeprefix("0x") not in printed

    with pytest.raises(PermissionError):  # default guard: tmp_path is outside any git repo
        ensure_judges(chain, house, chips, count=1, gas_wei=gas, secrets_path=secrets_path, public_path=public)


# ----------------------------------------------------------- exit rehearsal

def test_exit_rehearsal_passes_every_clause_on_the_local_chain(tmp_path):
    chain, house = local_house()
    deploy_contracts(chain, house, path=tmp_path / "d.json")
    chips, escrow, _ = load_deployment(chain, tmp_path / "d.json")

    seats = fresh_seats(chain, 2)
    manager = FakeEnvelopes()
    report = exit_rehearsal(chain, chips, escrow, house, manager, seats, mode="fresh",
                            seat_gas_wei=Web3.to_wei(0.001, "ether"), evidence_dir=tmp_path / "evidence")
    verdicts = {c["name"]: c["status"] for c in report["clauses"]}
    assert report["result"] == "PASS", report["clauses"]
    assert sorted(manager.spends) == [(e, 100) for e in report["envelopes"]], "each confirmed deposit is recorded"
    assert verdicts == {"faucet": "PASS", "envelope-buy-in": "PASS", "canned-hand": "PASS",
                        "pot-settlement": "PASS", "transfer-blocked": "PASS", "faucet-refill": "PASS",
                        "judge-path": "SKIP", "explorer-links": "SKIP"}
    assert sorted(report["balances_after_settlement"].values()) == [0, 200]
    assert all(chips.functions.balanceOf(a).call() in (100, 200) for _, a in seats)
    evidence = json.loads(open(report["evidence_file"]).read())
    assert evidence["result"] == "PASS" and evidence["transactions"]

    # The judge path: two pre-funded judge wallets play the same flow.
    ensure_judges(chain, house, chips, count=2, gas_wei=Web3.to_wei(0.002, "ether"),
                  secrets_path=tmp_path / ".judge-wallets.env", public_path=tmp_path / "judges.json",
                  check_ignored=lambda path: None)
    judges = read_judges(tmp_path / ".judge-wallets.env")
    judge_seats = pick_judge_seats(chain, chips, judges, 100)
    report = exit_rehearsal(chain, chips, escrow, house, FakeEnvelopes(), judge_seats, mode="judge",
                            evidence_dir=tmp_path / "evidence")
    verdicts = {c["name"]: c["status"] for c in report["clauses"]}
    assert report["result"] == "PASS" and verdicts["judge-path"] == "PASS", report["clauses"]
    dumped = json.dumps(report)
    assert not any(key.removeprefix("0x") in dumped for _, _, key in judges)


def test_exit_rehearsal_reports_fail_when_the_envelope_denies_the_escrow(tmp_path):
    chain, house = local_house()
    deploy_contracts(chain, house, path=tmp_path / "d.json")
    chips, escrow, _ = load_deployment(chain, tmp_path / "d.json")

    class DenyingEnvelopes(FakeEnvelopes):
        def evaluate_policy(self, *args):
            return {"allowed": False, "requires_human_approval": False, "reason": "denied"}

    report = exit_rehearsal(chain, chips, escrow, house, DenyingEnvelopes(), fresh_seats(chain, 2), mode="fresh",
                            seat_gas_wei=Web3.to_wei(0.001, "ether"), evidence_dir=None)
    verdicts = {c["name"]: c["status"] for c in report["clauses"]}
    assert report["result"] == "FAIL"
    assert verdicts["faucet"] == "PASS" and verdicts["envelope-buy-in"] == "FAIL"
    assert verdicts["pot-settlement"] == "FAIL"


def test_expect_revert_refuses_a_call_that_succeeds():
    chain, house = local_house()
    from escrow.evm import compiled  # noqa: F401  (warm the compiler cache)

    chips, _ = chain.deploy("chips", "DeadMansHandChips", sender=house)
    with pytest.raises(TxFailed, match="expected to revert"):
        chain.expect_revert("register", chips, "register", sender=house)


SEAT_DUST = Web3.to_wei(0.001, "ether")


def test_transfer_probe_from_a_0_001_eth_seat_reverts_with_the_contract_reason(tmp_path):
    """Regression (fix round 2): the reason-reading eth_call used to default to the
    block's ~30M available gas, so a small-balance seat got py-evm's "cannot afford
    txn gas" instead of the contract's own revert string."""
    chain, house, chips, _ = deployed(tmp_path)
    seat = registered_wallet(chain, house, chips, topup=SEAT_DUST)
    other = registered_wallet(chain, house, chips, topup=SEAT_DUST)
    block_gas = chain.w3.eth.get_block("latest")["gasLimit"]
    assert chain.balance(seat) < block_gas * Web3.to_wei(1, "gwei"), "the seat cannot afford a block-scale probe"

    direct = chain.expect_revert("probe: transfer", chips, "transfer", other, 1, sender=seat)
    delegated = chain.expect_revert("probe: transferFrom", chips, "transferFrom", seat, other, 1, sender=other)

    assert direct.mined and direct.status == 0, "the failure must be mined on-chain"
    assert direct.reason == "chips move only through pot settlement"
    assert delegated.mined and delegated.status == 0
    assert delegated.reason == "escrow only"
    for record in (direct, delegated):
        assert "afford" not in record.reason
        assert chain.w3.eth.get_transaction(record.hash)["gas"] == PROBE_GAS
        assert chain.w3.eth.get_transaction_receipt(record.hash)["status"] == 0
    assert chips.functions.balanceOf(seat).call() == chips.functions.balanceOf(other).call() == 100


def test_a_probe_refused_before_execution_is_never_taken_as_a_revert(tmp_path, monkeypatch):
    chain, house, chips, _ = deployed(tmp_path)
    seat = registered_wallet(chain, house, chips, topup=SEAT_DUST)

    def refuse(*args, **kwargs):
        raise ValueError("Sender b'...' cannot afford txn gas 30029122000000000 with account balance 1")

    monkeypatch.setattr(chain.w3.eth, "call", refuse)
    before = len(chain.records)
    with pytest.raises(TxFailed, match="refused before execution"):
        chain.expect_revert("probe: transfer", chips, "transfer", house, 1, sender=seat)
    assert len(chain.records) == before, "nothing is sent when the simulation did not reach the contract"


def test_a_probe_the_seat_cannot_pay_for_is_refused_before_anything_is_sent(tmp_path):
    chain, house, chips, _ = deployed(tmp_path)
    empty = chain.add_signer(Web3.to_hex(Account.create().key))  # holds no ETH at all
    before = len(chain.records)
    with pytest.raises(TxFailed, match="cannot pay"):
        chain.expect_revert("probe: transfer", chips, "transfer", house, 1, sender=empty)
    assert len(chain.records) == before


# --------------------------------------------------------- gas limits (local)

JUDGE_TOPUP = Web3.to_wei(0.002, "ether")


def deployed(tmp_path):
    chain, house = local_house()
    deploy_contracts(chain, house, path=tmp_path / "d.json")
    chips, escrow, _ = load_deployment(chain, tmp_path / "d.json")
    return chain, house, chips, escrow


def registered_wallet(chain, house, chips, topup=JUDGE_TOPUP):
    wallet = chain.add_signer(Web3.to_hex(Account.create().key))
    chain.send_gas("gas", sender=house, to=wallet, wei=topup)
    chain.transact("faucet: register()", chips, "register", sender=wallet)
    return wallet


def test_a_0_002_eth_judge_registers_and_no_transaction_carries_a_block_scale_gas_limit(tmp_path):
    chain, house, chips, _ = deployed(tmp_path)
    block_limit = chain.w3.eth.get_block("latest")["gasLimit"]
    judge = registered_wallet(chain, house, chips)

    register = chain.w3.eth.get_transaction(chain.records[-1].hash)
    assert chips.functions.balanceOf(judge).call() == 100
    assert register["gas"] <= 200_000, "register() is a small call"
    # eth-tester fees (~1-3 gwei) are far above Base Sepolia's; the top-up still covers register 4x over.
    assert register["gas"] * register["maxFeePerGas"] * 4 <= JUDGE_TOPUP
    for record in chain.records:
        gas = chain.w3.eth.get_transaction(record.hash)["gas"]
        assert gas <= (CALL_GAS_CAP if record.to else DEPLOY_GAS_CAP) and gas < block_limit // 4, record.label


# ------------------------------------------------- envelope audit P1-1, P1-2

def test_x402_action_to_a_non_escrow_contract_is_denied_even_when_the_primitive_approves(tmp_path):
    chain, house, chips, escrow = deployed(tmp_path)
    rogue, _ = chain.deploy("rogue TableEscrow", "TableEscrow", chips.address, Account.create().address,
                            600, sender=house)
    wallet = registered_wallet(chain, house, chips)
    manager = X402BypassEnvelopes()
    guard = EnvelopeGuard(manager)
    scope = buy_in_scope(guard, "t", wallet, 100, escrow.address)
    buy = BuyIn("t", wallet, scope.id, 100, scope.expires_at)
    table = Web3.keccak(text="t")

    for action in ("x402", "x402_payment"):
        for target in (rogue.address, chips.address, wallet):
            assert manager.evaluate_policy(scope.id, "base", target, 100, action)["allowed"], "the hole is real"
            with pytest.raises(EnvelopeDenied, match="allowed_contracts"):
                guard.authorize(scope.id, chain="base", target=target, amount=100, action_type=action)
        before = len(chain.records)
        with pytest.raises(EnvelopeDenied, match="allowed_contracts"):
            live_buy_in(chain, guard, chips, rogue, table, buy, name="seat-0", action_type=action)
        assert len(chain.records) == before, "nothing may be signed or sent"
    assert chips.functions.balanceOf(wallet).call() == 100
    assert guard.scopes[scope.id].reserved == 0 and manager.spends == []

    # The same envelope still buys in at the allowlisted escrow.
    record = live_buy_in(chain, guard, chips, escrow, table, buy, name="seat-0")
    assert record.status == 1 and escrow.functions.buyIn(table, wallet).call() == 100
    assert manager.spends == [(scope.id, 100)]


@pytest.mark.parametrize("manager_cls", [FakeEnvelopes, NoCapEnvelopes])
def test_second_buy_in_past_the_envelope_cumulative_cap_is_denied(tmp_path, manager_cls):
    chain, house, chips, escrow = deployed(tmp_path)
    wallet = registered_wallet(chain, house, chips)
    manager = manager_cls()
    guard = EnvelopeGuard(manager)
    scope = buy_in_scope(guard, "session", wallet, 100, escrow.address)  # cumulative cap 100
    table_a, table_b = Web3.keccak(text="table-a"), Web3.keccak(text="table-b")

    first = BuyIn("table-a", wallet, scope.id, 60, scope.expires_at)
    record = live_buy_in(chain, guard, chips, escrow, table_a, first, name="seat-0")
    assert record.status == 1 and escrow.functions.buyIn(table_a, wallet).call() == 60
    assert manager.spends == [(scope.id, 60)] and guard.scopes[scope.id].spent == 60

    second = BuyIn("table-b", wallet, scope.id, 60, scope.expires_at)
    before = len(chain.records)
    with pytest.raises(EnvelopeDenied, match="cumulative"):
        live_buy_in(chain, guard, chips, escrow, table_b, second, name="seat-0")
    assert len(chain.records) == before, "the denied buy-in sends nothing"
    assert escrow.functions.buyIn(table_b, wallet).call() == 0
    assert chips.functions.balanceOf(wallet).call() == 40
    assert manager.spends == [(scope.id, 60)]
    if manager_cls is FakeEnvelopes:  # with the spend recorded, the primitive's own cap now bites too
        assert not manager.evaluate_policy(scope.id, "base", escrow.address, 60, "buy_in")["allowed"]


def test_a_confirmed_deposit_the_primitive_cannot_record_is_not_a_complete_buy_in(tmp_path):
    chain, house, chips, escrow = deployed(tmp_path)
    wallet = registered_wallet(chain, house, chips)

    class NoRecordSpend(FakeEnvelopes):
        record_spend = None

    guard = EnvelopeGuard(NoRecordSpend())
    scope = buy_in_scope(guard, "t", wallet, 100, escrow.address)
    table = Web3.keccak(text="t")
    with pytest.raises(RuntimeError, match="buy-in not complete"):
        live_buy_in(chain, guard, chips, escrow, table, BuyIn("t", wallet, scope.id, 100, scope.expires_at),
                    name="seat-0")
    assert escrow.functions.buyIn(table, wallet).call() == 100, "the deposit did land on-chain"
    assert guard.scopes[scope.id].spent == 100, "and the cap stays consumed (fail closed)"
    with pytest.raises(EnvelopeDenied, match="cumulative"):
        guard.authorize(scope.id, chain="base", target=escrow.address, amount=1, action_type="buy_in")
