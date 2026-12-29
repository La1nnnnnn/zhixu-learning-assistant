from flask import Blueprint, jsonify, request
from config import get_public_llm_config, save_llm_config

bp = Blueprint('llm_settings', __name__)


@bp.after_request
def private_response(response):
    response.headers['Cache-Control'] = 'no-store'
    return response


@bp.before_request
def local_settings():
    if request.host.split(':')[0] not in ('127.0.0.1', 'localhost'):
        return jsonify(error='仅允许本机访问'), 403
    if request.method not in ('GET', 'HEAD', 'OPTIONS'):
        origin = request.headers.get('Origin')
        if ((origin and origin not in (f'http://{request.host}', f'https://{request.host}'))
                or request.headers.get('Sec-Fetch-Site') == 'cross-site'):
            return jsonify(error='请求来源不允许'), 403
        if not request.is_json:
            return jsonify(error='设置须以 JSON 提交'), 415


@bp.get('/api/settings/llm')
def read_llm_settings():
    try:
        return jsonify(settings=get_public_llm_config())
    except OSError:
        return jsonify(error='本地配置无法读取，请检查程序目录的访问权限'), 500


@bp.put('/api/settings/llm')
def write_llm_settings():
    payload = request.get_json(silent=True)
    try:
        settings = save_llm_config(payload)
        return jsonify(status='saved', settings=settings)
    except ValueError as error:
        return jsonify(error=str(error)), 400
    except OSError:
        return jsonify(error='本地配置未能保存，请检查程序目录的写入权限后重试'), 500


@bp.get('/api/settings/retrieval')
def read_retrieval_settings():
    from reranking import reranker
    return jsonify(settings=reranker.status())


@bp.put('/api/settings/retrieval')
def write_retrieval_settings():
    from reranking import reranker
    try:
        return jsonify(status='saved', settings=reranker.save(request.get_json(silent=True)))
    except ValueError as error:
        return jsonify(error=str(error)), 400
    except OSError:
        return jsonify(error='本地重排设置未能保存，请检查目录权限后重试'), 500
