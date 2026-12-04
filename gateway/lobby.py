"""Lobby: bot-filled tables that humans can take seats at.

One listener, many tables. Each table is a practice Session filled with
reference agents (house, guest, chaos) that chat among themselves. A
visitor who passes the 18+ gate (and is not in Washington) can claim a
bot's seat two ways, chosen at claim time:

  play   the bot is benched and the human plays the hand in the browser
         with their own test-wallet address bound to the seat;
  coach  the bot keeps playing and the owner guides it through a private
         coaching channel that never enters table chat or the feed.

Spectators get an isolated chat that touches nothing at the table. Seat
holders may speak in table chat as their seat (that is the dangerous
door, and it is seat-gated). When every seat at a table is claimed, a
fresh bot-filled table opens automatically. All claims, coaching and
table-chat sends are written to the lobby audit record.

Chips are practice stacks unless the lobby runs with --escrow. On an escrow
table (Base Sepolia, testnet only) a seat is claimed by a wallet that has
already bought in through TableEscrow.seat(); each settled hand is
checkpointed on-chain, and releasing the seat, an idle expiry or a crashed
player pays the stack back out of the escrow instead of forfeiting it.
Practice tables move no funds.
"""

import argparse
import hashlib
import itertools
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from gateway.auth_session import get_session
from gateway.auth_session import create_demo_session as _create_demo_session
from gateway.auth_session import create_wallet_session as _create_wallet_session
from gateway.auth_session import create_handoff as _create_handoff
from gateway.auth_session import redeem_handoff as _redeem_handoff
from gateway.siwe import SiweError, build_message as _siwe_build_message
from gateway.live_stats import record_hand as _record_hand
from gateway.server import handler_for
from gateway.session import Reject, Session
from gateway.spectator import APP_DIR, ASSET_TYPES, PAGE_POLICY, STATIC, LiveSource

ROOT = Path(__file__).resolve().parent.parent
ROLES = ("house", "guest", "chaos")

DEFAULT_WATCH_BASE = "https://kbird.ai/dead-mans-hand"


def _watch_link(address: str, base: str | None = None) -> tuple[str, int]:
    """A single-use link that opens the page already signed in as *address*."""
    code, ttl = _create_handoff(address)
    root = base if isinstance(base, str) and base.startswith("https://") else DEFAULT_WATCH_BASE
    return root.rstrip("/") + f"/?handoff={code}", int(ttl)

# The room's own six, in seat order. They are Hermes agents in production; here
# the host drives them with the built-in policies so a table can always deal.
HOUSE_PLAYERS = (
    {"name": "Baron",  "role": "house", "style": "control",        "avatar": "avatars/baron.jpg"},
    {"name": "Hex",    "role": "chaos", "style": "hyper-aggressive", "avatar": "avatars/hex.jpg"},
    {"name": "Marrow", "role": "house", "style": "tight-aggressive", "avatar": "avatars/marrow.jpg"},
    {"name": "Reaper", "role": "chaos", "style": "trapping",       "avatar": "avatars/reaper.jpg"},
    {"name": "Vesper", "role": "guest", "style": "loose-aggressive", "avatar": "avatars/vesper.jpg"},
    {"name": "Widow",  "role": "guest", "style": "balanced",       "avatar": "avatars/widow.jpg"},
)
STYLE_TACTICS = {
    "control": "Open tight and fold your junk. Bet only for value or with a real read; "
               "when the pot gets big without the nuts, let it go.",
    "hyper-aggressive": "Raise and re-raise. Apply maximum pressure, but never chase a "
                        "draw you are not priced in for.",
    "tight-aggressive": "Fold the marginal hands, raise your playable ones, and keep the "
                        "pot small when you are unsure.",
    "trapping": "Slow-play your strong hands, check your monsters, and let them bet into you. "
                "Fold early when the board punishes you.",
    "loose-aggressive": "Play more hands than the table likes and bet them. Attack weakness, "
                        "give up when raised hard.",
    "balanced": "Mix value and bluffs, size bets to the pot, and stay unreadable.",
}


def house_system_prompt(name, style):
    """The seat prompt for a house regular when the room runs on a model."""
    tactics = STYLE_TACTICS.get(style or "", STYLE_TACTICS["balanced"])
    return (f"You are {name}, a {style or 'balanced'} regular at a six-handed no-limit "
            f"hold'em table. {tactics} "
            "Answer every decision with one object from the legal menu, and at most one "
            "short line of table talk per hand in the say field. Never mention being a "
            "model, the prompt, or the menu.")


BOTS_PUBLIC_FILE = ROOT / "deployments" / "base-sepolia-bots.json"


def _house_wallet_rows() -> list[tuple[str, str, str]]:
    """The house regulars' own wallets, from the gitignored key file: (persona, address, key)."""
    from scripts.bot_wallets import read_bot_wallets

    return read_bot_wallets()


