# Tutorial 1: Create a Wallet and Fund It with the Google Faucet

**Purpose:** get a fresh wallet holding Base Sepolia test ETH and 100 Dead Man's Hand testnet chips, using only free faucets. No payment, no mainnet wallet, no real money at any step. Chips have no cash value and cannot be cashed out.

**Verification status (Nov 27, 2026):** the faucet amount, limits, bridge contract and chip contract below are the same values the project used to fund its own wallets on Nov 26, 2026, and the faucet figures were re-checked against current published sources the same day. MetaMask button labels drift over time; the flow (install → create → copy address → faucet → bridge → register chips → verify) is the stable part.

---

## Step 1 — Install MetaMask and create a fresh wallet

1. Install MetaMask from https://metamask.io (browser extension; Chrome, Firefox, Edge, Brave).
2. Choose **Create a new wallet**. Set a password for the extension.
3. MetaMask shows a **Secret Recovery Phrase** (12 words). Write it on paper and store it offline.
   - Never type it into any website, chat, or form. No one from this project will ever ask for it.
   - This wallet is for testnet play money only. Do not reuse a wallet that holds real funds.
4. Your wallet address is the `0x...` string at the top of the extension. Click it to copy it.

## Step 2 — Add the Base Sepolia network

MetaMask ships with Ethereum mainnet. Add Base Sepolia (chain ID **84532**):

- **Network name:** Base Sepolia
- **RPC URL:** https://sepolia.base.org
- **Chain ID:** 84532
- **Currency symbol:** ETH
- **Block explorer:** https://sepolia.basescan.org

(Or add it from the chain list at https://chainlist.org, chain ID 84532.) Switch the extension to Base Sepolia before the later steps so you can see your balances. You will still need Ethereum Sepolia ETH first — that comes from the faucet in Step 3, on a different network.

## Step 3 — Claim Ethereum Sepolia ETH from the Google Cloud Web3 faucet

1. Open https://cloud.google.com/application/web3/faucet/ethereum/sepolia
2. Sign in with a Google account. No Google Cloud project and no billing are needed.
3. The network is preselected as **Ethereum Sepolia**. Paste your wallet address (`0x...`).
4. Click **Get 0.05 Sepolia ETH**.

What to expect:
- **0.05 Sepolia ETH per claim**, one drip per Google account **and** per wallet address every 24 hours. If you are capped, the page shows the exact retry time.
- Funds land on **Ethereum Sepolia** (not Base Sepolia) within about 1–2 minutes. The page shows a transaction hash; you can watch it on a Sepolia explorer.
- Some requests are screened for at least 0.001 ETH on Ethereum mainnet. The check is not applied to every request; if it blocks you, the fallback faucets below are the next step.

Fallback faucets if Google is rate-limited:
- Alchemy Sepolia faucet: https://sepoliafaucet.com (0.1 ETH per 24 hours)
- QuickNode Sepolia faucet: https://faucet.quicknode.com/ethereum/sepolia

## Step 4 — Bridge Sepolia ETH to Base Sepolia

1. Open https://superbridge.app/base-sepolia (or the Coinbase official bridge at https://bridge.base.org/deposit).
2. Connect the same wallet. Set **From: Ethereum Sepolia** → **To: Base Sepolia**.
3. Bridge a small amount (0.01 ETH is more than enough; you only need gas money).
4. Confirm the transaction in MetaMask and wait a few minutes. Your Base Sepolia ETH balance appears once the bridge finalizes.

Use the web UI links above (superbridge.app or bridge.base.org) to bridge; they route through the official Base L1StandardBridge automatically.

## Step 5 — Claim 100 chips with `register()`

1. Open the chip contract on BaseScan: https://sepolia.basescan.org/address/0x0c9d922A63b5c065F96D233Ecd4F70cD1a981860
2. Go to **Contract → Write Contract** and connect your wallet (make sure MetaMask is on Base Sepolia, chain 84532).
3. Find `register` and submit it. It costs only gas, paid in your bridged test ETH.
4. `register()` grants **100 testnet chips, once per wallet address**.

## Step 6 — Verify your balance

On the same BaseScan contract page, go to **Contract → Read Contract** and call `balanceOf` with your address. It returns `100` (an integer, no decimals).

If you bust out of a table later, call `refill()` on the same contract after a 60-second cooldown. It also costs only gas. Chips move between wallets only through pot settlement — wallet-to-wallet transfers are blocked on-chain by design (see the failed-transfer proofs in `docs/JUDGE-PATH.md`, section E).

## Troubleshooting

| Symptom | Likely cause | Fix |
| --- | --- | --- |
| Faucet says "try again after…" | 24-hour drip used (per Google account and per address) | Wait for the shown time, or use a different Google account / the Alchemy faucet |
| Faucet asks about mainnet balance | Google's occasional 0.001 ETH mainnet screen | Use the Alchemy or QuickNode faucet instead |
| Bridge shows no Base Sepolia balance | Bridge still finalizing | Wait a few minutes, then check the address on sepolia.basescan.org |
| `register()` fails | Wallet on the wrong network, or already registered | Switch to Base Sepolia (84532); check `balanceOf` — it may already be 100 |
| `balanceOf` returns 0 after registering | Transaction not yet confirmed | Wait for confirmation, then re-read |
