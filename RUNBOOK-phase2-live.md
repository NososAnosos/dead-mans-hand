# Runbook: Phase 2 on Base Sepolia

This runbook completes Phase 2 on the real Base Sepolia testnet (chain 84532). Run every command on the Legion, from the repo root, in the order given. Each step shows what success looks like and what a failure looks like. If a step fails, stop and send back the exact command, its full output and its exit code (`echo $?`). Don't improvise a fix.

**Hard rules for the operator**
- Testnet only. Every script checks for chain 84532 before it builds any transaction and refuses anything else, mainnet included. Don't edit `.env` to point at another network.
- Never print `.env` or `.judge-wallets.env`, and never `cat`, `grep`, `tail` or paste them. The checks below use `stat` and `git check-ignore`, which read neither file's contents.
- Never `git add -A` or `git add .`. Stage only the paths listed here.
- Commands that spend test ETH are marked **[spends testnet gas]**. Total for one full pass is about 0.011 ETH of the house wallet's 0.045 ETH: about 0.008 for four judge wallets, 0.002 for the fresh-seat rehearsal, and under 0.001 for the deploy and the judge rehearsal.

Exit codes for every script: `0` success, `1` failure (an `ERROR: ...` line on stderr, or a `RESULT: FAIL` line), `2` refused (for example, a deployment record already exists).

---

## 0. Branch and commit the code

The build session could write files but couldn't run git or Python, so these steps were never executed. Start here.

```sh
cd ~/Projects/dead-mans-hand
git status --short
```

Expected: these paths and nothing else. `??` marks a new path, ` M` a modified one.

```
 M .gitignore
 M README.md
 M docs/PHASE-HANDOFFS.md
 M escrow/evm.py
 M escrow/rehearsal.py
?? RUNBOOK-phase2-live.md
?? deployments/
?? escrow/chain.py
?? escrow/live.py
?? run-live-rehearsal.sh
?? scripts/
?? tests/test_chain_transport.py
```

Failure: `.env` or `.judge-wallets.env` appears in the list. That means `.gitignore` isn't in effect. Stop and report.

```sh
git switch -c claude/phase2-live-testnet
chmod +x run-live-rehearsal.sh
git add .gitignore README.md docs/PHASE-HANDOFFS.md escrow/evm.py escrow/rehearsal.py escrow/chain.py escrow/live.py \
        scripts/__init__.py scripts/testnet_status.py scripts/deploy_testnet.py scripts/judge_wallets.py \
        scripts/live_rehearsal.py run-live-rehearsal.sh tests/test_chain_transport.py deployments/README.md \
        RUNBOOK-phase2-live.md
git diff --cached --name-only | grep -E '(^|/)\.env|judge-wallets\.env' && echo "STOP: secret file staged" || echo "OK: no secret files staged"
```

Expected: `Switched to a new branch 'claude/phase2-live-testnet'`, then `OK: no secret files staged`. Don't commit yet. Step 1 must pass first.

---

## 1. Offline test suite (no network)

Fix round 1 added two files. Stage them alongside the paths staged in step 0. Re-adding the modified paths is harmless.

```sh
git add escrow/authorize.py tests/test_kbird_adapter.py escrow/chain.py escrow/live.py escrow/rehearsal.py \
        scripts/deploy_testnet.py tests/test_chain_transport.py RUNBOOK-phase2-live.md
git diff --cached --name-only | grep -E '(^|/)\.env|judge-wallets\.env' && echo "STOP: secret file staged" || echo "OK: no secret files staged"
.venv/bin/python -m pytest -q tests/test_chain_transport.py
.venv/bin/python -m pytest -q
```

Expected: `OK: no secret files staged`. The first pytest command ends in `23 passed` (19 after fix round 1, plus 4 from fix round 2). The second runs the whole suite and ends in `N passed, 1 skipped` with no `failed` and no `error`. The skip is `tests/test_kbird_adapter.py`, which needs kbird on `PYTHONPATH` and runs in step 2. The suite includes the existing tests, which must stay green.

Failure looks like `F` or `E` in the progress dots and a `FAILED tests/...::test_name - <reason>` summary. Send back the full output. The new tests run offline: the RPC path uses a mocked JSON-RPC provider, and everything else runs on eth-tester. A failure here means the code needs a fix, not the network.

When both commands pass, commit:

```sh
git commit -m "Phase 2 live: Base Sepolia transport, deploy, judge wallets, exit rehearsal

- escrow/chain.py: signing web3 transport; chain ID 84532 asserted before
  every transaction is built; mainnet chain IDs and RPC hosts hard-blocked;
  0600 secrets loading that never echoes keys; bounded gas estimation with
  per-transaction ceilings (1M gas for calls, 6M for deploys)
- escrow/authorize.py: DMH envelope guard; escrow allowlist enforced for
  every action type incl. x402 (audit P1-1); cumulative cap reserved at
  authorize and record_spend after each confirmed deposit (audit P1-2)
- escrow/live.py: deploy + wiring checks with refuse-unless---force records,
  judge wallets (gas from house, chips via the faucet), and the scripted
  exit rehearsal with a PASS/FAIL verdict per exit clause
- scripts/: testnet_status, deploy_testnet, judge_wallets, live_rehearsal
- tests/test_chain_transport.py: offline coverage via a mocked RPC provider
  and eth-tester; tests/test_kbird_adapter.py: guard vs the real kbird manager
- .gitignore: cover .env variants and .judge-wallets.env

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
```

