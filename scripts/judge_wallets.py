"""Create and pre-fund the judge wallets on Base Sepolia (84532).

Each judge wallet gets test ETH for gas from the house wallet, then claims its
free chip allotment by calling the faucet (register()) with its own key.

Keys are written ONLY to .judge-wallets.env (mode 0600, must be gitignored;
the script refuses otherwise). Existing judge keys are never replaced; rerunning
tops up gas, registers any judge not yet registered on the current chips
contract, and adds wallets if --count grew. Prints addresses and tx links only.
"""

import argparse
from decimal import Decimal
from pathlib import Path

from web3 import Web3

from scripts import DEFAULT_ENV, fail


def main(argv=None) -> None:
    from escrow.chain import TxFailed, WrongChain
    from escrow.live import (
        DEPLOYMENT_FILE, JUDGE_SECRETS_FILE, JUDGES_PUBLIC_FILE, connect_house, ensure_judges, load_deployment,
    )

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--deployment", type=Path, default=DEPLOYMENT_FILE)
    parser.add_argument("--count", type=int, default=4, help="number of judge wallets (default 4)")
    parser.add_argument("--gas-eth", type=Decimal, default=Decimal("0.002"),
                        help="target test-ETH gas balance per judge (default 0.002, max 0.01)")
    args = parser.parse_args(argv)
    try:
        chain, house = connect_house(args.env)
        chips, _, _ = load_deployment(chain, args.deployment)
        print(f"Base Sepolia (chain {chain.assert_chain()}) · house {house} · "
              f"{Web3.from_wei(chain.balance(house), 'ether')} ETH · chips {chips.address}")
        rows = ensure_judges(chain, house, chips, count=args.count, gas_wei=Web3.to_wei(args.gas_eth, "ether"),
                             secrets_path=JUDGE_SECRETS_FILE, public_path=JUDGES_PUBLIC_FILE)
    except (WrongChain, TxFailed, OSError, KeyError, ValueError, RuntimeError) as exc:
        fail(f"{type(exc).__name__}: {exc}")
    print("")
    for row in rows:
        print(f"JUDGE {row['name']} {row['address']} eth={row['eth']} chips={row['chips']} {row['url']}")
        for tx in row["txs"]:
            print(f"      {tx['step']}: {tx['url']}")
    print(f"keys: {JUDGE_SECRETS_FILE.name} (0600, gitignored, not printed) · addresses: {JUDGES_PUBLIC_FILE}")


if __name__ == "__main__":
    main()
