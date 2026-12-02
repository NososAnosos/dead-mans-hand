# WalletConnect Sign-In (Table App)

## Why
When the Dead Man's Hand table is embedded in an iframe on `kbird.ai/dead-mans-hand` (`/dmh-table/`), mobile/extension wallets such as Rainbow Wallet do not inject `window.ethereum` into the iframe. WalletConnect lets players scan a QR code with their mobile wallet and complete the existing SIWE flow without browser injection.

## What Changed
- `web/package.json`: added `@walletconnect/ethereum-provider` (`^2.26.1`) and included `web/src/walletConnect.js` in the `prebuild` copy-lint step.
- `web/src/walletConnect.js`: lazy-initializes a singleton `EthereumProvider` configured for **Base Sepolia** (`chainId: 84532`) with `showQrModal: true` and `VITE_WALLETCONNECT_PROJECT_ID`.
- `web/src/App.jsx`:
  - Extracted a shared `signInWithProvider(provider, label)` helper that runs the unchanged SIWE flow (`GET auth/siwe-nonce?address=...`, `personal_sign`, `POST auth/siwe-verify?attest=18`).
  - Kept the injected `window.ethereum` path (`Browser wallet`), added `WalletConnect` alongside it, and kept `Start demo session` working.
  - When `VITE_WALLETCONNECT_PROJECT_ID` is unset or empty, the WalletConnect button renders in a clear disabled `"WalletConnect (not configured yet)"` state and does not crash or block browser-wallet / demo sign-in.
  - On `Sign out`, any active WalletConnect session is disconnected in addition to clearing `localStorage` auth keys.
- `web/src/styles.css`: added `.wc-unconfigured` helper note styling matching the existing dusty-amber / charcoal theme.

## Sign-in domain (iframe)

EIP-4361 binds the message to the site the player is signing in from, so the
message must name the page's own origin — `deadmanshand.pages.dev` standalone,
`kbird.ai` inside the marketing page's `/dmh-table/` iframe. The app sends
`window.location.hostname` on `GET auth/siwe-nonce?address=...&domain=...`;
`gateway/siwe.py` accepts only `ALLOWED_DOMAINS` (`deadmanshand.pages.dev`,
`kbird.ai`, `www.kbird.ai`) and falls back to the default domain for anything
else. Verification rejects a domain outside that list, and a message whose
`URI:` names a different host, even with a valid signature.

WalletConnect and the injected-wallet path share this flow, so both work in the
embed once the lobby and the bundle are deployed together.

## Packages Added
- `@walletconnect/ethereum-provider` (in `web/package.json`)

## Configuration
Set the Reown / WalletConnect Cloud project ID at build time via `VITE_WALLETCONNECT_PROJECT_ID`:

```bash
cd web
VITE_WALLETCONNECT_PROJECT_ID=your_project_id_here npm run build
```

If `VITE_WALLETCONNECT_PROJECT_ID` is not set, the build still succeeds and the app falls back to the unconfigured UI state for WalletConnect.

## Build & Verify
1. Build the table app (runs `scripts/lint_copy.py` in `prebuild` and outputs to `spectator/app/`):
   ```bash
   cd web && npm run build
   ```
2. Verify relative asset paths in `spectator/app/index.html` (`base: "./"` in `web/vite.config.js`):
   ```bash
   grep -E 'src=|href=' spectator/app/index.html
   ```
   Confirm JS and CSS references use `./assets/...`.
3. Serve `spectator/app/` locally to smoke-test:
   ```bash
   python3 -m http.server 8480 --directory spectator/app
   ```
   Open `http://127.0.0.1:8480`, pass the 18+ gate, and open the **Play** / **Agents** tab:
   - Without `VITE_WALLETCONNECT_PROJECT_ID`: `Browser wallet`, `WalletConnect (not configured yet)` (disabled), and `Start demo session` are shown cleanly.
   - With a real `VITE_WALLETCONNECT_PROJECT_ID`: clicking `WalletConnect` opens the QR modal inside the page/iframe and persists the session in `localStorage`.

## Before Deploy
- Obtain a real WalletConnect / Reown project ID from [cloud.reown.com](https://cloud.reown.com) and allowlist `kbird.ai` (and any Pages preview origin) in its project settings.
- Rebuild `spectator/app/` with `VITE_WALLETCONNECT_PROJECT_ID=<real_id> npm run build` before deploying.
