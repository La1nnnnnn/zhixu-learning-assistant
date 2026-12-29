import os
from config_validation import validate_url,validate_model
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent
# Capture genuine process settings before loading .env. File values must not
# become environment overrides when a later browser save replaces the file.
_external_environment = dict(os.environ)


def _read_env(path):
    text = path.read_text(encoding='utf-8-sig') if path.exists() else ''
    return _parse_env(text)


def _parse_env(text):
    values = {}
    for line in text.splitlines():
        if line.strip() and not line.lstrip().startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            values[key.strip()] = value.strip().strip('"').strip("'")
    return text, values


class LLMSettings:
    """Local .env configuration with one consistent snapshot per LLM request.

    An explicit environment mapping is also an isolation seam for validation.
    public() never returns the secret or a masked part of it.
    """
    ENV_KEYS = {'api_key': 'LLM_API_KEY', 'base_url': 'LLM_BASE_URL', 'model': 'LLM_MODEL'}
    DEFAULTS = {'api_key': '', 'base_url': 'https://api.deepseek.com', 'model': 'deepseek-flash'}

    def __init__(self, path, environment=None):
        self.path = Path(path) if path is not None else None
        self.environment = dict(_external_environment if environment is None else environment)
        self.lock = threading.RLock()

    def _read(self):
        if self.path is None:
            return '', {}
        return _read_env(self.path)

    def _encode(self, text):
        return text.encode('utf-8')

    def snapshot(self):
        with self.lock:
            _, values = self._read()
            result = {field: self.environment.get(key, values.get(key, self.DEFAULTS[field]))
                      for field, key in self.ENV_KEYS.items()}
            result['base_url'] = result['base_url'].rstrip('/')
            return result

    def public(self):
        with self.lock:
            values = self.snapshot()
            invalid = False
            try:
                base_url = self.validate_url(values['base_url'])
            except ValueError:
                base_url = ''
                invalid = True
            try:
                model = self.validate_model(values['model'])
            except ValueError:
                model = ''
                invalid = True
            return {'configured': bool(values['api_key'] and not values['api_key'].startswith('sk-your')),
                    'base_url': base_url, 'model': model, 'configuration_error': invalid,
                    'locked_fields': [field for field, key in self.ENV_KEYS.items() if key in self.environment]}

    validate_url = staticmethod(validate_url)
    validate_model = staticmethod(validate_model)

    @staticmethod
    def endpoint_origin(value):
        parts = urlsplit(value)
        return parts.scheme.lower(), (parts.hostname or '').lower(), parts.port or (443 if parts.scheme.lower() == 'https' else 80)

    def update(self, payload):
        if self.path is None:
            raise ValueError('此入口未启用浏览器配置写入')
        if not isinstance(payload, dict) or set(payload) - set(self.ENV_KEYS) - {'confirm_endpoint'}:
            raise ValueError('设置须为 JSON 对象，且只包含 API Key、API 地址和模型名称')
        if 'confirm_endpoint' in payload and not isinstance(payload['confirm_endpoint'], bool):
            raise ValueError('请明确确认新的 API 服务地址')
        with self.lock:
            current = self.snapshot()
            changes = {}
            for field, key in self.ENV_KEYS.items():
                if field not in payload:
                    continue
                value = payload[field]
                if not isinstance(value, str):
                    raise ValueError('设置内容须为文本')
                value = value.strip()
                if field == 'api_key' and not value:
                    continue  # A blank password input means retain, never erase.
                if key in self.environment:
                    raise ValueError('该设置由系统环境变量控制，请在系统中修改后重启')
                if field == 'api_key':
                    if len(value) > 512 or any(not 33 <= ord(c) <= 126 or c in ('"', "'", '#', '\\') for c in value):
                        raise ValueError('API Key 格式无效，请粘贴不含空格或换行的密钥')
                    if value.startswith('sk-your'):
                        raise ValueError('请填写实际 API Key，不能使用模板占位值')
                elif field == 'base_url':
                    value = self.validate_url(value)
                elif field == 'model':
                    value = self.validate_model(value)
                changes[key] = value
            if not changes:
                raise ValueError('没有可保存的设置')
            if 'LLM_BASE_URL' in changes:
                try:
                    changed_host = self.endpoint_origin(current['base_url']) != self.endpoint_origin(changes['LLM_BASE_URL'])
                except ValueError:
                    changed_host = True
                if changed_host and not payload.get('confirm_endpoint', False):
                    raise ValueError('API 服务地址发生变化，请先确认新的服务商会接收密钥和请求内容')
            text, _ = self._read()
            written = set()
            output = []
            for line in text.splitlines():
                key = line.split('=', 1)[0].strip() if '=' in line and not line.lstrip().startswith('#') else None
                if key in changes:
                    if key not in written:
                        output.append(key + '=' + changes[key])
                        written.add(key)
                else:
                    output.append(line)
            for key, value in changes.items():
                if key not in written:
                    output.append(key + '=' + value)
            temporary = None
            try:
                fd, temporary = tempfile.mkstemp(prefix='.env-', suffix='.tmp', dir=self.path.parent)
                with os.fdopen(fd, 'wb') as stream:
                    stream.write(self._encode('\n'.join(output) + '\n'))
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, self.path)
            except OSError:
                raise OSError('本地配置未能保存，请检查程序目录的写入权限后重试') from None
            finally:
                if temporary and Path(temporary).exists():
                    Path(temporary).unlink()
            return self.public()


# Desktop and isolated tests select their profile before importing this module.
# Never open the browser file, even to initialize the legacy startup constants.
_browser_env = None if os.environ.get('ZHIXU_SKIP_BROWSER_ENV') == '1' else ROOT / '.env'
_llm_settings = LLMSettings(_browser_env)


def use_llm_settings(settings):
    """Install the host-specific store once, before creating the Flask app."""
    global _llm_settings
    _llm_settings = settings


def get_llm_config():
    return _llm_settings.snapshot()


def get_public_llm_config():
    return _llm_settings.public()


def save_llm_config(payload):
    return _llm_settings.update(payload)


# Preserve non-LLM environment behavior and existing import constants.
# LLM consumers use get_llm_config() rather than these startup constants.
for _key, _value in (_read_env(_browser_env)[1] if _browser_env else {}).items():
    if _key not in LLMSettings.ENV_KEYS.values():
        os.environ.setdefault(_key, _value)
DATA = Path(os.environ.get('LEARNING_DATA_DIR', str(ROOT / 'data'))).resolve()
MODEL_NAME = os.environ.get('EMBEDDING_MODEL', 'bge-small-zh-v1.5')
if MODEL_NAME not in ['bge-small-zh-v1.5', 'all-MiniLM-L6-v2']:
    raise ValueError('Unsupported local embedding model')
MODEL = Path(os.environ.get('EMBEDDING_MODEL_PATH', str(DATA / 'models' / MODEL_NAME))).resolve()
_initial_llm_config = get_llm_config()
API_KEY = _initial_llm_config['api_key']
BASE_URL = _initial_llm_config['base_url']
LLM_MODEL = _initial_llm_config['model']
PORT = int(os.environ.get('FLASK_PORT', '5000'))
for folder in [DATA, DATA / 'uploads', DATA / 'jobs', DATA / 'vectors']:
    folder.mkdir(parents=True, exist_ok=True)
