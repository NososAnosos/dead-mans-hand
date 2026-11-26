# Phase handoffs

Updated November 25, 2026. The submission deadline in the project plan is December 4 at 4 p.m. Central. Phase 2 is open. Each row below names the first integration to build and the evidence the following phase consumes. Use the [build plan](BUILD-PLAN.md) for the full exit criteria.

## Phase 2 working baseline

Run `./run-escrow-demo.sh` from the repo root. The launcher uses the actual kbird envelope manager with a temporary state file, an ephemeral derivation key and fixture parent addresses. The buy-in policy allows the local escrow address on the wallet's `base` chain alias, caps both transaction and total spend at the seat buy-in, and requests a one-hour TTL with sweep. Chip amounts in the local ledger are integers. The wallet's USD-named policy fields are used as unit ceilings in this rehearsal.

The coordinator checks the wallet policy and hands a scoped buy-in to the trusted Python runner. One SQLite transaction consumes each envelope ID once, debits the seats, runs the scripted actions in the Phase 1 engine and stores the settlement. Replaying identical inputs for the same hand returns the stored receipt. Failure rolls back the entire hand. The simulated faucet grants 100 chips at registration and refills a busted wallet after 60 seconds. These amounts and the fixed fixture deal are rehearsal settings.

The receipt identifies the hand, table, ruleset, ordered seats and pot winners. Seat indices refer to that ordered list. Each payout equals buy-in minus net contribution plus engine award. The engine subtracts uncalled excess from contributions before awarding the pots, so the excess field is informational. The receipt excludes hole cards and deck data. The receipt describes local accounting. Chain IDs, transaction hashes and confirmations belong to the eventual chain adapter.

### Next Phase 2 work, in order

1. DONE 2026-11-26, local EVM. The restricted chip token and table escrow contracts live in [contracts/](../contracts/), compiled with solc 0.8.28 through [escrow/evm.py](../escrow/evm.py) (`local_chain()` deploys both on eth-tester). `.venv/bin/python -m pytest tests/test_contracts.py` mirrors the rehearsal on-chain: the canned hand's pot awards and seat balances settle identically to the Python ledger (200/0, then a free post-cooldown refill to 100), duplicate hand IDs are rejected, settlement is zero-sum and settler-only, direct and delegated wallet-to-wallet transfers fail, approvals are escrow-only, seated wallets cannot refill, and pause/freeze halt the faucet, seating and settlement. Still open on-chain: nothing for item 1; the Base Sepolia deployment of these contracts is item 4.
2. Connect kbird authorization to an escrow deposit and verify its confirmed chain ID, contract, parent wallet and amount before crediting a live seat. Bind the authenticated owner, agent and table at entry. Enforce 18+ and the Washington geoblock before live claims or seating. Cover approval, expiry/revocation, sweep, reconnect and receipt replay. The local BuyIn object is an internal fixture, unsuitable as a client credential.
3. Separate durable funding from live hand execution. The offline runner can hold a transaction for a canned hand. Live agents need short transactions and persisted locks across decision clocks. Record and reconcile pending deposits and settlements across restarts before issuing receipts.
4. BUILT 2026-11-26, live run pending. Deploy to Base Sepolia with a test-only signer and gas. Prove a free judge wallet can claim, buy in, play, receive settlement and refill after bust. Retain explorer links, chain ID, addresses and the failed peer transfer result. The local wallet-policy denial cannot establish contract behavior. Attach the testnet evidence here to close Phase 2. The tooling is described in the next section. The [runbook](../RUNBOOK-phase2-live.md) gives the exact commands.

## Phase 2 live testnet (Base Sepolia, chain 84532)

**Built 2026-11-26, not yet executed.** The build session could write files but couldn't run Python or git. Step 1 of the runbook is the first time this code runs.

- **Transport.** [escrow/chain.py](../escrow/chain.py) is a signing web3 transport. It asserts chain ID 84532 when it connects and before every transaction is built, signs EIP-1559 transactions with chain ID 84532, and refuses mainnet chain IDs, mainnet-looking hosts and non-https RPC URLs. The same class runs on eth-tester for offline tests, so the tests exercise the code path the live run uses. The house key is read from `.env` (0600) at runtime and never printed.
- **Deploy.** `.venv/bin/python -m scripts.deploy_testnet` deploys the unchanged contracts from the house wallet. The house wallet is the token owner, the escrow owner and the settler. The script wires `chips.setEscrow(escrow)`, runs seven wiring checks, and writes [deployments/base-sepolia.json](../deployments/) and the ABIs. It refuses to overwrite an existing record without `--force`.
- **Judge wallets.** `.venv/bin/python -m scripts.judge_wallets --count 4` funds each judge wallet with gas from the house wallet, then claims chips through the faucet `register()` with the judge's own key. Keys go only to `.judge-wallets.env` (0600, gitignored, enforced before writing). Addresses and transactions go to `deployments/base-sepolia-judges.json`.
- **Exit rehearsal.** `bash run-live-rehearsal.sh [--judge-wallets]` runs these steps in order:
  1. Faucet.
  2. Buy-in through a kbird envelope locked to the deployed escrow, confirmed on-chain.
  3. The canned hand on the Phase 1 engine through the existing ledger.
  4. On-chain `settle` with the engine payouts.
  5. Mined `transfer` and `transferFrom` probes, each required to fail with status 0.
  6. A free `refill()` after the 60-second cooldown.

  The script prints PASS/FAIL per exit clause with BaseScan links and writes `deployments/evidence/phase2-exit-<mode>-<run>.json`.
