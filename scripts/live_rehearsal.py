"""Phase 2 exit rehearsal against Base Sepolia (84532).

Faucet -> kbird envelope buy-in locked to the escrow -> canned hand on the
Phase 1 engine -> on-chain pot settlement -> wallet-to-wallet transfer probes
that must revert on-chain -> free faucet refill after bust. Prints one
PASS/FAIL line per exit-criterion clause with BaseScan links, writes a
non-secret evidence JSON under deployments/evidence/, and exits non-zero on FAIL.

Default seats are two throwaway wallets (keys in memory only, funded with a
little gas from the house). --judge-wallets seats two judge wallets from
.judge-wallets.env to exercise the judge path. Run via ./run-live-rehearsal.sh
so the kbird-wallet checkout is importable.
"""

import argparse
import secrets
import tempfile
from decimal import Decimal
from pathlib import Path

from web3 import Web3

from scripts import DEFAULT_ENV, fail


def envelope_manager(directory: Path):
    try:
        from core.envelopes import ScopedEnvelopeManager
    except ImportError as exc:
        fail(f"kbird envelope manager is not importable ({exc}). Run ./run-live-rehearsal.sh, or set "
             "KBIRD_WALLET_DIR to a kbird-wallet checkout.")
    return ScopedEnvelopeManager(storage_path=str(directory / "envelopes.json"),
                                 key_material=secrets.token_bytes(32))


def main(argv=None) -> None:
    from escrow.chain import TxFailed, WrongChain
    from escrow.live import (
        DEPLOYMENT_FILE, EVIDENCE_DIR, JUDGE_SECRETS_FILE, connect_house, exit_rehearsal, fresh_seats,
        load_deployment, pick_judge_seats, read_judges,
    )

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--deployment", type=Path, default=DEPLOYMENT_FILE)
    parser.add_argument("--judge-wallets", action="store_true", help="seat two judge wallets instead of fresh ones")
    parser.add_argument("--seat-gas-eth", type=Decimal, default=Decimal("0.001"),
                        help="test-ETH gas per fresh seat (default 0.001, max 0.01)")
    parser.add_argument("--evidence-dir", type=Path, default=EVIDENCE_DIR)
    args = parser.parse_args(argv)

    with tempfile.TemporaryDirectory(prefix="dmh-envelopes-") as temp:
        manager = envelope_manager(Path(temp))
        try:
            chain, house = connect_house(args.env)
            chips, escrow, _ = load_deployment(chain, args.deployment)
            if args.judge_wallets:
                buy_in = chips.functions.ALLOTMENT().call()
                seats = pick_judge_seats(chain, chips, read_judges(JUDGE_SECRETS_FILE), buy_in)
                mode, gas = "judge", Web3.to_wei(Decimal("0.0005"), "ether")
            else:
                seats = fresh_seats(chain, 2)
                mode, gas = "fresh", Web3.to_wei(args.seat_gas_eth, "ether")
            report = exit_rehearsal(chain, chips, escrow, house, manager, seats, mode=mode,
                                    seat_gas_wei=gas, evidence_dir=args.evidence_dir)
        except (WrongChain, TxFailed, OSError, KeyError, ValueError, RuntimeError) as exc:
            fail(f"{type(exc).__name__}: {exc}")
    raise SystemExit(0 if report["result"] == "PASS" else 1)


if __name__ == "__main__":
    main()
