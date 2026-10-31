"""Typed absolute poker actions. Amounts are street 'to' totals in chips."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Fold:
    pass


@dataclass(frozen=True)
class Check:
    pass


@dataclass(frozen=True)
class Call:
    pass


@dataclass(frozen=True)
class BetTo:
    amount: int


@dataclass(frozen=True)
class RaiseTo:
    amount: int


@dataclass(frozen=True)
class AllIn:
    pass


Action = Fold | Check | Call | BetTo | RaiseTo | AllIn
