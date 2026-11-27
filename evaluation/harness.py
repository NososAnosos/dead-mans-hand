"""Phase 6 evaluation harness for Dead Man's Hand.

Implements the measurement contract in docs/DESIGN.md section 6:
  - Preregistered, versioned duplicate (mirrored) deals so card luck cancels
    to first order.
  - Cross-fitted AIVAT-style control variate variance reduction whenever an
    agent logs its true action distributions, alongside raw duplicate CIs.
  - Local-Best-Response (LBR) audit with off-tree bet sizes, reported strictly
    as a lower bound on exploitability.
  - Three published numbers per agent: scalar Elo rating, clone-invariant
    Nash-averaging population metric (with retained payoff matrix), and LBR
    lower bound.
"""

from __future__ import annotations

import copy
import hashlib
import math
import random
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from engine.actions import AllIn, BetTo, Call, Check, Fold, RaiseTo
from engine.cards import RANK_VALUE
from engine.engine import Hand, HandConfig
from engine.ruleset import RULESET_VERSION
from gateway.agent import choose as gateway_choose
from solver.abstraction import _equity
from solver.agent import BlueprintPolicy
from solver.blueprint import Blueprint

DEFAULT_STACK = 1000
DEFAULT_SB = 5
DEFAULT_BB = 10
OFF_TREE_FRACTIONS = (0.5, 0.75, 1.5, 2.0)


@dataclass
class EvalAgent:
    """One seatable policy in the Phase 6 evaluation pool."""

    agent_id: str
    label: str
    agent_type: str
    factory: Callable[[int], Any]  # seed -> callable(obs) -> list[dict]
    logs_distributions: bool = False


def generate_deal_seeds(n_deals: int, seed: int = 20261126) -> tuple[list[bytes], str]:
    """Return ``n_deals`` deterministic 16-byte deck seeds and their SHA-256 digest."""
    seeds = [
        hashlib.sha256(f"dmh.eval.deals/1:{seed}:{i}".encode()).digest()[:16]
        for i in range(n_deals)
    ]
    digest = hashlib.sha256(b"".join(seeds)).hexdigest()
    return seeds, digest


def _payload_to_action(payload: dict[str, Any]):
    kind = payload["action"]
    if kind == "fold":
        return Fold()
    if kind == "check":
        return Check()
    if kind == "call":
        return Call()
    if kind == "bet_to":
        return BetTo(int(payload["amount"]))
    if kind == "raise_to":
        return RaiseTo(int(payload["amount"]))
    if kind == "all_in":
        return AllIn()
    raise ValueError(f"unsupported action payload: {payload!r}")


def _build_obs(hand: Hand, seat: int, hand_id: int, turn: int, history: list[dict[str, Any]]) -> dict[str, Any]:
    legal = hand.legal_actions()
    assert legal is not None
    wager_type = "raise_to" if hand.current_bet > 0 else "bet_to"
    raise_range = [legal.min_raise_to, legal.max_raise_to] if legal.can_raise else None
    return {
        "schema": "holdem.obs/1",
        "ruleset_version": RULESET_VERSION,
        "hand_id": hand_id,
        "turn": turn,
        "seat": seat,
        "button": hand.config.button,
        "street": hand.street,
        "hole_cards": hand.hole_cards[seat],
        "board": hand.board,
        "stacks": hand.stacks,
        "street_contributions": hand.street_contributions,
        "contributions": hand.contributions,
        "pot_total": sum(hand.contributions),
        "current_bet": hand.current_bet,
        "amount_to_call": legal.call_amount,
        "legal": {
            "can_check": legal.can_check,
            "call_amount": legal.call_amount,
            "raise_to_range": raise_range,
            "wager_type": wager_type,
            "can_all_in": legal.can_all_in,
        },
        "history": list(history),
        "session_done": False,
    }


def _preflop_strength(hole: list[str]) -> float:
    """Fast heuristic preflop equity proxy in [0.30, 0.85] for HU baselines and LBR."""
    r1, s1 = RANK_VALUE[hole[0][0]], hole[0][1]
    r2, s2 = RANK_VALUE[hole[1][0]], hole[1][1]
    hi, lo = max(r1, r2), min(r1, r2)
    suited = 0.04 if s1 == s2 else 0.0
    gap = hi - lo
    if hi == lo:
        return min(0.85, 0.50 + (hi - 2) * 0.028)
    conn = 0.025 if gap == 1 else (0.012 if gap == 2 else 0.0)
    return max(0.32, min(0.72, 0.34 + (hi - 2) * 0.019 + (lo - 2) * 0.010 + suited + conn))