---

## 2. Preflight (read-only, no gas)

```sh
stat -c '%a %n' .env
git check-ignore -v .env .judge-wallets.env
PYTHONPATH="$PWD:$HOME/Projects/crypto/kbird-wallet" .venv/bin/python -c "from core.envelopes import ScopedEnvelopeManager; print('kbird envelopes OK')"
PYTHONPATH="$PWD:$HOME/Projects/crypto/kbird-wallet" .venv/bin/python -m pytest -q tests/test_kbird_adapter.py
.venv/bin/python -m scripts.testnet_status
```

Expected:

```
600 .env
.gitignore:15:*.env	.env
.gitignore:16:.judge-wallets.env	.judge-wallets.env
kbird envelopes OK
2 passed
chain_id 84532 (Base Sepolia) · latest block <number>
house 0x76fc9D706038b72958d64D893c0BE4252Aa6b2cC · 0.045 ETH · https://sepolia.basescan.org/address/0x76fc9D706038b72958d64D893c0BE4252Aa6b2cC
deployment: none (/home/nosos/Projects/dead-mans-hand/deployments/base-sepolia.json missing)
```

`git check-ignore -v` names the last matching pattern, so the line numbers and patterns may differ. What matters is that both files get a line.

Failures:
- `stat` shows anything other than `600`. Run `chmod 600 .env` and repeat. All scripts refuse a group- or world-readable secrets file with `ERROR: PermissionError: .env must be mode 0600`.
- `git check-ignore` prints nothing for a file, so the file isn't ignored. Stop and report.
- `ModuleNotFoundError: No module named 'core'`: the kbird-wallet checkout isn't at `~/Projects/crypto/kbird-wallet`. Rerun with `KBIRD_WALLET_DIR=/path/to/kbird-wallet` in place of the `$HOME/...` path, and pass the same variable to `run-live-rehearsal.sh` in step 5.
- `ModuleNotFoundError` for any other module: kbird needs a dependency that this repo's `.venv` lacks. If it's an ordinary PyPI package, run `.venv/bin/pip install <name>` and repeat. Otherwise report it.
- `ERROR: WrongChain: ...`: the RPC isn't Base Sepolia. Stop. Don't edit anything.
- `ERROR: ValueError: DMH_HOUSE_PRIVATE_KEY does not control DMH_HOUSE_ADDRESS`: `.env` is inconsistent. Stop and report. Don't open the file in a shared terminal.
- `ConnectionError` or a timeout: `https://sepolia.base.org` is unreachable or rate-limited. Wait a minute and retry once.
- `tests/test_kbird_adapter.py` shows `1 skipped` instead of `2 passed`: kbird isn't importable. Handle it as the `ModuleNotFoundError: No module named 'core'` case above.
- `tests/test_kbird_adapter.py` fails. If the failure says `record_spend needs an unknown parameter` or `did not record the spend`, the adapter couldn't call kbird's `record_spend`. If it says `the wallet layer's own cap must deny`, kbird recorded the spend but its policy ignores the cumulative cap. DMH's own guard still denies over-cap buy-ins either way, but stop and send the full output. Don't continue to step 3.

---

## 3. Deploy chips and escrow [spends testnet gas]

First a dry run. It compiles, connects, checks the chain ID and estimates gas, and sends nothing.

```sh
.venv/bin/python -m scripts.deploy_testnet --dry-run
```

Expected:

```
Base Sepolia (chain 84532) · deployer/house 0x76fc9D706038b72958d64D893c0BE4252Aa6b2cC · 0.045 ETH
dry run: DeadMansHandChips deploy ~<gas> gas; maxFeePerGas <wei> wei; upper-bound cost for the chips deploy <eth> ETH
dry run: no transactions sent
```

`<gas>` is the padded gas limit. It must be well under 6,000,000; expect about 1–2 million.

Then the real deploy:

```sh
.venv/bin/python -m scripts.deploy_testnet
```

Expected (takes under a minute):

