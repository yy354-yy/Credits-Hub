from app.adapters.base import AdapterContext
from app.adapters.manifest import (
    NOT_INTEGRATED_REASON,
    PLATFORM_BY_ID,
    PLATFORMS,
    REAL_PLATFORM_IDS,
    disabled_reason,
)
from app.adapters.registry import registry
from app.core.errors import UnsupportedOperation


def test_catalog_covers_remaining_providers_honestly():
    """M23/M24：目录补齐方案文件里的渠道；没有真实适配器的一律空能力 + 明确原因。"""
    assert len(PLATFORMS) == 21
    assert set(REAL_PLATFORM_IDS) == {
        "workbuddy_cn",
        "workbuddy_intl",
        "qoder_cn",
        "qoder_intl",
        "trae_cn",
        "minimax_cn",
        "minimax_intl",
        "zhima_cn",
        "deepseek",
        "openrouter",
        "xfyun",
        "sensenova",
    }
    manual = {p["platform_id"] for p in PLATFORMS if p["manual_only"]}
    assert manual == {"qwen_office", "codearts_doer", "doubao_work"}
    # 未接入的渠道：能力与登录方式都必须为空，原因不能是空话
    for platform_id in ("lobsterai", "loomy", "raccoon", "zcode", "cline", "gemini"):
        platform = PLATFORM_BY_ID[platform_id]
        assert platform["capabilities"] == (), platform_id
        assert platform["login_methods"] == (), platform_id
        assert platform_id not in REAL_PLATFORM_IDS
        assert platform["disabled_reason"].startswith("未接入"), platform_id
    # Qoder 国际版：复用国内版流程，只换主机（openapi.qoder.sh）
    qoder_intl = PLATFORM_BY_ID["qoder_intl"]
    assert qoder_intl["region"] == "GLOBAL"
    assert qoder_intl["login_methods"] == ("PAT", "IMPORT")
    assert qoder_intl["capabilities"] == (
        "CHECKIN_STATUS",
        "CHECKIN_CLAIM",
        "VALIDATE",
        "BALANCE_READ",
    )
    # 讯飞：API 口令 + 余额；商汤：只有校验（没有公开余额/签到）
    assert PLATFORM_BY_ID["xfyun"]["capabilities"] == ("BALANCE_READ", "VALIDATE")
    assert PLATFORM_BY_ID["xfyun"]["login_methods"] == ("IMPORT",)
    assert PLATFORM_BY_ID["sensenova"]["capabilities"] == ("VALIDATE",)
    assert PLATFORM_BY_ID["sensenova"]["login_methods"] == ("IMPORT",)
    # 国际版：与国内版隔离；登录是网页授权（DEVICE_CODE）+ 备选导入
    intl = PLATFORM_BY_ID["minimax_intl"]
    assert intl["region"] == "GLOBAL"
    assert intl["login_methods"] == ("DEVICE_CODE", "IMPORT")
    assert intl["capabilities"] == ("CHECKIN_STATUS", "VALIDATE")
    assert "CHECKIN_CLAIM" not in intl["capabilities"]
    assert "BALANCE_READ" not in intl["capabilities"]
    assert PLATFORM_BY_ID["workbuddy_cn"]["capabilities"]
    # Qoder：签到三件 + 余额（2026-12-18 真实 PAT 实测 userQuota 可读）
    assert PLATFORM_BY_ID["qoder_cn"]["capabilities"] == (
        "CHECKIN_STATUS",
        "CHECKIN_CLAIM",
        "VALIDATE",
        "BALANCE_READ",
    )
    assert PLATFORM_BY_ID["trae_cn"]["capabilities"] == (
        "CHECKIN_STATUS",
        "CHECKIN_CLAIM",
        "VALIDATE",
    )
    # M23：MiniMax 的余额读取真的接上了（get_membership_info），四个能力齐全。
    assert PLATFORM_BY_ID["minimax_cn"]["capabilities"] == (
        "BALANCE_READ",
        "CHECKIN_STATUS",
        "CHECKIN_CLAIM",
        "VALIDATE",
    )
    assert PLATFORM_BY_ID["lobsterai"]["capabilities"] == ()
    # 芝麻只做文本转发：能力仅 VALIDATE；登录是手机号 + 短信验证码，
    # 走 POST /auth/sessions（method=SMS），所以账号页可以「添加账号」。
    assert PLATFORM_BY_ID["zhima_cn"]["capabilities"] == ("VALIDATE",)
    assert PLATFORM_BY_ID["zhima_cn"]["login_methods"] == ("SMS",)
    assert disabled_reason("lobsterai").startswith("未接入")
    assert disabled_reason("minimax_cn") == "已接入真实接口"


def test_login_methods_match_the_implemented_flow():
    assert PLATFORM_BY_ID["workbuddy_cn"]["login_methods"] == ("QR",)
    assert PLATFORM_BY_ID["qoder_cn"]["login_methods"] == ("PAT", "IMPORT")
    assert PLATFORM_BY_ID["trae_cn"]["login_methods"] == ("IMPORT",)
    assert PLATFORM_BY_ID["minimax_cn"]["login_methods"] == (
        "DEVICE_CODE",
        "IMPORT",
    )
    assert PLATFORM_BY_ID["zhima_cn"]["login_methods"] == ("SMS",)
    assert PLATFORM_BY_ID["lobsterai"]["login_methods"] == ()


def test_platform_without_real_adapter_degrades_explicitly():
    reason = disabled_reason("lobsterai")
    assert reason.startswith("未接入")
    try:
        registry.get("lobsterai")
    except UnsupportedOperation as exc:
        assert str(exc) == NOT_INTEGRATED_REASON
    else:
        raise AssertionError("unintegrated platform must not resolve an adapter")


def test_manual_platform_adapter_refuses_without_io():
    ctx = AdapterContext(
        account_id="acct-x",
        platform_id="qwen_office",
        label="x",
        trace_id="t",
        business_date="2026-12-16",
        timezone_name="Asia/Shanghai",
    )
    try:
        registry.get("qwen_office").checkin_status(ctx)
    except UnsupportedOperation:
        pass
    else:
        raise AssertionError("manual-only adapter must refuse")
