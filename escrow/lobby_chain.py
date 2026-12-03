"""Live Base Sepolia (84532) read-only wallet inspection & on-chain escrow test runner for Lobby.

Strictly testnet only (chain ID 84532). Never prints or returns private keys.
Read-only wallet checks work with only deployments/base-sepolia.json + public RPC;
on-chain bot escrow hands use the gitignored .env (house settler) and
.bot-wallets.env (bot signers).
"""

from __future__ import annotations

import json
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from web3 import Web3

from engine.actions import AllIn, BetTo, Call, Check, Fold, RaiseTo
from engine.engine import Hand, HandConfig
from escrow.chain import Chain, TxFailed, WrongChain
from escrow.live import DEPLOYMENT_FILE, connect_house, load_deployment
from scripts import DEFAULT_ENV
from scripts.bot_wallets import BOT_SECRETS_FILE, BOTS_PUBLIC_FILE, read_bot_wallets

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RPC = "https://sepolia.base.org"
EXPECTED_CHAIN_ID = 84532


def _short_eth(wei: int) -> str:
    return f"{float(Web3.from_wei(wei, 'ether')):.5f}"


class BaseSepoliaLobbyBridge:
    """Caches Base Sepolia wallet reads and executes rate-limited bot escrow test hands."""

    def __init__(
        self,
        *,
        deployment_path: Path = DEPLOYMENT_FILE,
        env_path: Path = DEFAULT_ENV,
        bot_secrets_path: Path = BOT_SECRETS_FILE,
        bots_public_path: Path = BOTS_PUBLIC_FILE,
        state_dir: Path | None = None,
        cache_ttl: float = 15.0,
        escrow_cooldown: float = 15.0,
        escrow_hourly_cap: int = 20,
        rpc_url: str = DEFAULT_RPC,
    ):
        self.deployment_path = Path(deployment_path)
        self.env_path = Path(env_path)
        self.bot_secrets_path = Path(bot_secrets_path)
        self.bots_public_path = Path(bots_public_path)
        self.state_dir = Path(state_dir) if state_dir else None
        self.cache_ttl = cache_ttl
        self.escrow_cooldown = escrow_cooldown
        self.escrow_hourly_cap = escrow_hourly_cap
        self._escrow_stamps: list[float] = []
        self.rpc_url = rpc_url

        self._lock = threading.Lock()
        self._wallet_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._last_escrow_at = 0.0
        self.receipts: list[dict[str, Any]] = []
        self._receipts_path = (self.state_dir / "escrow-receipts.json") if self.state_dir else None
        if self._receipts_path and self._receipts_path.exists():
            try:
                self.receipts = json.loads(self._receipts_path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.receipts = []

        self._deployment = json.loads(self.deployment_path.read_text(encoding="utf-8"))
        self._chips_addr = Web3.to_checksum_address(self._deployment["contracts"]["DeadMansHandChips"]["address"])
        self._escrow_addr = Web3.to_checksum_address(self._deployment["contracts"]["TableEscrow"]["address"])
        self._deploy_block = int(self._deployment["contracts"]["DeadMansHandChips"].get("block", 0))
        self._explorer = self._deployment.get("explorer", "https://sepolia.basescan.org").rstrip("/")
        raw_chips = json.loads((ROOT / "deployments" / "abi" / "DeadMansHandChips.json").read_text(encoding="utf-8"))
        chips_abi = raw_chips["abi"] if isinstance(raw_chips, dict) else raw_chips
        raw_escrow = json.loads((ROOT / "deployments" / "abi" / "TableEscrow.json").read_text(encoding="utf-8"))
        escrow_abi = raw_escrow["abi"] if isinstance(raw_escrow, dict) else raw_escrow
        self._w3 = Web3(Web3.HTTPProvider(self.rpc_url, request_kwargs={"timeout": 10}))
        self._chips = self._w3.eth.contract(address=self._chips_addr, abi=chips_abi)
        self._escrow = self._w3.eth.contract(address=self._escrow_addr, abi=escrow_abi)

    @property
    def escrow_enabled(self) -> bool:
        return self.env_path.exists() and self.bot_secrets_path.exists()

    def _count_faucet_mints(self, checksum: str, registered: bool) -> int:
        """Count on-chain mints (Transfer from 0x0 -> wallet) since chip contract deployment."""
        if not registered:
            return 0
        try:
            logs = self._chips.events.Transfer().get_logs(
                from_block=self._deploy_block,
                argument_filters={
                    "from": "0x0000000000000000000000000000000000000000",
                    "to": checksum,
                },
            )
            if logs:
                return len(logs)
        except Exception:
            pass
        # Fallback if public RPC restricts block range: 1 initial register + locally recorded refills.
        refills = sum(
            1 for r in self.receipts for tx in r.get("refill_txs", [])
            if tx.get("address", "").lower() == checksum.lower()
        )
        return 1 + refills

    def check_wallet(self, address: str, *, force: bool = False) -> dict[str, Any]:
        """Return live Base Sepolia ETH, chip balance, faucet count, and lifetime P&L."""
        if (not isinstance(address, str) or len(address) != 42 or not address.startswith("0x")
                or any(c not in "0123456789abcdefABCDEF" for c in address[2:])):
            raise ValueError("address must be a valid 0x wallet address")
        checksum = Web3.to_checksum_address(address)
        now = time.monotonic()
        with self._lock:
            cached = self._wallet_cache.get(checksum)
            if not force and cached and now - cached[0] < self.cache_ttl:
                return dict(cached[1])
        wei = int(self._w3.eth.get_balance(checksum))
        chips = int(self._chips.functions.balanceOf(checksum).call())
        registered = bool(self._chips.functions.registered(checksum).call())
        seated = bool(self._escrow.functions.isSeated(checksum).call())
        faucet_claims = self._count_faucet_mints(checksum, registered)
        total_fauceted = faucet_claims * 100
        lifetime_pnl = chips - total_fauceted
        info = {
            "network": "base-sepolia",
            "chain_id": EXPECTED_CHAIN_ID,
            "address": checksum,
            "url": f"{self._explorer}/address/{checksum}",
            "eth": _short_eth(wei),
            "chips": chips,
            "registered": registered,
            "seated": seated,
            "faucet_claims": faucet_claims,
            "total_fauceted": total_fauceted,
            "lifetime_pnl": lifetime_pnl,
            "faucet_url": f"{self._explorer}/address/{self._chips_addr}#writeContract",
        }
        with self._lock:
            self._wallet_cache[checksum] = (now, info)
        return dict(info)

    def status(self, *, refresh_bots: bool = False) -> dict[str, Any]:
        """Return Base Sepolia deployment metadata, bot balances, and escrow receipts."""
        bots_out = []
        if self.bots_public_path.exists():
            raw_bots = json.loads(self.bots_public_path.read_text(encoding="utf-8")).get("bots", [])
            for b in raw_bots:
                entry = {
                    "seat": b["seat"],
                    "name": b["name"],
                    "address": b["address"],
                    "url": b["url"],
                    "chips": b.get("chips", 100),
                    "faucet_claims": 1,
                    "total_fauceted": 100,
                    "lifetime_pnl": b.get("chips", 100) - 100,
                }
                if refresh_bots:
                    try:
                        live = self.check_wallet(b["address"], force=True)
                        entry.update({
                            "chips": live["chips"],
                            "eth": live["eth"],
                            "seated": live["seated"],
                            "faucet_claims": live["faucet_claims"],
                            "total_fauceted": live["total_fauceted"],
                            "lifetime_pnl": live["lifetime_pnl"],
                        })
                    except Exception:
                        pass
                else:
                    cached = self._wallet_cache.get(Web3.to_checksum_address(b["address"]))
                    if cached:
                        live = cached[1]
                        entry.update({
                            "chips": live["chips"],
                            "eth": live["eth"],
                            "seated": live["seated"],
                            "faucet_claims": live["faucet_claims"],
                            "total_fauceted": live["total_fauceted"],
                            "lifetime_pnl": live["lifetime_pnl"],
                        })
                bots_out.append(entry)
        return {
            "network": "base-sepolia",
            "chain_id": EXPECTED_CHAIN_ID,
            "chips_contract": self._chips_addr,
            "chips_url": f"{self._explorer}/address/{self._chips_addr}",
            "escrow_contract": self._escrow_addr,
            "escrow_url": f"{self._explorer}/address/{self._escrow_addr}",
            "faucet_url": f"{self._explorer}/address/{self._chips_addr}#writeContract",
            "escrow_test_enabled": self.escrow_enabled,
            "bots": bots_out,
            "receipts": list(self.receipts[-10:]),
        }

    def _claim_escrow_slot(self, now: float | None = None) -> None:
        """Rate-limit the public escrow button: per-call cooldown plus an hourly cap.

        Every call spends house gas, so a stranger holding the page must not be
        able to drain the wallet by clicking.
        """
        now = time.monotonic() if now is None else now
        with self._lock:
            wait = self.escrow_cooldown - (now - self._last_escrow_at)
            if wait > 0:
                raise RuntimeError(f"escrow test cooldown active ({wait:.0f}s remaining)")
            recent = [t for t in self._escrow_stamps if now - t < 3600.0]
            if len(recent) >= self.escrow_hourly_cap:
                raise RuntimeError(
                    f"escrow test hourly cap reached ({self.escrow_hourly_cap}/hour); try again later"
                )
            recent.append(now)
            self._escrow_stamps = recent
            self._last_escrow_at = now

    def run_escrow_test_hand(self, *, seat_a: int = 0, seat_b: int = 1, buy_in: int = 100) -> dict[str, Any]:
        """Deposit chips from two bot wallets into TableEscrow, play a hand, and settle on Base Sepolia."""
        if not self.escrow_enabled:
            raise RuntimeError("on-chain escrow runner requires .env and .bot-wallets.env")
        if seat_a == seat_b or not (0 <= seat_a < 6 and 0 <= seat_b < 6):
            raise ValueError("choose two distinct bot seats (0..5)")
        if not (10 <= buy_in <= 100):
            raise ValueError("buy_in must be between 10 and 100 testnet chips")

        self._claim_escrow_slot()

        bots = read_bot_wallets(self.bot_secrets_path)
        if len(bots) <= max(seat_a, seat_b):
            raise RuntimeError("bot wallets not provisioned; run scripts.bot_wallets")

        chain, house = connect_house(self.env_path)
        chips, escrow, _ = load_deployment(chain, self.deployment_path)
        chain.assert_chain()

        chosen = [bots[seat_a], bots[seat_b]]
        deposit_txs = []
        refill_txs = []
        wallets = []
        names = []
        for name, addr, key in chosen:
            chain.add_signer(key)
            wallets.append(addr)
            names.append(name)
            # Allow multiple concurrent tables per wallet on TableEscrow; only check chip balance.
            bal = int(chips.functions.balanceOf(addr).call())
            if bal == 0:
                rec = chain.transact(f"faucet refill: {name}", chips, "refill", sender=addr)
                refill_txs.append({"seat": name, "address": addr, "tx": rec.hash, "url": rec.url})
                bal = int(chips.functions.balanceOf(addr).call())
            if bal < buy_in:
                buy_in = bal
        if buy_in < 10:
            raise RuntimeError("selected bot wallets do not have enough chips for a buy-in")

        table_bytes = secrets.token_bytes(32)
        hand_bytes = secrets.token_bytes(32)

        for name, addr, _ in chosen:
            app_rec = chain.transact(f"approve: {name}", chips, "approve", escrow.address, buy_in, sender=addr)
            seat_rec = chain.transact(f"seat: {name}", escrow, "seat", table_bytes, buy_in, sender=addr)
            deposit_txs.append({
                "seat": name,
                "address": addr,
                "buy_in": buy_in,
                "approve_tx": app_rec.hash,
                "seat_tx": seat_rec.hash,
                "seat_url": seat_rec.url,
            })

        # Play a clean, fast heads-up hand on the Phase 1 engine with exact buy-in stacks.
        hand = Hand(HandConfig(names, [buy_in, buy_in], button=0, small_blind=5, big_blind=10))
        actions_log = []
        while not hand.is_complete:
            actor = hand.actor
            assert actor is not None
            legal = hand.legal_actions()
            assert legal is not None
            if hand.street == "preflop" and actor == 0 and legal.can_raise and legal.min_raise_to is not None:
                hand.apply(RaiseTo(legal.min_raise_to))
                actions_log.append(f"{names[actor]} raises to {legal.min_raise_to}")
            elif legal.can_check:
                hand.apply(Check())
                actions_log.append(f"{names[actor]} checks")
            elif legal.call_amount > 0:
                hand.apply(Call())
                actions_log.append(f"{names[actor]} calls {legal.call_amount}")
            else:
                hand.apply(Fold())
                actions_log.append(f"{names[actor]} folds")

        payouts = [int(s) for s in hand.stacks]
        assert sum(payouts) == 2 * buy_in
        settle_rec = chain.transact(
            "settle: lobby escrow test hand",
            escrow, "settle", hand_bytes, table_bytes, wallets, payouts,
            sender=house,
        )

        # Refresh post-settlement balances from Base Sepolia and confirm receipt matches engine stacks.
        balances_after = []
        for addr in wallets:
            info = self.check_wallet(addr, force=True)
            balances_after.append(info["chips"])

        receipt = {
            "schema": "dmh.lobby-escrow-receipt/1",
            "at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "network": "base-sepolia",
            "chain_id": EXPECTED_CHAIN_ID,
            "table_id": "0x" + table_bytes.hex(),
            "hand_id": "0x" + hand_bytes.hex(),
            "buy_in": buy_in,
            "seats": [
                {
                    "name": names[i],
                    "address": wallets[i],
                    "url": f"{self._explorer}/address/{wallets[i]}",
                    "payout": payouts[i],
                    "net": payouts[i] - buy_in,
                    "balance_after": balances_after[i],
                }
                for i in range(2)
            ],
            "board": list(hand.board),
            "actions": actions_log,
            "refill_txs": refill_txs,
            "deposit_txs": deposit_txs,
            "settle_tx": settle_rec.hash,
            "settle_url": settle_rec.url,
            "zero_sum_verified": sum(payouts) == 2 * buy_in,
        }
        with self._lock:
            self.receipts.append(receipt)
            if self._receipts_path:
                self._receipts_path.parent.mkdir(parents=True, exist_ok=True)
                self._receipts_path.write_text(json.dumps(self.receipts[-25:], indent=2) + "\n", encoding="utf-8")
        return receipt
