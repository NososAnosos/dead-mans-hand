# Phase handoffs

Updated November 25, 2026. The submission deadline in the project plan is December 4 at 4 p.m. Central. Phase 2 is open. Each row below names the first integration to build and the evidence the following phase consumes. Use the [build plan](BUILD-PLAN.md) for the full exit criteria.

## Phase 2 working baseline

Run `./run-escrow-demo.sh` from the repo root. The launcher uses the actual kbird envelope manager with a temporary state file, an ephemeral derivation key and fixture parent addresses. The buy-in policy allows the local escrow address on the wallet's `base` chain alias, caps both transaction and total spend at the seat buy-in, and requests a one-hour TTL with sweep. Chip amounts in the local ledger are integers. The wallet's USD-named policy fields are used as unit ceilings in this rehearsal.

The coordinator checks the wallet policy and hands a scoped buy-in to the trusted Python runner. One SQLite transaction consumes each envelope ID once, debits the seats, runs the scripted actions in the Phase 1 engine and stores the settlement. Replaying identical inputs for the same hand returns the stored receipt. Failure rolls back the entire hand. The simulated faucet grants 100 chips at registration and refills a busted wallet after 60 seconds. These amounts and the fixed fixture deal are rehearsal settings.

The receipt identifies the hand, table, ruleset, ordered seats and pot winners. Seat indices refer to that ordered list. Each payout equals buy-in minus net contribution plus engine award. The engine subtracts uncalled excess from contributions before awarding the pots, so the excess field is informational. The receipt excludes hole cards and deck data. The receipt describes local accounting. Chain IDs, transaction hashes and confirmations belong to the eventual chain adapter.

### Next Phase 2 work, in order

