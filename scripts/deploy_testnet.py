"""Deploy DeadMansHandChips + TableEscrow to Base Sepolia (84532) from the house wallet.

Wires chips.setEscrow(escrow), with the house wallet as token owner, escrow
owner and settler. Writes deployments/base-sepolia.json (no secrets) and
deployments/abi/*.json, and prints BaseScan links.

Refuses to run if deployments/base-sepolia.json exists, unless --force is given;
--force deploys a new pair and archives the old record under deployments/archive/.
"""

import argparse
from pathlib import Path

from web3 import Web3

from scripts import DEFAULT_ENV, fail


def main(argv=None) -> None:
    from escrow.chain import TxFailed, WrongChain
    from escrow.evm import compiled, constructor_data
    from escrow.live import DEPLOYMENT_FILE, DeploymentExists, connect_house, deploy_contracts

    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--deployment", type=Path, default=DEPLOYMENT_FILE)
    parser.add_argument("--force", action="store_true", help="deploy a new pair even if a record exists")
    parser.add_argument("--dry-run", action="store_true", help="compile, connect and estimate gas only")
    args = parser.parse_args(argv)

    if args.deployment.exists() and not args.force and not args.dry_run:
        fail(f"{args.deployment} already exists; refusing to redeploy. Pass --force to deploy a new pair.", 2)
    try:
        compiled()
        chain, house = connect_house(args.env)
        balance = chain.balance(house)
        print(f"Base Sepolia (chain {chain.assert_chain()}) · deployer/house {house} · "
              f"{Web3.from_wei(balance, 'ether')} ETH")
        if args.dry_run:
            gas, fees = chain.gas_limit_for("dry run: deploy DeadMansHandChips",
                                            {"data": constructor_data("DeadMansHandChips"), "value": 0}, sender=house)
            print(f"dry run: DeadMansHandChips deploy ~{gas} gas; maxFeePerGas {fees['maxFeePerGas']} wei; "
                  f"upper-bound cost for the chips deploy {Web3.from_wei(gas * fees['maxFeePerGas'], 'ether')} ETH")
            print("dry run: no transactions sent")
            return
        if balance < Web3.to_wei(0.002, "ether"):
            fail("house wallet holds under 0.002 ETH; top it up from a Base Sepolia faucet first")
        record = deploy_contracts(chain, house, path=args.deployment, force=args.force)
    except DeploymentExists as exc:
        fail(str(exc), 2)
    except (WrongChain, TxFailed, OSError, KeyError, ValueError, RuntimeError) as exc:
        fail(f"{type(exc).__name__}: {exc}")
    chips, escrow = record["contracts"]["DeadMansHandChips"], record["contracts"]["TableEscrow"]
    print(f"DEPLOYED chips  {chips['address']}  {chips['url']}")
    print(f"DEPLOYED escrow {escrow['address']}  {escrow['url']}")
    print(f"wrote {args.deployment}")


if __name__ == "__main__":
    main()
