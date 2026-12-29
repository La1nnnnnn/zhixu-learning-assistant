"""Optional offline cross-encoder stage; lexical/hybrid retrieval is not loaded."""
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
import threading
import time

import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer

from config import DATA

MODEL_NAME = 'bge-reranker-base-int8'
MODEL_FILES = {
    'tokenizer.json': '48564c5c7d3fa64d85d95e65414a542385f88b0f128fd8d4163fd7a57f2be05c',
    'onnx/model_quantized.onnx': 'dd98f3e67837d23210a6b7550c08cced4f61845b940ac45be3565840a10f3244',
}


class LocalReranker:
    def __init__(self, directory=None, settings_path=None):
        self.directory = Path(directory or os.environ.get('RERANKER_MODEL_PATH', str(DATA / 'models/bge-reranker-base')))
        self.settings_path = Path(settings_path or DATA / 'retrieval-settings.json')
        self.lock = threading.RLock()
        self.settings_lock = threading.RLock()
        self.session = None
        self.last_status = 'not_loaded'
        self.retry_after = 0
        self.candidate_limit = 30
        self.timeout_seconds = 15

    def available(self):
        return all((self.directory / name).is_file() for name in MODEL_FILES)

    def enabled(self):
        override = os.environ.get('RERANK_ENABLED')
        if override is not None:
            return override.lower() in ('1', 'true', 'yes')
        with self.settings_lock:
            if not self.settings_path.exists():
                return True
            try:
                value = json.loads(self.settings_path.read_text(encoding='utf-8'))
                if not isinstance(value.get('rerank_enabled'), bool):
                    return False
                return value['rerank_enabled']
            except (OSError, ValueError, AttributeError):
                return False

    def status(self):
        return {'enabled': self.enabled(), 'available': self.available(), 'loaded': self.session is not None,
                'model': MODEL_NAME, 'last_status': self.last_status,
                'locked': 'RERANK_ENABLED' in os.environ, 'hybrid_enabled': False}

    def save(self, payload):
        if not isinstance(payload, dict) or set(payload) != {'rerank_enabled'} or not isinstance(payload['rerank_enabled'], bool):
            raise ValueError('请明确选择开启或关闭本地重排序')
        if 'RERANK_ENABLED' in os.environ:
            raise ValueError('重排序由系统环境变量控制，请在系统中修改后重启')
        with self.settings_lock:
            temporary = None
            try:
                descriptor, temporary = tempfile.mkstemp(prefix='retrieval-', suffix='.tmp', dir=self.settings_path.parent)
                with os.fdopen(descriptor, 'w', encoding='utf-8') as output:
                    json.dump(payload, output)
                    output.flush(); os.fsync(output.fileno())
                os.replace(temporary, self.settings_path)
            finally:
                if temporary and Path(temporary).exists():
                    Path(temporary).unlink()
        return self.status()

    def load(self):
        if self.session is not None:
            return
        for name, expected in MODEL_FILES.items():
            path = self.directory / name
            result = hashlib.sha256()
            with path.open('rb') as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    result.update(block)
            if result.hexdigest() != expected:
                raise ValueError('Reranker integrity check failed')
        tokenizer = Tokenizer.from_file(str(self.directory / 'tokenizer.json'))
        tokenizer.no_truncation(); tokenizer.no_padding()
        options = ort.SessionOptions()
        options.intra_op_num_threads = min(8, os.cpu_count() or 4)
        options.inter_op_num_threads = 1
        options.add_session_config_entry('session.intra_op.allow_spinning', '0')
        options.add_session_config_entry('session.inter_op.allow_spinning', '0')
        session = ort.InferenceSession(str(self.directory / 'onnx/model_quantized.onnx'),
                                       sess_options=options, providers=['CPUExecutionProvider'])
        self.tokenizer = tokenizer
        self.session = session

    def score(self, query, passages, deadline):
        self.load()
        tokenizer = self.tokenizer
        tokenizer.no_truncation(); tokenizer.no_padding()
        encoded_query = tokenizer.encode(query, add_special_tokens=False)
        if len(encoded_query.ids) > 128:
            query = query[:encoded_query.offsets[127][1]]
        tokenizer.enable_truncation(max_length=512, strategy='only_second')
        tokenizer.enable_padding(pad_id=tokenizer.token_to_id('<pad>'), pad_token='<pad>')
        scores = []
        for start in range(0, len(passages), 4):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError('Local rerank budget exceeded')
            encoded = tokenizer.encode_batch([(query, text) for text in passages[start:start + 4]])
            inputs = {'input_ids': np.array([e.ids for e in encoded], dtype=np.int64),
                      'attention_mask': np.array([e.attention_mask for e in encoded], dtype=np.int64),
                      'token_type_ids': np.array([e.type_ids for e in encoded], dtype=np.int64)}
            run_options = ort.RunOptions()
            timer = threading.Timer(remaining, lambda: setattr(run_options, 'terminate', True))
            timer.daemon = True
            timer.start()
            try:
                logits = self.session.run(None, {i.name: inputs[i.name] for i in self.session.get_inputs()}, run_options=run_options)[0]
            finally:
                timer.cancel()
            values = np.asarray(logits).reshape(-1)
            if len(values) != len(encoded) or not np.isfinite(values).all():
                raise ValueError('Invalid local reranker scores')
            scores.extend(float(value) for value in values)
        if time.monotonic() > deadline:
            raise TimeoutError('Local rerank budget exceeded')
        return scores

    def rank(self, query, candidates, use_rerank=None, budget_seconds=None):
        started = time.monotonic()
        diagnostic = {'used': False, 'model': MODEL_NAME, 'candidate_count': 0,
                      'reason': 'disabled', 'elapsed_ms': 0, 'hybrid_enabled': False}
        original = [dict(candidate) for candidate in candidates]
        if use_rerank is False or not self.enabled():
            return original, diagnostic
        if not original:
            diagnostic['reason'] = 'empty'
            return original, diagnostic
        if not self.available():
            self.last_status = diagnostic['reason'] = 'model_missing'
            return original, diagnostic
        if time.monotonic() < self.retry_after:
            diagnostic['reason'] = 'temporarily_unavailable'
            return original, diagnostic
        acquired = self.lock.acquire(timeout=0.1)
        if not acquired:
            diagnostic['reason'] = 'busy'
            return original, diagnostic
        try:
            batch = original[:self.candidate_limit]
            diagnostic['candidate_count'] = len(batch)
            scores = self.score(query, [row['text'] for row in batch], started + min(self.timeout_seconds, budget_seconds if budget_seconds is not None else self.timeout_seconds))
            if len(scores) != len(batch) or not all(math.isfinite(score) for score in scores):
                raise ValueError('Invalid rerank output')
            for row, score in zip(batch, scores):
                row['rerank_score'] = round(score, 6)
            ordered = sorted(batch, key=lambda row: row['rerank_score'], reverse=True) + original[self.candidate_limit:]
            self.last_status = 'ready'
            diagnostic.update(used=True, reason='ok')
            return ordered, diagnostic
        except Exception as error:
            self.last_status = 'timeout' if isinstance(error, TimeoutError) else 'unavailable'
            self.retry_after = time.monotonic() + 30
            diagnostic['reason'] = self.last_status
            return original, diagnostic
        finally:
            diagnostic['elapsed_ms'] = round((time.monotonic() - started) * 1000, 2)
            self.lock.release()


reranker = LocalReranker()