```
Base Sepolia (chain 84532) · deployer/house 0x76fc9D706038b72958d64D893c0BE4252Aa6b2cC · 0.045 ETH
[tx] deploy DeadMansHandChips  https://sepolia.basescan.org/tx/0x<hash>
     DeadMansHandChips at 0x<chips>  https://sepolia.basescan.org/address/0x<chips>
[tx] deploy TableEscrow  https://sepolia.basescan.org/tx/0x<hash>
     TableEscrow at 0x<escrow>  https://sepolia.basescan.org/address/0x<escrow>
[tx] chips.setEscrow(escrow)  https://sepolia.basescan.org/tx/0x<hash>
wiring verified: chips.escrow == escrow, escrow.chips == chips, escrow.settler == house, chips.owner == house, escrow.owner == house, chips.paused == false, escrow.paused == false
DEPLOYED chips  0x<chips>  https://sepolia.basescan.org/address/0x<chips>
DEPLOYED escrow 0x<escrow>  https://sepolia.basescan.org/address/0x<escrow>
wrote /home/nosos/Projects/dead-mans-hand/deployments/base-sepolia.json
```

Check the refusal guard, which must not deploy again:

```sh
.venv/bin/python -m scripts.deploy_testnet; echo "exit=$?"
```

Expected: `ERROR: .../deployments/base-sepolia.json already exists; refusing to redeploy. Pass --force to deploy a new pair.` then `exit=2`.

Failures:
- `ERROR: TxFailed: deploy ...: would revert: ...` or `rejected: ...`: nothing was mined for that step. Send the output.
- `ERROR: TxFailed: ...: no receipt: ...` with a URL: the transaction was broadcast but not confirmed within 180 s. Open the URL. If it confirmed later, report the URL before doing anything else. If the chips deploy confirmed and a later step failed, an orphan chips contract exists on testnet. That's harmless. Rerun with `--force` only after reporting.
- `ERROR: RuntimeError: contract wiring check failed: ...`: the contracts deployed but aren't wired correctly. Stop and report. The deployment file wasn't written.

Use `--force` only when told to. It deploys a new pair and moves the old record to `deployments/archive/`.

---

## 4. Create and fund the judge wallets [spends testnet gas]

```sh
.venv/bin/python -m scripts.judge_wallets --count 4
stat -c '%a %n' .judge-wallets.env
git status --short | grep -F judge-wallets.env && echo "STOP: judge key file visible to git" || echo "OK: judge key file ignored"
```

Expected (one gas top-up and one faucet registration per judge, about 1–2 minutes):

```
Base Sepolia (chain 84532) · house 0x76fc9D706038b72958d64D893c0BE4252Aa6b2cC · 0.04... ETH · chips 0x<chips>
wrote 4 judge wallets to .judge-wallets.env (mode 0600, gitignored); keys are not printed
[tx] gas: house -> judge-01  https://sepolia.basescan.org/tx/0x<hash>
[tx] faucet: judge-01 register()  https://sepolia.basescan.org/tx/0x<hash>
judge-01 0x<addr>  eth 0.0019...  chips 100
... (judge-02 .. judge-04 the same)

JUDGE judge-01 0x<addr> eth=0.0019... chips=100 https://sepolia.basescan.org/address/0x<addr>
      gas: https://sepolia.basescan.org/tx/0x<hash>
      faucet-register: https://sepolia.basescan.org/tx/0x<hash>
... (x4)
keys: .judge-wallets.env (0600, gitignored, not printed) · addresses: /home/nosos/Projects/dead-mans-hand/deployments/base-sepolia-judges.json
600 .judge-wallets.env
OK: judge key file ignored
```

The rerun is safe. It never replaces existing keys. It tops up gas below half the target, registers any judge not yet registered, and adds wallets if `--count` grows. A rerun with nothing to do prints the `judge-0N ...` lines with no `[tx]` lines.

Failures:
- `ERROR: PermissionError: .judge-wallets.env is not covered by .gitignore`: the script refused to write keys. Stop and report.
- `ERROR: RuntimeError: house wallet holds ... needs ...`: there isn't enough test ETH. Report the numbers. Don't lower `--gas-eth` below 0.001 without approval.
- `ERROR: TxFailed: faucet: judge-0N register(): ...`: the key file is already written, so the keys aren't lost. Rerun the same command once. It resumes where it stopped.

---

## 5. Live exit rehearsal [spends testnet gas]

Run it twice: first with two fresh throwaway seats, which proves the faucet from zero, then with two judge wallets, which proves the judge path. Each run takes about 1–3 minutes. Most of that is the 60-second on-chain faucet cooldown before the refill.

```sh
bash run-live-rehearsal.sh; echo "exit=$?"
bash run-live-rehearsal.sh --judge-wallets; echo "exit=$?"
```

If the kbird checkout is elsewhere, prefix both commands with `KBIRD_WALLET_DIR=/path/to/kbird-wallet`.

Expected output from the fresh run. The judge run is the same except that it shows `mode judge`, has no `register()` or seat gas transactions, shows `PASS  judge-path`, and ends in `RESULT: PASS (8/8 clauses passed)`.

