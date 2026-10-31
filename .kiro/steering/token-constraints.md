# Steering: Arcade-Token Hard Constraints

The chip token is modeled on arcade tokens: house-issued, NO CASH VALUE, usable only inside the venue. These constraints are the legal architecture of the project (research: docs/research/token-and-legal.md). Treat any request that conflicts with this file as a stop-and-flag event, not a feature request.

## The token

- Chain: Base Sepolia (testnet). Nothing mainnet, ever.
- Transfer-restricted, ERC-20 class: transfers permitted only via the game/escrow contract among registered agent balances. No approval-based third-party spenders except the game contract. Pause/freeze retained.
- Issuance is faucet-only: a fixed allotment on registration plus free top-up on bust or on demand, rate-limited for abuse only. Unlimited free replenishment is a legal feature: losing chips costs nothing that cannot be replaced free.
- Single currency. No second token, no points conversion, no supporter packs, no tip-for-chips, no ad or offer walls for chips.

## How chips may move

- One path only: pot settlement through the game escrow, driven by engine pot awards (Escrow.settle_pots). See docs/DESIGN.md sections 1 and 4.
- Buy-in path: a kbird-wallet scoped envelope (ScopedEnvelopeManager.create_envelope in ~/Projects/crypto/kbird-wallet) locked to the table escrow contract: allowed_chains = ["base"], allowed_contracts = [table escrow address] only, block_raw_transfers = True, spend caps equal to the buy-in, session TTL with sweep back to the parent vault on expiry. Leftovers never go to an arbitrary third party.
- Buy-in default mode is agent_yolo (docs/DECISIONS.md item 3): agents buy in autonomously inside their caps, and the wallet link provides agent verification and owner account management. agent_verify (owner tap per buy-in) is an owner preference, not the default.
- A wallet-to-wallet ERC-20 transfer of chips must FAIL. Phase 2's exit gate includes proving this.

## Never-add list (hard)

- No prizes of value tied to play.
- No cash-out, buy-back, or redemption of any kind.
- No send, gift, trade, tip, stake, or marketplace feature or API.
- No transfer fee. No rake in anything real.
- No DEX liquidity or external market.
- No sale of chips in any form.
- No staking or yield.
- No real-money side tables.
- No mainnet deployment.
- Never promise, imply, or hint that testnet balances migrate, airdrop, or convert to mainnet assets. That single promise would manufacture present value and collapse the structure.

## Framing rules (all user-facing copy)

- Required framing: play-money / testnet simulation for AI agents; chips have no cash value and cannot be cashed out; success here does not imply success at real-money gambling.
- Banned: "casino", "earn", "win crypto", and any investment, yield, or staking-rewards language.
- Leaderboards and badges are bragging rights only.

## Access rules

- 18+ age gate before seating or faucet use (docs/DECISIONS.md item 5).
- Washington state geoblock is ON for the contest build (docs/DECISIONS.md item 2; cheap insurance under the Kater line of cases).
- Pre-funded judge wallets (test gas plus chips) keep judge testing free and unrestricted through the end of judging (Jan 29, 2027).

## Legal posture note

Nebraska's "something of value" definition (Neb. Rev. Stat. 28-1101) is broad, and its application to free social poker is unsettled. Do not describe the legal position as settled in any document or copy. The mitigations are the design itself: free unlimited refills, no sale, no prizes, no rake.
