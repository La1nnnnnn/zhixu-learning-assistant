"""Pure checks shared with the standalone launcher. Never initialize a library."""
import re
from urllib.parse import urlsplit

def validate_url(value):
    if not isinstance(value, str) or not value or len(value) > 500 or any(ord(c) < 33 or ord(c) > 126 for c in value):
        raise ValueError('API 地址须为有效的 HTTPS 地址；本机服务可用 HTTP')
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise ValueError('API 地址格式无效') from None
    if (parts.scheme not in ('https', 'http') or not parts.hostname or parts.username is not None
            or parts.password is not None or parts.query or parts.fragment or '\\' in value
            or any(c in value for c in ('"', "'", '#'))
            or (parts.scheme == 'http' and parts.hostname not in ('127.0.0.1', 'localhost', '::1'))
            or (port is not None and not 1 <= port <= 65535)):
        raise ValueError('API 地址不能含账号、密码、查询参数或片段；远程服务须用 HTTPS')
    if not re.fullmatch(r'[A-Za-z0-9.:-]+', parts.hostname) or not re.fullmatch(r'[A-Za-z0-9/_~.%-]*', parts.path):
        raise ValueError('API 地址格式无效')
    return value.rstrip('/')

def validate_model(value):
    if not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}', value):
        raise ValueError('模型名称须为1至128位字母、数字或 . _ : / -')
    return value