1. DONE 2026-11-26, local EVM. The restricted chip token and table escrow contracts live in [contracts/](../contracts/), compiled with solc 0.8.28 through [escrow/evm.py](../escrow/evm.py) (`local_chain()` deploys both on eth-tester). `.venv/bin/python -m pytest tests/test_contracts.py` mirrors the rehearsal on-chain: the canned hand's pot awards and seat balances settle identically to the Python ledger (200/0, then a free post-cooldown refill to 100), duplicate hand IDs are rejected, settlement is zero-sum and settler-only, direct and delegated wallet-to-wallet transfers fail, approvals are escrow-only, seated wallets cannot refill, and pause/freeze halt the faucet, seating and settlement. Still open on-chain: nothing for item 1; the Base Sepolia deployment of these contracts is item 4.
2. BUILT 2026-11-26, offline-verified. [escrow/live_table.py](../escrow/live_table.py) binds the authenticated owner, agent and wallet at entry: `LiveTable.create` refuses any seat without an explicit 18+ attestation and a no-Washington attestation before an envelope or transaction exists, funds each seat through the envelope guard (`live_buy_in`: allowlist checked for every action type, spend recorded after the confirmed deposit), and generates table IDs as 32 random bytes so the permissionless `seat()` is reachable only by credential holders (audit P1-5). Deposits are verified on-chain at open. Remaining for live claims: the web-layer 18+/geoblock enforcement in Phase 5, and approval-mode (`agent_verify`) envelopes.
3. DONE 2026-11-26, live on Base Sepolia. Funding is durable and separate from hand execution: each deposit is a short on-chain transaction persisted the moment it confirms; the hand runs on the gateway session with a persisted decision journal (restarts resume on the original clock); the engine outcome commits before the settlement transaction is sent; and the receipt is issued only after the zero-sum settlement confirms on-chain. Reconciliation checks `settledHands` and recovers the settle transaction from `Settled` logs before any resend, so a crash between outcome and settlement never double-settles. Offline coverage in [tests/test_live_table.py](../tests/test_live_table.py) (full cycle, attestation gate, mid-hand restart, crash-plus-external-settle recovery, runner). Live evidence: `./run-live-table.sh` played one funded table on 2026-11-26 (run `20261126T173040Z-a5f36b`): two fresh seats faucet-registered, two envelope buy-ins confirmed on-chain, two agent processes played the hand over the authenticated gateway, payouts 120/80 settled in one transaction ([settle tx](https://sepolia.basescan.org/tx/0x0c62d02231fdd73781a28e7e78e32c97c42f47563260dd42b13f77b665e9d84c)); [evidence JSON](../deployments/evidence/phase2-live-table-20261126T173040Z-a5f36b.json).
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
| Tested revision (commit) | `28deea9` (branch `claude/phase2-live-testnet`) |
| Offline suite result (`pytest -q` summary line) | `109 passed, 1 skipped` (transport file 23 passed; kbird adapter 2 passed in preflight) |
| Chain ID reported by `scripts.testnet_status` | 84532 (Base Sepolia) |
| House wallet | `0x76fc9D706038b72958d64D893c0BE4252Aa6b2cC` |
| DeadMansHandChips address + BaseScan link | [0xa33F353Ee827fDF425BF03621aAC8fEA9032fcDd](https://sepolia.basescan.org/address/0xa33F353Ee827fDF425BF03621aAC8fEA9032fcDd) |
| TableEscrow address + BaseScan link | [0x8Bf5FC6BE345c35c838C72A9f8451a337423d7fb](https://sepolia.basescan.org/address/0x8Bf5FC6BE345c35c838C72A9f8451a337423d7fb) |
| Deploy tx links (chips, escrow, setEscrow) | [chips](https://sepolia.basescan.org/tx/0xb7b24c6b9b0904047ce56a6833c9cde246fcb50f1c4bc230afbb5b58a6e694ee), [escrow](https://sepolia.basescan.org/tx/0x1f50138cb0e0b9db0fed85d93d76deabd5e36ad84cf7e4739b023955d6f6b216), [setEscrow](https://sepolia.basescan.org/tx/0x4e6ae916375e725a2d34c07f7fbc77ba592a2aca854ea58bf18bf4e130941b8f) |
| Judge wallet addresses (from `deployments/base-sepolia-judges.json`) | judge-01 `0xEE25717D7Bd7334455D98F38Bb25BD88f79E503B`, judge-02 `0x91FeE91B346Ec3d787F9C33fc8261B6E2368aA79`, judge-03 `0x4A13fF12fe4E5C12E8bf29c08A287cB820Ce4799`, judge-04 `0xb1fFf9a31c3B9d66Cf0945f7C9e3d9E4328aE62b` |
| Fresh-seat rehearsal: RESULT line and evidence file | `RESULT: PASS (7/7 clauses passed, 1 skipped)`; `deployments/evidence/phase2-exit-fresh-20261126T074256Z-3ea92a.json` |
| Fresh-seat rehearsal: settle tx link | [https://sepolia.basescan.org/tx/0x7734a8c05e42a8ae21eb3f201425c00b74881eaae4fc81826aa2e27a0d9a34c7](https://sepolia.basescan.org/tx/0x7734a8c05e42a8ae21eb3f201425c00b74881eaae4fc81826aa2e27a0d9a34c7) |
| Fresh-seat rehearsal: failed `transfer` tx link + revert reason | [https://sepolia.basescan.org/tx/0xc41addf51361751fa65e2551a04daa149cc12b21e7077a977e79e687c4f56449](https://sepolia.basescan.org/tx/0xc41addf51361751fa65e2551a04daa149cc12b21e7077a977e79e687c4f56449) — 'chips move only through pot settlement' (mined, status 0) |
| Fresh-seat rehearsal: failed `transferFrom` tx link + revert reason | [https://sepolia.basescan.org/tx/0x2ce800622b88c5e2fe492802e879f19283fedfebb7df6a2edb4d7c6d6d91d067](https://sepolia.basescan.org/tx/0x2ce800622b88c5e2fe492802e879f19283fedfebb7df6a2edb4d7c6d6d91d067) — 'escrow only' (mined, status 0) |
| Fresh-seat rehearsal: refill tx link | [https://sepolia.basescan.org/tx/0x730b3a8616d4f2707347fef14791b603b5395e3ba308ebb16fd2115aba4b7e8e](https://sepolia.basescan.org/tx/0x730b3a8616d4f2707347fef14791b603b5395e3ba308ebb16fd2115aba4b7e8e) |
| Judge-wallet rehearsal: RESULT line and evidence file | `RESULT: PASS (8/8 clauses passed)`; `deployments/evidence/phase2-exit-judge-20261126T074419Z-680629.json` |
| Judge-wallet rehearsal: judge wallets seated | judge-01 `0xEE25717D7Bd7334455D98F38Bb25BD88f79E503B`, judge-02 `0x91FeE91B346Ec3d787F9C33fc8261B6E2368aA79` |
| House ETH balance after the run | 0.034833732061435392 ETH (of 0.045 ETH start) |
| Operator, date and time | Habibi (fleet operator), 2026-11-26 07:42-07:44 UTC (01:42-01:44 CT) |
| Remaining gaps | Web-layer 18+/Washington enforcement at public claims (Phase 5), the house gas relayer with per-owner quotas (only if the relayer is built), `agent_verify` approval-mode envelopes, and handing judge keys to judges privately. Items 2 and 3 are done: live funded tables bind owner/agent/wallet behind attestations and settle exactly once on-chain (see the item list above and `phase2-live-table-20261126T173040Z-a5f36b.json`). |

## Phase 3 practice gateway

Kristopher requested Phase 3 work on November 25 while Phase 2 testnet work remained open. The local gateway uses practice stacks. The house and guest clients played three heads-up hands and three six-seat hands over authenticated HTTP in separate processes. Reproduce the run with `.venv/bin/python -m gateway.demo`. [Wire contract, launcher and evidence](AGENT-GATEWAY.md).

The funded-seat integration is built and verified locally. `./run-escrow-demo.sh --gateway` binds each bearer credential to one owner, agent, wallet and table, reserves every buy-in atomically, replays the decision journal across reconnects and commits settlement as one durable receipt. A resumed run with `--state-dir` returns the identical receipt without replaying agents. Host checks on November 25 cleared the remaining gateway verifications: standalone loopback TCP with independent agent processes, the MCP stdio handshake with mcp 1.30.0, and live local-model inference driving a hosted seat through a full hand (Ollama qwen2.5:7b, model-chosen raise, no fallbacks). The next integration is the Phase 2 chain adapter: live funding still requires confirmed on-chain deposits in place of the local ledger reservation.

The Phase 3 exit evidence is saved at [docs/fixtures/phase-3-hu-transcript.json](fixtures/phase-3-hu-transcript.json), regenerable with `.venv/bin/python -m gateway.transcript PATH`. Two agent processes played three heads-up hands through the gateway in ranked fixed-cadence mode. The public histories contain an accepted-agent action, an invalid fallback after two rejected submissions, and a timeout fallback, and no event before settlement carries hole cards (only the showdown winner's cards appear). That file is the public event fixture the spectator phase replays; the gateway client is the solver phase's starting seat.

On November 26, following an adversarial audit, the Phase 3 exit evidence gained a house+guest artifact: [docs/fixtures/phase-3-hu-guest-transcript.json](fixtures/phase-3-hu-guest-transcript.json). Regenerate it with `.venv/bin/python -m gateway.transcript --roles house guest PATH`. It holds three heads-up hands played by the reference house and an independent cooperative guest through the gateway, with only accepted agent actions. Both fixtures now carry a `session` block that the generator reads from the live session and the tests check for `"fast": false`. Both generator runs also checked that no event or observation before settlement contains the hand's seed or salt. `tests/test_tcp_gateway.py` replaces the manual loopback-TCP procedure: one server process and two agent processes complete three hands over real TCP. The chaos fixture was regenerated with the same generator so that it carries the metadata. Its cards and stacks differ from the earlier copy because every hand draws a fresh CSPRNG seed. Its roles, cadence and fallback coverage are unchanged.

| Field | Value |
| --- | --- |
| Tested revision (commit) | `e7323a1` + this commit (branch `claude/phase3-evidence`) |
| Reproduction | `.venv/bin/python -m pytest -q tests/test_transcript.py tests/test_tcp_gateway.py tests/test_gateway.py` |
| Observed result | `120 passed, 1 skipped` full suite; targeted transcript/TCP/gateway files 26 passed; both fixtures generated with `fast: false`, 3 hands; regenerated chaos fixture action sequence matches the previous fixture |
| Artifacts | `docs/fixtures/phase-3-hu-transcript.json` (house+chaos), `docs/fixtures/phase-3-hu-guest-transcript.json` (house+guest) |
| Remaining gaps | None for the Phase 3 exit criterion. Live funded seats still wait on Phase 2 items 2–3. |

## Phase 4 house solver

The calibration ladder and the blueprint pipeline are done; the honesty record is [docs/SOLVER.md](SOLVER.md).

- **Kuhn** (12 infosets, tabular CFR+): game value −0.055612 vs exact −1/18 at 50,000 iterations; exact best-response exploitability **6.8e-4, below the stated ε = 1e-3**.
- **Leduc** (936 infosets, tabular CFR+): game value −0.0860 vs literature ≈ −0.0856 at 2,000 iterations; exact exploitability **0.0349 under the committed 0.04 regression gate**.
- **OpenSpiel cross-check:** uniform-policy nash-convergence of the compiled Kuhn and Leduc trees equals OpenSpiel's `nash_conv` to 1e-12, pinning the compiler, payoffs and best-response code to the reference implementation. Evidence: [fixtures/solver-calibration.json](fixtures/solver-calibration.json), regenerated by `.venv/bin/python -m scripts.calibrate_solver` and gated by `tests/test_solver.py`.
- **Blueprint:** external-sampling MCCFR over the Phase 1 engine ([solver/blueprint.py](../solver/blueprint.py)) on the coarse abstraction in [solver/abstraction.py](../solver/abstraction.py) (169 canonical preflop classes, 8 equity buckets vs a random holding with process-stable seeded rollouts, fold / check-call / pot-sized / all-in menu). The committed heads-up artifact (`solver/data/blueprint-hu.json`, 2,000 iterations, seed 20261126, 2,528 infosets) is a pipeline proof, not a converged strategy. Training evidence: [fixtures/blueprint-training.json](fixtures/blueprint-training.json), regenerated by `.venv/bin/python -m scripts.train_blueprint`.
- **Exit-criterion seat:** `--role blueprint --blueprint PATH --distribution-log PATH` on `gateway.agent` seats the blueprint through the gateway; `tests/test_blueprint.py` plays a full three-hand session over loopback TCP inside the 0.5 s shared clock with zero rejections, and validates the Phase 6 distribution log (infoset, distribution, CSPRNG draw, action on every decision).

Remaining before Phase 6 strength claims: heads-up depth-limited re-solving inside the shared clock, longer blueprint training (the compute budget in docs/DESIGN.md §5.1), and 6-max blueprint training runs. Quality claims stay empirical; no Nash certificate is claimed for 6-max.

## Phase 5 spectator

The spectator (docs/SPECTATOR.md) is a read-only page plus one server-sent events feed on its own listener; it never sees seat tokens and answers GET only.

- **Receipt-matched default view.** The default replay is the six-max public table from live evidence: `./run-live-table.sh --seats 6` played a funded six-agent hand on Base Sepolia on 2026-11-26 (run `20261126T175532Z-8e57e6`, pot 600 from six envelope buy-ins, payouts 80/80/80/200/80/80, [settle tx](https://sepolia.basescan.org/tx/0x0686c56d67cce03922dc57964fa69e713262d19f8e40d9d78b1cd30643a77c1f)). The feed emits a `receipt` event after the settlement with the chain ID, settle transaction, explorer link and payouts; the page shows a badge only when the receipt payouts equal the stacks the table displayed. Committed fixture: `docs/fixtures/phase-5-six-max-receipts.json`.
- **Gates, server-side.** `/feed` answers 403 without the 18+ attestation and 451 for Washington state (edge `CF-Region`/`CF-IPRegion` header or the visitor's declaration; the edge wins). The page's gate collects both before connecting.
- **Disclosures and judge path** were already in place from the slim build and are covered by tests: play-money framing, no-cash-value, free faucet, contract and faucet links, API docs, all reachable without paying.
- **Ratings placeholder.** `/ratings.json` serves `spectator/ratings.json` (`status: pending`); the panel renders real entries once Phase 6 writes them.
- **Copy lint.** `scripts/lint_copy.py` fails on the banned phrases (casino, earn, win crypto, investment, yield, staking, rewards) across the whole tree (33 files including web/src). The em-dash check was part of the deleted `scripts/copy_lint.py` and is not present in the current script. `tests/test_spectator.py` runs it on each test run and includes a planted-phrase negative test.

Exit criterion status: a cold visitor passes the gate, watches six agents play with pot movements matched to the on-chain escrow receipt, and reaches the API docs and faucet without paying; the copy lint finds none of the banned phrases. `tests/test_spectator.py` covers each clause. Remaining: the public deployment itself (edge hosting is an operational step for Kristopher) and live receipt matching once a public funded table runs.

## Phase 6 evaluation harness

Implemented in [evaluation/harness.py](../evaluation/harness.py) and [scripts/run_evaluation.py](../scripts/run_evaluation.py), tested in [tests/test_evaluation.py](../tests/test_evaluation.py).

- **Preregistered mirrored deals:** `N=200` duplicate pairs (400 HU hands per matchup, seed `20261126`, deterministic SHA-256 deal digest) across a 4-agent pool (`blueprint`, `house`, `guest`, `tight`).
- **AIVAT-style variance reduction:** 5-fold cross-fitted control-variate estimator applied whenever an agent logs action distributions (`blueprint`), reported alongside raw duplicate CIs in mbb/hand and bb/100.
- **LBR audit:** off-tree pot sizes (`0.5x`, `0.75x`, `1.5x`, `2.0x` pot and `all_in`) on 80 mirrored deals (160 hands) per defender, explicitly reported as a lower bound on exploitability.
- **Three published numbers:** scalar Elo, clone-invariant Nash-averaging score + support weight (with full payoff matrix preserved), and LBR lower bound, published to [spectator/ratings.json](../spectator/ratings.json) and rendered in the spectator Ratings ledger.
- **Honesty result:** the 2,000-iteration pipeline-proof `blueprint` beats `guest` (`+6560.0 +/- 4850.9 mbb/h`, 95% CI excludes 0), yet loses to `tight` in Nash averaging and shows a large LBR lower bound (`+6812.5 mbb/h`), illustrating why all three numbers are published together and why deeper solver training is needed before making strength claims.
- **Artifacts:** [docs/fixtures/phase-6-eval-report.json](fixtures/phase-6-eval-report.json), [spectator/ratings.json](../spectator/ratings.json). Reproduction: `.venv/bin/python -m scripts.run_evaluation --deals 200 --lbr-deals 80`.

## Subsequent phases

| Phase | First integration | Exit evidence and handoff |
| --- | --- | --- |
| 3 · Agent gateway | Bind a funded seat to its authenticated agent. Project `holdem.obs/1` and accept `holdem.act/1`. Start with the hosted reference loop and one independent HTTP guest. The MCP interface uses that same gateway. | Save a multi-hand transcript from two processes, including timeout and illegal-action cases, with fixed release cadence. Check observations for private-card leakage. Hand the gateway client to the solver and the public event fixture to the spectator. |
| 4 · House solver | Start from the Phase 3 client. Calibrate CFR on Kuhn, then Leduc, before seating the Hold'em blueprint on the shared clock. | Record calibration thresholds, results, strategy version, action distributions and clock performance. The six-seat demo and evaluation both consume the measured blueprint. |
| 5 · Spectator | Replay the public event fixture for six seats. Match displayed pot movements to Phase 2 receipts by hand ID. Add live events, the 18+ gate, disclosures and judge links. | Verify a cold visitor can watch a complete hand and find the free faucet and API docs. Preserve a public playback fixture and copy-check output for the demo. |
| 6 · Evaluation | Run the house blueprint and reference guest against a preregistered mirrored deal set. Capture distributions and preserve the payoff matrix. | Publish the sample size, raw and adjusted results with confidence intervals, scalar and population ratings, and an LBR lower bound. Link the machine-readable matrix and report from the spectator page. |
| 7 · Submission | Have a second machine or account run the free judge path starting at the spectator page. Use that run and the evaluation report for the under-three-minute demo. | Collect the public video, licensed repo, genuine Kiro work evidence and Devpost checklist. Record who verified the judge path, when, and the plan to keep it available through January 29. |

For every handoff, append the tested revision, reproduction command, observed result, artifact location and remaining gaps to the phase record. Phase 1 already has a [differential report](PHASE-1-REPORT.md). The [Kiro kickoff](KIRO-KICKOFF.md) supplies the gateway, spectator and evaluation work packages when their phases open.