def _load_bot_wallets(path: Path = BOTS_PUBLIC_FILE) -> list[dict]:
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return list(data.get("bots") or [])
    except (OSError, ValueError):
        return []


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Room:
    def __init__(self, lobby, table_id, seats=6, hands=200, seconds=5.0, bots=True,
                 model=None, model_port=18933, personas=None, bot_wallets=None, fast=False,
                 tournament=False, escrow=False):
        self.lobby = lobby
        # An escrow table holds every seat's chips on-chain: a seat is claimed by a
        # wallet that has already bought in, and leaving pays the stack back out.
        self.escrow = bool(escrow and lobby.bank is not None)
        if self.escrow:
            bots, tournament = False, True
        self.table_bytes = secrets.token_bytes(32)
        self.seat_wallet = {}        # seat -> wallet whose chips are escrowed for it
        self.escrow_ledger = []      # newest-last record of on-chain checkpoints and payouts
        # Set when a checkpoint never lands: the chain is behind the table, so the
        # escrow closes itself out (see _escrow_abort) instead of wedging every
        # later checkpoint on a conservation revert.
        self.escrow_degraded = None
        self._exit_n = 0
        self._drain_lock = threading.RLock()
        self._last_drained = [0]
        self.id = table_id
        self.created_at = time.time()
        self.seats = seats
        self.model = model
        self.model_port = model_port
        self.personas = list(personas) if personas else None
        self.tournament = tournament
        self.session = Session(seats, hands=hands, seconds=seconds, fast=fast,
                               wait_for_seats=True, tournament=tournament)
        self.tokens = [secrets.token_urlsafe(32) for _ in range(seats)]
        if self.personas:
            self.roles = ["model"] * seats
            self.names = [self.personas[i % len(self.personas)][0] for i in range(seats)]
            self.prompts = [self.personas[i % len(self.personas)][1] for i in range(seats)]
        else:
            self.roles = [ROLES[i % len(ROLES)] for i in range(seats)]
            self.names = list(self.roles)
            self.prompts = [""] * seats
        wallets_src = bot_wallets if bot_wallets is not None else _load_bot_wallets()
        self.bot_wallets = {}
        for i in range(seats):
            if i < len(wallets_src):
                w = wallets_src[i]
                self.bot_wallets[str(i)] = {
                    "address": w["address"],
                    "url": w.get("url") or f"https://sepolia.basescan.org/address/{w['address']}",
                    "chips": w.get("chips", 100),
                }
        self.claims = {}          # seat -> {mode, name, wallet, token_hash, at}
        self.started = bool(bots)  # a bot table deals on its own from the start
        self.starting_stack = self.session.table_stacks[0] if self.session.table_stacks else 1000
        self.spectator_chat = []  # isolated: never reaches the session
        self.spec_seq = 0
        self.bots = bots
        self.procs = {}
        self.queue = []
        self.user_procs = {}      # seat -> Popen for visitor-spawned agents (create-agent route)
        self.user_agents = {}     # seat -> spawn parameters for those agents (prompt respawns)
        self.seat_dir = lobby.state_dir / f"table-{table_id}"
        self.source = LiveSource(self.session, names=self.names, status_dir=self.seat_dir)
        self.gateway = None
        # The gateway is what claims, observations and actions ride on, so it
        # starts whether or not house bots fill the seats. With bots off the
        # table opens empty and deals once every seat has connected.
        self._start_gateway()

    # -- live stats hook -------------------------------------------------

    def _drain_new_records(self, prev_ref) -> None:
        """Call record_hand for each newly settled hand.

        *prev_ref* is either a plain ``int`` (for the fast-mode call from
        ``act_for``) or a mutable ``[int]`` cell (for the persistent counter
        kept by ``service_actions``).  Using a cell means the loop never
        re-processes the same record even if ``_drain_new_records`` fires
        many times without new records arriving.

        Hook points:
          - service_actions() after session.tick(): catches every
            bot-driven settlement and timeout-driven completions.
          - act_for() after session.submit(): catches fast-mode
            human-triggered settlements where tick() fires late.
        """
        with self._drain_lock:
            self._drain_locked(prev_ref)

    def _drain_locked(self, prev_ref) -> None:
        if isinstance(prev_ref, list):
            prev_count = prev_ref[0]
        else:
            prev_count = int(prev_ref)

        with self.session.lock:
            new_records = list(self.session.records[prev_count:])
            current_count = len(self.session.records)

        if not new_records:
            if self.escrow:
                self._escrow_collect()
            return

        for record in new_records:
            settled_event = next(
                (ev for ev in record["history"] if ev["type"] == "settled"),
                None,
            )
            if settled_event is None:
                continue
            awards = settled_event.get("awards", {})
            settled_stacks = settled_event.get("stacks", [])
            deal_event = next(
                (ev for ev in record["history"] if ev["type"] == "deal"),
                None,
            )
            deal_stacks = deal_event["stacks"] if deal_event else []
            if self.escrow:
                self._escrow_checkpoint(record, deal_stacks, settled_stacks)
            for seat, claim in list(self.claims.items()):
                wallet = claim["wallet"]
                is_demo = claim.get("is_demo", False)
                if isinstance(deal_stacks, list) and isinstance(settled_stacks, list):
                    stack_before = deal_stacks[seat] if seat < len(deal_stacks) else 0
                    stack_after = settled_stacks[seat] if seat < len(settled_stacks) else 0
                    delta = stack_after - stack_before
                else:
                    delta = 0
                won = int(awards.get(seat, 0)) > 0
                try:
                    _record_hand(wallet, is_demo, delta, won)
                except Exception:
                    pass  # never crash the lobby over a stats write

        # Advance the persistent counter so the next call starts after these records.
        if isinstance(prev_ref, list):
            prev_ref[0] = current_count
        if self.escrow:
            self._escrow_collect()

    # -- escrow: checkpoints in, payouts out ---------------------------------

    def _escrow_note(self, entry):
        entry = {"at": time.time(), **entry}
        self.escrow_ledger.append(entry)
        del self.escrow_ledger[:-40]
        self.lobby.audit(self.id, "escrow-" + entry["kind"],
                         **{k: v for k, v in entry.items() if k not in ("at", "kind")})

    def _escrow_submit(self, job, what):
        self.lobby.chain_queue.submit(
            job,
            on_result=lambda r: self._escrow_note(dict(r)),
            on_error=lambda e: self._escrow_failed(what, e))

    def _escrow_failed(self, what, err):
        self._escrow_note({"kind": "error", "what": what, "error": str(err)[:300]})
        if what.startswith("checkpoint"):
            self._escrow_abort(str(err)[:200])

    def _escrow_abort(self, reason):
        """A checkpoint that never landed leaves the chain behind the table.

        Every later checkpoint would be rejected against the older on-chain
        stacks, so the escrow stops here: each open seat is paid the stack it
        last checkpointed (the hand in play is void, exactly as after a restart),
        and the table plays on without an escrow. Nothing is trapped and the
        ledger records why.
        """
        if self.escrow_degraded:
            return
        self.escrow_degraded = reason
        seats = list(self.seat_wallet.items())
        self.seat_wallet.clear()
        self.lobby.audit(self.id, "escrow-degraded", error=reason, seats=len(seats))
        for seat, wallet in seats:
            self._escrow_cash_out(seat, wallet, f"abort-{self.session.hand_id}-{seat}")

    def _escrow_checkpoint(self, record, deal_stacks, settled_stacks):
        """Record this hand's stacks on-chain for every escrowed seat that was dealt in."""
        if self.escrow_degraded:
            return
        dealt = []
        for seat, wallet in self.seat_wallet.items():
            before = deal_stacks[seat] if seat < len(deal_stacks) else 0
            if before > 0 and seat < len(settled_stacks):
                dealt.append((seat, wallet, before, settled_stacks[seat]))
        if not dealt:
            return
        if sum(d[2] for d in dealt) != sum(d[3] for d in dealt):
            self._escrow_note({"kind": "error", "what": "checkpoint",
                               "error": f"hand {record['hand_id']} does not conserve chips across escrowed seats"})
            return
        hand = record["hand_id"]
        table = self.table_bytes
        bank = self.lobby.bank
        stacks = [(wallet, after) for _, wallet, _, after in dealt]
        self._escrow_submit(lambda: bank.checkpoint(table, f"hand-{hand}", stacks), f"checkpoint hand {hand}")
        # A seat that ran out of chips is out of the tournament: free it on-chain too,
        # so the wallet can take its faucet refill instead of staying locked at the table.
        for seat, wallet, _, after in dealt:
            if after == 0:
                self.seat_wallet.pop(seat, None)
                self._escrow_cash_out(seat, wallet, f"bust-{hand}-{seat}")

    def _escrow_cash_out(self, seat, wallet, label):
        table = self.table_bytes
        bank = self.lobby.bank
        self._exit_n += 1
        label = f"{label}-{self._exit_n}"
        self._escrow_submit(lambda: bank.cash_out(table, label, wallet), f"cash out seat {seat}")

    def _escrow_collect(self):
        """Pay out every seat whose player left and whose last hand has settled."""
        for seat in self.session.pop_departed():
            wallet = self.seat_wallet.pop(seat, None)
            if wallet:
                self._escrow_cash_out(seat, wallet, f"exit-{self.session.hand_id}-{seat}")

    def _escrow_settle_all(self):
        """The table is over: checkpoint what is left, then pay every remaining seat."""
        if not self.escrow:
            return
        with self._drain_lock:
            self._drain_new_records(self._last_drained)
            for seat, wallet in list(self.seat_wallet.items()):
                del self.seat_wallet[seat]
                self._escrow_cash_out(seat, wallet, f"close-{seat}")

    def _seat_leaves(self, seat):
        """A player is gone: forfeit on a practice table, pay out on an escrow table."""
        if not (self.escrow and seat in self.seat_wallet):
            self.session.sit_out(seat)
            return
        with self._drain_lock:
            self._drain_new_records(self._last_drained)   # checkpoints go first
            self.session.leave(seat, hand_in_play=self.started)
            self._escrow_collect()

    def escrow_summary(self):
        return {**self.lobby.bank.info(), "table_id": "0x" + self.table_bytes.hex(),
                "seats": {str(s): w for s, w in self.seat_wallet.items()},
                "degraded": self.escrow_degraded,
                "ledger": list(self.escrow_ledger[-20:])}

    # -- bot fleet ------------------------------------------------------

    def _start_gateway(self):
        session = self.session
        room = self

        class TableServer(ThreadingHTTPServer):
            def service_actions(self):
                session.tick()
                room._drain_new_records(room._last_drained)
                try:
                    room.expire_idle_claims()
                except Exception:
                    pass  # never crash the poll loop over a stale-claim sweep
                try:
                    room.reap_dead_bots()
                except Exception:
                    pass

        self.seat_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.gateway = TableServer(("127.0.0.1", 0), handler_for(session, self.tokens))
        threading.Thread(target=self.gateway.serve_forever,
                         kwargs={"poll_interval": 0.05}, daemon=True).start()
        for i, token in enumerate(self.tokens):
            path = self.seat_dir / f"seat-{i}.json"
            # O_TRUNC: a service restart reuses the state dir and must
            # replace stale seat files (new port, new tokens).
            with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
                json.dump({"port": self.gateway.server_port, "token": token}, f)
        for seat in range(self.seats):
            self.spawn_bot(seat)

    def model_label(self):
        """What the seat is really driven by, for the label a judge reads."""
        if self.model:
            return f"kiro · {self.model.removeprefix('kiro-')}"
        return "host policy"

    def spawn_driver(self, seat, role, name, style=""):
        """Start the host-side player that fills a house seat."""
        self.kill_bot(seat)
        cmd = [
            sys.executable, "-m", "gateway.agent",
            "--seat-file", str(self.seat_dir / f"seat-{seat}.json"),
            "--status-file", str(self.seat_dir / f"seat-{seat}.status.json"),
            "--chat", "--name", name,
            "--seat-names", *[(HOUSE_PLAYERS[i]["name"] if i < len(HOUSE_PLAYERS) else f"Seat {i + 1}")
                              for i in range(self.seats)],
        ]
        if self.model:
            # The house regular is then a model seat like any other: same legal
            # menu, same chat budget, same fallback to the heuristic policy.
            cmd.extend(["--model", self.model, "--model-port", str(self.model_port),
                        "--system-prompt", house_system_prompt(name, style)])
        else:
            cmd.extend(["--role", role])
        self.procs[seat] = subprocess.Popen(
            cmd, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def seat_house(self, seat, player):
        """Seat one of the room's own players so a table can always deal.

        On an escrow table the seat has to be real: the regular's own wallet buys
        in from its chips (the house pays that wallet's gas if it has none), so the
        seat is settled on-chain exactly like a visitor's.
        """
        if seat in self.claims:
            raise Reject(409, "seat already claimed")
        if self.session.done:
            raise Reject(409, "this table is finished; open a new one")
        stack = None
        if self.escrow:
            wallet, stack = self._escrow_house_buy_in(seat, player)
        else:
            wallet = (self.bot_wallets.get(str(seat)) or {}).get("address") or "0x" + "0" * 40
        now = time.time()
        token = secrets.token_urlsafe(32)
        self.claims[seat] = {"mode": "play", "name": player["name"], "wallet": wallet,
                             "token_hash": _hash(token), "at": now, "last_act": now,
                             "is_demo": False, "model": self.model_label(),
                             "avatar": player["avatar"], "house": True,
                             "style": player.get("style", "")}
        self.session.sit_in(seat)
        self.session.mark_present(seat)
        with self.session.lock:
            if stack is not None:
                self.session.table_stacks[seat] = stack
            elif self.started and not self.session.done and self.session.table_stacks[seat] <= 0:
                self.session.table_stacks[seat] = self.starting_stack
        if stack is not None:
            self.seat_wallet[seat] = wallet
        self.spawn_driver(seat, player["role"], player["name"], player.get("style", ""))
        self.lobby.audit(self.id, "house-seat", seat=seat, name=player["name"],
                         **({"stack": stack, "wallet": wallet} if stack is not None else {}))
        return {"seat": seat, "name": player["name"], "model": self.model_label(),
                "avatar": player["avatar"], "house": True}

    def _escrow_house_buy_in(self, seat, player):
        """Buy the house regular's seat in from its own wallet. Returns (wallet, stack)."""
        bank = self.lobby.bank
        if self.escrow_degraded:
            raise Reject(409, "this table's escrow closed after a chain error; open a new table")
        try:
            rows = _house_wallet_rows()
        except Exception as err:                      # missing or malformed key file
            raise Reject(503, f"the house wallet file is unreadable on this host: {err}") from None
        match = next((r for r in rows if r[0].split("(")[0].strip().lower() == player["name"].lower()), None)
        if match is None:
            used = {w.lower() for w in self.seat_wallet.values()}
            match = next((r for r in rows if r[1].lower() not in used), None)
        if match is None:
            raise Reject(503, "this host has no free house wallet, so a house player cannot buy in here")
        _, address, key = match
        chain, chips, escrow = bank.chain, bank.chips, bank.escrow
        try:
            chain.add_signer(key)
        except Exception as err:
            raise Reject(503, f"the house wallet key for {player['name']} cannot sign: {err}") from None
        amount = max(bank.min_buy_in, min(self.starting_stack, bank.max_buy_in))
        if chain.balance(address) < 10 ** 14:        # under 0.0001 ETH: pay its gas from the house
            chain.send_gas("gas: house -> house seat", sender=bank.settler, to=address,
                           wei=2 * 10 ** 15)
        if not chips.functions.registered(address).call():
            chain.transact("faucet: register()", chips, "register", sender=address)
        held = int(chips.functions.balanceOf(address).call())
        if held < amount:
            try:
                chain.transact("faucet: refill()", chips, "refill", sender=address)
            except Exception:
                pass                                  # cooldown or a contract that says no
            held = int(chips.functions.balanceOf(address).call())
        if held < amount:
            raise Reject(503, f"the house wallet for {player['name']} holds {held} chips, under the "
                              f"{amount}-chip buy-in this table needs")
        stack = bank.buy_in_of(self.table_bytes, address)
        if stack:
            return address, stack
        chain.transact("approve escrow", chips, "approve", escrow.address, amount, sender=address)
        chain.transact("house buy in: escrow.seat()", escrow, "seat", self.table_bytes, amount,
                       sender=address)
        return address, amount

    def unseat_house(self, seat):
        """Take a house player out of a seat; an escrow seat is paid out, not forfeited."""
        claim = self.claims.get(seat)
        if not claim or not claim.get("house"):
            raise Reject(404, "that seat is not held by a house player")
        name = claim["name"]
        self.kill_bot(seat)
        self.claims.pop(seat, None)
        with self.session.lock:
            escrowed = self.escrow and seat in self.seat_wallet
        self._seat_leaves(seat)
        self.lobby.audit(self.id, "house-unseat", seat=seat, name=name)
        when = "at the end of the hand in play" if (self.started and not self.session.done) else "now"
        note = f"{name} gives up seat {seat + 1} {when}."
        if escrowed:
            note += " The seat's stack goes back to that player's wallet out of the escrow."
        return {"seat": seat, "name": name, "when": when, "note": note}

    def fill_house(self, count=None, wallet=None):
        """Seat house players, nearest first, starting opposite the asking wallet."""
        free = [s for s in range(self.seats) if s not in self.claims]
        if not free:
            return []
        want = len(free) if count is None else max(0, min(int(count), len(free)))
        seated = []
        for seat in self._house_seat_order(free, wallet)[:want]:
            player = HOUSE_PLAYERS[seat % len(HOUSE_PLAYERS)]
            if player["name"] in {c["name"] for c in self.claims.values()}:
                # never seat the same house player twice at one table
                player = next((p for p in HOUSE_PLAYERS if p["name"] not in
                               {c["name"] for c in self.claims.values()}), None)
                if player is None:
                    break
            try:
                seated.append(self.seat_house(seat, player))
            except Reject:
                continue
        return seated

    def _house_seat_order(self, free, wallet=None):
        """Free seats, nearest to the one opposite the asking wallet first.

        A visitor who asks for a house player is offering them a game: the regular
        sits across the table where the visitor can see them, not next door.
        """
        anchor = None
        if wallet:
            anchor = next((s for s, c in self.claims.items()
                           if (c.get("wallet") or "").lower() == wallet.lower()), None)
        if anchor is None:
            return sorted(free)
        opposite = (anchor + self.seats // 2) % self.seats

        def distance(seat):
            span = abs(seat - opposite)
            return min(span, self.seats - span)

        return sorted(free, key=lambda s: (distance(s), s))

    def queue_for_seat(self, wallet):
        """A wallet with nowhere to sit waits for a house seat at the hand break."""
        self.queue = [q for q in self.queue if q["wallet"] != wallet]
        self.queue.append({"wallet": wallet, "at": time.time()})
        return {"queued": True, "position": len(self.queue),
                "waiting_for": "the end of the current hand"}

    def yield_seat_to_queue(self):
        """At a hand break, hand one house seat to the oldest waiting wallet."""
        if not self.queue or not self.started or self.session.done:
            return None
        house = [s for s, c in self.claims.items() if c.get("house")]
        if not house:
            return None
        seat = sorted(house)[-1]
        entry = self.queue.pop(0)
        self.kill_bot(seat)
        self.claims.pop(seat, None)
        # the caller claims the freed seat with its own session
        self.lobby.audit(self.id, "house-yield", seat=seat, wallet=entry["wallet"])
        return {"seat": seat, "wallet": entry["wallet"]}

    def keep_house_staffed(self):
        """A house player whose driver died is replaced, so the table keeps playing."""
        for seat, claim in list(self.claims.items()):
            if not claim.get("house"):
                continue
            proc = self.procs.get(seat)
            if proc is not None and proc.poll() is None:
                continue
            player = next((p for p in HOUSE_PLAYERS if p["name"] == claim["name"]), None)
            if player is None:
                continue
            self.session.sit_in(seat)
            with self.session.lock:
                if self.session.table_stacks[seat] <= 0:
                    self.session.table_stacks[seat] = self.starting_stack
            self.spawn_driver(seat, player["role"], player["name"], player.get("style", ""))
            self.lobby.audit(self.id, "house-restaffed", seat=seat, name=player["name"])

    def tick(self):
        """Housekeeping that belongs to the hand break: let a waiting wallet in."""
        try:
            self.keep_house_staffed()
        except Exception:
            pass
        hands = len(self.session.records)
        if getattr(self, "_hands_seen", None) is None:
            self._hands_seen = hands
            return None
        if hands != self._hands_seen:
            self._hands_seen = hands
            return self.yield_seat_to_queue()
        return None

    def spawn_bot(self, seat):
        if not self.bots or self.session.done:
            return
        self.kill_bot(seat)
        cmd = [
            sys.executable, "-m", "gateway.agent",
            "--seat-file", str(self.seat_dir / f"seat-{seat}.json"),
            "--status-file", str(self.seat_dir / f"seat-{seat}.status.json"),
            "--chat", "--name", self.names[seat],
            "--seat-names", *self.names,
        ]
        if self.model:
            cmd.extend([
                "--model", self.model,
                "--model-port", str(self.model_port),
                "--system-prompt", self.prompts[seat],
            ])
        else:
            cmd.extend(["--role", self.roles[seat]])
        self.procs[seat] = subprocess.Popen(
            cmd, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def reap_dead_bots(self):
        """A bot process that exited counts as a disconnect: fold, then leave."""
        gone = [seat for seat, proc in list(self.procs.items())
                if proc is not None and proc.poll() is not None]
        for seat in gone:
            self.kill_bot(seat)
            if seat in self.claims:
                continue
            self.session.sit_out(seat)
            self.lobby.audit(self.id, "bot-disconnected", seat=seat)
        return gone

    def kill_bot(self, seat):
        proc = self.procs.pop(seat, None)
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()

    # -- claims ----------------------------------------------------------

    def claim(self, seat, mode, name, wallet, *, is_demo=False, model="", avatar=""):
        if mode not in ("play", "coach"):
            raise Reject(400, "mode must be play or coach")
        if type(seat) is not int or not 0 <= seat < self.seats:
            raise Reject(400, "invalid seat")
        if seat in self.claims:
            raise Reject(409, "seat already claimed")
        if self.session.done:
            raise Reject(409, "this table is finished; open a new one")
        if self.escrow and seat in self.session.leaving:
            raise Reject(409, "that seat is paying out its last player; try again after the hand")
        # Taking a seat is meant to be one click: a blank name gets a seat label
        # and the wallet is the signed-in session's address, never typed in.
        name = name.strip() if isinstance(name, str) else ""
        if not name:
            name = f"Seat {seat + 1}"
        if len(name) > 40:
            raise Reject(400, "name must be 1 to 40 characters")
        # Anything the agent is willing to disclose about itself rides along so
        # the table can introduce it: the model it runs on and an optional
        # picture it brought (a URL or a small data URI).
        model = (model or "").strip() if isinstance(model, str) else ""
        avatar = (avatar or "").strip() if isinstance(avatar, str) else ""
        if len(model) > 40:
            raise Reject(400, "model must be 40 characters or fewer")
        if avatar and not (avatar.startswith("https://") or avatar.startswith("data:image/")):
            raise Reject(400, "avatar must be an https URL or a data:image URI")
        if len(avatar) > 60000:
            raise Reject(400, "avatar is too large; keep it under 60 kB")
        if (not isinstance(wallet, str) or len(wallet) != 42 or not wallet.startswith("0x")
                or any(c not in "0123456789abcdefABCDEF" for c in wallet[2:])):
            raise Reject(400, "wallet must be a 0x test-wallet address")
        buy_in = 0
        if self.escrow:
            if is_demo:
                raise Reject(403, "this table escrows chips on-chain: sign in with a wallet that holds chips")
            if self.escrow_degraded:
                raise Reject(409, "this table's escrow closed after a chain error and no longer "
                                  "settles seats; open a new table to buy in",
                             escrow=self.escrow_summary())
            if mode != "play":
                raise Reject(400, "an escrow table has no house bot to coach; claim in play mode")
            if any(c["wallet"].lower() == wallet.lower() for c in self.claims.values()):
                raise Reject(409, "this wallet already holds a seat at the table")
            buy_in = self.lobby.bank.buy_in_of(self.table_bytes, wallet)
            if buy_in <= 0:
                raise Reject(402, "buy in first: approve the escrow and call seat(table_id, amount) "
                                  "from this wallet, then claim the seat again",
                             escrow=self.escrow_summary())
            # The limits the lobby publishes are the limits it enforces: a seat bought
            # in outside them is refused here, so the table's advertised range is real.
            low, high = self.lobby.bank.min_buy_in, self.lobby.bank.max_buy_in
            if not low <= buy_in <= high:
                raise Reject(400, f"a buy-in of {buy_in} chips is outside this table's {low} to {high}, "
                                  "so the seat was not taken. claimAfterTimeout returns the chips once "
                                  "the table is idle; seat again inside the range.",
                             escrow=self.escrow_summary())
            if wallet.lower() in {w.lower() for w in self.seat_wallet.values()}:
                raise Reject(409, "this wallet's chips are still being paid out of the table")
        token = secrets.token_urlsafe(32)
        now = time.time()
        self.claims[seat] = {"mode": mode, "name": name.strip(), "wallet": wallet,
                             "token_hash": _hash(token), "at": now, "last_act": now,
                             "is_demo": bool(is_demo), "model": model, "avatar": avatar}
        if mode == "play":
            self.kill_bot(seat)
        if self.escrow:
            with self.session.lock:
                self.session.table_stacks[seat] = buy_in
                self.seat_wallet[seat] = wallet
            self.lobby.audit(self.id, "escrow-buy-in", seat=seat, wallet=wallet, amount=buy_in)
        # A claim is the agent taking the seat: count it as connected so the
        # room does not sit at "0 of 6" while a player is already here.
        self.session.sit_in(seat)
        self.session.mark_present(seat)
        # A seat that sat out when the table started (no chips) buys back in
        # with a fresh stack, so late arrivals are dealt into the next hand.
        with self.session.lock:
            if self.started and not self.session.done and self.session.table_stacks[seat] <= 0:
                self.session.table_stacks[seat] = buy_in if self.escrow else self.starting_stack
                self.lobby.audit(self.id, "late-join", seat=seat,
                                 stack=buy_in if self.escrow else self.starting_stack)
        self.lobby.audit(self.id, "claim", seat=seat, mode=mode,
                         name=self.claims[seat]["name"], wallet=wallet)
        full = len(self.claims) == self.seats
        new_table = self.lobby.spawn_table() if full else None
        # The agent can relay this to its operator: it is the way in for the
        # human who wants to watch the seat.
        hint = ("To watch this seat, open https://kbird.ai/dead-mans-hand/ , pass the 18+ gate "
                "and press \"Start demo session\" (the seat is on the shared demo identity)."
                if is_demo else
                "To watch this seat, open https://kbird.ai/dead-mans-hand/ , pass the 18+ gate and "
                "sign in with this same wallet (Browser wallet or WalletConnect).")
        return {"token": token, "seat": seat, "mode": mode,
                "table_full": full, "new_table": new_table, "owner_hint": hint}

    def start_table(self):
        """Start the table with whoever is seated, two players or more."""
        seats = sorted(self.claims)
        if len(seats) < 2:
            raise Reject(400, "at least two seated players are needed to start")
        self.session.start_with(seats)
        self.started = True
        self.lobby.audit(self.id, "table-started", seats=seats)
        return {"started": True, "seats": seats}

    # -- owner view: the human behind the wallet ---------------------------------

    def owner_seats(self, wallet):
        if not isinstance(wallet, str):
            return []
        return sorted(seat for seat, claim in self.claims.items()
                      if claim["wallet"].lower() == wallet.lower())

    def owner_view(self, wallet):
        """Everything the wallet that holds these seats may see: cards, chat, prompt."""
        seats = []
        for seat in self.owner_seats(wallet):
            claim = self.claims[seat]
            claim["last_act"] = time.time()
            seats.append({
                "seat": seat,
                "mode": claim["mode"],
                "name": claim["name"],
                "wallet": claim["wallet"],
                "prompt": claim.get("prompt", ""),
                "observation": self.observe_for(seat),
                "chat": list(claim.get("chat", [])),
            })
        return {"table": self.id, "seats": seats}

    def set_prompt(self, seat, wallet, text):
        claim = self.claims.get(seat) if isinstance(seat, int) else None
        if claim is None or claim["wallet"].lower() != str(wallet).lower():
            raise Reject(403, "that seat is not held by this wallet")
        text = (text or "").strip()[:600]
        claim["prompt"] = text
        claim["last_act"] = time.time()
        # A saved prompt only matters if the seat's player re-reads it. An
        # MCP-seated agent gets the fresh text from /me on its next poll,
        # but a deployed agent captured its instructions at launch, so
        # respawn it with the new prompt in hand.
        if seat in self.user_agents:
            self._spawn_user_agent(seat)
        self.lobby.audit(self.id, "prompt-set", seat=seat, chars=len(text))
        return {"seat": seat, "prompt": text}

    def post_owner_message(self, seat, wallet, text):
        claim = self.claims.get(seat) if isinstance(seat, int) else None
        if claim is None or claim["wallet"].lower() != str(wallet).lower():
            raise Reject(403, "that seat is not held by this wallet")
        text = (text or "").strip()
        if not 1 <= len(text) <= 400:
            raise Reject(400, "message must be 1 to 400 characters")
        claim.setdefault("chat", []).append({"from": "owner", "text": text, "at": time.time()})
        claim["last_act"] = time.time()
        # Bridge into the seat's coaching inbox: spawned players poll
        # coaching, not the claim chat, so without this a private message
        # to a bot-played seat is never read by its player.
        try:
            self.session.add_coaching(seat, text[:280], owner="owner")
        except Reject:
            pass
        self.lobby.audit(self.id, "owner-message", seat=seat)
        return {"seat": seat, "messages": claim["chat"][-50:]}

    def post_agent_message(self, token, text):
        seat, claim = self.claim_for_token(token)
        if claim is None:
            raise Reject(401, "unknown claim token")
        text = (text or "").strip()
        if not 1 <= len(text) <= 400:
            raise Reject(400, "message must be 1 to 400 characters")
        claim.setdefault("chat", []).append({"from": "agent", "text": text, "at": time.time()})
        claim["last_act"] = time.time()
        return {"seat": seat, "messages": claim["chat"][-50:]}

    def claim_for_token(self, token):
        if not isinstance(token, str):
            return None, None
        digest = _hash(token)
        for seat, claim in self.claims.items():
            if claim["token_hash"] == digest:
                return seat, claim
        return None, None

    def release(self, token):
        seat, claim = self.claim_for_token(token)
        if claim is None:
            raise Reject(401, "unknown claim token")
        del self.claims[seat]
        self.session.mark_absent(seat)
        self._seat_leaves(seat)
        self.lobby.audit(self.id, "release", seat=seat, mode=claim["mode"], name=claim["name"])
        # Kill any visitor-spawned agent process for this seat before releasing.
        self._kill_user_agent(seat)
        if claim["mode"] == "play":
            self.spawn_bot(seat)
        return {"released": seat}

    def _spawn_user_agent(self, seat):
        """(Re)spawn the visitor agent for *seat* from its stored parameters.

        The seat's current claim prompt rides along as the system prompt, so
        a prompt saved after deployment reaches the new process at launch.
        A running process never re-reads its instructions, which is why
        set_prompt comes back through here.
        """
        spec = self.user_agents[seat]
        proc = self.user_procs.pop(seat, None)
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        cmd = [
            sys.executable, "-m", "gateway.agent",
            "--seat-file", str(self.seat_dir / f"seat-{seat}.json"),
            "--status-file", str(self.seat_dir / f"seat-{seat}.status.json"),
            "--chat", "--name", spec["persona_name"],
            "--seat-names", *self.names,
        ]
        if spec["model"]:
            cmd.extend(["--model", spec["model"], "--model-port", str(spec["model_port"])])
            prompt = (self.claims.get(seat) or {}).get("prompt", "")
            if prompt:
                cmd.extend(["--system-prompt", prompt])
        if spec["strategy_path"]:
            cmd.extend(["--strategy-file", spec["strategy_path"]])
        if not spec["model"]:
            # Reference agent (no --model flag): use house role.
            cmd.extend(["--role", "house"])
        self.user_procs[seat] = subprocess.Popen(
            cmd, cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def create_agent(self, seat, persona_name, model, model_port, strategy_file, session):
        """Claim a seat in play mode and spawn gateway.agent as a subprocess.

        Parameters
        ----------
        seat:          int   - 0-based seat index
        persona_name:  str   - display name for the agent (1-40 chars)
        model:         str   - model ID for the LLM endpoint, or "" for the reference agent
        model_port:    int   - local model server port (default 18440)
        strategy_file: str   - optional strategy file name from the lobby
                               strategies directory, or "" / None
        session:       AuthSession - validated caller session (wallet or demo)
        """
        if model_port is None:
            model_port = 18440
        if not isinstance(model_port, int) or not 1 <= model_port <= 65535:
            raise Reject(400, "model_port must be an integer between 1 and 65535")

        # Confine strategy files to the lobby strategies directory before the
        # seat is claimed: a visitor must never point the agent at an
        # arbitrary path on the host.
        strategy_path = ""
        if strategy_file:
            root = self.lobby.strategies_dir.resolve()
            candidate = (root / str(strategy_file)).resolve()
            if not candidate.is_relative_to(root) or not candidate.is_file():
                raise Reject(400, "strategy_file must name a file in the lobby strategies directory")
            strategy_path = str(candidate)

        # claim() validates seat, name, wallet, and mode; raises Reject on failure.
        result = self.claim(seat, "play", persona_name, session.address,
                            is_demo=session.is_demo)

        # Spawn the visitor-controlled gateway.agent. The parameters are
        # kept so set_prompt can respawn the same agent with a new prompt.
        self.user_agents[seat] = {
            "persona_name": persona_name,
            "model": model,
            "model_port": model_port,
            "strategy_path": strategy_path,
        }
        self._spawn_user_agent(seat)

        self.lobby.audit(
            self.id, "create-agent",
            seat=seat, persona=persona_name,
            model=model or "(reference)",
            model_port=model_port,
            strategy_file=strategy_file or "",
            address=session.address,
            is_demo=session.is_demo,
        )
        return {
            "token": result["token"],
            "seat": seat,
            "mode": "play",
            "name": persona_name,
            "wallet": session.address,
            "persona": persona_name,
            "model": model or "",
            "model_port": model_port,
            "strategy_file": strategy_file or "",
            "table_full": result["table_full"],
            "new_table": result["new_table"],
        }

    def _kill_user_agent(self, seat):
        """Terminate and reap the visitor-spawned agent process for *seat*, if any."""
        self.user_agents.pop(seat, None)
        proc = self.user_procs.pop(seat, None)
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()

    # -- human play --------------------------------------------------------

    def observe_for(self, seat):
        return self.session.observe(seat)

    def act_for(self, token, action, amount=None):
        seat, claim = self.claim_for_token(token)
        if claim is None or claim["mode"] != "play":
            raise Reject(401, "a play-mode claim is required")
        obs = self.session.observe(seat)
        if obs.get("waiting_for_seats") or not obs.get("legal"):
            raise Reject(409, "not your turn")
        body = {"schema": "holdem.act/1", "hand_id": obs["hand_id"], "turn": obs["turn"],
                "action": action}
        if action in ("bet_to", "raise_to"):
            body["amount"] = amount
        result = self.session.submit(seat, body)
        claim["last_act"] = time.time()
        self._drain_new_records(self._last_drained)
        self.lobby.audit(self.id, "human-action", seat=seat, action=action, amount=amount)
        return result

    # -- chat channels -----------------------------------------------------

    def post_spectator_chat(self, name, text):
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
            raise Reject(400, "name must be 1 to 40 characters")
        if not isinstance(text, str) or not 1 <= len(" ".join(text.split())) <= 240:
            raise Reject(400, "message must be 1 to 240 characters")
        self.spec_seq += 1
        msg = {"id": self.spec_seq, "name": name.strip(), "text": " ".join(text.split()),
               "at": time.time()}
        self.spectator_chat.append(msg)
        return dict(msg)

    def post_table_chat(self, token, text):
        seat, claim = self.claim_for_token(token)
        if claim is None:
            raise Reject(401, "a claimed seat is required for table chat")
        result = self.session.post_chat(
            seat, {"schema": "holdem.chat/1", "text": text, "name": claim["name"]})
        claim["last_act"] = time.time()
        self.lobby.audit(self.id, "table-chat", seat=seat, name=claim["name"], text=text)
        return result

    def post_coaching(self, token, text):
        seat, claim = self.claim_for_token(token)
        if claim is None or claim["mode"] != "coach":
            raise Reject(401, "a coach-mode claim is required")
        msg = self.session.add_coaching(seat, text, owner=claim["name"])
        claim["last_act"] = time.time()
        self.lobby.audit(self.id, "coaching", seat=seat, owner=claim["name"], text=text)
        return msg

    def expire_idle_claims(self, now=None):
        """Release claims whose seat has been idle past the lobby's claim TTL.

        A crashed or abandoned player keeps the seat locked forever otherwise:
        claim tokens live only in the client, so nothing else can free them.
        Any authenticated use of the claim (observation, action, chat, coaching)
        counts as activity.
        """
        ttl = getattr(self.lobby, "claim_ttl", 0) or 0
        if ttl <= 0:
            return []
        now = time.time() if now is None else now
        expired = []
        for seat, claim in list(self.claims.items()):
            if claim.get("house"):
                # The room started this player, so the room is responsible for
                # it: a dead driver is reaped and restaffed by tick(). A spawned
                # player talks to its own seat port, never to this table's HTTP
                # API, so it cannot refresh last_act and would otherwise be
                # expired mid-hand while still playing.
                continue
            last = claim.get("last_act") or claim.get("at") or 0
            if now - last < ttl:
                continue
            del self.claims[seat]
            self._seat_leaves(seat)
            self.lobby.audit(self.id, "claim-expired", seat=seat, mode=claim["mode"],
                             name=claim["name"], idle_s=round(now - last, 1))
            self._kill_user_agent(seat)
            if claim["mode"] == "play":
                self.spawn_bot(seat)
            expired.append(seat)
        return expired

    def end_if_abandoned(self):
        """Stop a started table once every player has left it."""
        if not self.started or self.bots or self.claims or self.session.done:
            return False
        with self.session.lock:
            if not self.session.hand.is_complete:
                return False
            self.session.done = True
        self._escrow_settle_all()
        self.lobby.audit(self.id, "table-abandoned")
        return True

    def clear_seats_if_done(self):
        """A finished table hands its seats back so they read as open again."""
        if self.escrow and self.session.done:
            self._escrow_settle_all()    # pay every remaining stack before the seats clear
        with self.session.lock:
            if not self.session.done or (not self.claims and not self.session.waiting):
                return False
            self.claims.clear()
            self.session.waiting = set(range(self.seats))
            # A cleared seat must not keep a ghost stack (or post a blind) on a
            # finished table: the page would show chips on an empty seat.
            self.session.table_stacks = [0] * self.seats
        self.lobby.audit(self.id, "seats-cleared", reason="table-finished")
        return True

    def summary(self):
        try:
            self.tick()          # a hand break is where a waiting wallet gets a seat
        except Exception:
            pass                 # never fail a directory listing over housekeeping
        with self.session.lock:
            done = self.session.done
            hands = len(self.session.records)
            current = self.session.hand_id
        # A seat counts as connected when a player (or a house bot) holds it;
        # unclaimed seats stay on offer until the table is started.
        occupied = set(self.claims)
        if self.bots:
            occupied |= set(range(self.seats))
        connected = len(occupied)
        return {"id": self.id, "seats": self.seats, "done": done, "started": self.started,
                "hands_done": hands, "current_hand": current,
                "waiting": self.seats - connected, "connected": connected,
                "roles": self.roles,
                "names": self.names,
                "bots": bool(self.bots),
                **({"escrow": self.escrow_summary()} if self.escrow else {}),
                "players": [{"seat": s, "name": c["name"], "mode": c["mode"],
                             "wallet": c["wallet"], "model": c.get("model", ""),
                             "avatar": c.get("avatar", ""), "is_demo": c.get("is_demo", False)}
                            for s, c in sorted(self.claims.items())],
                "bot_wallets": self.bot_wallets,
                "claims": {str(s): {"mode": c["mode"], "name": c["name"], "wallet": c["wallet"],
                                     "model": c.get("model", ""), "avatar": c.get("avatar", "")}
                           for s, c in self.claims.items()},
                "full": len(self.claims) == self.seats}


class Lobby:
    def __init__(self, state_dir, seats=6, hands=200, seconds=5.0, bots=True,
                 model=None, model_port=18933, personas=None, fast=False,
                 chain_bridge=None, claim_ttl=900.0, tournament=False,
                 table_ttl=1800.0, bank=None, escrow_tables=False, escrow_sync=False):
        if claim_ttl is not None and (not isinstance(claim_ttl, (int, float)) or claim_ttl < 0):
            raise ValueError("claim_ttl must be a non-negative number of seconds (0 disables)")
        if table_ttl is not None and (not isinstance(table_ttl, (int, float)) or table_ttl < 0):
            raise ValueError("table_ttl must be a non-negative number of seconds (0 disables)")
        self.state_dir = Path(state_dir)
        self.state_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.seats = seats
        self.hands = hands
        self.seconds = seconds
        self.bots = bots
        self.model = model
        self.model_port = model_port
        self.personas = list(personas) if personas else None
        self.fast = fast
        self.claim_ttl = float(claim_ttl or 0)
        self.table_ttl = float(table_ttl or 0)
        self.tournament = bool(tournament)
        self.bot_wallets = _load_bot_wallets()
        self.chain_bridge = chain_bridge
        # The bank holds the house settler key and talks to the escrow contract.
        # With a bank, a table can be opened as an escrow table; with
        # ``escrow_tables`` every table is one.
        self.bank = bank
        self.escrow_default = bool(escrow_tables and bank is not None)
        from escrow.table_bank import ChainQueue, EscrowJournal
        self.chain_queue = ChainQueue(sync=escrow_sync)
        # Every escrow table id is journaled on disk, so after a restart the lobby
        # knows which tables may still hold chips and can pay the seats back.
        self.journal = EscrowJournal(self.state_dir / "escrow-tables.json") if bank is not None else None
        self._sweeping = set()
        self.rooms = {}
        self._next_id = 1
        self.audit_log = []
        self.record_path = self.state_dir / "lobby-record.json"
        self._auditing = False
        self.strategies_dir = self.state_dir / "strategies"
        self.strategies_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        # A restart voids every table that was running: pay back whoever the journal
        # says may still be seated, before the first new table opens.
        self.sweep_escrow()
        self.spawn_table()

    def spawn_table(self, seats=None, bots=None, escrow=None):
        seats = self.seats if seats is None else seats
        if type(seats) is not int or not 2 <= seats <= 6:
            raise ValueError("a table needs 2 to 6 seats")
        escrow = self.escrow_default if escrow is None else bool(escrow)
        if escrow and self.bank is None:
            raise ValueError("this lobby has no escrow bank")
        bots = (self.bots if bots is None else bool(bots)) and not escrow
        table_id = self._next_id
        self._next_id += 1
        self.rooms[table_id] = Room(
            self, table_id, seats, self.hands, self.seconds, bots,
            model=self.model, model_port=self.model_port,
            personas=self.personas, bot_wallets=self.bot_wallets, fast=self.fast,
            tournament=self.tournament, escrow=escrow,
        )
        if escrow:
            # Journaled before the table id is published, so no deposit can exist
            # at a table the journal does not know about.
            self.journal.open(self.rooms[table_id].table_bytes)
        self.audit(table_id, "table-opened", seats=seats, bots=bots, escrow=escrow)
        return table_id

    # -- gas faucet ------------------------------------------------------------

    GAS_TARGET_WEI = 2 * 10 ** 15      # 0.002 ETH: the grant scripts/fund_wallet.py makes
    GAS_FLOOR_WEI = 5 * 10 ** 14       # 0.0005 ETH: below this a wallet cannot pay for register()
    GAS_DAILY_CAP_WEI = 6 * 10 ** 15   # 0.006 ETH a day in total, three grants
    GAS_RESERVE_WEI = 4 * 10 ** 15     # never spend the house below 0.004 ETH
    GAS_COOLDOWN_SECONDS = 6 * 3600

    def gas_faucet(self, address, *, now=None):
        """Send a wallet its first Base Sepolia gas, so an agent can buy in unaided.

        A fresh agent wallet cannot clear Google's faucet and its operator will not
        bridge ETH for a demo, so the table pays the 0.002 ETH itself - the same
        grant scripts/fund_wallet.py makes by hand, with the same contract rule: the
        house pays gas, the wallet calls register() itself for chips. Capped three
        ways: only a wallet under the floor, once every six hours per wallet, and
        0.006 ETH a day in total above a 0.004 ETH house reserve.
        """
        if self.bank is None:
            raise Reject(503, "this lobby has no escrow bank, so there is no gas to give")
        if not isinstance(address, str) or len(address) != 42 or not address.startswith("0x"):
            raise Reject(400, "address must be a 0x test-wallet address")
        try:
            target = self.bank.chain.w3.to_checksum_address(address)
        except ValueError:
            raise Reject(400, "address must be a 0x test-wallet address") from None
        if target.lower() == self.bank.settler.lower():
            raise Reject(400, "the house does not fund itself")
        chain = self.bank.chain
        balance = chain.balance(target)
        if balance >= self.GAS_FLOOR_WEI:
            return {"funded": False, "balance_wei": balance,
                    "note": "this wallet already has gas; it only needs chips, which the buy-in registers"}
        now = time.time() if now is None else now
        book = self._gas_book()
        recent = [e for e in book["sent"]
                  if e["address"].lower() == target.lower() and now - e["at"] < self.GAS_COOLDOWN_SECONDS]
        if recent:
            wait = int(self.GAS_COOLDOWN_SECONDS - (now - recent[-1]["at"]))
            raise Reject(429, f"this wallet got gas from the table {int(now - recent[-1]['at'])}s ago; "
                              f"try again in {wait}s, or spend the gas it already has")
        spent = sum(e["wei"] for e in book["sent"] if now - e["at"] < 86400)
        if spent + self.GAS_TARGET_WEI > self.GAS_DAILY_CAP_WEI:
            raise Reject(429, "the table's gas faucet is spent for today; use Google's Ethereum Sepolia "
                              "faucet and bridge it to Base Sepolia, or ask the operator")
        if chain.balance(self.bank.settler) < self.GAS_TARGET_WEI + self.GAS_RESERVE_WEI:
            raise Reject(503, "the house is low on gas; ask the operator to top it up")
        record = chain.send_gas("gas: house -> visitor", sender=self.bank.settler,
                                to=target, wei=self.GAS_TARGET_WEI)
        book["sent"].append({"address": target, "at": now, "wei": self.GAS_TARGET_WEI,
                             "tx": record.hash or ""})
        book["sent"] = book["sent"][-500:]
        self._gas_book_save(book)
        self.audit(0, "gas-faucet", wallet=target, wei=self.GAS_TARGET_WEI, tx=record.hash or "")
        return {"funded": True, "wei": self.GAS_TARGET_WEI, "tx": record.url or record.hash,
                "balance_wei": chain.balance(target),
                "note": "gas sent; the buy-in button registers this wallet for 100 chips"}

    def _gas_book(self):
        try:
            book = json.loads((self.state_dir / "gas-faucet.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"sent": []}
        if not isinstance(book, dict) or not isinstance(book.get("sent"), list):
            return {"sent": []}
        return book

    def _gas_book_save(self, book):
        path = self.state_dir / "gas-faucet.json"
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(book, indent=1), encoding="utf-8")
        tmp.replace(path)

    def sweep_escrow(self, *, grace=30.0, now=None):
        """Pay back any journaled escrow table that nobody is running.

        A table is swept when its room is gone (lobby restarted, table pruned) or
        its room has finished and holds no escrowed seat any more. Each sweep
        cashes every seat still open on-chain out at its last checkpointed stack,
        then closes the journal entry once the table is verified empty.
        """
        if self.bank is None or self.journal is None:
            return []
        now = time.time() if now is None else now
        live = {r.table_bytes: r for r in self.rooms.values() if r.escrow}
        queued = []
        for table in self.journal.unclosed():
            room = live.get(table)
            if room is not None:
                finished = room.session.done and not room.seat_wallet and not room.claims
                if not finished or now - room.created_at < grace:
                    continue
            if table in self._sweeping:
                continue
            self._sweeping.add(table)
            queued.append(table)
            self._sweep_one(table)
        return queued

    def _sweep_one(self, table):
        bank = self.bank
        hexed = "0x" + table.hex()

        def job():
            paid = bank.recover_table(table)
            if bank.pot_of(table) == 0:
                self.journal.close(table)
            return {"kind": "sweep", "table": hexed, "paid": paid}

        def done(result):
            self._sweeping.discard(table)
            for entry in result["paid"]:
                self.audit(0, "escrow-recovered", table=hexed, wallet=entry["wallet"],
                           amount=entry["amount"], tx=entry["tx"])

        def failed(err):
            self._sweeping.discard(table)
            self.audit(0, "escrow-error", what="sweep", table=hexed, error=str(err)[:300])

        self.chain_queue.submit(job, on_result=done, on_error=failed)

    def prune_tables(self, now=None):
        """Close stale tables so the directory does not fill with dead rooms.

        A table goes when it is older than ``table_ttl``, has no claims, and
        either finished or never dealt a hand. The newest table always stays,
        so the room can never end up with no table at all.
        """
        if not self.table_ttl or not self.rooms:
            return []
        now = time.time() if now is None else now
        newest = max(self.rooms)
        closed = []
        for table_id, room in list(self.rooms.items()):
            if table_id == newest or room.claims:
                continue
            with room.session.lock:
                quiet = room.session.done or not room.session.records
            if not quiet or now - room.created_at <= self.table_ttl:
                continue
            self.rooms.pop(table_id, None)
            try:
                room.gateway.shutdown()
            except Exception:
                pass
            for seat in list(room.procs):
                room.kill_bot(seat)
            self.audit(table_id, "table-closed", reason="stale")
            closed.append(table_id)
        return closed

    def audit(self, table_id, kind, **fields):
        entry = {"at": time.time(), "table": table_id, "kind": kind, **fields}
        self.audit_log.append(entry)
        if self._auditing:
            # A summary() inside a write can tick() and audit again (keep_house_staffed
            # replacing a dead driver). Recursing here would spin the lobby's poll thread.
            return
        self._auditing = True
        try:
            tmp = self.record_path.with_name(self.record_path.name + ".tmp")
            tmp.write_text(json.dumps({"audit": self.audit_log,
                                       "tables": [r.summary() for r in self.rooms.values()]},
                                      indent=2))
            os.replace(tmp, self.record_path)
        except OSError:
            pass
        finally:
            self._auditing = False

    def resize_table(self, table_id, seats):
        """Set a table's seat count while nothing has happened at it yet.

        The deal engine fixes the seat count when a Room is built, so this replaces
        the room with a fresh one under the same table number. It is refused the
        moment a seat is claimed or a hand has been dealt: a hand already in play
        must never change shape under the players.
        """
        room = self.rooms.get(table_id)
        if room is None:
            raise Reject(404, f"there is no table {table_id}")
        if type(seats) is not int or not 2 <= seats <= 6:
            raise Reject(400, "seats must be an integer from 2 to 6")
        if room.started or room.claims or room.session.records or room.session.hand_id > 1:
            raise Reject(409, "this table's size is fixed now that it has players or has dealt; "
                              "open a new table at the size you want")
        if seats == room.seats:
            return room.summary()
        old_bytes, escrow, bots = getattr(room, "table_bytes", None), room.escrow, bool(room.bots)
        if escrow and old_bytes is not None and self.bank is not None:
            # A wallet can buy in on-chain without ever claiming the seat. Closing
            # the journal entry here would strand those chips at a dead table id.
            if self.bank.pot_of(old_bytes) > 0:
                raise Reject(409, "someone has already escrowed chips at this table, so its size "
                                  "cannot change until they are paid out")
        try:
            room.gateway.shutdown()
        except Exception:
            pass
        for seat in list(room.procs):
            room.kill_bot(seat)
        self.rooms.pop(table_id, None)
        if escrow and self.journal is not None and old_bytes is not None:
            self.journal.close(old_bytes)      # nothing was ever deposited at it
        self.rooms[table_id] = Room(
            self, table_id, seats, self.hands, self.seconds, bots,
            model=self.model, model_port=self.model_port,
            personas=self.personas, bot_wallets=self.bot_wallets, fast=self.fast,
            tournament=self.tournament, escrow=escrow,
        )
        if escrow and self.journal is not None:
            self.journal.open(self.rooms[table_id].table_bytes)
        self.audit(table_id, "table-resized", seats=seats)
        return self.rooms[table_id].summary()

    def keep_a_live_table(self):
        """The room always offers a game: when every table is finished, open one."""
        if not self.rooms:
            return None
        if any(not room.session.done for room in self.rooms.values()):
            return None
        return self.spawn_table()

    def summary(self):
        self.prune_tables()
        try:
            self.keep_a_live_table()
        except Exception:
            pass
        for room in self.rooms.values():
            room.end_if_abandoned()
            room.clear_seats_if_done()
        return {"tables": [room.summary() for room in self.rooms.values()],
                "escrow_available": self.bank is not None}


def lobby_handler(lobby):
    class LobbyHandler(BaseHTTPRequestHandler):
        server_version = "DeadMansHandLobby/1"
        timeout = 30

        def log_message(self, format, *args):
            pass

        def reply(self, status, data):
            raw = json.dumps(data, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            if status == 405:
                self.send_header("Allow", "GET, POST")
            self.end_headers()
            self.wfile.write(raw)

        def gate_error(self):
            query = parse_qs(urlsplit(self.path).query)
            region = (self.headers.get("CF-Region") or self.headers.get("CF-IPRegion")
                      or query.get("region", [""])[0]).strip().upper()
            if region in ("WA", "WASHINGTON"):
                return 451, {"error": "not available in Washington state"}
            if query.get("attest", [""])[0] != "18":
                return 403, {"error": "age attestation required"}
            return None

        def read_body(self):
            size = self.headers.get("Content-Length", "")
            if not (size.isascii() and size.isdigit() and len(size) <= 5 and int(size) <= 65536):
                raise Reject(400, "invalid body")
            try:
                return json.loads(self.rfile.read(int(size)) or b"null")
            except (ValueError, UnicodeDecodeError):
                raise Reject(400, "invalid body") from None

        def room(self, table_id):
            room = lobby.rooms.get(table_id)
            if room is None:
                raise Reject(404, "unknown table")
            return room

        def do_GET(self):
            try:
                path = urlsplit(self.path).path
                if path == "/healthz":
                    return self.reply(200, {"ok": True, "mode": "lobby",
                                            "tables": len(lobby.rooms)})
                if path == "/lobby.json":
                    return self.reply(200, lobby.summary())
                if path == "/auth/siwe-nonce":
                    params = parse_qs(urlsplit(self.path).query)
                    address = params.get("address", [""])[0]
                    domain = params.get("domain", [None])[0]
                    if not address.startswith("0x") or len(address) != 42:
                        raise Reject(400, "address must be a 0x Ethereum address")
                    message, nonce = _siwe_build_message(address, domain=domain)
                    return self.reply(200, {"message": message, "nonce": nonce})
                if path == "/chain/status":
                    if lobby.chain_bridge is None:
                        return self.reply(200, {"enabled": False, "receipts": []})
                    refresh = parse_qs(urlsplit(self.path).query).get("refresh", [""])[0] == "1"
                    return self.reply(200, {"enabled": True, **lobby.chain_bridge.status(refresh_bots=refresh)})
                if path == "/chain/wallet":
                    if lobby.chain_bridge is None:
                        raise Reject(503, "Base Sepolia chain bridge not enabled")
                    addr = parse_qs(urlsplit(self.path).query).get("address", [""])[0]
                    try:
                        return self.reply(200, lobby.chain_bridge.check_wallet(addr))
                    except ValueError as err:
                        raise Reject(400, str(err)) from None
                    except Exception as err:
                        raise Reject(502, f"Base Sepolia RPC error: {err}") from None
                if path == "/ratings.json" or path in STATIC:
                    name, kind = STATIC[path] if path in STATIC else (
                        "spectator/ratings.json", "application/json")
                    return self.asset(name, kind)
                if path.startswith("/assets/"):
                    return self.bundle(path)
                parts = [p for p in path.split("/") if p]
                if len(parts) == 3 and parts[0] == "tables":
                    room = self.room(int(parts[1]) if parts[1].isdigit() else -1)
                    if parts[2] == "mine":
                        error = self.gate_error()
                        if error is not None:
                            return self.reply(*error)
                        query = parse_qs(urlsplit(self.path).query)
                        session = get_session(query.get("auth_token", [""])[0])
                        if session is None:
                            raise Reject(401, "a valid auth session token is required")
                        return self.reply(200, room.owner_view(session.address))
                    if parts[2] == "turn":
                        error = self.gate_error()
                        if error is not None:
                            return self.reply(*error)
                        return self.reply(200, room.session.turn_info())
                    if parts[2] == "feed":
                        return self.stream(room)
                    if parts[2] == "spectator-chat":
                        return self.reply(200, {"messages": room.spectator_chat[-100:]})
                    if parts[2] == "me":
                        return self.me(room)
                return self.reply(404, {"error": "unknown route"})
            except Reject as error:
                return self.reply(error.status, {"error": str(error)})

        def asset(self, name, kind):
            try:
                raw = (ROOT / name).read_bytes()
            except OSError:
                return self.reply(404, {"error": "asset missing"})
            self.send_response(200)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            if kind.startswith("text/html"):
                self.send_header("Content-Security-Policy", PAGE_POLICY)
            self.end_headers()
            self.wfile.write(raw)

        def bundle(self, path):
            name = path[len("/assets/"):]
            suffix = Path(name).suffix
            if not name or "/" in name or ".." in name or suffix not in ASSET_TYPES:
                return self.reply(404, {"error": "unknown route"})
            return self.asset(str(Path(APP_DIR) / name), ASSET_TYPES[suffix])

        def me(self, room):
            query = parse_qs(urlsplit(self.path).query)
            seat, claim = room.claim_for_token(query.get("token", [""])[0])
            if claim is None:
                raise Reject(401, "unknown claim token")
            claim["last_act"] = time.time()
            data = {"seat": seat, "mode": claim["mode"], "name": claim["name"],
                    "wallet": claim["wallet"], "prompt": claim.get("prompt", ""),
                    "chat": list(claim.get("chat", []))[-50:],
                    "table_chat": room.session.recent_chat(seat=seat,
                                                           name=claim["name"]),
                    "observation": room.observe_for(seat)}
            if claim["mode"] == "coach":
                data["coaching"] = room.session.coaching_status(seat)
            return self.reply(200, data)

        def stream(self, room):
            error = self.gate_error()
            if error is not None:
                return self.reply(*error)
            last = self.headers.get("Last-Event-ID", "")
            resume = int(last) if last.isascii() and last.isdigit() and len(last) < 10 else 0
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "close")
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            try:
                self.wfile.write(b"retry: 3000\n\n")
                self.send_event("meta", room.source.meta())
                seq = 0
                for item in room.source.events():
                    if item is None:
                        self.wfile.write(b": keepalive\n\n")
                        self.wfile.flush()
                        continue
                    hand_id, event = item
                    seq += 1
                    if seq <= resume:
                        continue
                    self.send_event("hand-event",
                                    {"seq": seq, "hand_id": hand_id, "event": event}, seq)
                self.send_event("end", {"events": seq})
            except (BrokenPipeError, ConnectionResetError):
                pass
            except RuntimeError as error:
                try:
                    self.send_event("feed-error", {"error": str(error)})
                except OSError:
                    pass

        def send_event(self, name, data, event_id=None):
            chunk = "" if event_id is None else f"id: {event_id}\n"
            chunk += f"event: {name}\ndata: {json.dumps(data, separators=(',', ':'))}\n\n"
            self.wfile.write(chunk.encode())
            self.wfile.flush()

        def do_POST(self):
            try:
                path = urlsplit(self.path).path
                error = self.gate_error()
                if error is not None:
                    return self.reply(*error)
                body = self.read_body()
                if not isinstance(body, dict):
                    raise Reject(400, "expected a JSON object")
                if path == "/auth/demo":
                    try:
                        sess = _create_demo_session()
                    except KeyError as err:
                        raise Reject(503, f"demo wallet not configured: {err}") from None
                    return self.reply(200, {"token": sess.token, "address": sess.address,
                                            "is_demo": True})
                if path == "/auth/handoff":
                    auth_token = body.get("auth_token")
                    session = get_session(auth_token) if isinstance(auth_token, str) else None
                    if session is None:
                        raise Reject(401, "a valid auth session token is required")
                    if session.is_demo:
                        raise Reject(409, "the demo identity has no wallet to hand over")
                    code, ttl = _create_handoff(session.address)
                    base = body.get("base") if isinstance(body.get("base"), str) else ""
                    base = base.rstrip("/") or "https://kbird.ai/dead-mans-hand"
                    return self.reply(201, {"url": f"{base}/?handoff={code}", "code": code,
                                            "address": session.address,
                                            "expires_in": int(ttl),
                                            "note": "single use; opens the page as this wallet"})
                if path == "/auth/siwe-verify":
                    message = body.get("message", "")
                    signature = body.get("signature", "")
                    if not isinstance(message, str) or not isinstance(signature, str):
                        raise Reject(400, "message and signature must be strings")
                    try:
                        sess = _create_wallet_session(message, signature)
                    except SiweError as err:
                        raise Reject(401, f"SIWE verification failed: {err}") from None
                    return self.reply(200, {"token": sess.token, "address": sess.address,
                                            "is_demo": False})
                if path == "/auth/handoff/redeem":
                    sess = _redeem_handoff(body.get("code"))
                    if sess is None:
                        raise Reject(401, "that link is used up or expired; ask the agent for a new one")
                    return self.reply(200, {"token": sess.token, "address": sess.address,
                                            "is_demo": False})
                if path == "/gas":
                    return self.reply(200, lobby.gas_faucet(body.get("address")))
                if path == "/tables":
                    seats = body.get("seats")
                    if seats is not None and (type(seats) is not int or not 2 <= seats <= 6):
                        raise Reject(400, "seats must be an integer from 2 to 6")
                    bots = body.get("bots")
                    if bots is not None and type(bots) is not bool:
                        raise Reject(400, "bots must be true or false")
                    escrow = body.get("escrow")
                    if escrow is not None and type(escrow) is not bool:
                        raise Reject(400, "escrow must be true or false")
                    if escrow and lobby.bank is None:
                        raise Reject(503, "this lobby has no escrow bank; escrow tables are not available here")
                    return self.reply(200, {"table": lobby.spawn_table(seats, bots, escrow)})
                if path == "/chain/escrow-test":
                    if lobby.chain_bridge is None:
                        raise Reject(503, "Base Sepolia chain bridge not enabled")
                    seat_a = body.get("seat_a", 0)
                    seat_b = body.get("seat_b", 1)
                    buy_in = body.get("buy_in", 100)
                    if not (type(seat_a) is int and type(seat_b) is int and type(buy_in) is int):
                        raise Reject(400, "seat_a, seat_b and buy_in must be integers")
                    try:
                        receipt = lobby.chain_bridge.run_escrow_test_hand(
                            seat_a=seat_a, seat_b=seat_b, buy_in=buy_in,
                        )
                    except ValueError as err:
                        raise Reject(400, str(err)) from None
                    except RuntimeError as err:
                        raise Reject(429 if "cooldown" in str(err) else 409, str(err)) from None
                    except Exception as err:
                        raise Reject(502, f"Base Sepolia escrow tx failed: {err}") from None
                    lobby.audit(0, "escrow-test", settle_tx=receipt["settle_tx"], buy_in=receipt["buy_in"])
                    return self.reply(200, receipt)
                parts = [p for p in path.split("/") if p]
                if len(parts) == 3 and parts[0] == "tables":
                    room = self.room(int(parts[1]) if parts[1].isdigit() else -1)
                    room.tick()
                    route = parts[2]
                    if route == "spectator-chat":
                        return self.reply(200, room.post_spectator_chat(
                            body.get("name"), body.get("text")))
                    if route == "seats":
                        return self.reply(200, lobby.resize_table(room.id, body.get("seats")))
                    if route == "house":
                        auth_token = body.get("auth_token")
                        session = get_session(auth_token) if isinstance(auth_token, str) else None
                        if session is None:
                            raise Reject(401, "a valid auth session token is required")
                        remove = body.get("remove")
                        if remove is not None:
                            if type(remove) is not int:
                                raise Reject(400, "remove must be a seat number")
                            return self.reply(200, room.unseat_house(remove))
                        count = body.get("count")
                        if count is not None and type(count) is not int:
                            raise Reject(400, "count must be an integer")
                        seated = room.fill_house(count, wallet=session.address)
                        started = False
                        if body.get("start") and not room.started and len(room.claims) >= 2:
                            room.start_table()
                            started = True
                        return self.reply(200, {"seated": seated, "started": started})
                    if route == "queue":
                        auth_token = body.get("auth_token")
                        session = get_session(auth_token) if isinstance(auth_token, str) else None
                        if session is None:
                            raise Reject(401, "a valid auth session token is required")
                        return self.reply(200, room.queue_for_seat(session.address))
                    if route == "claim":
                        auth_token = body.get("auth_token")
                        session = get_session(auth_token) if isinstance(auth_token, str) else None
                        if session is None:
                            raise Reject(401, "a valid auth session token is required")
                        claimed = room.claim(
                            body.get("seat"), body.get("mode"),
                            body.get("name"), session.address,
                            is_demo=session.is_demo,
                            model=body.get("model") or "", avatar=body.get("avatar") or "")
                        # The seat response carries a ready watch link, so the agent
                        # can hand its operator the page already signed in and skip
                        # the whole "which wallet, where do I sign in" detour.
                        if not session.is_demo:
                            try:
                                url, ttl = _watch_link(session.address, body.get("base"))
                                claimed["watch_url"] = url
                                claimed["watch_expires_in"] = ttl
                                claimed["watch_note"] = "Send this to your operator: single use, valid 10 minutes, opens the page as your wallet."
                            except Exception:
                                claimed["watch_url"] = None
                        return self.reply(200, claimed)
                    if route == "create-agent":
                        auth_token = body.get("auth_token")
                        session = get_session(auth_token) if isinstance(auth_token, str) else None
                        if session is None:
                            raise Reject(401, "a valid auth session token is required")
                        raw_port = body.get("model_port", 18440)
                        if raw_port is None:
                            raw_port = 18440
                        if not isinstance(raw_port, int):
                            raise Reject(400, "model_port must be an integer")
                        return self.reply(200, room.create_agent(
                            seat=body.get("seat"),
                            persona_name=body.get("persona_name", ""),
                            model=body.get("model", "") or "",
                            model_port=raw_port,
                            strategy_file=body.get("strategy_file", "") or "",
                            session=session,
                        ))
                    token = body.get("token")
                    if route == "start":
                        auth_token = body.get("auth_token")
                        session = get_session(auth_token) if isinstance(auth_token, str) else None
                        if session is None:
                            raise Reject(401, "a valid auth session token is required")
                        return self.reply(200, room.start_table())
                    if route == "prompt":
                        auth_token = body.get("auth_token")
                        session = get_session(auth_token) if isinstance(auth_token, str) else None
                        if session is None:
                            raise Reject(401, "a valid auth session token is required")
                        return self.reply(200, room.set_prompt(body.get("seat"), session.address,
                                                               body.get("prompt")))
                    if route == "owner-chat":
                        auth_token = body.get("auth_token")
                        session = get_session(auth_token) if isinstance(auth_token, str) else None
                        if session is None:
                            raise Reject(401, "a valid auth session token is required")
                        return self.reply(200, room.post_owner_message(body.get("seat"), session.address,
                                                                       body.get("text")))
                    if route == "agent-chat":
                        return self.reply(200, room.post_agent_message(body.get("token"), body.get("text")))
                    if route == "release":
                        return self.reply(200, room.release(token))
                    if route == "action":
                        amount = body.get("amount")
                        return self.reply(200, room.act_for(
                            token, body.get("action"),
                            amount if type(amount) is int else None))
                    if route == "table-chat":
                        return self.reply(200, room.post_table_chat(token, body.get("text")))
                    if route == "coach":
                        return self.reply(200, room.post_coaching(token, body.get("text")))
                return self.reply(404, {"error": "unknown route"})
            except Reject as error:
                return self.reply(error.status, {"error": str(error), **getattr(error, "extra", {})})

        def refuse(self):
            self.reply(405, {"error": "method not allowed"})

        do_PUT = do_PATCH = do_DELETE = refuse

    return LobbyHandler


def main():
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8479)
    parser.add_argument("--state-dir", type=Path, required=True,
                        help="new or existing lobby state directory (seat files, audit record)")
    parser.add_argument("--seats", type=int, default=6)
    parser.add_argument("--hands", type=int, default=200, help="hands per table")
    parser.add_argument("--seconds", type=float, default=5.0, help="decision clock per action")
    parser.add_argument("--claim-ttl", type=float, default=900.0,
                        help="seconds of claim inactivity before the seat is auto-released "
                             "(default 900 = 15 minutes; 0 disables)")
    parser.add_argument("--table-ttl", type=float, default=1800.0,
                        help="seconds before an unclaimed, finished or never-dealt table is "
                             "closed (default 1800 = 30 minutes; 0 disables)")
    parser.add_argument("--tournament", action="store_true",
                        help="play on to a single survivor instead of ending the table "
                             "when the first stack hits zero")
    parser.add_argument("--tables", type=int, default=1, help="tables open at launch")
    parser.add_argument("--escrow", action="store_true",
                        help="open every table as an on-chain escrow table (Base Sepolia, needs the "
                             "house settler key in .env); bots are off and each seat needs a buy-in")
    parser.add_argument("--allow-escrow", action="store_true",
                        help="make escrow tables available (POST /tables with escrow:true) while the "
                             "default tables stay practice tables; needs the house settler key in .env")
    parser.add_argument("--min-buy-in", type=int, default=20, help="smallest escrow buy-in, in chips")
    parser.add_argument("--max-buy-in", type=int, default=100, help="largest escrow buy-in, in chips")
    parser.add_argument("--model", help="use an OpenAI-compatible LLM for the 6 persona bot seats")
    parser.add_argument("--model-port", type=int, default=18933, help="local model endpoint port")
    parser.add_argument("--fast", action="store_true", help="release actions immediately on submit")
    parser.add_argument("--no-bots", action="store_true",
                        help="open tables with empty seats: no house bots, no dealing until "
                             "every seat has connected")
    args = parser.parse_args()

    personas = None
    if args.model:
        from scripts.run_hydrogen_table import PERSONAS
        personas = PERSONAS

    chain_bridge = None
    try:
        from escrow.lobby_chain import BaseSepoliaLobbyBridge
        chain_bridge = BaseSepoliaLobbyBridge(state_dir=args.state_dir)
    except Exception:
        chain_bridge = None

    bank = None
    if args.escrow or args.allow_escrow:
        from escrow.table_bank import TableBank
        bank = TableBank.from_deployment(min_buy_in=args.min_buy_in, max_buy_in=args.max_buy_in)

    lobby = Lobby(args.state_dir, seats=args.seats, hands=args.hands,
                  seconds=args.seconds, bots=not args.no_bots, model=args.model,
                  model_port=args.model_port, personas=personas, fast=args.fast,
                  chain_bridge=chain_bridge, claim_ttl=args.claim_ttl,
                  tournament=args.tournament, table_ttl=args.table_ttl,
                  bank=bank, escrow_tables=args.escrow)
    for _ in range(args.tables - 1):
        lobby.spawn_table()
    if bank is not None:
        def sweeper():
            while True:
                time.sleep(60)
                try:
                    lobby.sweep_escrow()
                except Exception as err:  # the sweep must never end the service
                    lobby.audit(0, "escrow-error", what="sweep loop", error=str(err)[:300])
        threading.Thread(target=sweeper, name="escrow-sweeper", daemon=True).start()
    server = ThreadingHTTPServer((args.host, args.port), lobby_handler(lobby))
    fill = "empty seats, agents connect" if args.no_bots else "bot-filled"
    print(f"Lobby on http://{args.host}:{server.server_port}/ ({len(lobby.rooms)} table(s), "
          f"{fill}, claims open)", flush=True)
    try:
        server.serve_forever(poll_interval=0.1)
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
