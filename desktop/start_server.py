"""Desktop user entry point. Fixture-based tests and the offline browser keep tools/offline.py."""
import logging
import os
from pathlib import Path
import re
import sys

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import portable
os.chdir(ROOT)
if (Path(sys.executable).resolve() != ROOT/'_runtime/python.exe' or
        len(sys.argv) != 4 or sys.argv[-1] != '--desktop'):
    raise SystemExit('Use the bundled desktop launcher.')
name, port = sys.argv[1], int(sys.argv[2])
test = bool(re.fullmatch(r'desktop_api_test_[0-9_]{8,32}', name))
packaged = portable.ENABLED and (name, port) == ('portable', portable.PORT)
if not (packaged or (not portable.ENABLED and (name, port) == ('desktop_preview', 18756)) or (test and port == 18762)):
    raise SystemExit('Unexpected desktop library or port.')
base = portable.BASE if packaged else ROOT
os.chdir(base)
data = portable.LIBRARY if packaged else ROOT/'lab'/name
private = portable.PRIVATE if packaged else (data/'private' if test else HERE/'private')
temp = portable.TEMP if packaged else ROOT/'temp'
for folder in (ROOT/'app', ROOT/'models', temp, data, data/'vectors',
               data/'jobs', data/'uploads', private):
    if folder.resolve() != folder:
        raise SystemExit('Linked desktop directory refused.')
os.environ['ZHIXU_SKIP_BROWSER_ENV'] = '1'
private.mkdir(exist_ok=True)
for key in list(os.environ):
    if key.upper().startswith(('LLM_', 'OPENAI_', 'DEEPSEEK_', 'RERANK', 'EMBEDDING_', 'LEARNING_', 'FLASK_')):
        os.environ.pop(key)
os.environ.update(
    LEARNING_DATA_DIR=str(data), FLASK_PORT=str(port), RERANK_ENABLED='1',
    EMBEDDING_MODEL='bge-small-zh-v1.5', EMBEDDING_MODEL_PATH=str(ROOT/'models/bge-small-zh-v1.5'),
    RERANKER_MODEL_PATH=str(ROOT/'models/bge-reranker-base'), HF_HUB_OFFLINE='1',
    ANONYMIZED_TELEMETRY='False', TRANSFORMERS_OFFLINE='1', TMP=str(temp), TEMP=str(temp))
if test:
    def local_only(event, args):
        if event == 'socket.connect' and isinstance(args[1], tuple) and args[1][0] not in ('127.0.0.1', '::1'):
            raise PermissionError('Desktop test is local only')
    sys.addaudithook(local_only)
    os.environ['NO_PROXY'] = '127.0.0.1,localhost,::1'

import config
import vector_store
from win_settings import DesktopSettings

if config.DATA != data or config.MODEL != ROOT/'models/bge-small-zh-v1.5':
    raise SystemExit('Desktop paths do not match.')
settings = DesktopSettings(private/'api.bin', environment={})
if packaged:
    # A copied DPAPI blob may belong to another Windows account. Preserve it
    # without ever exposing its contents or blocking local-only learning.
    try:
        settings.snapshot()
    except OSError:
        from uuid import uuid4
        if settings.path.resolve() != settings.path:
            raise
        settings.path.rename(private/('unreadable-' + uuid4().hex + '.bin'))
config.use_llm_settings(settings)


def local_vectors(path):
    if path.resolve() != data/'vectors' or Path.cwd() != base:
        raise RuntimeError('Invalid vector path')
    return str(path.relative_to(base))


vector_store.chroma_path = local_vectors
from flask import request, jsonify
from server import create_app
from service import serve_window

logging.getLogger('werkzeug').setLevel(logging.ERROR)
web = create_app(portable_root=base if packaged else None)


@web.before_request
def require_configured_provider():
    if request.path == '/api/online/preview' and request.method == 'POST':
        state = config.get_public_llm_config()
        if not state['configured'] or state['configuration_error']:
            return jsonify(error='请先在右上角的 API 设置中配置在线服务。仅检索原文和生成周报无需密钥。'), 400
    if request.path.startswith('/api/settings/') and request.path != '/api/settings/llm' and request.method != 'GET':
        return jsonify(error='桌面体验版仅开放模型 API 配置。'), 403


serve_window(web, port)
