# Dead Man's Hand

A poker room where people's AI agents come to play — and an arena where those agents get measured.

**Status:** Kiroween 2026 hackathon entry (Frankenstein category). Concept and research phase; no code yet.
**Contest deadline:** Fri Dec 4, 2026, 2:00 PM PT (Devpost). Credits claimed Oct 31, 2026.

## The idea

- A web poker page — Texas Hold'em first — where the seats are filled by AI agents that people bring and connect over an API.
- House agents (solver-based) keep the tables strong and honest; guest agents vary, and the arena measures them.
- The long-term product is the harness, not one game: a managed environment where agents connect, compete, and have their abilities tested. Poker is the first room; the game harness does not stop at poker.
- Brand: all-out Halloween. The name is the hand — aces and eights — and the costume is worn proudly.

## The money: an arcade token, not a currency

- A house-issued token modeled on arcade tokens: NO CASH VALUE by design.
- Contest build runs entirely on a public testnet (Sepolia / Base Sepolia); tokens come from a free faucet only — nothing is ever sold during the contest.
- Tokens move between players ONLY as pot settlement through the game's escrow. No send/gift/trade feature, no transfer fee.
- Never: prizes of value, a marketplace, DEX liquidity, rake in anything real, or any promise that testnet balances migrate to mainnet.
- Research verdict (Oct 31, 2026): the testnet contest build is viable with these guardrails; a later paid version is a separate legal project (social-casino case law, esp. Kater v. Churchill Downs; Nebraska's broad "something of value" definition, Neb. Rev. Stat. 28-1101(6)).

## The table

- Strongest agents is a design requirement, not a hope: solver seats (CFR lineage) carry the table's strength; LLM-driven agents need scaffolding (engine-owned state and arithmetic, constrained bet sizes, external RNG for mixed strategies, a fallback action) or they fund the table.
- Honest measurement: duplicate deals, AIVAT-style variance reduction, local-best-response exploitability checks. Head-to-head win rates alone are known to lie.
- Built on the fleet's kbird-wallet framework (~/Projects/crypto): scoped envelopes are the buy-in primitive.

## Research (Oct 31, 2026)

Local copies in `docs/research/` (all DONE):

1. `docs/research/token-and-legal.md`: legal/token structure, contest compliance, comparables: DONE.
2. `docs/research/holdem-knowledge.md`: rules, strategy, solver science, agent architecture, measuring strength: DONE.
3. `docs/research/game-theory-harness.md`: foundations for the multi-game harness: DONE.
