"""Signing transport for the chip token and table escrow.

Two backends share one code path:

* ``Chain.base_sepolia(url)``: a real JSON-RPC endpoint. The chain ID must be
  Base Sepolia (84532) when the transport connects and again before every
  transaction is built. Any other chain, mainnet included, raises ``WrongChain``.
* ``Chain.local_tester(w3)``: an in-process eth-tester chain for offline tests.
  It is accepted only when the provider really is ``EthereumTesterProvider``.

Every transaction is signed locally by a key registered with ``add_signer``.
Keys are never logged, printed, written or included in exception text.
"""

from __future__ import annotations

import os
import stat
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from urllib.parse import urlparse

from eth_account import Account
from web3 import Web3
from web3.providers.eth_tester import EthereumTesterProvider

BASE_SEPOLIA_CHAIN_ID = 84532
BASESCAN_SEPOLIA = "https://sepolia.basescan.org"

# Never accepted, whatever an RPC URL claims to be. The chain-ID check is the
# authoritative guard; this list only makes a mistake fail with a clear message.
MAINNET_CHAIN_IDS = frozenset({1, 10, 56, 100, 137, 250, 324, 8453, 42161, 42220, 43114, 59144, 81457})
MAINNET_HOST_MARKERS = ("mainnet", "base.llamarpc.com", "cloudflare-eth.com", "base.publicnode.com")

# Gas top-ups for seats and judges are tiny. A single send above this is a typo.
MAX_GAS_TOPUP_WEI = Web3.to_wei(0.01, "ether")

# Per-transaction gas ceilings. Every limit the transport builds stays under
# these, and estimation is never allowed to search above them. An ordinary
# contract call (register ~70k, approve ~50k, seat/settle ~150k) needs a small
# fraction of CALL_GAS_CAP; only contract creation gets the larger ceiling.
# Neither is anywhere near a block gas limit (30M on eth-tester, more on Base).
CALL_GAS_CAP = 1_000_000
DEPLOY_GAS_CAP = 6_000_000
TRANSFER_GAS = 21_000
GAS_SEARCH_TOLERANCE = 1_000
# Fixed gas for a must-revert probe (expect_revert). It is used for both the
# eth_call that reads the revert reason and the transaction that is mined. A
# chip transfer/transferFrom probe costs 21k intrinsic + ~1k calldata + a
# few k up to the require/revert. A plain ERC-20 transfer that SUCCEEDED (the
# restriction missing) is ~35-55k, so 100k lets a broken restriction show as
# status 1 rather than as an out-of-gas status 0. 100k x eth-tester's ~1-3 gwei
# is 0.0001-0.0003 ETH, which a post-hand seat can pay.
PROBE_GAS = 100_000


def _is_revert(exc: Exception) -> bool:
    """True only for a contract revert, not for a node refusing the call up front.

    A JSON-RPC revert arrives as web3's ContractLogicError and an eth-tester
    revert as eth_tester's TransactionFailed. Pre-execution refusals such as
    py-evm's "Sender ... cannot afford txn gas", "insufficient funds" or
    intrinsic-gas errors are other types. They never say why the contract
    refused, so they must never be recorded as a revert reason.
    """
    from web3.exceptions import ContractLogicError

    if isinstance(exc, ContractLogicError):
        return True
    try:
        from eth_tester.exceptions import TransactionFailed
    except ImportError:  # eth-tester is a test-only dependency
        return False
    return isinstance(exc, TransactionFailed)


def _is_out_of_gas(exc: Exception) -> bool:
    """True when the call ran out of gas rather than being refused by the contract.

    eth-tester raises TransactionFailed for EVERY failed computation, so an
    out-of-gas looks exactly like a revert to ``_is_revert`` (py-evm: "Out of
    gas: Needed ..."; geth and most nodes: "out of gas"). Running out of the
    probe's fixed gas says nothing about whether the contract would refuse.
    """
    return "out of gas" in _reason(exc).lower()


