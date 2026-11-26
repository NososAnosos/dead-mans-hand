# Phase handoffs

Updated November 25, 2026. The submission deadline in the project plan is December 4 at 4 p.m. Central. Phase 2 is open. Each row below names the first integration to build and the evidence the following phase consumes. Use the [build plan](BUILD-PLAN.md) for the full exit criteria.

## Phase 2 working baseline

Run `./run-escrow-demo.sh` from the repo root. The launcher uses the actual kbird envelope manager with a temporary state file, an ephemeral derivation key and fixture parent addresses. The buy-in policy allows the local escrow address on the wallet's `base` chain alias, caps both transaction and total spend at the seat buy-in, and requests a one-hour TTL with sweep. Chip amounts in the local ledger are integers. The wallet's USD-named policy fields are used as unit ceilings in this rehearsal.

The coordinator checks the wallet policy and hands a scoped buy-in to the trusted Python runner. One SQLite transaction consumes each envelope ID once, debits the seats, runs the scripted actions in the Phase 1 engine and stores the settlement. Replaying identical inputs for the same hand returns the stored receipt. Failure rolls back the entire hand. The simulated faucet grants 100 chips at registration and refills a busted wallet after 60 seconds. These amounts and the fixed fixture deal are rehearsal settings.

The receipt identifies the hand, table, ruleset, ordered seats and pot winners. Seat indices refer to that ordered list. Each payout equals buy-in minus net contribution plus engine award. The engine subtracts uncalled excess from contributions before awarding the pots, so the excess field is informational. The receipt excludes hole cards and deck data. The receipt describes local accounting. Chain IDs, transaction hashes and confirmations belong to the eventual chain adapter.

### Next Phase 2 work, in order

1. Build and test the restricted chip and table escrow contracts on a local EVM. Cover registration, faucet issuance, pause/freeze, envelope-backed buy-in, authorized settlement, duplicate hand IDs and rejected direct or delegated wallet-to-wallet transfers. Reuse the rehearsal's pot and seat balances as expected outputs.
2. Connect kbird authorization to an escrow deposit and verify its confirmed chain ID, contract, parent wallet and amount before crediting a live seat. Bind the authenticated owner, agent and table at entry. Enforce 18+ and the Washington geoblock before live claims or seating. Cover approval, expiry/revocation, sweep, reconnect and receipt replay. The local BuyIn object is an internal fixture, unsuitable as a client credential.
3. Separate durable funding from live hand execution. The offline runner can hold a transaction for a canned hand. Live agents need short transactions and persisted locks across decision clocks. Record and reconcile pending deposits and settlements across restarts before issuing receipts.
4. Deploy to Base Sepolia with a test-only signer and gas. Prove a free judge wallet can claim, buy in, play, receive settlement and refill after bust. Retain explorer links, chain ID, addresses and the failed peer transfer result. The local wallet-policy denial cannot establish contract behavior. Attach the testnet evidence here to close Phase 2.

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
