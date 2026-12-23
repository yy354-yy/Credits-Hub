"""Platform manifests for the live-only backend.

Only platforms with a real adapter may advertise capabilities. Every other
catalog entry is kept so existing accounts remain readable, but it is marked as
not integrated and can never be presented as usable for automated execution.

M21 adds ``login_methods`` (CONTRACT M21 §1) and only advertises an
implemented flow: ``QR`` for WorkBuddy, ``IMPORT`` for TRAE, ``PAT`` +
``IMPORT`` for Qoder, ``DEVICE_CODE`` + ``IMPORT`` for MiniMax.

M21g: MiniMax Code now has a real device-code login and a real check-in status
reader.

M21h (owner instruction 2026-12-17 18:3x): ``CHECKIN_CLAIM`` is now advertised
for MiniMax as well, because the owner's only account really has to be claimed
from the hub instead of the official client. ``BALANCE_READ`` stays absent:
there is still no verified credits contract the owner asked to rely on.
"""
from __future__ import annotations

import json

CONTRACT_VERSION = "internal-v1"
NOT_INTEGRATED_REASON = "该平台尚未接入真实接口"
FULL_CAPABILITIES = ("BALANCE_READ", "CHECKIN_STATUS", "CHECKIN_CLAIM", "VALIDATE")
CHECKIN_CAPABILITIES = ("CHECKIN_STATUS", "CHECKIN_CLAIM", "VALIDATE")
# Qoder 一手实测（2026-12-18，真实 PAT）：/sash/api/v2/me/usage 的
# qoderUsage.userQuota 给 total/used/remaining/unit=credits，所以余额能精确读。
QODER_CAPABILITIES = CHECKIN_CAPABILITIES + ("BALANCE_READ",)
# Used when no automated claim is advertised yet: the user must claim in the
# official client. Never reported as a fake success.
CLAIM_NOT_ENABLED_REASON = "该平台暂未开放自动签到，请在官方客户端手动领取"

