"""Compile a small extensive-form game into flat arrays, then run tabular
CFR+ and exact best-response exploitability on it.

The compiler is the calibration core for the Kuhn and Leduc ladders: games
small enough to enumerate fit in memory, iterations run on plain lists, and
the best response is exact (per-infoset argmax over counterfactual values,
infosets resolved deepest-first under perfect recall). Hold'em does not
compile; the blueprint uses external-sampling MCCFR instead (solver.blueprint).
"""

from collections import defaultdict

TERMINAL, CHANCE, DECISION = 0, 1, 2


class Compiled:
    def __init__(self, game):
        self.kind = []
        self.player = []
        self.infoset = []      # infoset id per decision node, -1 elsewhere
        self.children = []     # child node ids
        self.probs = []        # chance probabilities (aligned with children)
        self.util = []         # player-0 utility at terminals, 0 elsewhere
        self.depth = []
        infosets = {}
        self.infoset_nodes = []

        def visit(state, depth):
            node = len(self.kind)
            self.depth.append(depth)
            if state.terminal():
                self.kind.append(TERMINAL)
                self.player.append(-1)
                self.infoset.append(-1)
                self.children.append(())
                self.probs.append(())
                self.util.append(state.utility0())
                return node
            chance = state.chance()
            if chance is not None:
                self.kind.append(CHANCE)
                self.player.append(-1)
                self.infoset.append(-1)
                self.util.append(0.0)
                self.children.append(())
                self.probs.append(())
                self.children[node] = tuple(visit(child, depth + 1) for _, child in chance)
                self.probs[node] = tuple(p for p, _ in chance)
                return node
            key = state.infoset()
            if key not in infosets:
                infosets[key] = len(self.infoset_nodes)
                self.infoset_nodes.append([])
            info = infosets[key]
            self.kind.append(DECISION)
            self.player.append(state.player())
            self.infoset.append(info)
            self.util.append(0.0)
            self.children.append(())
            self.probs.append(())
            self.infoset_nodes[info].append(node)
            kids_states = state.children()
            self.children[node] = tuple(visit(child, depth + 1) for _, child in kids_states)
            return node

        self.root = visit(game.root(), 0)
        self.players = game.players


def _regret_matching_plus(regrets):
    total = sum(regrets)
    if total > 0:
        return [r / total for r in regrets]
    n = len(regrets)
    return [1 / n] * n


def cfr_plus(game: Compiled, iterations: int):
    """Tabular CFR+ with linear average-strategy weighting. Returns average strategy.

    The recursion carries both reach probabilities: ``pi_self`` (the updating
    player's own strategy) weights the average-strategy sum, and ``pi_opp``
    (opponent and chance) weights the counterfactual regret update.
    """
    n_infosets = len(game.infoset_nodes)
    width = [len(game.children[nodes[0]]) for nodes in game.infoset_nodes]
    regret = [[0.0] * width[i] for i in range(n_infosets)]
    ssum = [[0.0] * width[i] for i in range(n_infosets)]
    kind, player, infoset, children, probs, util = (
        game.kind, game.player, game.infoset, game.children, game.probs, game.util)

    def cfr(node, pi_self, pi_opp, updating, weight):
        k = kind[node]
        if k == TERMINAL:
            u = util[node]
            return u if updating == 0 else -u
        if k == CHANCE:
            return sum(p * cfr(c, pi_self, pi_opp * p, updating, weight)
                       for p, c in zip(probs[node], children[node]))
        info = infoset[node]
        sigma = _regret_matching_plus(regret[info])
        mine = player[node] == updating
        values = [cfr(c, pi_self * s if mine else pi_self,
                      pi_opp if mine else pi_opp * s, updating, weight)
                  for s, c in zip(sigma, children[node])]
        node_value = sum(s * v for s, v in zip(sigma, values))
        if mine:
            r = regret[info]
            row = ssum[info]
            for a in range(len(values)):
                r[a] = max(0.0, r[a] + pi_opp * (values[a] - node_value))
                row[a] += weight * pi_self * sigma[a]
        return node_value

    for t in range(1, iterations + 1):
        for updating in range(game.players):
            cfr(game.root, 1.0, 1.0, updating, t)
    return average_strategy(ssum)


def average_strategy(ssum):
    strategy = []
    for row in ssum:
        total = sum(row)
        n = len(row)
        strategy.append([x / total for x in row] if total > 0 else [1 / n] * n)
    return strategy


def policy_value(game: Compiled, strategy) -> float:
    """Expected utility for player 0 when both players follow ``strategy``."""
    def value(node):
        k = game.kind[node]
        if k == TERMINAL:
            return game.util[node]
        if k == CHANCE:
            return sum(p * value(c) for p, c in zip(game.probs[node], game.children[node]))
        row = strategy[game.infoset[node]]
        return sum(s * value(c) for s, c in zip(row, game.children[node]))

    return value(game.root)


def best_response(game: Compiled, strategy, br_player: int) -> float:
    """Exact best-response value for ``br_player`` against ``strategy``.

    Counterfactual values are accumulated per infoset with infosets resolved
    deepest-first, which is exact under perfect recall.
    """
    # Reach weight of chance and the opponent at every node.
    reach = [0.0] * len(game.kind)
    reach[game.root] = 1.0
    order = [game.root]
    for node in order:  # BFS/DFS over the tree: parents precede children
        order.extend(game.children[node])
        k = game.kind[node]
        if k == CHANCE:
            for p, c in zip(game.probs[node], game.children[node]):
                reach[c] = reach[node] * p
        elif k == DECISION and game.player[node] != br_player:
            row = strategy[game.infoset[node]]
            for s, c in zip(row, game.children[node]):
                reach[c] = reach[node] * s
        elif k == DECISION:
            for c in game.children[node]:
                reach[c] = reach[node]

    # Group best-responder states by infoset, deepest infosets first.
    by_infoset = defaultdict(list)
    for node in order:
        if game.kind[node] == DECISION and game.player[node] == br_player:
            by_infoset[game.infoset[node]].append(node)
    resolved = {}  # infoset id -> chosen action index
    memo = {}

    def value(node):
        if node in memo:
            return memo[node]
        k = game.kind[node]
        if k == TERMINAL:
            u = game.util[node]
            result = u if br_player == 0 else -u
        elif k == CHANCE:
            result = sum(p * value(c) for p, c in zip(game.probs[node], game.children[node]))
        elif game.player[node] == br_player:
            result = value(game.children[node][resolved[game.infoset[node]]])
        else:
            row = strategy[game.infoset[node]]
            result = sum(s * value(c) for s, c in zip(row, game.children[node]))
        memo[node] = result
        return result

    for info in sorted(by_infoset, key=lambda i: -max(game.depth[n] for n in by_infoset[i])):
        width = len(game.children[by_infoset[info][0]])
        cfv = [0.0] * width
        for node in by_infoset[info]:
            w = reach[node]
            if w == 0.0:
                continue
            for a, child in enumerate(game.children[node]):
                cfv[a] += w * value(child)
        resolved[info] = max(range(width), key=lambda a: cfv[a])
        memo.clear()  # values above an unresolved infoset may change once it resolves
    return value(game.root)


def nash_conv(game: Compiled, strategy) -> float:
    """BR0 + BR1 in game-value units (OpenSpiel's convention); 0 at equilibrium."""
    return best_response(game, strategy, 0) + best_response(game, strategy, 1)


def exploitability(game: Compiled, strategy) -> float:
    """nash_conv / 2; 0 at a Nash equilibrium."""
    return nash_conv(game, strategy) / 2
