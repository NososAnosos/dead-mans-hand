# Deployments (Base Sepolia, chain 84532, testnet only)

Every file in this directory is public and safe to commit: addresses, transaction hashes, ABIs and explorer links. Nothing here contains a key. Keys live only in the gitignored, mode 0600 files at the repo root (`.env` for the house wallet, `.judge-wallets.env` for judge wallets).

| File | Written by | Contents |
| --- | --- | --- |
| `base-sepolia.json` | `python -m scripts.deploy_testnet` | Chips and escrow addresses, deploy and wiring transactions, the creation bytecode hash and on-chain constants |
| `abi/*.json` | the deploy step | ABIs for `DeadMansHandChips` and `TableEscrow` |
| `archive/` | `deploy_testnet --force` | Earlier deployment records, kept when a new pair replaces them |
| `base-sepolia-judges.json` | `python -m scripts.judge_wallets` | Judge wallet addresses with their gas and faucet-registration transactions |
| `evidence/escrow-exit-live-*.json` | `python -m scripts.escrow_agent` against `gateway.lobby --escrow` | A live escrow table: on-chain buy-ins, per-hand checkpoints, a disconnect payout and a table-close payout, with final balances read back from the chain |
| `evidence/phase2-exit-*.json` | `./run-live-rehearsal.sh` | Verdict for each Phase 2 exit clause, with every transaction and BaseScan link |

Chips are play money with no cash value. They can't be transferred wallet to wallet. They move only as pot settlement through the escrow. Nothing in this project runs on mainnet.