def _hand_equity(hole: list[str], board: list[str]) -> float:
    if not board:
        return _preflop_strength(hole)
    return _equity(tuple(sorted(hole)), tuple(board))


class _LoggingBlueprint:
    """Wraps BlueprintPolicy to record per-decision distributions in memory."""

    def __init__(self, blueprint: Blueprint, seed: int):
        self.policy = BlueprintPolicy(blueprint, rng=random.Random(seed))
        self.decisions: list[dict[str, Any]] = []

    def __call__(self, obs: dict[str, Any]):
        from solver.abstraction import menu
        from solver.blueprint import STREET_CODE
        from solver.abstraction import bucket

        legal = obs["legal"]
        actions = menu(
            legal["can_check"], legal["call_amount"], legal["raise_to_range"],
            legal["wager_type"], legal["can_all_in"], obs["pot_total"],
            max(obs["street_contributions"]),
        )
        labels = [label for label, _ in actions]
        board = obs["board"] if obs["street"] != "preflop" else []
        hist = "/".join(self.policy._abstract_history(obs))
        key = f"{STREET_CODE[obs['street']]}:{bucket(obs['hole_cards'], board)}:{hist}"
        sigma = self.policy.blueprint.strategy(key, labels)
        draw = self.policy.rng.random()
        acc = 0.0
        choice = len(labels) - 1
        for i, p in enumerate(sigma):
            acc += p
            if draw < acc:
                choice = i
                break
        self.decisions.append({
            "infoset": key,
            "distribution": dict(zip(labels, sigma)),
            "action": labels[choice],
        })
        return [actions[choice][1]]


def _make_gateway_policy(role: str):
    def factory(_seed: int):
        state = {"stage": 0}

        def policy(obs):
            return gateway_choose(obs, role, state)

        return policy

    return factory