PLATFORMS: tuple[dict, ...] = (
    {
        "platform_id": "minimax_cn",
        "display_name": "MiniMax Code CN",
        "region": "CN",
        "unit": "minimax_points",
        # M21h: real device-code login, real sign-in status and a real claim
        # (``POST /minimax-cloud/api/v1/signin/claim``).
        # M23: ``BALANCE_READ`` 也接了——``fetch_credits`` 打
        # ``POST /matrix/api/v1/commerce/get_membership_info``（同一套 Bearer），
        # 读 ``op_credit_summary.total_remaining_amount``，读不到就报失败，
        # 不会返回编造的 0 或总量。
        "capabilities": FULL_CAPABILITIES,
        "login_methods": ("DEVICE_CODE", "IMPORT"),
        "manual_only": False,
        "disabled_reason": "已接入真实接口",
    },
    {
        "platform_id": "minimax_intl",
        "display_name": "MiniMax Code International",
        "region": "GLOBAL",
        "unit": "minimax_points",
        # M23：国际版与国内版主机/凭据域隔离（授权 account.minimax.io、
        # 业务 agent.minimax.io）。注意 minimaxi.com 是**国内站**账号域，别把国际版
        # 登录指到那边；国际版业务 API 只有 /minimax-cloud/api/v1/* 一族，
        # 没有 user/profile，账号标识从 credit/details 里取（见 adapters/minimax_intl.py）。
        # 登录走 DEVICE_CODE（RFC 8628，浏览器打开 account.minimax.io 确认），IMPORT 备用；
        # 只能真做的部分才声明：签到状态读取可用，领取与余额未实测，
        # 因此不声明 CHECKIN_CLAIM / BALANCE_READ。
        "capabilities": ("CHECKIN_STATUS", "VALIDATE"),
        "login_methods": ("DEVICE_CODE", "IMPORT"),
        "manual_only": False,
        "disabled_reason": "已接入真实接口（设备码登录 + 签到状态；领取/余额待实测）",
    },
    {
        "platform_id": "workbuddy_cn",
        "display_name": "WorkBuddy CN",
        "region": "CN",
        "unit": "workbuddy_credits",
        "capabilities": FULL_CAPABILITIES,
        "login_methods": ("QR",),
        "manual_only": False,
        "disabled_reason": "已接入真实接口",
    },
    {
        "platform_id": "workbuddy_intl",
        "display_name": "WorkBuddy 国际版",
        "region": "GLOBAL",
        "unit": "workbuddy_intl_credits",
        "capabilities": FULL_CAPABILITIES,
        "login_methods": ("QR",),
        "manual_only": False,
        "disabled_reason": "国际站独立授权、签到和额度查询",
    },
    {
        "platform_id": "zhima_cn",
        "display_name": "芝麻 Copilot CN",
        "region": "CN",
        "unit": "zhima_tokens",
        # 芝麻只做文本转发（OpenAI 兼容），不提供签到/额度接口；登录是手机号
        # + 短信验证码，走 POST /auth/sessions（method=SMS），所以账号页的
        # 「添加账号」里有短信登录入口，和 WorkBuddy/MiniMax 一致。
        "capabilities": ("VALIDATE",),
        "login_methods": ("SMS",),
        "manual_only": False,
        "disabled_reason": "已接入真实转发接口（仅对话，不含签到）",
    },
    {
        "platform_id": "lobsterai",
        "display_name": "LobsterAI",
        "region": "CN",
        "unit": "lobster_credits",
        "capabilities": (),
        "login_methods": (),
        "manual_only": False,
        "disabled_reason": "未接入：活动/资格/领取契约已读但未实测，且原实现依赖桌面投放身份，不做伪装客户端",
    },
    # --------------------------------------------------------------------- #
    # M23 目录登记（业主方案文件 §5）：先如实占位，未核实的渠道不编造能力。
    # 这些条目只有一个作用——供应商页能看见「还差什么」，而不是消失。
    # --------------------------------------------------------------------- #
    {
        "platform_id": "loomy",
        "display_name": "Loomy",
        "region": "CN",
        "unit": "loomy_credits",
        "capabilities": (),
        "login_methods": (),
        "manual_only": False,
        "disabled_reason": "未接入：只有短信/微信登录与每日额度函数名，HTTP 参数未核实，且无刷新端点（约 14 天会话）",
    },
    {
        "platform_id": "raccoon",
        "display_name": "Raccoon",
        "region": "CN",
        "unit": "raccoon_credits",
        "capabilities": (),
        "login_methods": (),
        "manual_only": False,
        "disabled_reason": "未接入：微信扫码/短信、refresh 轮换与奖励周期均未核实，不能按每日签到处理",
    },
    {
        "platform_id": "qoder_intl",
        "display_name": "Qoder International",
        "region": "GLOBAL",
        "unit": "qoder_credits",
        # 2026-12-18：无凭据实测 openapi.qoder.sh 的 /api/v1/userinfo、
        # /sash/api/v1/me/campaigns 都回 401 TOKEN_INVALID（路由存在、布局与国内版一致），
        # 因此复用国内版流程、只换主机。余额接口与国内版同路径，真实调用仍未测。
        "capabilities": QODER_CAPABILITIES,
        "login_methods": ("PAT", "IMPORT"),
        "manual_only": False,
        "disabled_reason": "已接入真实接口（入口 openapi.qoder.sh；真实调用未测）",
    },
    {
        "platform_id": "deepseek",
        "display_name": "DeepSeek",
        "region": "CN",
        "unit": "CNY",
        "capabilities": ("BALANCE_READ", "VALIDATE"),
        "login_methods": ("IMPORT",),
        "manual_only": False,
        "disabled_reason": "API Key · 查询账户余额，含充值和赠金",
    },
    {
        "platform_id": "openrouter",
        "display_name": "OpenRouter",
        "region": "GLOBAL",
        "unit": "openrouter_limit_usd",
        "capabilities": ("BALANCE_READ", "VALIDATE"),
        "login_methods": ("IMPORT",),
        "manual_only": False,
        "disabled_reason": "官网授权 · 查询密钥剩余限额，免费模型按日限流，无需签到",
    },
    {
        "platform_id": "xfyun",
        "display_name": "讯飞星火",
        "region": "CN",
        "unit": "xfyun_points",
        # 端点实测存在（无口令回 401 而非 404）：/v1/models、/v1/user/balance。
        # 星火没有签到/领取接口，所以只声明余额与校验。
        "capabilities": ("BALANCE_READ", "VALIDATE"),
        "login_methods": ("IMPORT",),
        "manual_only": False,
        "disabled_reason": "已接入真实接口（API 口令；余额字段未用真实账号验证，只给 PARTIAL）",
    },
    {
        "platform_id": "sensenova",
        "display_name": "商汤日日新",
        "region": "CN",
        "unit": "sensenova_points",
        # 端点实测存在（401 Forbidden）：/v1/llm/models、/v1/llm/chat-completions。
        # 商汤没有公开的余额/签到契约，所以只声明校验。
        "capabilities": ("VALIDATE",),
        "login_methods": ("IMPORT",),
        "manual_only": False,
        "disabled_reason": "已接入真实接口（AK/SK 或 API Key 校验；无公开余额/签到接口）",
    },
    {
        "platform_id": "zcode",
        "display_name": "ZCode",
        "region": "CN",
        "unit": "zcode_points",
        "capabilities": (),
        "login_methods": (),
        "manual_only": False,
        "disabled_reason": "未接入：签到需要人工验证码，不做无人值守领取",
    },
    {
        "platform_id": "cline",
        "display_name": "Cline",
        "region": "GLOBAL",
        "unit": "cline_credits",
        "capabilities": (),
        "login_methods": (),
        "manual_only": False,
        "disabled_reason": "未接入：只读额度优先，接口契约未核实",
    },
    {
        "platform_id": "gemini",
        "display_name": "Gemini",
        "region": "GLOBAL",
        "unit": "gemini_credits",
        "capabilities": (),
        "login_methods": (),
        "manual_only": False,
        "disabled_reason": "未接入：需要 Google OAuth 且 Code Assist 网络可达，额度接口未核实",
    },
    {
        "platform_id": "trae_cn",
        "display_name": "Trae CN",
        "region": "CN",
        "unit": "trae_credits",
        "capabilities": CHECKIN_CAPABILITIES,
        # M21 contract expected DEVICE_CODE, but no reference implements a TRAE
        # device-code endpoint; the documented desktop login-state import is used.
        # Reported to the controller instead of silently inventing an endpoint.
        "login_methods": ("IMPORT",),
        "manual_only": False,
        "disabled_reason": "已接入真实接口",
    },
    {
        "platform_id": "qoder_cn",
        "display_name": "Qoder CN",
        "region": "CN",
        "unit": "qoder_credits",
        # 余额来自 /sash/api/v2/me/usage（真实 PAT 实测，userQuota 有 total/remaining）。
        "capabilities": QODER_CAPABILITIES,
        "login_methods": ("PAT", "IMPORT"),
        "manual_only": False,
        "disabled_reason": "已接入真实接口",
    },
    {
        "platform_id": "qwen_office",
        "display_name": "千问办公（人工）",
        "region": "CN",
        "unit": "qwen_tokens",
        "capabilities": ("MANUAL_ONLY",),
        "login_methods": (),
        "manual_only": True,
        "disabled_reason": "仅人工：签到生产网关 404，未获许可，只读亦未授权",
    },
    {
        "platform_id": "codearts_doer",
        "display_name": "CodeArts Doer（人工）",
        "region": "CN",
        "unit": "codearts_points",
        "capabilities": ("MANUAL_ONLY",),
        "login_methods": (),
        "manual_only": True,
        "disabled_reason": "仅人工：claim/confirm 分离，需人工在官方界面完成",
    },
    {
        "platform_id": "doubao_work",
        "display_name": "豆包工作（人工）",
        "region": "CN",
        "unit": "doubao_points",
        "capabilities": ("MANUAL_ONLY",),
        "login_methods": (),
        "manual_only": True,
        "disabled_reason": "仅人工：无可靠 HTTP 契约，仅官方页面跳转与提醒",
    },
)

