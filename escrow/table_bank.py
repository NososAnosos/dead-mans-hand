"""The lobby's bank: verify buy-ins, checkpoint stacks, cash seats out on-chain.

An escrow table holds every player's chips in ``TableEscrow`` for as long as
they sit there. The lobby never holds a player's key. The player (or the agent
acting for them) approves and seats from their own wallet; the bank only reads
that buy-in back, and the house settler key then does three things:

  checkpoint(...)  after each hand, record every dealt seat's new stack (the
                   contract refuses a checkpoint that creates or burns chips);
  cash_out(...)    pay one seat its checkpointed stack and free the seat while
                   the others keep playing;
  the contract's own claimAfterTimeout() covers a settler that never returns.

Every write goes through one lock and carries a deterministic id derived from
the table and a label, so a retried job can never apply twice. Testnet only:
the chain object refuses any chain id but the one it was built for.
"""

from __future__ import annotations

import json
import os
import queue
import threading
import time
from pathlib import Path
from typing import Any, Callable

from web3 import Web3

DEFAULT_MIN_BUY_IN = 20
DEFAULT_MAX_BUY_IN = 100


class BankError(RuntimeError):
    pass


class TableBank:
    def __init__(self, chain, chips, escrow, settler: str, *,
                 min_buy_in: int = DEFAULT_MIN_BUY_IN, max_buy_in: int = DEFAULT_MAX_BUY_IN):
        if not 1 <= min_buy_in <= max_buy_in:
            raise ValueError("buy-in limits must satisfy 1 <= min <= max")
        self.chain = chain
        self.chips = chips
        self.escrow = escrow
        self.settler = settler
        self.min_buy_in = min_buy_in
        self.max_buy_in = max_buy_in
        self._lock = threading.Lock()

    @classmethod
    def from_deployment(cls, env_path: Path | None = None, deployment_path: Path | None = None, **limits):
        from escrow.live import DEPLOYMENT_FILE, connect_house
        from scripts import DEFAULT_ENV

        chain, house = connect_house(Path(env_path) if env_path else DEFAULT_ENV)
        chain.assert_chain()
        path = Path(deployment_path) if deployment_path else DEPLOYMENT_FILE
        record = json.loads(path.read_text(encoding="utf-8"))
        if record.get("chain_id") != chain.expected_chain_id:
            raise BankError(f"{path.name} is for chain {record.get('chain_id')}, not {chain.expected_chain_id}")
        contracts = {}
        for name in ("DeadMansHandChips", "TableEscrow"):
            address = Web3.to_checksum_address(record["contracts"][name]["address"])
            if not chain.w3.eth.get_code(address):
                raise BankError(f"no contract code at {name} {address}")
            # ABIs come from the committed JSON, not a solc compile: a small host
            # should not have to run the compiler just to talk to two contracts.
            abi = json.loads((path.parent / "abi" / f"{name}.json").read_text(encoding="utf-8"))["abi"]
            contracts[name] = chain.w3.eth.contract(address=address, abi=abi)
        chips, escrow = contracts["DeadMansHandChips"], contracts["TableEscrow"]
        if escrow.functions.settler().call() != house:
            raise BankError("the house key is not this escrow's settler; refusing to start an escrow lobby")
        return cls(chain, chips, escrow, house, **limits)

    # -- read side ------------------------------------------------------------

    def info(self) -> dict[str, Any]:
        return {"chain_id": self.chain.expected_chain_id,
                "network": "base-sepolia" if not self.chain.local else "local",
                "chips": self.chips.address, "escrow": self.escrow.address,
                "min_buy_in": self.min_buy_in, "max_buy_in": self.max_buy_in,
                "exit_delay_seconds": int(self.escrow.functions.exitDelay().call()),
                "explorer": self.chain.explorer}

    def buy_in_of(self, table: bytes, wallet: str) -> int:
        """Chips the wallet has escrowed at this table right now (0 if not seated)."""
        return int(self.escrow.functions.buyIn(table, Web3.to_checksum_address(wallet)).call())

    def stack_of(self, table: bytes, wallet: str) -> int:
        return int(self.escrow.functions.stackOf(table, Web3.to_checksum_address(wallet)).call())

    def pot_of(self, table: bytes) -> int:
        return int(self.escrow.functions.pot(table).call())

    def open_seats(self, table: bytes) -> list[tuple[str, int]]:
        """Every wallet still seated at the table, with its last checkpointed stack."""
        return [(w, self.stack_of(table, w)) for w in self.escrow.functions.seats(table).call()]

    # -- write side (house settler) --------------------------------------------

    @staticmethod
    def op_id(table: bytes, label: str) -> bytes:
        return bytes(Web3.keccak(table + label.encode()))

    def _applied(self, op: bytes) -> bool:
        return bool(self.escrow.functions.settledHands(op).call())

    def checkpoint(self, table: bytes, label: str, stacks: list[tuple[str, int]]) -> dict[str, Any] | None:
        """Record the post-hand stacks of the seats dealt into one hand."""
        if not stacks:
            return None
        op = self.op_id(table, label)
        players = [Web3.to_checksum_address(w) for w, _ in stacks]
        values = [int(v) for _, v in stacks]
        with self._lock:
            if self._applied(op):
                return None
            rec = self.chain.transact(f"checkpoint {label}", self.escrow, "checkpoint",
                                      op, table, players, values, sender=self.settler)
        return {"kind": "checkpoint", "label": label, "tx": rec.hash, "url": rec.url,
                "stacks": {w: v for w, v in stacks}}

    def cash_out(self, table: bytes, label: str, wallet: str) -> dict[str, Any] | None:
        """Pay the wallet its checkpointed stack and free its seat."""
        op = self.op_id(table, label)
        player = Web3.to_checksum_address(wallet)
        with self._lock:
            if self._applied(op) or self.buy_in_of(table, player) == 0:
                return None
            amount = self.stack_of(table, player)
            rec = self.chain.transact(f"cash out {label}", self.escrow, "cashOut",
                                      op, table, player, sender=self.settler)
        return {"kind": "cash-out", "label": label, "wallet": player, "amount": amount,
                "tx": rec.hash, "url": rec.url}


    def recover_table(self, table: bytes) -> list[dict[str, Any]]:
        """Pay every seat still open at a table nobody is running any more.

        Used after a lobby restart or crash: the chain holds each seat's stack as
        of the last settled hand, so each wallet gets exactly that back. A hand
        that was in progress when the lobby went down is void; its players keep
        the stacks they had before it was dealt.
        """
        paid = []
        for wallet, _ in self.open_seats(table):
            result = self.cash_out(table, f"recover-{wallet.lower()}", wallet)
            if result:
                result["kind"] = "recovered"
                paid.append(result)
        return paid


