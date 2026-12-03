"""Tests for gateway/siwe.py -- all offline, no network calls."""

import re
from datetime import datetime, timezone, timedelta
from unittest.mock import patch

import pytest
from eth_account import Account
from eth_account.messages import encode_defunct

from gateway.siwe import (
    ALLOWED_DOMAINS,
    DOMAIN,
    STATEMENT,
    SiweError,
    _used_nonces,
    build_message,
    resolve_domain,
    verify_message,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _sign(message: str, private_key: str) -> str:
    signable = encode_defunct(text=message)
    return Account.sign_message(signable, private_key=private_key).signature.hex()


def _make_account():
    acct = Account.create()
    return acct.address, acct.key.hex()


def _fresh_state():
    """Clear the in-process nonce store between tests."""
    _used_nonces.clear()


# ---------------------------------------------------------------------------
# Valid-signature test
# ---------------------------------------------------------------------------

class TestValidSignature:
    def test_valid_signature_verifies_and_returns_address(self):
        _fresh_state()
        address, privkey = _make_account()
        message, _nonce = build_message(address)
        sig = _sign(message, privkey)

        recovered = verify_message(message, sig)

        assert recovered.lower() == address.lower()


# ---------------------------------------------------------------------------
# Negative cases
# ---------------------------------------------------------------------------

class TestForgedSignature:
    def test_forged_signature_fails(self):
        """A signature made by a different key should not verify for the original address."""
        _fresh_state()
        address, _real_key = _make_account()
        _attacker_address, attacker_key = _make_account()

        message, _nonce = build_message(address)
        # Sign with the attacker's key -- the recovered address will differ.
        forged_sig = _sign(message, attacker_key)

        with pytest.raises(SiweError, match="signature address does not match"):
            verify_message(message, forged_sig)


class TestReplayedNonce:
    def test_replayed_nonce_fails(self):
        """The same (message, signature) pair verified a second time must fail."""
        _fresh_state()
        address, privkey = _make_account()
        message, _nonce = build_message(address)
        sig = _sign(message, privkey)

        # First attempt: succeeds.
        verify_message(message, sig)

        # Second attempt: same nonce must be rejected.
        with pytest.raises(SiweError, match="nonce already used"):
            verify_message(message, sig)


class TestExpiredMessage:
    def test_expired_message_fails(self):
        """A message whose expiration time is in the past must be rejected."""
        _fresh_state()
        address, privkey = _make_account()

        # Build a message, then rewrite the expiration to be 1 second in the past.
        message, _nonce = build_message(address)
        past = datetime.now(timezone.utc) - timedelta(seconds=1)
        past_str = past.strftime("%Y-%m-%dT%H:%M:%SZ")

        # Replace the Expiration Time line.
        expired_message = re.sub(
            r"Expiration Time: .+",
            f"Expiration Time: {past_str}",
            message,
        )

        # Sign the modified (expired) message.
        sig = _sign(expired_message, privkey)

        with pytest.raises(SiweError, match="expired"):
            verify_message(expired_message, sig)


class TestWrongDomain:
    def test_wrong_domain_fails(self):
        """A message whose domain is not on the allowlist must be rejected even if the signature is valid."""
        _fresh_state()
        address, privkey = _make_account()

        message, _nonce = build_message(address)

        # Replace the domain in the first line.
        wrong_message = message.replace(DOMAIN, "evil.example.com", 1)

        # Sign the modified message so the signature itself is valid for this text.
        sig = _sign(wrong_message, privkey)

        with pytest.raises(SiweError, match="wrong domain"):
            verify_message(wrong_message, sig)


class TestAllowedDomains:
    def test_kbird_embed_signs_in(self):
        """The iframe host (kbird.ai) gets a message naming itself and verifies."""
        _fresh_state()
        address, privkey = _make_account()

        message, _nonce = build_message(address, domain="kbird.ai")
        assert message.splitlines()[0].startswith("kbird.ai wants you to sign in")
        assert "URI: https://kbird.ai" in message

        sig = _sign(message, privkey)
        assert verify_message(message, sig).lower() == address.lower()

    def test_hostname_is_normalized(self):
        """Case and a trailing dot resolve to the canonical allowlisted host."""
        _fresh_state()
        address, privkey = _make_account()

        message, _nonce = build_message(address, domain="KBIRD.AI.")
        assert "kbird.ai wants you to sign in" in message
        sig = _sign(message, privkey)
        verify_message(message, sig)

    def test_unlisted_host_falls_back_to_default(self):
        """An unknown page host must never produce an arbitrary sign-in domain."""
        _fresh_state()
        address, _privkey = _make_account()

        message, _nonce = build_message(address, domain="evil.example.com")
        assert f"{DOMAIN} wants you to sign in" in message
        assert "evil.example.com" not in message

    def test_uri_must_match_domain(self):
        """An allowlisted domain with a URI pointing elsewhere is rejected."""
        _fresh_state()
        address, privkey = _make_account()

        message, _nonce = build_message(address)
        mixed = message.replace("URI: https://" + DOMAIN, "URI: https://kbird.ai", 1)
        sig = _sign(mixed, privkey)

        with pytest.raises(SiweError, match="wrong domain"):
            verify_message(mixed, sig)

    def test_resolve_domain_allowlist(self):
        assert resolve_domain("kbird.ai") == "kbird.ai"
        assert resolve_domain("www.kbird.ai") == "www.kbird.ai"
        assert resolve_domain("deadmanshand.pages.dev") == "deadmanshand.pages.dev"
        assert resolve_domain("127.0.0.1") == DOMAIN
        assert resolve_domain(None) == DOMAIN
        assert ALLOWED_DOMAINS == {"deadmanshand.pages.dev", "kbird.ai", "www.kbird.ai"}


def test_handoff_code_is_single_use_and_short_lived():
    from gateway.auth_session import create_handoff, redeem_handoff, _clear_all

    _clear_all()
    address = "0xB3824433Ac17f2DC9D8157225b37906D7580F8EF"
    code, ttl = create_handoff(address)
    assert ttl <= 600
    session = redeem_handoff(code)
    assert session is not None and session.address == address and not session.is_demo
    assert redeem_handoff(code) is None          # single use
    assert redeem_handoff("not-a-code") is None
