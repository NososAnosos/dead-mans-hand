"""Kuhn and Leduc poker as small extensive-form games.

States are immutable and expose the interface solver.tree compiles:
``terminal()``, ``chance()`` (list of (probability, child) or None),
``player()``, ``infoset()``, ``children()`` (list of (label, child)) and
``utility0()`` (net chips for player 0 at terminal nodes; zero-sum).

Parameters match OpenSpiel's ``kuhn_poker`` and ``leduc_poker`` so the
uniform-policy nash-convergence values agree exactly (see tests): antes 1,
Kuhn bets 1 with no raises; Leduc bets 2 in round 1 and 4 in round 2 with at
most one raise per round (two bet levels).
"""

from dataclasses import dataclass, replace

KUHN_CARDS = "JQK"


@dataclass(frozen=True)
class KuhnState:
    deal: tuple | None = None  # (player0 card, player1 card) as indices into KUHN_CARDS
    history: str = ""

    def terminal(self):
        return self.deal is not None and self.history in ("cc", "cbc", "cbf", "bc", "bf")

    def chance(self):
        if self.deal is not None:
            return None
        return [(1 / 6, KuhnState((a, b), "")) for a in range(3) for b in range(3) if a != b]

    def player(self):
        # Player 0 acts at "" and "cb"; player 1 acts at "c" and "b".
        return 0 if self.history in ("", "cb") else 1

    def infoset(self):
        return (self.player(), self.deal[self.player()], self.history)

    def children(self):
        second = "b" if self.history in ("", "c") else "f"
        return [("check/call", KuhnState(self.deal, self.history + "c")),
                ("bet/fold", KuhnState(self.deal, self.history + second))]

    def utility0(self):
        if self.history == "cbf":
            return -1.0  # antes only; player 0 folded to the bet
        if self.history == "bf":
            return 1.0
        pot = 2.0 if self.history in ("cbc", "bc") else 1.0
        winner = 0 if self.deal[0] > self.deal[1] else 1
        return pot * (1 if winner == 0 else -1)


class Kuhn:
    players = 2

    def root(self):
        return KuhnState()


LEDEUC_DECK = tuple((rank, suit) for rank in range(3) for suit in range(2))  # 6 cards


@dataclass(frozen=True)
class LeducState:
    cards: tuple | None = None    # (player0 card, player1 card, board) deck indices; board None until round 2
    stage: str = "deal"           # deal -> bet -> board -> bet -> over
    round: int = 0
    done: tuple = ()              # completed round histories
    rhist: str = ""               # current round history
    contrib: tuple = (1, 1)       # total contributions including antes
    to_call: int = 0
    level: int = 0                # bet levels used this round (bet=1, raise=2)
    actor: int = 0
    folder: int | None = None     # set on fold terminals

    def terminal(self):
        return self.stage == "over"

    def chance(self):
        if self.stage == "deal":
            return [(1 / 30, replace(self, cards=(a, b, None), stage="bet"))
                    for a in range(6) for b in range(6) if a != b]
        if self.stage == "board":
            rest = [i for i in range(6) if i not in self.cards[:2]]
            return [(1 / 4, replace(self, cards=(*self.cards[:2], board), stage="bet", round=1,
                                    rhist="", level=0, to_call=0, actor=0)) for board in rest]
        return None

    def player(self):
        return self.actor

    def infoset(self):
        board = self.cards[2] if self.cards[2] is not None else -1
        return (self.actor, self.cards[self.actor], board, *self.done, self.rhist)

    def _bet_size(self):
        return 2 if self.round == 0 else 4

    def children(self):
        size = self._bet_size()
        out = []
        if self.to_call == 0:
            out.append(("check", replace(self, rhist=self.rhist + "k")._advance()))
            if self.level == 0:
                out.append(("bet", replace(self, rhist=self.rhist + "b", level=1,
                                           to_call=size, contrib=self._put(size), actor=1 - self.actor)))
        else:
            out.append(("fold", replace(self, stage="over", folder=self.actor)))
            out.append(("call", replace(self, rhist=self.rhist + "c",
                                        contrib=self._put(self.to_call), to_call=0)._advance()))
            if self.level == 1:
                out.append(("raise", replace(self, rhist=self.rhist + "r", level=2,
                                             to_call=size, contrib=self._put(self.to_call + size),
                                             actor=1 - self.actor)))
        return out

    def _put(self, amount):
        contrib = list(self.contrib)
        contrib[self.actor] += amount
        return tuple(contrib)

    def _advance(self):
        """Apply round-end transitions after a check or call."""
        closed = self.rhist.endswith("c") or self.rhist == "kk"
        if not closed:
            return replace(self, actor=1 - self.actor)  # first check: the other player acts
        if self.round == 0:
            return replace(self, stage="board", done=(*self.done, self.rhist))
        return replace(self, stage="over", done=(*self.done, self.rhist))

    def utility0(self):
        if self.folder is not None:
            winner = 1 - self.folder
            return self.contrib[1 - winner] * (1 if winner == 0 else -1)
        c0, c1, board = (LEDEUC_DECK[i] for i in self.cards)
        if c0[0] == board[0]:
            winner = 0
        elif c1[0] == board[0]:
            winner = 1
        elif c0[0] == c1[0]:
            return 0.0  # split: both hold the two copies of one rank
        else:
            winner = 0 if c0[0] > c1[0] else 1
        return self.contrib[1 - winner] * (1 if winner == 0 else -1)


class Leduc:
    players = 2

    def root(self):
        return LeducState()
