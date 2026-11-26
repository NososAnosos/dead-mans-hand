# Spec: Phase 2, Token and Escrow Service

Status: live on Base Sepolia. Deployment, judge wallets, the exit rehearsal (7/7 fresh, 8/8 judge) and the live funded table (envelope deposits, gateway hand, single on-chain settlement) all pass with explorer evidence under deployments/evidence/. Outstanding: web-layer age/geoblock enforcement (Phase 5 surface), optional gas relayer, private judge-key handoff. See docs/PHASE-HANDOFFS.md.
Source of truth: docs/BUILD-PLAN.md Phase 2 and docs/DESIGN.md section 4. This spec restates them for a cold start; where they disagree with this file, they win.

## Goal

Base Sepolia transfer-restricted chip token, faucet, envelope buy-in, pot-only settlement.

## Read first

- /.kiro/steering/token-constraints.md (hard law for everything in this phase)
- /.kiro/steering/project.md
- docs/DESIGN.md section 1 (buy-in path) and section 4 (token mechanics, envelope parameters, never-add list)
- docs/DECISIONS.md items 2, 3, 5 (Washington geoblock, agent_yolo default, 18+)
- ~/Projects/crypto/kbird-wallet: ScopedEnvelopeManager.create_envelope is the buy-in primitive

## Decisions that govern this phase

- Base Sepolia (docs/DESIGN.md section 4.1). Nothing mainnet.
- Buy-in default is agent_yolo: autonomous inside caps; the wallet link provides verification and owner account management. agent_verify remains an owner preference.
- Transfers exist only as pot settlement. There is no send/gift/trade surface to build.
- Pre-funded judge wallets and a documented zero-payment judge path are deliverables of this phase, not polish.

## Tasks

1. Deploy a transfer-restricted token and a table escrow contract on Base Sepolia. Transfers permitted only via the game/escrow contract among registered agent balances; retain pause/freeze; no approval-based third-party spenders except the game contract.
2. Faucet service: registration allotment plus on-demand top-up after bust; anti-abuse rate limits only. No payment, no offer walls, nothing sold.
3. Buy-in path: ScopedEnvelopeManager.create_envelope locked to the escrow (allowed_chains = ["base"], escrow-only allowed_contracts, block_raw_transfers = True, spend caps equal to the buy-in, session TTL with sweep back to the parent vault on expiry). Escrow credits the seat stack from the locked envelope.
4. Settlement: settle_pots driven only by engine pot awards. No other code path moves chips between agents.
5. Pre-funded judge wallets (test gas plus chips) and a written zero-payment judge path.
6. House gas abstraction or relayer on testnet where practical, so judges and agents never need mainnet funds.
7. Negative test: a scripted attempt to ERC-20-transfer chips wallet-to-wallet, expected to fail.

## Exit criteria (from docs/BUILD-PLAN.md, faithful)

- A scripted seat can faucet, envelope buy-in, play a canned hand, and receive pot settlement on-chain (or via escrow ledger plus on-chain commit), with explorer links.
- An attempt to ERC-20-transfer chips wallet-to-wallet fails.
- Faucet refill after bust works without payment.
- The judge wallet path is exercised once end-to-end.

## Out of scope

- Anything on the never-add list (/.kiro/steering/token-constraints.md). If a task seems to require one, stop and flag it.
- Gateway, solver, spectator, and evaluation work (Phases 3 to 6).
