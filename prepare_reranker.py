"""Explicit public model download. Runtime inference never downloads anything."""
import argparse
import hashlib
import json
import os
import time
import urllib.request
from pathlib import Path

REPOSITORY = 'Xenova/bge-reranker-base'
REVISION = '280bcc27a84e0b898c251e06fddb25171bd9b101'
FILES = {
    'tokenizer.json': (17098079, '48564c5c7d3fa64d85d95e65414a542385f88b0f128fd8d4163fd7a57f2be05c'),
    'onnx/model_quantized.onnx': (279301077, 'dd98f3e67837d23210a6b7550c08cced4f61845b940ac45be3565840a10f3244'),
}


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def prepare(destination):
    destination = Path(destination)
    destination.mkdir(parents=True, exist_ok=True)
    records = {}
    for name, (size, expected) in FILES.items():
        path = destination / name
        path.parent.mkdir(parents=True, exist_ok=True)
        if not (path.is_file() and path.stat().st_size == size and digest(path) == expected):
            partial = path.with_suffix(path.suffix + '.partial')
            for attempt in range(3):
                offset = partial.stat().st_size if partial.exists() else 0
                if offset >= size:
                    partial.unlink(); offset = 0
                request = urllib.request.Request(
                    f'https://huggingface.co/{REPOSITORY}/resolve/{REVISION}/{name}',
                    headers={'Range': f'bytes={offset}-'} if offset else {})
                try:
                    with urllib.request.urlopen(request, timeout=90) as response:
                        append = offset > 0 and response.status == 206
                        downloaded = offset if append else 0
                        reported = downloaded // (32 * 1024 * 1024)
                        with partial.open('ab' if append else 'wb') as output:
                            for block in iter(lambda: response.read(1024 * 1024), b''):
                                output.write(block); downloaded += len(block)
                                if downloaded // (32 * 1024 * 1024) > reported:
                                    reported = downloaded // (32 * 1024 * 1024)
                                    print(f'{name}: {downloaded}/{size} bytes', flush=True)
                    if partial.stat().st_size != size or digest(partial) != expected:
                        partial.unlink()
                        raise ValueError('Public model checksum mismatch: ' + name)
                    os.replace(partial, path)
                    break
                except Exception:
                    if attempt == 2:
                        raise
                    time.sleep(1)
        records[name] = {'bytes': size, 'sha256': expected}
        print('Verified ' + name, flush=True)
    manifest = {'repository': REPOSITORY, 'base_model': 'BAAI/bge-reranker-base',
                'revision': REVISION, 'quantization': 'int8', 'license': 'MIT',
                'model_card': 'https://huggingface.co/BAAI/bge-reranker-base', 'files': records}
    (destination / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    (destination / 'model-source.txt').write_text(
        'Base model: https://huggingface.co/BAAI/bge-reranker-base\n'
        'Model card license: MIT\nONNX export: https://huggingface.co/' + REPOSITORY + '\n'
        'Pinned revision: ' + REVISION + '\nQuantization: int8\n'
        'Used only for local query-passage relevance scoring. No remote code is executed.\n', encoding='utf-8')
    print(json.dumps({'prepared': str(destination), 'bytes': sum(r['bytes'] for r in records.values())}), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    default = Path(os.environ.get('LEARNING_DATA_DIR', str(Path(__file__).resolve().parent / 'data')))
    parser.add_argument('--destination', default=str(default / 'models/bge-reranker-base'))
    prepare(parser.parse_args().destination)