class WrongChain(RuntimeError):
    """The transport is not connected to Base Sepolia (or the local tester)."""


class TxFailed(RuntimeError):
    """A transaction could not be built, was rejected, or reverted."""

    def __init__(self, label: str, reason: str, record: TxRecord | None = None):
        super().__init__(f"{label}: {reason}" + (f" ({record.url})" if record and record.url else ""))
        self.label = label
        self.reason = reason
        self.record = record


@dataclass
class TxRecord:
    label: str
    hash: str
    status: int | None
    block: int | None
    gas_used: int | None
    sender: str
    to: str | None
    value_wei: int
    url: str | None
    contract_address: str | None = None
    reason: str | None = None
    mined: bool = True

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass
class Chain:
    w3: Web3
    expected_chain_id: int
    explorer: str | None = None
    local: bool = False
    receipt_timeout: float = 180.0
    log: Callable[[str], None] = print
    records: list[TxRecord] = field(default_factory=list)
    _signers: dict = field(default_factory=dict, repr=False)
    _nonces: dict = field(default_factory=dict, repr=False)

    def __post_init__(self):
        if self.local:
            if not isinstance(self.w3.provider, EthereumTesterProvider):
                raise WrongChain("local mode is reserved for the in-process eth-tester chain")
        elif self.expected_chain_id != BASE_SEPOLIA_CHAIN_ID:
            raise WrongChain(f"only Base Sepolia ({BASE_SEPOLIA_CHAIN_ID}) is permitted, not {self.expected_chain_id}")
        self.assert_chain()

    # ---- construction ----

    @classmethod
    def base_sepolia(cls, rpc_url: str, *, timeout: float = 30.0, **kwargs) -> Chain:
        check_rpc_url(rpc_url)
        w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={"timeout": timeout}))
        return cls(w3, BASE_SEPOLIA_CHAIN_ID, explorer=BASESCAN_SEPOLIA, **kwargs)

    @classmethod
    def local_tester(cls, w3: Web3 | None = None, **kwargs) -> Chain:
        w3 = w3 or Web3(EthereumTesterProvider())
        return cls(w3, w3.eth.chain_id, local=True, **kwargs)

    # ---- guards ----

    def assert_chain(self) -> int:
        """Ask the node for its chain ID; refuse anything but the expected testnet."""
        actual = int(self.w3.eth.chain_id)
        if actual in MAINNET_CHAIN_IDS:
            raise WrongChain(f"refusing mainnet chain {actual}: this project is testnet only")
        if actual != self.expected_chain_id:
            raise WrongChain(f"connected to chain {actual}, expected {self.expected_chain_id}")
        if not self.local and actual != BASE_SEPOLIA_CHAIN_ID:
            raise WrongChain(f"connected to chain {actual}, only Base Sepolia is permitted")
        return actual

    # ---- signers ----

    def add_signer(self, private_key: str) -> str:
        """Register a key for signing and return its checksum address only."""
        try:
            account = Account.from_key(private_key)
        except Exception:
            raise ValueError("a private key is malformed (value withheld)") from None
        self._signers[account.address] = account
        return account.address

    def has_signer(self, address: str) -> bool:
        return Web3.to_checksum_address(address) in self._signers

    # ---- explorer ----

    def tx_url(self, tx_hash: str) -> str | None:
        return f"{self.explorer}/tx/{tx_hash}" if self.explorer else None

    def address_url(self, address: str) -> str | None:
        return f"{self.explorer}/address/{address}" if self.explorer else None

    # ---- reads ----

    def balance(self, address: str) -> int:
        return self.w3.eth.get_balance(Web3.to_checksum_address(address))

    def latest_timestamp(self) -> int:
        return int(self.w3.eth.get_block("latest")["timestamp"])

    def advance_to(self, timestamp: int, *, poll: float = 3.0, max_wait: float = 600.0) -> None:
        """Wait until the chain's latest block is at or past ``timestamp``."""
        if self.latest_timestamp() >= timestamp:
            return
        if self.local:
            self.w3.provider.ethereum_tester.time_travel(timestamp)
            return
        deadline = time.monotonic() + max_wait
        while self.latest_timestamp() < timestamp:
            if time.monotonic() > deadline:
                raise TimeoutError(f"chain did not reach timestamp {timestamp}")
            time.sleep(poll)

    # ---- writes ----

    def transact(self, label: str, contract, fn_name: str, *args, sender: str) -> TxRecord:
        """Call a contract function; raise TxFailed if it would revert or does."""
        data = contract.encode_abi(fn_name, args=list(args))
        return self._send(label, sender, {"to": contract.address, "data": data, "value": 0})

    def send_gas(self, label: str, *, sender: str, to: str, wei: int) -> TxRecord:
        """Top up an account with test ETH for gas. This never moves chips."""
        if not 0 < wei <= MAX_GAS_TOPUP_WEI:
            raise ValueError(f"gas top-up must be between 1 wei and {Web3.from_wei(MAX_GAS_TOPUP_WEI, 'ether')} ETH")
        return self._send(label, sender, {"to": Web3.to_checksum_address(to), "value": wei, "data": "0x"},
                          gas=TRANSFER_GAS)

    def deploy(self, label: str, name: str, *args, sender: str):
        from escrow.evm import compiled, constructor_data

        abi, _ = compiled()[name]
        record = self._send(label, sender, {"data": constructor_data(name, *args), "value": 0})
        if not record.contract_address:
            raise TxFailed(label, "no contract address in receipt", record)
        return self.w3.eth.contract(address=record.contract_address, abi=abi), record

    def expect_revert(self, label: str, contract, fn_name: str, *args, sender: str,
                      gas: int = PROBE_GAS) -> TxRecord:
        """Broadcast a call that must fail, with a fixed gas limit so it is mined.

        The probe never goes through eth_estimateGas: a real node rejects a
        reverting call at estimation, so nothing would be mined or linkable.

        The revert reason is captured by simulating the same call first, with
        the SAME fixed gas and fee fields as the transaction. A call without a
        ``gas`` field defaults to the block's available gas (~30M on
        eth-tester). The node then checks ``balance >= gas * maxFee`` at that
        size, and a near-empty seat "cannot afford" it before any contract code
        runs. Only a genuine contract revert is accepted as the reason.

        The returned record has ``status == 0`` when the failure was mined
        on-chain. Raises TxFailed if the call unexpectedly succeeds, if the
        node refuses it before execution, if the sender cannot pay for it, or
        if it only runs out of the probe gas (eth-tester reports out-of-gas as
        TransactionFailed, but it is not a contract revert; see
        ``_refuse_out_of_gas_probe``). Nothing is sent in any of those cases.
        """
        sender = Web3.to_checksum_address(sender)
        self.assert_chain()
        cap = CALL_GAS_CAP
        if not TRANSFER_GAS <= gas <= cap:
            raise TxFailed(label, f"probe gas {gas} is outside [{TRANSFER_GAS}, {cap}]")
        fees = self._fees()
        balance = self.balance(sender)
        if balance < gas * int(fees["maxFeePerGas"]):
            raise TxFailed(label, f"sender balance {balance} wei cannot pay for the {gas}-gas probe at "
                                  f"maxFeePerGas {fees['maxFeePerGas']} wei")
        data = contract.encode_abi(fn_name, args=list(args))
        tx = {"to": contract.address, "data": data, "value": 0}
        reason = None
        try:
            self.w3.eth.call({"from": sender, **tx, "gas": gas, **fees})
        except Exception as exc:
            if not _is_revert(exc):
                raise TxFailed(label, f"the probe was refused before execution, not reverted by the "
                                      f"contract: {_reason(exc)}") from None
            reason = _reason(exc)
            if _is_out_of_gas(exc):
                self._refuse_out_of_gas_probe(label, sender, tx, gas, fees, balance, reason)
        if reason is None:
            raise TxFailed(label, "call simulates successfully; it was expected to revert")
        try:
            record = self._send(label, sender, tx, gas=gas, fees=fees, allow_revert=True)
        except TxFailed as exc:
            # Rejected before inclusion (eth-tester raises on reverting sends).
            record = TxRecord(label, "", None, None, None, sender, contract.address, 0, None,
                              reason=reason, mined=False)
            self.records.append(record)
            self.log(f"[revert] {label}: rejected before inclusion ({exc.reason})")
            return record
        if record.status != 0:
            raise TxFailed(label, "transaction succeeded; it was expected to revert", record)
        record.reason = reason
        self.log(f"[revert] {label}: mined with status 0 ({reason})")
        return record

    def _refuse_out_of_gas_probe(self, label: str, sender: str, tx: dict, gas: int, fees: dict,
                                 balance: int, oog: str) -> None:
        """The probe ran out of its fixed gas. Classify it by simulation only, then always raise.

        Out-of-gas is never accepted as a contract revert: mining it would put a
        status-0 transaction on-chain that "proves" nothing about the contract
        (a call that would SUCCEED with more gas would pass as blocked). One
        more eth_call (never eth_estimateGas) at a wider gas, still capped at
        CALL_GAS_CAP and at what the sender can pay for, with the same fees,
        tells the caller what the call really does. Nothing is sent.
        """
        wide = min(CALL_GAS_CAP, balance // max(int(fees["maxFeePerGas"]), 1))
        if wide > gas:
            try:
                self.w3.eth.call({"from": sender, **tx, "gas": wide, **fees})
            except Exception as exc:
                if _is_revert(exc) and not _is_out_of_gas(exc):
                    raise TxFailed(label, f"the contract refuses it ({_reason(exc)}) only after the {gas}-gas "
                                          f"probe runs out ({oog}); a mined probe would show out-of-gas, "
                                          f"not that refusal") from None
            else:
                raise TxFailed(label, f"call simulates successfully at {wide} gas (it only ran out of the "
                                      f"{gas}-gas probe: {oog}); it was expected to revert")
        raise TxFailed(label, f"ran out of the {gas}-gas probe ({oog}); out-of-gas is not a contract revert")

    def _send(self, label: str, sender: str, tx: dict, *, gas: int | None = None, fees: dict | None = None,
              allow_revert: bool = False) -> TxRecord:
        sender = Web3.to_checksum_address(sender)
        account = self._signers.get(sender)
        if account is None:
            raise TxFailed(label, f"no signer registered for {sender}")
        chain_id = self.assert_chain()  # asserted before anything is built
        cap = _gas_cap(tx)
        fees = fees or self._fees()
        if gas is None:
            gas = self._gas_limit(label, sender, tx, fees, cap)
        if not 0 < gas <= cap:
            raise TxFailed(label, f"gas limit {gas} is outside the per-transaction ceiling {cap}")
        nonce = self._next_nonce(sender)
        built = {**tx, "chainId": chain_id, "nonce": nonce, "gas": gas, **fees}
        if built["chainId"] != self.expected_chain_id:
            raise WrongChain("transaction chain ID does not match the asserted chain")
        signed = account.sign_transaction(built)
        try:
            tx_hash = Web3.to_hex(self.w3.eth.send_raw_transaction(signed.raw_transaction))
        except Exception as exc:
            self._nonces.pop(sender, None)  # resync from the node next time
            raise TxFailed(label, f"rejected: {_reason(exc)}") from None
        self._nonces[sender] = nonce + 1
        url = self.tx_url(tx_hash)
        try:
            receipt = self.w3.eth.wait_for_transaction_receipt(
                tx_hash, timeout=self.receipt_timeout, poll_latency=1 if not self.local else 0.1)
        except Exception as exc:
            self._nonces.pop(sender, None)
            record = TxRecord(label, tx_hash, None, None, None, sender, tx.get("to"), tx.get("value", 0), url,
                              mined=False)
            raise TxFailed(label, f"no receipt: {_reason(exc)}", record) from None
        record = TxRecord(
            label=label, hash=tx_hash, status=int(receipt["status"]), block=int(receipt["blockNumber"]),
            gas_used=int(receipt["gasUsed"]), sender=sender, to=tx.get("to"), value_wei=int(tx.get("value", 0)),
            url=url, contract_address=receipt.get("contractAddress"),
        )
        self.records.append(record)
        self.log(f"[tx] {label}  {url or tx_hash}" + ("" if record.status == 1 else "  (status 0)"))
        if record.status != 1 and not allow_revert:
            raise TxFailed(label, "reverted on-chain", record)
        return record

    def gas_limit_for(self, label: str, tx: dict, *, sender: str) -> tuple[int, dict]:
        """The bounded gas limit and fees ``_send`` would use for ``tx``. Sends nothing."""
        sender = Web3.to_checksum_address(sender)
        self.assert_chain()
        fees = self._fees()
        return self._gas_limit(label, sender, tx, fees, _gas_cap(tx)), fees

    def _gas_limit(self, label: str, sender: str, tx: dict, fees: dict, cap: int) -> int:
        """A padded gas limit for ``tx``, never above ``cap`` or what the sender can pay for.

        Estimation is always bounded. An unbounded estimate lets the node search
        up to the block gas limit, and both eth-tester and real nodes then check
        ``balance >= gas * maxFeePerGas`` at that ceiling: a wallet topped up
        with 0.002 ETH "cannot afford" a ~30M-gas probe even though the call
        itself needs ~70k. So the probe carries the real fee fields and a gas
        ceiling of min(cap, affordable).
        """
        balance = self.balance(sender)
        affordable = (balance - int(tx.get("value", 0))) // max(int(fees["maxFeePerGas"]), 1)
        limit = min(cap, affordable)
        if limit < TRANSFER_GAS:
            raise TxFailed(label, f"sender balance {balance} wei cannot pay for even {TRANSFER_GAS} gas at "
                                  f"maxFeePerGas {fees['maxFeePerGas']} wei")
        probe = {"from": sender, **tx, "gas": limit, **fees}
        if self.local:
            # eth-tester's estimate_gas ignores the supplied gas and always
            # probes at the block limit, so search with bounded eth_call instead.
            estimate = self._search_gas(label, probe)
        else:
            # A JSON-RPC node treats the supplied gas as the search ceiling and
            # caps it again at balance / maxFeePerGas.
            try:
                estimate = int(self.w3.eth.estimate_gas(probe))
            except Exception as exc:
                raise TxFailed(label, f"would revert: {_reason(exc)}") from None
        if estimate > limit:
            raise TxFailed(label, f"needs {estimate} gas, above the ceiling {limit}")
        return min(int(estimate * 1.25) + 10_000, limit)

    def _search_gas(self, label: str, probe: dict) -> int:
        """Smallest gas (within tolerance) at which ``probe`` succeeds, never above ``probe['gas']``."""
        try:
            self.w3.eth.call(probe)
        except Exception as exc:
            raise TxFailed(label, f"would revert: {_reason(exc)}") from None
        low, high = TRANSFER_GAS - 1, probe["gas"]  # low fails (or is below intrinsic), high succeeds
        while high - low > GAS_SEARCH_TOLERANCE:
            middle = (low + high) // 2
            try:
                self.w3.eth.call({**probe, "gas": middle})
                high = middle
            except Exception:
                low = middle
        return high

    def _next_nonce(self, sender: str) -> int:
        pending = self.w3.eth.get_transaction_count(sender, "pending")
        # Public RPC nodes behind a load balancer can lag; never go backwards.
        return max(pending, self._nonces.get(sender, 0))

    def _fees(self) -> dict:
        base = int(self.w3.eth.get_block("latest").get("baseFeePerGas") or 0)
        try:
            tip = int(self.w3.eth.max_priority_fee)
        except Exception:
            tip = Web3.to_wei(1 if self.local else 0.01, "gwei")
        return {"maxFeePerGas": 2 * base + tip, "maxPriorityFeePerGas": tip}


def _gas_cap(tx: dict) -> int:
    """Contract creation gets the deploy ceiling; everything with a ``to`` is an ordinary call."""
    return CALL_GAS_CAP if tx.get("to") else DEPLOY_GAS_CAP


def check_rpc_url(url: str) -> None:
    parsed = urlparse(url or "")
    if parsed.scheme != "https" or not parsed.hostname:
        raise WrongChain("the RPC URL must be an https URL")
    lowered = url.lower()
    if any(marker in lowered for marker in MAINNET_HOST_MARKERS):
        raise WrongChain("the RPC URL looks like a mainnet endpoint; this project is testnet only")


def rpc_host(url: str) -> str:
    """The hostname only: provider URLs may carry an API key in the path."""
    return urlparse(url).hostname or ""


def _reason(exc: Exception) -> str:
    message = getattr(exc, "message", None) or (exc.args[0] if exc.args else repr(exc))
    if isinstance(message, bytes):
        message = message.decode(errors="replace")
    message = str(message)
    for prefix in ("execution reverted: ", "execution reverted:"):
        if message.startswith(prefix):
            message = message[len(prefix):]
    return message.strip()


# ---- secret files ----

def load_env(path: Path) -> dict[str, str]:
    """Parse a KEY=VALUE secrets file that must be private to its owner."""
    path = Path(path)
    info = path.stat()
    if not stat.S_ISREG(info.st_mode):
        raise ValueError(f"{path} is not a regular file")
    if info.st_mode & 0o077:
        raise PermissionError(f"{path} must be mode 0600 (run: chmod 600 {path})")
    values = {}
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        line = line.removeprefix("export ").strip()
        key, sep, value = line.partition("=")
        if not sep:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
            value = value[1:-1]
        values[key.strip()] = value
    return values


def write_private(path: Path, text: str) -> None:
    """Atomically write a 0600 file. The temp file is never world-readable."""
    path = Path(path)
    tmp = path.with_name(f".{path.name}.tmp-{os.getpid()}")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, "w") as handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