PLATFORM_BY_ID = {platform["platform_id"]: platform for platform in PLATFORMS}
PLATFORM_IDS = tuple(platform["platform_id"] for platform in PLATFORMS)
REAL_PLATFORM_IDS = tuple(
    platform["platform_id"]
    for platform in PLATFORMS
    if platform["platform_id"]
    in {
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
)


# Providers whose upstream channel is exposed by the Hub API gateway (proxyable).
# workbuddy_cn is deliberately excluded: the owner asked channel status to hide
# the domestic WorkBuddy lane that must not be resold through the gateway. The
# lane implementation itself stays in services/gateway.py for existing key
# routing, but it is not advertised by the channel-status surface.
# workbuddy_intl is exposed per owner request (2026-12-23): it appears in the
# channel-status list, gateway key channel choices and the forwardable category.
PROXYABLE_PLATFORM_IDS = frozenset(
    {"minimax_cn", "trae_cn", "zhima_cn", "workbuddy_intl"}
)

# "可转发" category: providers that can check in AND whose channel the API
# gateway can proxy. Derived from capabilities so a newly added proxyable
# provider automatically enters the category once it advertises CHECKIN_CLAIM.
FORWARDABLE_PLATFORM_IDS = frozenset(
    platform["platform_id"]
    for platform in PLATFORMS
    if platform["platform_id"] in PROXYABLE_PLATFORM_IDS
    and "CHECKIN_CLAIM" in platform["capabilities"]
)


def is_proxyable(platform_id: str) -> bool:
    return platform_id in PROXYABLE_PLATFORM_IDS


def is_forwardable(platform_id: str) -> bool:
    return platform_id in FORWARDABLE_PLATFORM_IDS


def platform_category(
    platform_id: str,
    *,
    capabilities: set[str] | list[str] | tuple[str, ...] | None = None,
    manual_only: bool | None = None,
    forwardable: bool | None = None,
) -> str:
    """Classify a provider for the console: forwardable/checkin_only/manual_only/other."""
    platform = PLATFORM_BY_ID.get(platform_id)
    caps = set(
        capabilities
        if capabilities is not None
        else (platform["capabilities"] if platform else ())
    )
    manual = (
        manual_only
        if manual_only is not None
        else bool(platform and platform["manual_only"])
    )
    can_forward = (
        forwardable
        if forwardable is not None
        else is_forwardable(platform_id)
    )
    if can_forward:
        return "forwardable"
    if manual or "MANUAL_ONLY" in caps:
        return "manual_only"
    if caps & {"CHECKIN_STATUS", "CHECKIN_CLAIM"}:
        return "checkin_only"
    return "other"


def disabled_reason(platform_id: str) -> str:
    platform = PLATFORM_BY_ID.get(platform_id)
    return platform["disabled_reason"] if platform else NOT_INTEGRATED_REASON


def login_methods(platform_id: str) -> list[str]:
    platform = PLATFORM_BY_ID.get(platform_id)
    if platform is None:
        return []
    return list(platform["login_methods"])


def capabilities(platform_id: str) -> list[str]:
    platform = PLATFORM_BY_ID.get(platform_id)
    if platform is None:
        return []
    return list(platform["capabilities"])


def manifest_rows(now: int) -> list[dict]:
    """Structural platform rows only; no accounts, credentials or snapshots."""
    rows = []
    for platform in PLATFORMS:
        integrated = platform["platform_id"] in REAL_PLATFORM_IDS
        if integrated:
            evidence = "LIVE"
        elif platform["manual_only"]:
            evidence = "MANUAL_ONLY"
        else:
            evidence = "NOT_INTEGRATED"
        # The platform-level live switch stays closed in seeded/test rows until
        # the owner approves a credential; the catalog only states the truth.
        rows.append(
            {
                "id": platform["platform_id"],
                "display_name": platform["display_name"],
                "region": platform["region"],
                "unit": platform["unit"],
                "contract_version": CONTRACT_VERSION,
                "evidence": evidence,
                "approval_ref": None,
                "capability_json": _json_list(platform["capabilities"]),
                "login_methods_json": _json_list(platform["login_methods"]),
                "live_enabled": 0,
                "manual_only": 1 if platform["manual_only"] else 0,
                "forwardable": 1 if platform["platform_id"] in FORWARDABLE_PLATFORM_IDS else 0,
                "updated_at": now,
            }
        )
    return rows


def _json_list(values: tuple[str, ...]) -> str:
    return json.dumps(list(values))