```
== Dead Man's Hand · Phase 2 exit rehearsal · chain 84532 · run 2026...Z-xxxxxx ==
mode fresh · chips 0x<chips> · escrow 0x<escrow> · seats seat-0 0x<a>, seat-1 0x<b>
[tx] gas: house -> seat-0  https://sepolia.basescan.org/tx/0x...
[tx] gas: house -> seat-1  https://sepolia.basescan.org/tx/0x...
[tx] faucet: seat-0 register()  https://sepolia.basescan.org/tx/0x...
[tx] faucet: seat-1 register()  https://sepolia.basescan.org/tx/0x...
[tx] buy-in: seat-0 approve(escrow, 100)  https://...
[tx] buy-in: seat-0 escrow.seat(100)  https://...
[tx] buy-in: seat-1 approve(escrow, 100)  https://...
[tx] buy-in: seat-1 escrow.seat(100)  https://...
[tx] settle: escrow.settle(hand, table, seats, payouts)  https://...
[tx] probe: seat-0 chips.transfer(seat-1, 1)  https://...  (status 0)
[revert] probe: seat-0 chips.transfer(seat-1, 1): mined with status 0 (chips move only through pot settlement)
[tx] probe: seat-1 chips.transferFrom(seat-0, self, 1)  https://...  (status 0)
[revert] probe: seat-1 chips.transferFrom(seat-0, self, 1): mined with status 0 (escrow only)
waiting ~NNs for the 60s faucet cooldown on seat-1
[tx] faucet: seat-1 refill()  https://...

PASS  faucet           scripted seat faucets (free registration allotment)
      seat-0 registered now; seat-1 registered now; chips seat-0=100, seat-1=100
      - faucet: seat-0 register(): https://sepolia.basescan.org/tx/0x...
      ...
PASS  envelope-buy-in  envelope buy-in locked to the escrow, confirmed on-chain
PASS  canned-hand      Phase 1 engine plays the canned hand
PASS  pot-settlement   pot settlement received on-chain, matching engine awards
      chips seat-0=200, seat-1=0; hand marked settled, pot 0, seats released
PASS  transfer-blocked wallet-to-wallet chip transfer fails on-chain
      transfer reverted: 'chips move only through pot settlement' (mined=True, status=0); transferFrom reverted: 'escrow only' (mined=True, status=0); balances unchanged=True
PASS  faucet-refill    faucet refill after bust, no payment
      seat-1 0 -> 100 chips; tx value 0 wei; refill() is nonpayable
SKIP  judge-path       judge wallet path exercised end-to-end
PASS  explorer-links   explorer link for every on-chain step
RESULT: PASS (7/7 clauses passed, 1 skipped)
evidence: /home/nosos/Projects/dead-mans-hand/deployments/evidence/phase2-exit-fresh-<run>.json
exit=0
```

Which seat wins depends on the fixed canned deal. The local suite and the offline rehearsal both give seat 0 the 200-chip pot.

A failure looks like a `FAIL` clause with its reason, any later clauses showing `FAIL ... not reached`, `RESULT: FAIL (...)`, and `exit=1`. The evidence JSON is still written. Send the full output and the evidence file path. Specific cases:
- `FAIL transfer-blocked ... mined=False`: the RPC rejected the probe before inclusion, so no on-chain failure was recorded. Report it. The fix is to use a different RPC, not to accept the result.
- `FAIL transfer-blocked ... cannot pay for the 100000-gas probe`: the winning seat ran out of test ETH before the probe. Rerun with a larger `--seat-gas-eth` (the default 0.001 covers it many times over at Base Sepolia fees). Do not lower the probe gas.
- `FAIL transfer-blocked ... refused before execution`: the node refused the probe's `eth_call` (insufficient funds, intrinsic gas) before the contract ran, so there is no contract reason to record. Report the full message.
- `FAIL faucet-refill ... no seat busted`: in judge mode, the losing judge held more than 100 chips. Rerun with `--judge-wallets` (it prefers judges holding exactly 100) or report it.
- `TimeoutError: chain did not reach timestamp`: Base Sepolia stalled. Retry once.
- `ERROR: kbird envelope manager is not importable`: see step 2.

Finally, check status (read-only):

```sh
.venv/bin/python -m scripts.testnet_status
```

Expected: the deployment lines, `wiring OK: ...`, and `judge wallets: 4`, then one line per judge. The two judges that played show chips like `200` and `100`.

---

## 6. Record the evidence and commit it

Fill in the blank fields under "Phase 2 live testnet evidence" in `docs/PHASE-HANDOFFS.md` from the step 3–5 output and `deployments/*.json`. Then:

```sh
git add deployments/base-sepolia.json deployments/abi deployments/base-sepolia-judges.json deployments/evidence docs/PHASE-HANDOFFS.md
git diff --cached --name-only | grep -E '(^|/)\.env|judge-wallets\.env' && echo "STOP: secret file staged" || echo "OK: no secret files staged"
grep -qF -f <(sed -n 's/^[A-Z0-9_]*PRIVATE_KEY=\(0x\)\{0,1\}//p' .env .judge-wallets.env) <(git diff --cached) && echo "STOP: key material staged" || echo "OK: no key material staged"
git commit -m "Phase 2 live evidence: Base Sepolia deployment, judge wallets, exit rehearsal

Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>"
git push -u origin claude/phase2-live-testnet
```