def _make_tight_policy():
    """Tight-aggressive reference baseline: folds weak hands to pressure, bets strong hands."""
    def factory(_seed: int):
        def policy(obs):
            legal = obs["legal"]
            eq = _hand_equity(obs["hole_cards"], obs["board"])
            call_amt = legal["call_amount"]
            pot = max(obs["pot_total"], 1)
            pot_odds = call_amt / (pot + call_amt) if call_amt > 0 else 0.0
            bounds = legal["raise_to_range"]
            if eq >= 0.66 and bounds:
                target = min(max(obs["current_bet"] + max(pot // 2, DEFAULT_BB), bounds[0]), bounds[1])
                return [{"action": legal["wager_type"], "amount": target}]
            if call_amt > 0:
                if eq + 0.05 < pot_odds:
                    return [{"action": "fold"}]
                return [{"action": "call"}]
            return [{"action": "check"}]

        return policy

    return factory


def build_default_pool(blueprint_path: Path | None = None) -> list[EvalAgent]:
    """Return the default 4-agent Phase 6 evaluation pool."""
    root = Path(__file__).resolve().parent.parent
    bp_path = blueprint_path or (root / "solver" / "data" / "blueprint-hu.json")
    blueprint = Blueprint.load(bp_path)
    return [
        EvalAgent(
            agent_id="blueprint",
            label="House blueprint (MCCFR)",
            agent_type="solver_blueprint",
            factory=lambda seed: _LoggingBlueprint(blueprint, seed),
            logs_distributions=True,
        ),
        EvalAgent(
            agent_id="house",
            label="House reference (heuristic)",
            agent_type="heuristic",
            factory=_make_gateway_policy("house"),
        ),
        EvalAgent(
            agent_id="guest",
            label="Guest reference (check-call)",
            agent_type="heuristic",
            factory=_make_gateway_policy("guest"),
        ),
        EvalAgent(
            agent_id="tight",
            label="Tight-aggressive baseline",
            agent_type="heuristic",
            factory=_make_tight_policy(),
        ),
    ]


def _play_single_hu_hand(
    seed: bytes,
    policy_seat0,
    policy_seat1,
    hand_id: int,
    stack: int = DEFAULT_STACK,
    sb: int = DEFAULT_SB,
    bb: int = DEFAULT_BB,
) -> tuple[int, list[dict[str, Any]], list[dict[str, Any]]]:
    """Play one heads-up hand on the Phase 1 engine; return (seat0_net_chips, dec0, dec1)."""
    config = HandConfig(["p0", "p1"], [stack, stack], button=0, small_blind=sb, big_blind=bb)
    hand = Hand(config, seed=seed)
    history: list[dict[str, Any]] = []
    policies = [policy_seat0, policy_seat1]
    turn = 0
    for p in policies:
        if hasattr(p, "decisions"):
            p.decisions.clear()
    while not hand.is_complete:
        seat = hand.actor
        assert seat is not None
        obs = _build_obs(hand, seat, hand_id, turn, history)
        choices = policies[seat](obs) or ()
        applied = False
        for payload in choices:
            try:
                action = _payload_to_action(payload)
                hand.apply(action)
                entry = {"type": "action", "seat": seat, "street": obs["street"], "action": payload["action"]}
                if "amount" in payload:
                    entry["amount"] = int(payload["amount"])
                history.append(entry)
                applied = True
                break
            except Exception:
                continue
        if not applied:
            legal = hand.legal_actions()
            assert legal is not None
            fb = Check() if legal.can_check else Fold()
            hand.apply(fb)
            history.append({
                "type": "action", "seat": seat, "street": obs["street"],
                "action": "check" if legal.can_check else "fold",
            })
        turn += 1
    dec0 = list(policy_seat0.decisions) if hasattr(policy_seat0, "decisions") else []
    dec1 = list(policy_seat1.decisions) if hasattr(policy_seat1, "decisions") else []
    return hand.stacks[0] - stack, dec0, dec1


def _summarize_samples(samples_chips: list[float], bb: int = DEFAULT_BB) -> dict[str, float]:
    n = len(samples_chips)
    if n == 0:
        return {"mean_mbb_hand": 0.0, "ci95_mbb_hand": 0.0, "mean_bb_100": 0.0, "ci95_bb_100": 0.0, "std_mbb_hand": 0.0}
    mbb = [1000.0 * c / bb for c in samples_chips]
    mean = sum(mbb) / n
    var = sum((x - mean) ** 2 for x in mbb) / max(n - 1, 1)
    std = math.sqrt(var)
    ci95 = 1.96 * std / math.sqrt(n)
    return {
        "mean_mbb_hand": round(mean, 2),
        "ci95_mbb_hand": round(ci95, 2),
        "mean_bb_100": round(mean / 10.0, 2),
        "ci95_bb_100": round(ci95 / 10.0, 2),
        "std_mbb_hand": round(std, 2),
    }


def aivat_estimate(
    deal_payoffs: list[float],
    deal_decisions: list[list[tuple[float, dict[str, Any]]]],
    bb: int = DEFAULT_BB,
    folds: int = 5,
) -> dict[str, Any]:
    """5-fold cross-fitted AIVAT-style control-variate estimator.

    Each entry in ``deal_decisions[d]`` is ``(sign_payoff, decision_dict)`` for
    agent A's decisions on deal ``d`` (across both mirrored seats). Because the
    baseline value function v_hat(infoset, action) is estimated strictly from
    the other K-1 folds, E[v_hat(I, a*) - sum_a sigma(a|I) v_hat(I, a)] = 0
    holds exactly, keeping the estimator unbiased while reducing strategy
    randomization variance.
    """
    n = len(deal_payoffs)
    if n < folds or not any(deal_decisions):
        return {"available": False}

    adjusted: list[float] = []
    for fold in range(folds):
        # Fit v_hat(infoset, action) on training folds only.
        sums: dict[tuple[str, str], float] = {}
        counts: dict[tuple[str, str], int] = {}
        for d in range(n):
            if d % folds == fold:
                continue
            for payoff, dec in deal_decisions[d]:
                key = (dec["infoset"], dec["action"])
                sums[key] = sums.get(key, 0.0) + payoff
                counts[key] = counts.get(key, 0) + 1
        v_hat = {k: sums[k] / counts[k] for k in sums}

        for d in range(n):
            if d % folds != fold:
                continue
            cv = 0.0
            for _payoff, dec in deal_decisions[d]:
                info = dec["infoset"]
                dist = dec["distribution"]
                act = dec["action"]
                # Only apply control variate when every support action has an out-of-fold estimate.
                support = [a for a, p in dist.items() if p > 0]
                if len(support) > 1 and all((info, a) in v_hat for a in support):
                    expected = sum(dist[a] * v_hat[(info, a)] for a in support)
                    cv += v_hat[(info, act)] - expected
            # Duplicate pair averages two hands, so divide total control variate by 2.
            adjusted.append(deal_payoffs[d] - 0.5 * cv)

    raw_stats = _summarize_samples(deal_payoffs, bb=bb)
    adj_stats = _summarize_samples(adjusted, bb=bb)
    raw_var = raw_stats["std_mbb_hand"] ** 2
    adj_var = adj_stats["std_mbb_hand"] ** 2
    vr_pct = round(100.0 * (1.0 - adj_var / raw_var), 1) if raw_var > 0 else 0.0
    return {
        "available": True,
        "folds": folds,
        "mean_mbb_hand": adj_stats["mean_mbb_hand"],
        "ci95_mbb_hand": adj_stats["ci95_mbb_hand"],
        "mean_bb_100": adj_stats["mean_bb_100"],
        "ci95_bb_100": adj_stats["ci95_bb_100"],
        "variance_reduction_pct": vr_pct,
    }


def run_duplicate_match(
    agent_a: EvalAgent,
    agent_b: EvalAgent,
    deal_seeds: list[bytes],
    rng_seed: int = 1000,
    bb: int = DEFAULT_BB,
) -> dict[str, Any]:
    """Run a mirrored heads-up match between ``agent_a`` and ``agent_b``."""
    pol_a = agent_a.factory(rng_seed + 1)
    pol_b = agent_b.factory(rng_seed + 2)
    pair_payoffs: list[float] = []
    deal_decisions_a: list[list[tuple[float, dict[str, Any]]]] = []

    for i, dseed in enumerate(deal_seeds):
        # Leg 1: A on button (seat 0), B in BB (seat 1)
        net_a0, dec_a0, _ = _play_single_hu_hand(dseed, pol_a, pol_b, hand_id=2 * i + 1, bb=bb)
        # Leg 2: B on button (seat 0), A in BB (seat 1)
        net_b0, _, dec_a1 = _play_single_hu_hand(dseed, pol_b, pol_a, hand_id=2 * i + 2, bb=bb)
        net_a1 = -net_b0
        pair_payoffs.append(0.5 * (net_a0 + net_a1))
        decs: list[tuple[float, dict[str, Any]]] = []
        if agent_a.logs_distributions:
            decs.extend((float(net_a0), d) for d in dec_a0)
            decs.extend((float(net_a1), d) for d in dec_a1)
        deal_decisions_a.append(decs)

    raw = _summarize_samples(pair_payoffs, bb=bb)
    aivat = aivat_estimate(pair_payoffs, deal_decisions_a, bb=bb) if agent_a.logs_distributions else {"available": False}
    ci_excludes_zero = abs(raw["mean_mbb_hand"]) > raw["ci95_mbb_hand"]
    return {
        "agent_a": agent_a.agent_id,
        "agent_b": agent_b.agent_id,
        "duplicate_pairs": len(deal_seeds),
        "hands_played": 2 * len(deal_seeds),
        "raw": raw,
        "aivat": aivat,
        "ci_excludes_zero": ci_excludes_zero,
    }


class _LBRAttacker:
    """Local-Best-Response attacker (Lisy & Bowling 2017) with off-tree bet sizes.

    At each decision, evaluates fold, check/call, and candidate bet/raise sizes
    (including off-tree 0.5x, 0.75x, 1.5x, 2.0x pot and all-in) by probing the
    defender's immediate response on a cloned hand state and choosing the action
    maximizing local expected value.
    """

    def __init__(self, defender_policy):
        self.defender = defender_policy

    def choose(self, hand: Hand, seat: int, hand_id: int, turn: int, history: list[dict[str, Any]]) -> dict[str, Any]:
        obs = _build_obs(hand, seat, hand_id, turn, history)
        legal = obs["legal"]
        eq = _hand_equity(obs["hole_cards"], obs["board"])
        pot = max(obs["pot_total"], 1)
        call_amt = legal["call_amount"]

        candidates: list[tuple[float, dict[str, Any]]] = []
        if call_amt > 0:
            candidates.append((0.0, {"action": "fold"}))
            call_ev = eq * (pot + call_amt) - call_amt
            candidates.append((call_ev, {"action": "call"}))
        else:
            candidates.append((eq * pot, {"action": "check"}))

        bounds = legal["raise_to_range"]
        my_street = obs["street_contributions"][seat]
        seen_amounts: set[int] = set()
        if bounds:
            lo, hi = bounds
            for frac in OFF_TREE_FRACTIONS:
                target = int(round(obs["current_bet"] + frac * pot))
                target = min(max(target, lo), hi)
                if target in seen_amounts:
                    continue
                seen_amounts.add(target)
                payload = {"action": legal["wager_type"], "amount": target}
                ev = self._probe_bet_ev(hand, seat, hand_id, turn, history, payload, target - my_street, eq, pot)
                candidates.append((ev, payload))
        if legal["can_all_in"] and obs["stacks"][seat] > 0:
            payload = {"action": "all_in"}
            ev = self._probe_bet_ev(hand, seat, hand_id, turn, history, payload, obs["stacks"][seat], eq, pot)
            candidates.append((ev, payload))

        candidates.sort(key=lambda item: item[0], reverse=True)
        return candidates[0][1]

    def _probe_bet_ev(
        self,
        hand: Hand,
        seat: int,
        hand_id: int,
        turn: int,
        history: list[dict[str, Any]],
        payload: dict[str, Any],
        added: int,
        eq: float,
        pot: int,
    ) -> float:
        """Estimate immediate EV of a wager by querying the defender's response."""
        clone = copy.deepcopy(hand)
        try:
            clone.apply(_payload_to_action(payload))
        except Exception:
            return -1e9
        if clone.is_complete:
            return float(clone.stacks[seat] - hand.stacks[seat])
        opp = 1 - seat
        if clone.actor != opp:
            # All-in runout or street closed immediately
            return eq * (pot + added) - added
        probe_hist = [*history, {"type": "action", "seat": seat, "street": hand.street, "action": payload["action"]}]
        opp_obs = _build_obs(clone, opp, hand_id, turn + 1, probe_hist)
        # Clone defender so probing never mutates defender RNG/state
        opp_clone = copy.deepcopy(self.defender)
        resp_list = opp_clone(opp_obs) or ()
        resp = resp_list[0]["action"] if resp_list else ("check" if opp_obs["legal"]["can_check"] else "fold")
        if resp == "fold":
            return float(pot)
        # Opponent calls or raises: evaluate expected value of contesting the enlarged pot
        opp_call = opp_obs["legal"]["call_amount"]
        return eq * (pot + added + opp_call) - added


def run_lbr_audit(
    defender: EvalAgent,
    deal_seeds: list[bytes],
    rng_seed: int = 5000,
    bb: int = DEFAULT_BB,
) -> dict[str, Any]:
    """Run an LBR-style attacker (with off-tree sizes) against ``defender``.

    Returns the attacker's mean win rate in mbb/hand (with 95% CI), explicitly
    framed as a lower bound on exploitability.
    """
    def_pol = defender.factory(rng_seed)
    attacker = _LBRAttacker(def_pol)
    pair_attacker_payoffs: list[float] = []

    for i, dseed in enumerate(deal_seeds):
        # Leg 1: attacker seat 0, defender seat 1
        net0 = _play_lbr_hand(dseed, attacker, def_pol, attacker_seat=0, hand_id=2 * i + 1, bb=bb)
        # Leg 2: defender seat 0, attacker seat 1
        net1 = _play_lbr_hand(dseed, attacker, def_pol, attacker_seat=1, hand_id=2 * i + 2, bb=bb)
        pair_attacker_payoffs.append(0.5 * (net0 + net1))

    stats = _summarize_samples(pair_attacker_payoffs, bb=bb)
    return {
        "defender": defender.agent_id,
        "duplicate_pairs": len(deal_seeds),
        "hands_played": 2 * len(deal_seeds),
        "off_tree_pot_fractions": list(OFF_TREE_FRACTIONS),
        "lbr_lower_bound_mbb_hand": stats["mean_mbb_hand"],
        "lbr_ci95_mbb_hand": stats["ci95_mbb_hand"],
        "lbr_lower_bound_bb_100": stats["mean_bb_100"],
        "note": "Lower bound on exploitability only (never full exploitability); includes off-tree bet sizes.",
    }


def _play_lbr_hand(
    seed: bytes,
    attacker: _LBRAttacker,
    defender_pol,
    attacker_seat: int,
    hand_id: int,
    stack: int = DEFAULT_STACK,
    sb: int = DEFAULT_SB,
    bb: int = DEFAULT_BB,
) -> int:
    config = HandConfig(["p0", "p1"], [stack, stack], button=0, small_blind=sb, big_blind=bb)
    hand = Hand(config, seed=seed)
    history: list[dict[str, Any]] = []
    turn = 0
    while not hand.is_complete:
        seat = hand.actor
        assert seat is not None
        if seat == attacker_seat:
            payload = attacker.choose(hand, seat, hand_id, turn, history)
            hand.apply(_payload_to_action(payload))
            history.append({"type": "action", "seat": seat, "street": hand.street, "action": payload["action"]})
        else:
            obs = _build_obs(hand, seat, hand_id, turn, history)
            choices = defender_pol(obs) or ()
            applied = False
            for payload in choices:
                try:
                    hand.apply(_payload_to_action(payload))
                    history.append({"type": "action", "seat": seat, "street": obs["street"], "action": payload["action"]})
                    applied = True
                    break
                except Exception:
                    continue
            if not applied:
                legal = hand.legal_actions()
                assert legal is not None
                hand.apply(Check() if legal.can_check else Fold())
        turn += 1
    return hand.stacks[attacker_seat] - stack


def compute_elo_ratings(agent_ids: list[str], matrix: list[list[float]], scale: float = 400.0) -> dict[str, float]:
    """Fit zero-sum Bradley-Terry / Elo ratings from a pairwise mbb/hand matrix."""
    n = len(agent_ids)
    ratings = [1500.0] * n
    # Map mbb/hand differences into [0.05, 0.95] logistic win-score targets
    scores = [[0.5] * n for _ in range(n)]
    for i in range(n):
        for j in range(n):
            if i != j:
                scores[i][j] = 1.0 / (1.0 + math.exp(-matrix[i][j] / 250.0))
    for _ in range(400):
        grads = [0.0] * n
        for i in range(n):
            for j in range(n):
                if i == j:
                    continue
                expected = 1.0 / (1.0 + 10.0 ** ((ratings[j] - ratings[i]) / scale))
                grads[i] += scores[i][j] - expected
        for i in range(n):
            ratings[i] += 16.0 * grads[i] / max(n - 1, 1)
        mean = sum(ratings) / n
        ratings = [r - mean + 1500.0 for r in ratings]
    return {agent_ids[i]: round(ratings[i], 1) for i in range(n)}


def compute_nash_averaging(
    agent_ids: list[str],
    matrix: list[list[float]],
    iterations: int = 8000,
) -> tuple[dict[str, float], dict[str, float]]:
    """Compute max-entropy Nash equilibrium weights and Nash-average scores.

    For an antisymmetric payoff matrix M (M[i][j] = -M[j][i]), the minimax
    equilibrium p* satisfies (M p*)_i <= 0 for all i, with equality on the
    support. Solved via exponential weights (Hedge) on the symmetric game.
    """
    n = len(agent_ids)
    if n == 0:
        return {}, {}
    max_abs = max((abs(v) for row in matrix for v in row), default=1.0) or 1.0
    norm = [[v / max_abs for v in row] for row in matrix]
    weights = [1.0 / n] * n
    avg_weights = [0.0] * n
    eta = math.sqrt(2.0 * math.log(max(n, 2)) / max(iterations, 1))

    burn = iterations // 4
    counted = 0
    for step in range(iterations):
        # Expected payoff of each pure strategy against current mixture
        payoffs = [sum(norm[i][j] * weights[j] for j in range(n)) for i in range(n)]
        max_p = max(payoffs)
        unnorm = [weights[i] * math.exp(eta * (payoffs[i] - max_p)) for i in range(n)]
        total = sum(unnorm)
        weights = [u / total for u in unnorm]
        if step >= burn:
            counted += 1
            for i in range(n):
                avg_weights[i] += weights[i]

    nash_w = [w / max(counted, 1) for w in avg_weights]
    # Clean near-zero numerical dust and renormalize
    nash_w = [w if w >= 1e-3 else 0.0 for w in nash_w]
    w_sum = sum(nash_w) or 1.0
    nash_w = [w / w_sum for w in nash_w]

    nash_scores = [sum(matrix[i][j] * nash_w[j] for j in range(n)) for i in range(n)]
    return (
        {agent_ids[i]: round(nash_w[i], 4) for i in range(n)},
        {agent_ids[i]: round(nash_scores[i], 2) for i in range(n)},
    )


def run_evaluation(
    n_deals: int = 200,
    lbr_deals: int = 80,
    seed: int = 20261126,
    blueprint_path: Path | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run the full Phase 6 evaluation and return (full_report, ratings_payload)."""
    pool = build_default_pool(blueprint_path)
    agent_ids = [a.agent_id for a in pool]
    deal_seeds, deals_digest = generate_deal_seeds(n_deals, seed=seed)
    lbr_seeds, lbr_digest = generate_deal_seeds(lbr_deals, seed=seed + 999)

    n = len(pool)
    matrix = [[0.0] * n for _ in range(n)]
    matchups: list[dict[str, Any]] = []
    headline: dict[str, Any] | None = None

    for i in range(n):
        for j in range(i + 1, n):
            res = run_duplicate_match(pool[i], pool[j], deal_seeds, rng_seed=seed + i * 31 + j)
            matchups.append(res)
            val = res["raw"]["mean_mbb_hand"]
            matrix[i][j] = val
            matrix[j][i] = round(-val, 2)
            if pool[i].agent_id == "blueprint" and pool[j].agent_id == "guest":
                headline = res

    elo = compute_elo_ratings(agent_ids, matrix)
    nash_weights, nash_scores = compute_nash_averaging(agent_ids, matrix)
    lbr_audits = {
        agent.agent_id: run_lbr_audit(agent, lbr_seeds, rng_seed=seed + 500 + idx)
        for idx, agent in enumerate(pool)
    }

    entries = []
    for agent in pool:
        aid = agent.agent_id
        lbr = lbr_audits[aid]
        entries.append({
            "agent_id": aid,
            "label": agent.label,
            "agent_type": agent.agent_type,
            "elo": elo[aid],
            "nash_avg_mbb_hand": nash_scores[aid],
            "nash_weight": nash_weights[aid],
            "lbr_lower_bound_mbb_hand": lbr["lbr_lower_bound_mbb_hand"],
            "lbr_ci95_mbb_hand": lbr["lbr_ci95_mbb_hand"],
        })
    entries.sort(key=lambda e: (-e["nash_avg_mbb_hand"], -e["elo"]))

    sample_size_note = (
        f"Preregistered duplicate evaluation: N={n_deals} mirrored deals ({2 * n_deals} HU hands per pair, "
        f"seed {seed}, deals SHA-256 {deals_digest[:12]}), plus LBR lower-bound audit on {lbr_deals} mirrored deals "
        f"({2 * lbr_deals} hands, off-tree pot sizes 0.5x/0.75x/1.5x/2.0x and all-in). "
        "Head-to-head margins alone can hide large holes (ACPC 2016 / LBR caution: always-folding loses 750 mbb/hand). "
        "Never claim one agent beats another unless the 95% confidence interval excludes 0; LBR is a lower bound on "
        "exploitability, never full exploitability."
    )

    full_report = {
        "schema": "dmh.eval-report/1",
        "ruleset_version": RULESET_VERSION,
        "format": "hu-duplicate",
        "blinds": [DEFAULT_SB, DEFAULT_BB],
        "starting_stack": DEFAULT_STACK,
        "preregistration": {
            "seed": seed,
            "duplicate_pairs": n_deals,
            "hands_per_matchup": 2 * n_deals,
            "deals_sha256": deals_digest,
            "lbr_duplicate_pairs": lbr_deals,
            "lbr_deals_sha256": lbr_digest,
        },
        "agents": agent_ids,
        "payoff_matrix_mbb_hand": matrix,
        "entries": entries,
        "headline_matchup": headline,
        "matchups": matchups,
        "lbr_audits": lbr_audits,
        "sample_size_note": sample_size_note,
    }

    ratings_payload = {
        "schema": "dmh.ratings/1",
        "status": "published",
        "ruleset_version": RULESET_VERSION,
        "format": "hu-duplicate",
        "duplicate_pairs": n_deals,
        "deals_sha256": deals_digest[:16],
        "note": sample_size_note,
        "entries": entries,
        "headline_matchup": headline,
        "payoff_matrix": {
            "agents": agent_ids,
            "units": "mbb/hand",
            "values": matrix,
        },
    }
    return full_report, ratings_payload