- **Offline coverage.** [tests/test_chain_transport.py](../tests/test_chain_transport.py) has 12 tests. They use a mocked JSON-RPC provider for the chain-ID guard and signing, and eth-tester for deploy, judges and the full rehearsal in both modes.

### Phase 2 live testnet evidence (operator fills in)

| Field | Value |
| --- | --- |
| Tested revision (commit) | |
| Offline suite result (`pytest -q` summary line) | |
| Chain ID reported by `scripts.testnet_status` | |
| House wallet | `0x76fc9D706038b72958d64D893c0BE4252Aa6b2cC` |
| DeadMansHandChips address + BaseScan link | |
| TableEscrow address + BaseScan link | |
| Deploy tx links (chips, escrow, setEscrow) | |
| Judge wallet addresses (from `deployments/base-sepolia-judges.json`) | |
| Fresh-seat rehearsal: RESULT line and evidence file | |
| Fresh-seat rehearsal: settle tx link | |
| Fresh-seat rehearsal: failed `transfer` tx link + revert reason | |
| Fresh-seat rehearsal: failed `transferFrom` tx link + revert reason | |
| Fresh-seat rehearsal: refill tx link | |
| Judge-wallet rehearsal: RESULT line and evidence file | |
| Judge-wallet rehearsal: judge wallets seated | |
| House ETH balance after the run | |
| Operator, date and time | |
| Remaining gaps | Items 2–3 above (live seat bound to a confirmed deposit, durable reconciliation, 18+ and geoblock at live claims), the house gas relayer, and handing judge keys to judges privately |

## Phase 3 practice gateway

Kristopher requested Phase 3 work on November 25 while Phase 2 testnet work remained open. The local gateway uses practice stacks. The house and guest clients played three heads-up hands and three six-seat hands over authenticated HTTP in separate processes. Reproduce the run with `.venv/bin/python -m gateway.demo`. [Wire contract, launcher and evidence](AGENT-GATEWAY.md).

The funded-seat integration is built and verified locally. `./run-escrow-demo.sh --gateway` binds each bearer credential to one owner, agent, wallet and table, reserves every buy-in atomically, replays the decision journal across reconnects and commits settlement as one durable receipt. A resumed run with `--state-dir` returns the identical receipt without replaying agents. Host checks on November 25 cleared the remaining gateway verifications: standalone loopback TCP with independent agent processes, the MCP stdio handshake with mcp 1.30.0, and live local-model inference driving a hosted seat through a full hand (Ollama qwen2.5:7b, model-chosen raise, no fallbacks). The next integration is the Phase 2 chain adapter: live funding still requires confirmed on-chain deposits in place of the local ledger reservation.

The Phase 3 exit evidence is saved at [docs/fixtures/phase-3-hu-transcript.json](fixtures/phase-3-hu-transcript.json), regenerable with `.venv/bin/python -m gateway.transcript PATH`. Two agent processes played three heads-up hands through the gateway in ranked fixed-cadence mode. The public histories contain an accepted-agent action, an invalid fallback after two rejected submissions, and a timeout fallback, and no event before settlement carries hole cards (only the showdown winner's cards appear). That file is the public event fixture the spectator phase replays; the gateway client is the solver phase's starting seat.

## Subsequent phases

| Phase | First integration | Exit evidence and handoff |
| --- | --- | --- |
| 3 · Agent gateway | Bind a funded seat to its authenticated agent. Project `holdem.obs/1` and accept `holdem.act/1`. Start with the hosted reference loop and one independent HTTP guest. The MCP interface uses that same gateway. | Save a multi-hand transcript from two processes, including timeout and illegal-action cases, with fixed release cadence. Check observations for private-card leakage. Hand the gateway client to the solver and the public event fixture to the spectator. |
| 4 · House solver | Start from the Phase 3 client. Calibrate CFR on Kuhn, then Leduc, before seating the Hold'em blueprint on the shared clock. | Record calibration thresholds, results, strategy version, action distributions and clock performance. The six-seat demo and evaluation both consume the measured blueprint. |
| 5 · Spectator | Replay the public event fixture for six seats. Match displayed pot movements to Phase 2 receipts by hand ID. Add live events, the 18+ gate, disclosures and judge links. | Verify a cold visitor can watch a complete hand and find the free faucet and API docs. Preserve a public playback fixture and copy-check output for the demo. |
| 6 · Evaluation | Run the house blueprint and reference guest against a preregistered mirrored deal set. Capture distributions and preserve the payoff matrix. | Publish the sample size, raw and adjusted results with confidence intervals, scalar and population ratings, and an LBR lower bound. Link the machine-readable matrix and report from the spectator page. |
| 7 · Submission | Have a second machine or account run the free judge path starting at the spectator page. Use that run and the evaluation report for the under-three-minute demo. | Collect the public video, licensed repo, genuine Kiro work evidence and Devpost checklist. Record who verified the judge path, when, and the plan to keep it available through January 29. |

For every handoff, append the tested revision, reproduction command, observed result, artifact location and remaining gaps to the phase record. Phase 1 already has a [differential report](PHASE-1-REPORT.md). The [Kiro kickoff](KIRO-KICKOFF.md) supplies the gateway, spectator and evaluation work packages when their phases open.