The second `grep` compares the staged diff against the key values with `-q`, so it prints only `OK`/`STOP` and never a key. Both checks must print `OK`. If either prints `STOP`, run `git reset` and report. Push only if Kristopher wants the branch on the remote.

If both rehearsals passed, append the fleet lesson. The build session couldn't reach `~/fleet`, so this step falls to you.

```sh
printf '%s\n' "2026-11-26: on-chain negative tests never land if gas is estimated (eth_estimateGas rejects the revert before broadcast) | fix: eth_call first to capture the revert reason, then send with a fixed gas limit so the failure is mined with status 0 and has an explorer link | transfers to: any contract revert proof on testnets (Dead Man's Hand, kbird-wallet, crypto hub)" >> ~/fleet/notes/lessons.md
```

---

## BUILD SUMMARY

Written 2026-11-26 by Claude Code in a session that could edit files but couldn't run Python or git. **None of this code has been executed yet.** Step 1 is its first run.

- **Transport (`escrow/chain.py`).** One signing web3 transport. `Chain.base_sepolia(url)` asserts chain ID 84532 when it connects and again before every transaction is built. It signs with chain ID 84532 (EIP-1559), refuses known mainnet chain IDs and mainnet-looking RPC hosts, and requires an https RPC. `Chain.local_tester()` runs the same code on eth-tester for offline tests and accepts only the real `EthereumTesterProvider`. Gas top-ups are capped at 0.01 ETH per send. Secrets load from 0600 files only. Keys are never printed, and malformed-key errors withhold the value. The existing local-EVM path in `escrow/evm.py` is unchanged; I added only a `constructor_data` helper.
- **Deploy (`scripts/deploy_testnet.py`).** Deploys `DeadMansHandChips` and `TableEscrow` (with house as settler) from the house wallet, calls `chips.setEscrow(escrow)`, and verifies seven wiring checks. Writes `deployments/base-sepolia.json` and `deployments/abi/*.json` and prints BaseScan links. It refuses to run over an existing record (exit 2) unless `--force`, which archives the old record. `--dry-run` sends nothing.
- **Judge wallets (`scripts/judge_wallets.py`).** Four wallets by default. Each gets 0.002 test ETH from the house, then claims 100 chips by calling the faucet `register()` with its own key. Keys go only to `.judge-wallets.env` (0600). The script refuses to write unless git ignores that path, writes keys before any funding, never replaces existing keys and is safe to rerun. Public addresses and transactions go to `deployments/base-sepolia-judges.json`.
- **Live exit rehearsal (`run-live-rehearsal.sh` → `scripts/live_rehearsal.py` → `escrow/live.py`).** Faucet → kbird `ScopedEnvelopeManager` envelope (`agent_yolo`, `allowed_chains=["base"]`, `allowed_contracts=[escrow]`, cap = buy-in, `block_raw_transfers`, 1 h TTL + sweep) → on-chain `approve`/`seat`, confirmed → canned hand on the unchanged Phase 1 engine via the existing ledger → on-chain `settle` with engine payouts, with balance deltas checked → `transfer` and `transferFrom` probes broadcast with a fixed gas limit so they are mined and must revert (status 0, reasons captured) → free `refill()` after the 60 s cooldown, with tx value 0. It prints a PASS/FAIL/SKIP line per clause, writes evidence JSON and exits non-zero on any FAIL. `--judge-wallets` covers the judge-path clause.
- **Chips stay transfer-restricted.** No contract changed, and no send, gift or trade path exists. The only chip-transfer calls in the code are the two failure probes. The kbird `"base"` label is only a policy alias; every transaction goes through the 84532-asserting transport.
- **Tests (`tests/test_chain_transport.py`, 12 offline tests).** A mocked JSON-RPC provider checks that wrong chain IDs (8453, 1, 11155111) stop before anything is built and that the signed raw transaction carries chain ID 84532. Other tests cover mainnet URL and chain refusals, the gas cap, 0600/gitignore enforcement and no key leakage in output, deploy plus the refuse/force behavior, the CLI's exit 2 before any network access, judge creation, growth and never-printed keys, the full rehearsal on eth-tester in both fresh and judge modes (every clause PASS), an envelope denial reported as FAIL, and `expect_revert` refusing a call that succeeds.
- **Other changes.** `.gitignore` now covers `.env`, `.env.*`, `*.env`, `.judge-wallets.env`, temp key files and `*.key`. `escrow/rehearsal.open_buy_in` takes an optional escrow address, and its default behavior is unchanged. `docs/PHASE-HANDOFFS.md` has a live-evidence section with blanks for the operator. `deployments/README.md` and a README pointer are new.
- **Not done and still open in Phase 2.** Handoff items 2–3: binding a live gateway seat to a confirmed on-chain deposit, durable pending-deposit reconciliation, and enforcing 18+ and the WA geoblock at live claims. Also the house gas relayer, and handing judge keys to judges privately (Devpost private field). No engine bugs were found or touched.