class EscrowJournal:
    """The escrow tables a lobby has opened, kept on disk across restarts.

    Chips can only sit at a table id the lobby generated, so this list is
    everything a recovery sweep has to look at. An entry is closed once the
    table is verified empty on-chain.
    """

    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.Lock()
        self._tables: dict[str, dict[str, Any]] = {}
        if self.path.exists():
            try:
                self._tables = dict(json.loads(self.path.read_text(encoding="utf-8")).get("tables", {}))
            except (OSError, ValueError):
                self._tables = {}

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps({"tables": self._tables}, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def open(self, table: bytes) -> None:
        with self._lock:
            self._tables.setdefault(table.hex(), {"opened_at": time.time(), "closed_at": None})
            self._save()

    def close(self, table: bytes) -> None:
        with self._lock:
            entry = self._tables.get(table.hex())
            if entry and entry["closed_at"] is None:
                entry["closed_at"] = time.time()
                self._save()

    def unclosed(self) -> list[bytes]:
        with self._lock:
            return [bytes.fromhex(h) for h, e in self._tables.items() if e["closed_at"] is None]


class ChainQueue:
    """Runs chain jobs one at a time, in order, off the table's poll loop.

    Order matters: a hand's checkpoint is enqueued before the exit that pays
    out its result. ``sync=True`` runs each job inline (tests and scripts).
    """

    def __init__(self, *, sync: bool = False, retries: int = 3, backoff: float = 2.0):
        self.sync = sync
        self.retries = retries
        self.backoff = backoff
        self._queue: queue.Queue = queue.Queue()
        self._thread: threading.Thread | None = None
        self._guard = threading.Lock()

    def submit(self, job: Callable[[], Any], *, on_result: Callable[[Any], None],
               on_error: Callable[[Exception], None]) -> None:
        if self.sync:
            self._run(job, on_result, on_error)
            return
        with self._guard:
            if self._thread is None:
                self._thread = threading.Thread(target=self._loop, name="escrow-chain", daemon=True)
                self._thread.start()
        self._queue.put((job, on_result, on_error))

    def wait(self, timeout: float = 60.0) -> bool:
        """Block until every submitted job has finished (for tests and shutdown)."""
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._queue.unfinished_tasks == 0:
                return True
            time.sleep(0.02)
        return self._queue.unfinished_tasks == 0

    def _loop(self) -> None:
        while True:
            job, on_result, on_error = self._queue.get()
            try:
                self._run(job, on_result, on_error)
            finally:
                self._queue.task_done()

    def _run(self, job, on_result, on_error) -> None:
        last: Exception | None = None
        for attempt in range(1, self.retries + 1):
            try:
                result = job()
            except Exception as err:  # a chain hiccup must never kill the worker
                last = err
                if attempt < self.retries and not self.sync:
                    time.sleep(self.backoff * attempt)
                continue
            if result is not None:
                on_result(result)
            return
        on_error(last or RuntimeError("chain job failed"))
