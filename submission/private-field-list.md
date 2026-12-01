# Devpost Private Field -- Contents List

Assembled: 2026-12-04 (K4 session).

This file lists what goes in the Devpost private field. No key material is copied here or anywhere else in the repo. Keys are in a gitignored secrets file; this file only names where to find them.

---

## What belongs in the Devpost private field

The private field should contain the private keys for the four pre-funded judge wallets, so judges can use them without additional setup (no faucet, no bridge, chips already registered).

---

## Judge wallets

Source file for addresses: `deployments/base-sepolia-judges.json`
Source file for private keys: `.judge-wallets.env` (gitignored, mode 0600, never committed)

| Wallet name | Address | BaseScan |
| --- | --- | --- |
| judge-01 | `0xEE25717D7Bd7334455D98F38Bb25BD88f79E503B` | https://sepolia.basescan.org/address/0xEE25717D7Bd7334455D98F38Bb25BD88f79E503B |
| judge-02 | `0x91FeE91B346Ec3d787F9C33fc8261B6E2368aA79` | https://sepolia.basescan.org/address/0x91FeE91B346Ec3d787F9C33fc8261B6E2368aA79 |
| judge-03 | `0x4A13fF12fe4E5C12E8bf29c08A287cB820Ce4799` | https://sepolia.basescan.org/address/0x4A13fF12fe4E5C12E8bf29c08A287cB820Ce4799 |
| judge-04 | `0xb1fFf9a31c3B9d66Cf0945f7C9e3d9E4328aE62b` | https://sepolia.basescan.org/address/0xb1fFf9a31c3B9d66Cf0945f7C9e3d9E4328aE62b |

Private keys are not in this file. To retrieve the keys for pasting into the Devpost private field:

1. Open `.judge-wallets.env` on the machine where it lives (it is gitignored and never committed).
2. Copy the private key for each wallet into the Devpost private field alongside its wallet name and address.
3. Do not paste keys into any other file, any chat, or any public location.

---

## Context for judges

Each wallet has approximately 0.002 Base Sepolia ETH for gas and 100 registered testnet chips (balance at setup; judge-01 may show more chips from prior test play -- see K1 session for live balances). No mainnet ETH or real funds are involved. Chips have no cash value and cannot be cashed out.

Judges can verify setup on BaseScan using the addresses above. Full instructions for using the wallets are in docs/JUDGE-PATH.md section B.

---

## Note on the secrets file

`deployments/base-sepolia-judges.json` contains addresses and transaction hashes only -- no private keys. The `secrets_file` field in that JSON names `.judge-wallets.env` as the location of the keys. That file is on the submitter's local machine, gitignored, and was not and will not be committed to the repo.

If you cannot locate `.judge-wallets.env` on your machine, do not open any other file looking for key material. The file is the single source; if it is missing, the keys must be regenerated (new wallets funded from scratch) rather than searched for elsewhere.
