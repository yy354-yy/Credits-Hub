import json
import httpx
import pytest
from app.services import zhima_lane, zhima_password
from tests.helpers import make_client, prepare, login, auth_headers


@pytest.fixture
def invoke(settings, monkeypatch):
    prepare(settings, seed=True)
    client = make_client(settings)
    client.base_url = 'https://testserver'
    login(client)
    headers = auth_headers(client)
    seen = []
    replies = []

    def handle(req):
        seen.append(req)
        return httpx.Response(200, json=replies.pop(0))

    monkeypatch.setattr(zhima_lane, '_client', lambda timeout: httpx.Client(transport=httpx.MockTransport(handle)))

    def post(path, **body):
        return client.post('/api/v1/zhima/password/' + path, json=body, headers=headers)
    return post, replies, seen, client


LOGIN = dict(name='demo', password='Passw0rd!', code='abcd', code_id='image-id')


def test_login(invoke, caplog):
    post, replies, seen, client = invoke
    replies.extend([
        dict(status='success', data=dict(codeId='image-id', code='data:image/png;base64,YQ==')),
        dict(status='success', code=306, data=dict(token='Authorization', Authorization='Bearer mock-access-token', refreshToken='mock-refresh-token')),
        dict(status='success', data=dict(cellphone='13800001111')),
        dict(status='success', data=dict(token='second-test-token', user=dict(cellphone='13800001111'))),
    ])
    assert post('captcha').json()['code_id'] == 'image-id'
    result = post('login', **LOGIN)
    assert result.status_code == 200, result.text
    assert result.json()['reminder']
    assert json.loads(seen[1].content) == dict(loginName='demo', password='3cwcmQhUGFzc', loginType=1, codeId='image-id', code='abcd')
    assert seen[2].headers['authorization'] == 'Bearer mock-access-token'
    assert post('login', **LOGIN).json()['account_id'] == result.json()['account_id']
    for secret in ('Passw0rd!', '3cwcmQhUGFzc', 'mock-access-token', 'mock-refresh-token'):
        assert secret not in result.text + caplog.text


def test_reset(invoke):
    post, replies, seen, _ = invoke
    replies.extend([dict(status='success', data=dict(codeId='sms-id')), dict(status='success')])
    phone = '13800001111'
    assert post('reset/sms', phone=phone).json()['sms_id'] == 'sms-id'
    assert seen[0].url.params['templateCode'] == 'forgetPassword'
    assert post('reset/sms', phone=phone).status_code == 429
    assert post('reset', phone=phone, sms_id='sms-id', sms_code='1234', password='12345678').json()['reset']
    assert json.loads(seen[1].content) == dict(cellphone=phone, smsId='sms-id', smsCode='1234', password='MTIzNDU2Nzg=')
    assert zhima_password.encode_login_password('12345678') == 'DU2NzgMTIzN'


def test_rejection(invoke):
    post, replies, seen, client = invoke
    replies.extend([dict(status='error', code=200), dict(status='success', code=307, data={'token':'temporary'})])
    assert post('login', **LOGIN).status_code == 409
    assert post('login', **LOGIN).json()['code'] == 'ZHIMA_RESET_REQUIRED'
    assert post('login', **{**LOGIN, 'password':'中文'}).status_code == 422
    # 运营方确认走 HTTP 公网：非 HTTPS 连接不再拦截，请求应照常打到上游。
    client.base_url = 'http://testserver'
    replies.append(dict(status='success', data=dict(token='third-token', user=dict(cellphone='13800001111'))))
    assert post('login', **LOGIN).status_code == 200
    assert len(seen) == 3