---

## FIX ROUND 1

Written 2026-11-26 by Claude Code, again in a session that could edit files but couldn't run Python or git. Shell access was limited to reading files in this repo, so **none of this has been executed**. Step 1 is its first run. I couldn't read `~/Projects/crypto/kbird-wallet` either: the session had no permission outside this repo. Step 2's `tests/test_kbird_adapter.py` therefore checks the kbird integration against the real manager.

**The gas bug.** The traceback blamed a ballooned gas limit, but no transaction was ever built with one. The failure happened during estimation. On eth-tester, `Chain._send` called `eth_estimateGas` with no gas ceiling and no fee fields. eth-tester's `estimate_gas` discards any supplied `gas` and runs py-evm's `binary_gas_search`. When the minimum-gas probe fails, the search probes again at the block gas limit (~29,999,828). py-evm validates every probe as a London transaction: `balance >= gas × max_fee_per_gas`. eth-tester fills in a 1 gwei `max_fee_per_gas` when none is given, which makes 29,999,828 × 1 gwei = 0.029999828 ETH, the exact number in the traceback. Any wallet holding less than ~0.03 ETH failed, even though `register()` needs about 95k gas. The house wallet (10 test ETH) never hit it. Judges (0.002) and fresh seats (0.001) always did. That's why all three tests failed, and the code confirms it. The judge test failed in `ensure_judges → register()`. Both rehearsal tests fund seats with 0.001 ETH and fail at the faucet `register()`. The denial test then failed because it asserts `faucet == PASS` before the envelope step. A real node with fee fields set would also cap its search at the sender's balance, and the old code set neither field. Nothing bounded the gas limit either: an estimate of any size went straight into the signed transaction.

Fix in `escrow/chain.py`:
- Fixed ceilings per transaction: `CALL_GAS_CAP = 1,000,000` for anything with a `to`, and `DEPLOY_GAS_CAP = 6,000,000` for contract creation. `_send` refuses to sign any transaction whose gas limit is above its ceiling, including fixed-gas ones.
- Fees are computed once, before estimation. The estimate's search ceiling is `min(cap, (balance − value) // maxFeePerGas)`, so the probe is affordable by construction and the signed transaction uses the same fees.
- Live path: `eth_estimateGas` now carries that `gas` ceiling and the real `maxFeePerGas`/`maxPriorityFeePerGas`. An estimate above the ceiling raises `TxFailed` before anything is signed.
- Local path: eth-tester can't bound its own estimator, so the transport binary-searches with bounded `eth_call`s instead, with a 1,000-gas tolerance. The first probe at the ceiling also surfaces the revert reason.
- The padding is unchanged (`estimate × 1.25 + 10k`) but is now clamped to the ceiling. `deploy_testnet --dry-run` uses the same bounded path (`Chain.gas_limit_for`).
- The result: `register()` gets a limit of about 130k gas. At Base Sepolia fees that's around 1/100 of a 0.002 ETH top-up or less. Even at eth-tester's ~2 gwei it's under 1/4.

**P1-1: x402 skips the allowlist.** I added `escrow/authorize.py` with an `EnvelopeGuard`, and every DMH envelope action now goes through it: the live buy-in (`escrow/live.live_buy_in`) and the local and gateway rehearsals (`escrow/rehearsal.open_buy_in`).
- `authorize()` checks the target against the envelope's allowed contracts itself, for every action type, before it asks the primitive. A miss is denied whatever `evaluate_policy` returns.
- The allowlist it checks is the one DMH passed to `create_envelope`. If the primitive reports a different stored allowlist, the envelope is refused.
- It also checks chain, expiry, the per-action cap and the cumulative cap, then calls the primitive, which must approve too.
- Denials raise `EnvelopeDenied`, a `ValueError`, so existing callers behave as before.
- kbird wasn't edited.
- Regression test `test_x402_action_to_a_non_escrow_contract_is_denied_even_when_the_primitive_approves` uses a fake primitive that reproduces the hole (x402 → allowed for any target). `x402` and `x402_payment` actions aimed at a rogue `TableEscrow` with an attacker as settler, at the chips contract, or at a bare wallet are all denied. `live_buy_in` against the rogue escrow sends nothing, and the same envelope still buys in at the real escrow.

