"""House faucet: send Base Sepolia gas to an agent wallet so it can self-register.

The chip contract's register() is per-caller, so the house cannot claim chips
on someone else's behalf. What it can do is pay the gas: this sends a small
amount of test ETH from the house wallet to a wallet that has none, after which
that wallet calls register() itself and gets its 100 play-money chips.

Testnet only (chain 84532), capped, and read-only unless --send is passed:

    python -m scripts.fund_wallet --address 0xB382... --dry-run
    python -m scripts.fund_wallet --address 0xB382... --send

Neither the house key nor the recipient's key is printed; the house key is
read from the gitignored .env by the existing transport.
"""

import argparse
from decimal import Decimal
from pathlib import Path

from web3 import Web3

from scripts import DEFAULT_ENV, fail

CAP_WEI = Web3.to_wei(0.01, "ether")     # never send more than this in one call
MIN_WEI = Web3.to_wei(0.0005, "ether")   # below this it cannot pay for a register()


def main(argv=None) -> None:
    from escrow.chain import TxFailed, WrongChain
    from escrow.live import connect_house

    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--address", required=True, help="the agent wallet to fund")
    parser.add_argument("--gas-eth", type=Decimal, default=Decimal("0.002"),
                        help="target gas balance for the wallet (default 0.002, max 0.01)")
    parser.add_argument("--env", type=Path, default=DEFAULT_ENV)
    parser.add_argument("--send", action="store_true",
                        help="actually send; without it the script only reports")
    parser.add_argument("--dry-run", action="store_true", help="explicit no-send alias")
    args = parser.parse_args(argv)

    target = Web3.to_checksum_address(args.address)
    want = Web3.to_wei(args.gas_eth, "ether")
    if not MIN_WEI <= want <= CAP_WEI:
        fail(f"gas target must be between 0.0005 and 0.01 ETH (got {args.gas_eth})")

    try:
        chain, house = connect_house(args.env)
        chain_id = chain.assert_chain()
        house_balance = chain.balance(house)
        target_balance = chain.balance(target)
    except (WrongChain, TxFailed, OSError, KeyError, ValueError, RuntimeError) as exc:
        fail(f"{type(exc).__name__}: {exc}")
        return

    topup = max(0, want - target_balance)
    print(f"chain {chain_id} (Base Sepolia) · house {house}")
    print(f"house balance {Web3.from_wei(house_balance, 'ether')} ETH")
    print(f"target {target} holds {Web3.from_wei(target_balance, 'ether')} ETH")
    print(f"top-up needed {Web3.from_wei(topup, 'ether')} ETH")

    if topup == 0:
        print("target already has the gas it needs; nothing to send")
        return
    if topup > CAP_WEI:
        fail(f"refusing to send {Web3.from_wei(topup, 'ether')} ETH in one call")
        return
    if house_balance < topup + Web3.to_wei(0.002, "ether"):
        fail("house balance is too low to fund this and keep a reserve")
        return

    if not args.send or args.dry_run:
        print("dry run: nothing sent. Re-run with --send to pay the gas.")
        print(f"afterwards the wallet calls register() on the chip contract for 100 chips")
        return

    try:
        record = chain.send_gas("gas: house -> agent", sender=house, to=target, wei=topup)
    except (TxFailed, RuntimeError) as exc:
        fail(f"{type(exc).__name__}: {exc}")
        return
    print(f"sent {Web3.from_wei(topup, 'ether')} ETH")
    print(f"tx: {record.url}")
    print("next, from the funded wallet: register() on 0xa33F353Ee827fDF425BF03621aAC8fEA9032fcDd")


if __name__ == "__main__":
    main()
