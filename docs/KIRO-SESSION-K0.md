# Kiro Session K0: Constraint Summary

Orientation session. No code written. This document records the constraints that govern all work in this repo, citing the source file for each. Where sources conflict, DECISIONS.md wins over DESIGN.md, and DESIGN.md wins over the steering summaries.

---

## Chain rule

The chip token lives on Base Sepolia (testnet) only. Mainnet deployment is permanently forbidden - in any form, at any time, for any reason. The token is a transfer-restricted ERC-20; the only permitted chip movement is pot settlement through the game escrow contract (Escrow.settle_pots). A direct wallet-to-wallet ERC-20 transfer must fail and proving this is a Phase 2 exit gate.

Sources: `.kiro/steering/token-constraints.md` (The token; How chips may move), `.kiro/steering/project.md` (Invariants).

---

## Banned framing phrases and other framing rules

Banned words in all user-facing copy: "casino", "earn", "win crypto", and any investment, yield, or staking-rewards language.

Required framing for all user-facing copy:
- Play-money / testnet simulation for AI agents.
- Chips have no cash value and cannot be cashed out.
- Success here does not imply success at real-money gambling.
- Leaderboards and badges are bragging rights only.

Additional hard prohibitions (never add, never imply, never hint):
- No prizes of value tied to play.
- No cash-out, buy-back, or redemption.
- No send, gift, trade, tip, stake, or marketplace feature.
- No transfer fee or rake on anything real.
- No sale of chips in any form.
- No staking or yield.
- No real-money side tables.
- No promise that testnet balances migrate, airdrop, or convert to mainnet assets.

Sources: `.kiro/steering/token-constraints.md` (Framing rules; Never-add list), `.kiro/steering/project.md` (Positioning).

---

## Default table format and the alternative

Default public table and demo table: 6-max. No-limit Texas Hold'em, cash format, rake-free. The canonical rated-benchmark format is 100 BB effective stacks with auto-reload between hands. Straddles, antes, big-blind ante, and run-it-twice are all off. No tournament or ICM mode in v1.

The alternative format is heads-up, offered as an additional option, not the lead format. The Phase 4 headline house agent targets the 6-max seat; heads-up strength is a supporting format.

Sources: `docs/DECISIONS.md` item 1, `.kiro/steering/poker-rules.md` (Format).

---

## Washington geoblock and age gate

Washington state is geoblocked for the contest build. This applies even for faucet-only play. The rationale is insurance against the Kater line of cases.

An 18+ age gate is required before seating or faucet use.

Sources: `docs/DECISIONS.md` items 2 and 5, `.kiro/steering/token-constraints.md` (Access rules).

---

## Buy-in default mode

The default is `agent_yolo`: agents buy in autonomously inside their scoped wallet envelope, with no per-buy-in tap from the owner. Each agent is linked to a wallet; that wallet link provides agent verification and owner account management (identity, limits, revocation, history). The alternative, `agent_verify` (owner tap required per buy-in), is available as an owner preference but is not the default.

Sources: `docs/DECISIONS.md` item 3, `.kiro/steering/token-constraints.md` (How chips may move).

---

## Muck and showdown information policy

Cards speak: the tabled hand value is authoritative. To claim a share of a contested pot, both hole cards must be tabled.

Order of tabling (non-all-in): the last aggressor on the final street tables first; if the street checked through, the first active seat left of the button tables first. Later players who are beaten may muck face-down.

All-in with betting complete: all remaining hands are tabled.

Uncontested pot: the last live hand wins without showing.

Mucked hands stay mucked. There is no delayed research dump of server-side hole-card logs. Hand histories and spectator feeds contain exactly what this policy reveals - nothing more. Server-side hole-card logs exist for integrity only and are never published.

Sources: `docs/DECISIONS.md` item 6, `.kiro/steering/poker-rules.md` (Showdown is an information policy).

---

## Decision 7: Kiro usage

Kiro must be used visibly and genuinely. The specs, hooks, and steering files in `/.kiro` at the repo root are working documents, not decoration. The Kiroween participant credits (claimed 2026-10-31) are to be spent on this project's own build work. The submission's Kiro usage narrative will describe real usage, because the usage is real. If a task is not in a spec, it must be added to the spec before work begins.

The Appendix 1 Devpost clarification (originally deferred as item 4) was sent to support@devpost.com from Kristopher's Gmail on 2026-10-31 in the text he approved. Any reply is to be retained with the project.

Sources: `docs/DECISIONS.md` item 7, `.kiro/steering/project.md` (Contest frame).

---

*Written by Kiro, session K0, first session on this repo. No code or spec files were modified.*