@dataclass(frozen=True)
class HouseConfig:
    address: str
    rpc_url: str
    private_key: str = field(repr=False)


def house_config(env_path: Path) -> HouseConfig:
    """Read the house wallet settings from .env and cross-check them."""
    env = load_env(env_path)
    missing = [k for k in ("DMH_HOUSE_ADDRESS", "DMH_HOUSE_PRIVATE_KEY", "BASE_SEPOLIA_RPC_URL") if not env.get(k)]
    if missing:
        raise KeyError(f"{env_path} is missing {', '.join(missing)}")
    declared = env.get("BASE_SEPOLIA_CHAIN_ID", str(BASE_SEPOLIA_CHAIN_ID))
    if declared != str(BASE_SEPOLIA_CHAIN_ID):
        raise WrongChain(f"BASE_SEPOLIA_CHAIN_ID in {env_path} is {declared}, expected {BASE_SEPOLIA_CHAIN_ID}")
    check_rpc_url(env["BASE_SEPOLIA_RPC_URL"])
    try:
        derived = Account.from_key(env["DMH_HOUSE_PRIVATE_KEY"]).address
    except Exception:
        raise ValueError("DMH_HOUSE_PRIVATE_KEY is malformed (value withheld)") from None
    if derived != Web3.to_checksum_address(env["DMH_HOUSE_ADDRESS"]):
        raise ValueError("DMH_HOUSE_PRIVATE_KEY does not control DMH_HOUSE_ADDRESS")
    return HouseConfig(derived, env["BASE_SEPOLIA_RPC_URL"], env["DMH_HOUSE_PRIVATE_KEY"])
