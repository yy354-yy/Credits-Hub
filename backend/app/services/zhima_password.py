"""芝麻交互式密码登录、短信找回；只返回可持久化的令牌和账号信息。"""
import base64
import re

import httpx

from . import zhima_lane as lane
from .zhima_lane import ZhimaError


def _b64(password: str) -> str:
    try:
        return base64.b64encode(password.encode('latin-1')).decode('ascii')
    except UnicodeEncodeError:
        raise ZhimaError(422, '芝麻密码不支持中文等非 Latin-1 字符') from None


def encode_login_password(password: str) -> str:
    value = _b64(password).rstrip('=')
    return value[5:] + value[:5] if len(value) > 5 else value


def _call(client, path, *, payload=None, params=None, auth=None, login=False):
    lane._ensure_cookies()
    headers = lane._headers({'Referer': lane.BASE + '/account/index.html',
                             'Accept': 'application/json, text/plain, */*'})
    if auth:
        headers.update(auth)
    try:
        response = client.request('POST' if payload is not None else 'GET', lane._url(path),
                                  headers=headers, params=params, json=payload)
        if response.status_code == 429:
            raise ZhimaError(429, '请求频繁，请稍后再试')
        if 400 <= response.status_code < 500:
            raise ZhimaError(409, '芝麻拒绝了请求，请检查输入后重试')
        response.raise_for_status()
        body = response.json()
    except (ValueError, httpx.HTTPError):
        raise ZhimaError(502, '未收到芝麻的有效响应，请确认操作结果后再试') from None
    if not isinstance(body, dict):
        raise ZhimaError(502, '芝麻响应格式异常')
    code = str(body.get('code', 200))
    ok = body.get('status') == 'success'
    if login and ok and code == '307':
        raise ZhimaError(409, '芝麻要求先修改密码，请通过短信重置后再登录', kind='reset')
    if not ok or (code not in ('0', '200') and not (login and code == '306')):
        if code == '1020':
            raise ZhimaError(409, '验证码错误，请重新输入')
        if path.endswith('/reset'):
            raise ZhimaError(409, '重置失败，请检查短信验证码和新密码是否符合要求')
        if login:
            raise ZhimaError(409, '登录失败，请检查账号、密码和图形验证码')
        raise ZhimaError(409, '芝麻未接受请求，请检查手机号或稍后再试')
    data = body.get('data')
    return (data if isinstance(data, dict) else {}), code


def _id(data):
    value = data.get('codeId')
    if not isinstance(value, str) or not value.strip() or len(value) > 120:
        raise ZhimaError(502, '芝麻未返回验证码标识，请稍后重试')
    return value


def captcha():
    with lane._client(20) as client:
        data, _ = _call(client, '/system/login/verify/code')
    image = data.get('code')
    if not isinstance(image, str) or len(image) > 500000 or not re.fullmatch(
        r'data:image/png;base64,[a-zA-Z0-9+/]+=*', image
    ):
        raise ZhimaError(502, '图形验证码格式异常，请换一张')
    return {'image': image, 'code_id': _id(data)}


def send_reset(phone):
    with lane._client(30) as client:
        data, _ = _call(client, '/system/login/sms/code',
                        params={'templateCode': 'forgetPassword', 'cellphone': phone})
    return {'sms_id': _id(data)}


def reset(phone, sms_id, sms_code, password):
    with lane._client(30) as client:
        _call(client, '/system/account/password/reset', payload={
            'cellphone': phone, 'smsId': sms_id, 'smsCode': sms_code, 'password': _b64(password),
        })
    return {'reset': True}


def login(name, password, code, code_id):
    with lane._client(30) as client:
        data, result = _call(client, '/system/login', login=True, payload={
            'loginName': name, 'password': encode_login_password(password),
            'code': code, 'codeId': code_id, 'loginType': 1,
        })
        key = data.get('token')
        indirect = isinstance(key, str) and key in data and key != 'token'
        access = data[key] if indirect else key or data.get('accessToken')
        if (not isinstance(access, str) or not access.strip() or not access.isascii()
                or not access.isprintable() or access.lower() in ('authorization', 'token', 'accesstoken')):
            raise ZhimaError(502, '芝麻未返回有效登录令牌')
        user = data.get('user')
        phone = user.get('cellphone') if isinstance(user, dict) else None
        if not re.fullmatch(r'1[0-9]{10}', str(phone)):
            headers = lane._auth(access)
            if indirect and re.fullmatch(r'(?i:authorization|[a-z0-9_-]{0,48}token)', key):
                headers = {key: access}
            try:
                profile, _ = _call(client, '/system/member/current/info', auth=headers)
                phone = profile.get('cellphone')
            except ZhimaError:
                phone = None
        uid = str(phone) if re.fullmatch(r'1[0-9]{10}', str(phone)) else name
    refresh = data.get('refreshToken')
    return {'access_token': access, 'refresh_token': refresh if isinstance(refresh, str) else None,
            'uid': uid, 'nickname': uid, 'domain': lane.HOST, 'kind': 'PASSWORD',
            'expires_at': lane._jwt_exp(access)}, result == '306'
