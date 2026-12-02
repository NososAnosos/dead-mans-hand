"""EIP-4361 Sign-In With Ethereum (SIWE) for Dead Man's Hand.

Provides two public functions:
  build_message(address, domain=None)  -> (message_text, nonce)
  verify_message(message_text, signature) -> address

The domain in the message must be one the app is actually served from
(``ALLOWED_DOMAINS``): ``deadmanshand.pages.dev`` and ``kbird.ai`` (which
embeds the table in an iframe at ``/dmh-table/``).  The caller passes the
requesting page's hostname; unknown hosts fall back to the default domain.

Verification raises SiweError on any failure: bad signature, replayed nonce,
expired message, or a domain/URI pair that is not on the allowlist.

Nonces are single-use and tracked in memory. A nonce is consumed on first
successful verification; a second attempt with the same nonce raises SiweError.
"""

import re
import secrets
from datetime import datetime, timezone, timedelta

from eth_account import Account
from eth_account.messages import encode_defunct

DOMAIN = "deadmanshand.pages.dev"
# Every origin the table app is served from.  A wallet must only ever be asked
# to sign for one of these: EIP-4361 binds the message to the requesting site,
# and wallets flag or refuse a message naming a different domain.
ALLOWED_DOMAINS = frozenset({
    "deadmanshand.pages.dev",
    "kbird.ai",
    "www.kbird.ai",
})
STATEMENT = "Sign in to Dead Man's Hand"
VERSION = "1"
EXPIRY_MINUTES = 10

# In-memory single-use nonce store.
_used_nonces: set[str] = set()


class SiweError(Exception):
    """Raised when SIWE verification fails for any reason."""


def resolve_domain(candidate: str | None = None) -> str:
    """Return the domain to put in the message.

    ``candidate`` is the hostname of the page the player is signing in from
    (``window.location.hostname``).  Only allowlisted hosts are honoured;
    anything else falls back to ``DOMAIN`` so local/dev pages still work.
    """
    if isinstance(candidate, str):
        value = candidate.strip().lower().rstrip(".")
        if value in ALLOWED_DOMAINS:
            return value
    return DOMAIN


def build_message(address: str, domain: str | None = None) -> tuple[str, str]:
    """Return (eip4361_message, nonce).

    ``domain`` is the origin hostname the page is served from; it is resolved
    against ``ALLOWED_DOMAINS``.  The caller should store the nonce and pass
    the message to the wallet for signing.  The nonce is not consumed until
    verify_message succeeds.
    """
    domain = resolve_domain(domain)
    nonce = secrets.token_hex(16)
    now = datetime.now(timezone.utc)
    expiry = now + timedelta(minutes=EXPIRY_MINUTES)

    # EIP-4361 canonical format.
    message = (
        f"{domain} wants you to sign in with your Ethereum account:\n"
        f"{address}\n"
        f"\n"
        f"{STATEMENT}\n"
        f"\n"
        f"URI: https://{domain}\n"
        f"Version: {VERSION}\n"
        f"Chain ID: 84532\n"
        f"Nonce: {nonce}\n"
        f"Issued At: {_fmt_iso(now)}\n"
        f"Expiration Time: {_fmt_iso(expiry)}"
    )
    return message, nonce


def verify_message(message: str, signature: str) -> str:
    """Verify a signed EIP-4361 message.

    Returns the checksummed signer address on success.
    Raises SiweError on any failure.
    """
    parsed = _parse(message)

    _check_domain(parsed)
    _check_expiry(parsed)
    _check_nonce(parsed)

    address = _recover(message, signature)

    # Case-insensitive comparison; return the canonical checksummed form.
    if address.lower() != parsed["address"].lower():
        raise SiweError("signature address does not match message address")

    # Consume the nonce now that everything checks out.
    _used_nonces.add(parsed["nonce"])

    return address


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _fmt_iso(dt: datetime) -> str:
    """Return an ISO-8601 UTC string with second precision and Z suffix."""
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse(message: str) -> dict:
    """Extract fields from an EIP-4361 message text."""
    lines = message.splitlines()
    if len(lines) < 10:
        raise SiweError("message too short to be valid EIP-4361")

    # Line 0: "<domain> wants you to sign in with your Ethereum account:"
    domain_match = re.match(r"^(.+) wants you to sign in with your Ethereum account:$", lines[0])
    if not domain_match:
        raise SiweError("malformed EIP-4361 header line")

    # Line 1: address
    address = lines[1].strip()

    # Remaining fields are key: value pairs after the blank lines and statement.
    fields: dict = {
        "domain": domain_match.group(1),
        "address": address,
    }
    for line in lines:
        for key in ("URI", "Version", "Chain ID", "Nonce", "Issued At", "Expiration Time"):
            prefix = f"{key}: "
            if line.startswith(prefix):
                fields[key.lower().replace(" ", "_")] = line[len(prefix):]

    required = {"domain", "address", "nonce", "issued_at", "expiration_time"}
    missing = required - fields.keys()
    if missing:
        raise SiweError(f"missing EIP-4361 fields: {missing}")

    return fields


def _check_domain(parsed: dict) -> None:
    domain = parsed["domain"].lower().rstrip(".")
    if domain not in ALLOWED_DOMAINS:
        raise SiweError(f"wrong domain: {parsed['domain']!r} is not an allowed origin")
    uri = (parsed.get("uri") or "").strip().lower().rstrip("/")
    if uri != f"https://{domain}":
        raise SiweError(
            f"wrong domain: URI {parsed.get('uri')!r} does not match domain {domain!r}"
        )
    parsed["domain"] = domain


def _check_expiry(parsed: dict) -> None:
    expiry_str = parsed["expiration_time"]
    try:
        expiry = datetime.strptime(expiry_str, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        raise SiweError(f"cannot parse expiration_time: {expiry_str!r}")
    if datetime.now(timezone.utc) >= expiry:
        raise SiweError("message has expired")


def _check_nonce(parsed: dict) -> None:
    nonce = parsed["nonce"]
    if nonce in _used_nonces:
        raise SiweError(f"nonce already used: {nonce!r}")


def _recover(message: str, signature: str) -> str:
    try:
        signable = encode_defunct(text=message)
        return Account.recover_message(signable, signature=signature)
    except Exception as exc:
        raise SiweError(f"signature recovery failed: {exc}") from exc
