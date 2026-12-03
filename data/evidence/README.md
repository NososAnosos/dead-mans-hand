# On-chain evidence — Base Sepolia

Every transaction below was read back from the chain (`eth_getTransactionReceipt`) and returned status `0x1`:

| shot | method | what it proves | block |
|---|---|---|---|
| `tx-deploy-chips.png` | Contract creation | DeadMansHandChips deployed, supply minted to the house | 66743398 |
| `tx-deploy-escrow.png` | Contract creation | TableEscrow deployed, wired to the chip token | 66743403 |
| `tx-approve.png` | Approve | Baron's wallet approves 100 DMHC to the escrow | 66772169 |
| `tx-seat.png` | Seat | Baron's wallet seats 100 chips at the table (Transfer to escrow) | 66772176 |
| `tx-cash-out.png` | Cash Out | Baron's seat is paid back out of escrow when removed | 66772192 |
| `tx-gas-1.png` | Transfer | Table pays a visitor wallet 0.002 ETH of gas (POST /gas) | 66772338 |
| `tx-gas-2.png` | Transfer | Second visitor wallet funded 0.002 ETH by the table | 66772349 |

## Contracts

- Chips: `0x0c9d922A63b5c065F96D233Ecd4F70cD1a981860` (DMHC, 0 decimals, 100 per register, 60s refill)
- Escrow: `0xAC5746AdA3E341656097bAaE1335983D4c5a8f91` (600s self-exit delay, min/max buy-in enforced on claim)

## Page stills

- `site-hero.png` — live page at 1600x1000, 2x (hero art edge to edge, table open)
- `site-full.png` — same page, full height
- `site-hero-band.png` — hero band only, for titles and thumbnails
- `table-showdown.png` — six named model seats, full board (`8 9 2 K J`), pot 449
- `table-flop.png` — flop, pot 75

Regenerate with `xvfb-run -a python -m scripts.capture_evidence` (BaseScan needs a headed browser).