**P1-2: `record_spend` never called.**
- `authorize()` reserves the amount against a DMH-side tally and requires spent + reserved + amount ≤ cap.
- `live_buy_in` runs authorize → `approve` → `seat`. It confirms that both receipts have status 1 and that the escrow's `buyIn` grew by exactly the amount. Only then does it call `guard.record_spend`, which commits the reservation and forwards the spend to kbird's `record_spend(envelope_id, amount, …)`. Extra parameters such as chain, target and tx hash are filled by name.
- If the deposit can't have landed (would-revert, rejected, or mined with status 0), the reservation is released. If the outcome is ambiguous (broadcast, no receipt), the reservation is held.
- If the deposit confirmed but kbird can't or won't record it, the cap stays consumed and `live_buy_in` raises `... buy-in not complete`. The rehearsal clause then fails rather than passing.
- The `envelope-buy-in` clause now also requires each envelope's recorded spend to equal the buy-in.
- Tests: `test_second_buy_in_past_the_envelope_cumulative_cap_is_denied` runs against a kbird-like fake and a fake whose policy ignores `spent_usd`. A 60 buy-in through a cap-100 envelope lands on-chain and is recorded. A second 60 at another table is denied before anything is sent, with balances and escrow unchanged. `test_a_confirmed_deposit_the_primitive_cannot_record_is_not_a_complete_buy_in` covers the fail-closed case.

**Test changes, with reasons.** No existing assertion was weakened or removed.
- `FakeEnvelopes` gained `record_spend` and a `spent_usd + amount <= max_spend_usd` check. The live path now calls `record_spend` (required by P1-2), and the fake has to mirror the kbird API the code uses. That's a fixture change, not a changed expectation.
- `test_exit_rehearsal_passes_every_clause_on_the_local_chain` gained one assertion: both confirmed deposits were recorded.
- New in `tests/test_chain_transport.py`, 19 tests in total:
  - the RPC estimate carries a bounded `gas` and fee fields, and the signed limit is 97,500 for a 70k estimate
  - a 29,999,828-gas node estimate is refused before signing
  - a 0.002 ETH judge registers on eth-tester, and no transaction exceeds its ceiling or a quarter of the block gas limit
  - the P1-1, P1-2 and fail-closed tests above
- New file `tests/test_kbird_adapter.py`, run in step 2 and skipped elsewhere: the guard against the real `ScopedEnvelopeManager`.
- Neither of the original tests encoded a wrong expectation. They failed only because of the transport bug.

**Runbook changes.**
- Step 1 now stages the two new files and expects `19 passed`, then `N passed, 1 skipped`.
- Step 2 adds the real-kbird adapter test.
- Step 3 notes the expected dry-run gas size.
- The step 1 commit message mentions the guard.
- Nothing else changed.

**Fleet lesson to append once step 1 passes.** This session can't reach `~/fleet`.

```sh
printf '%s\n' "2026-11-26: eth-tester estimate_gas made a 0.002 ETH wallet 'unable to afford' a 70k-gas call (py-evm probes at the ~30M block limit and checks balance >= gas*maxFee) | fix: bound estimation (gas ceiling + real fee fields on RPC; bounded eth_call binary search on eth-tester) and refuse any limit above a per-tx cap | transfers to: any low-balance wallet tests on eth-tester/py-evm (kbird-wallet, crypto hub, Dead Man's Hand)" >> ~/fleet/notes/lessons.md
```

---

## FIX ROUND 2

**What the probe gas default really was.** The probe transaction was never sent at ~30M gas. `expect_revert` already sent it with a fixed `gas=120_000`, which is why the operator's run shows `mined=True, status=0`. The 30M came from the step before the send: the `eth_call` that reads the revert reason. That call was built as `{"from", "to", "data", "value"}`, with no `gas` and no fee fields. eth-tester's `call()` fills a missing `gas` with the pending block's available gas (`gas_limit - gas_used`, 30,029,122 at that point) and a missing fee with `max_fee_per_gas = 1 gwei`. py-evm then checks `balance >= gas × max_fee`: 30,029,122 × 10⁹ = 30029122000000000 wei, the exact figure in the failure. The seat held 0.00055 ETH, so the call failed before any contract code ran. `expect_revert` took *any* exception from that call as the revert reason, so it recorded py-evm's "cannot afford txn gas" message against a probe that really had reverted on-chain. The rehearsal's reason check (`'pot settlement'` / `'escrow only'`) rightly rejected it. So this was a fixed-gas send whose companion simulation used a block-scale default. Fix round 1 never touched that path.

**Changes (`escrow/chain.py`).**
- New `PROBE_GAS = 100_000` is now the `expect_revert` default (previously 120,000). Why 100k: a probe of the chip `transfer`/`transferFrom` costs 21k intrinsic, ~1k calldata and a few k up to the `revert`/`require`. A plain ERC-20 transfer that *succeeded* (the restriction missing) costs ~35–55k. At 100k, a broken restriction shows up as status 1 (caught as "succeeded; expected to revert"), not as an out-of-gas status 0. At eth-tester's ~1–3 gwei that's 0.0001–0.0003 ETH, and it's far less at Base Sepolia fees. Probe gas must lie in `[21,000, CALL_GAS_CAP]`.
- Fees are computed once. The reason-reading `eth_call` and the mined transaction both carry the same `gas = PROBE_GAS` and the same `maxFeePerGas`/`maxPriorityFeePerGas`. `_send` gained a `fees=` parameter, so the signed transaction uses exactly what was simulated.
- Before anything is simulated or signed, the probe checks `balance >= gas × maxFeePerGas` and raises `TxFailed("... cannot pay for the 100000-gas probe ...")` if the check fails. A seat that can't pay therefore fails with a clear message, not a misleading revert reason.
- Only a real contract revert is accepted as the reason: web3 `ContractLogicError` (RPC) or eth-tester `TransactionFailed`. Anything else, such as py-evm's `ValidationError` "cannot afford", an RPC "insufficient funds" or an intrinsic-gas error, raises `TxFailed("the probe was refused before execution, not reverted by the contract: ...")` and sends nothing.
- Probes still never touch `eth_estimateGas`. A test asserts this on the RPC path.

