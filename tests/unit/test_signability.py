"""F1 (audit qa/AUDIT-M21-Reverify.md): signability is a capability, not a name.

MiniMax Code used to advertise only ``VALIDATE`` (sign-in happened inside its own
client), so its accounts never sat in the "expected check-in" denominator. M21h
advertises ``CHECKIN_CLAIM`` for it, so a MiniMax account with an enabled
schedule now counts as expected -- the switch that matters is still the
capability, which the manual-only and unintegrated platforms prove.
"""
from __future__ import annotations

from app.services.balances import _is_signable


def _row(platform_id: str, **overrides) -> dict:
    row = {
        "platform_id": platform_id,
        "enabled": 1,
        "manual_only": 0,
        "schedule_enabled": 1,
        "eligibility": "ELIGIBLE",
    }
    row.update(overrides)
    return row


def test_platform_without_checkin_capability_is_not_signable():
    # A platform that advertises no ``CHECKIN_CLAIM`` can never be "expected to
    # sign", whatever its name is: the capability decides, not the platform id.
    assert _is_signable(_row("qwen_office", manual_only=0)) is False


def test_platform_with_checkin_capability_is_signable():
    assert _is_signable(_row("workbuddy_cn")) is True
    assert _is_signable(_row("qoder_cn")) is True
    assert _is_signable(_row("trae_cn")) is True
    # M21h: MiniMax Code really claims from the hub now.
    assert _is_signable(_row("minimax_cn")) is True


def test_unknown_and_manual_platforms_are_not_signable():
    assert _is_signable(_row("lobsterai")) is False
    assert _is_signable(_row("qwen_office", manual_only=1)) is False


def test_disabled_or_unscheduled_or_ineligible_accounts_stay_out():
    assert _is_signable(_row("workbuddy_cn", enabled=0)) is False
    assert _is_signable(_row("workbuddy_cn", schedule_enabled=0)) is False
    assert _is_signable(_row("workbuddy_cn", eligibility="INELIGIBLE")) is False
    assert _is_signable(_row("workbuddy_cn", eligibility="INACTIVE")) is False


def test_expired_auth_is_still_expected_to_sign():
    # B/C: a logged-out account is "should sign" and shows up as need_login /
    # failed, never silently dropped from the denominator.
    assert _is_signable(_row("workbuddy_cn", eligibility="UNKNOWN")) is True
