"""Read-only Base Sepolia status: chain ID, house balance, deployment and judge wallets.

Sends no transactions. Prints addresses and balances only, never keys.
"""

import argparse
import json
from pathlib import Path

from web3 import Web3

from scripts import DEFAULT_ENV, fail


def main(argv=None) -> None:
    from escrow.chain import Chain, house_config
    from escrow.live import DEPLOYMENT_FILE, JUDGE_SECRETS_FILE, load_deployment, read_judges, verify_wiring

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--deployment", type=Path, default=DEPLOYMENT_FILE)
    parser.add_argument("--judges", type=Path, default=JUDGE_SECRETS_FILE)
    args = parser.parse_args(argv)
    try:
        config = house_config(args.env)
        chain = Chain.base_sepolia(config.rpc_url)
        print(f"chain_id {chain.assert_chain()} (Base Sepolia) · latest block {chain.w3.eth.block_number}")
        print(f"house {config.address} · {Web3.from_wei(chain.balance(config.address), 'ether')} ETH · "
              f"{chain.address_url(config.address)}")
        if not args.deployment.exists():
            print(f"deployment: none ({args.deployment} missing)")
            return
        chips, escrow, record = load_deployment(chain, args.deployment)
        print(f"chips  {chips.address} · {chain.address_url(chips.address)}")
        print(f"escrow {escrow.address} · {chain.address_url(escrow.address)}")
        print("wiring OK: " + ", ".join(verify_wiring(chips, escrow, config.address)))
        print(f"deployed_at {record['deployed_at']} · total chip supply {chips.functions.totalSupply().call()}")
        judges = read_judges(args.judges)
        print(f"judge wallets: {len(judges)}")
        for name, address, _ in judges:
            print(f"  {name} {address} · {Web3.from_wei(chain.balance(address), 'ether')} ETH · "
                  f"chips {chips.functions.balanceOf(address).call()} · "
                  f"registered {chips.functions.registered(address).call()}")
    except (OSError, KeyError, ValueError, RuntimeError, json.JSONDecodeError) as exc:
        fail(f"{type(exc).__name__}: {exc}")


if __name__ == "__main__":
    main()