**Other fixed-gas sends audited.**
- `send_gas` uses `TRANSFER_GAS = 21_000`, correct for a plain ETH transfer, with explicit fees from `_send`. It is unchanged.
- No other `gas=` send exists in `chain.py`, `live.py` or `scripts/`.
- The other `eth_call` in the transport is the local gas search, `_search_gas`. It already carried a bounded `gas` and fee fields after fix round 1. It is unchanged.
- The view calls in `live.py` (`balanceOf`, `registered`, ...) go through web3's default `from`, the funded eth-tester coinbase or no balance check on RPC. They don't involve the seat's balance and are unchanged.

**Tests (`tests/test_chain_transport.py`, +4).**
- `test_transfer_probe_from_a_0_001_eth_seat_reverts_with_the_contract_reason` is the requested regression. Two seats are topped up with 0.001 ETH and register. The test asserts that the seat can't afford a block-scale probe. Then both probes are mined with status 0 at exactly `PROBE_GAS`, with reasons `chips move only through pot settlement` and `escrow only`, and chip balances stay unchanged.
- `test_a_probe_refused_before_execution_is_never_taken_as_a_revert`: an `eth_call` that raises the "cannot afford" error is refused, and nothing is sent.
- `test_a_probe_the_seat_cannot_pay_for_is_refused_before_anything_is_sent`: a zero-ETH signer is refused by the affordability guard.
- `test_rpc_probe_is_simulated_and_mined_at_the_fixed_probe_gas_never_estimated`: on the mocked RPC, no `eth_estimateGas` is called. The `eth_call` and the signed transaction carry `PROBE_GAS` and the same `maxFeePerGas`, and the record is mined with status 0, the contract reason and a BaseScan link.
- `test_exit_rehearsal_passes_every_clause_on_the_local_chain` is unchanged. No assertion was weakened, and the rehearsal's reason check is unchanged.

**Runbook changes.**
- Step 1 now expects `23 passed`, then `N passed, 1 skipped`. The staged paths and commands are unchanged.
- Step 5 lists the two new `transfer-blocked` failure messages.
- Nothing else changed.

**Fleet lesson to append once step 1 passes.**

```sh
printf '%s\n' "2026-11-26: an eth_call used to read a revert reason had no gas field; eth-tester defaulted it to the ~30M block gas and py-evm's 'cannot afford txn gas' was recorded as the contract's revert reason | fix: simulate with the same fixed gas + fee fields as the probe tx, and accept only ContractLogicError/TransactionFailed as a revert | transfers to: any revert-reason capture via eth_call on eth-tester/py-evm or geth with fee fields (kbird-wallet, crypto hub)" >> ~/fleet/notes/lessons.md
```

## FIX ROUND 3

- **What the would-succeed case was doing after round 2:** `register()` on fresh chips needs more than the fixed 100k `PROBE_GAS` because of its cold storage writes. The 100k probe `eth_call` ran out of gas. eth-tester raises `TransactionFailed` for *every* failed computation, so `_is_revert` accepted "Out of gas: Needed ..." as a contract revert reason. `expect_revert` then mined a 100k status-0 out-of-gas transaction and returned it. A call that would succeed was recorded as blocked, nothing raised, and one transaction was sent.
- **What I restored (`escrow/chain.py`):** out-of-gas is never treated as a revert (`_is_out_of_gas`). `_refuse_out_of_gas_probe` runs one more `eth_call`, not `eth_estimateGas`, at `min(CALL_GAS_CAP, balance // maxFeePerGas)` gas with the same fees, and then always raises `TxFailed` without sending anything. If that call succeeds, the message is "... it was expected to revert". If it reverts with a contract reason, the message is "refuses it only after the probe runs out". Otherwise the message is "out-of-gas is not a contract revert".
- **Kept from round 2:** the mined probe still uses a fixed `PROBE_GAS` and explicit fees with no estimation, the affordability refusal, the pre-execution refusal, and the status-0 return for genuine contract reverts. The transfer and transferFrom probes revert well under 100k, so the rehearsal path is unchanged. The round-2 lesson line should read "accept only ContractLogicError/TransactionFailed that is not out-of-gas as a revert".
- **Expected after this fix:** `tests/test_chain_transport.py` 23 passed. Full suite: N passed, 1 skipped (108 + 1 = 109 passed).
