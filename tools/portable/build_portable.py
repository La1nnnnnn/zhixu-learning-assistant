"""Assemble a portable folder from explicit, locally prepared public inputs.

No application data or credentials are copied. This tool does not download,
install system software, or grant permission to publish the output.
"""
import argparse
import email.parser
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import runpy
import shutil
import zipfile

EMBEDDED_URL = 'https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip'
EMBEDDED_SHA256 = '4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3'


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def relative_path(name):
    value = PurePosixPath(name)
    if not name or value.is_absolute() or '..' in value.parts or '\\' in name or ':' in name:
        raise ValueError('Invalid relative packaging path')
    if any(part != part.rstrip(' .') for part in value.parts):
        raise ValueError('Ambiguous Windows packaging path')
    return value


def normalize(name):
    return re.sub(r'[-_.]+', '-', name).lower()


def validate(args):
    root = args.source_root.resolve()
    manifest = json.loads((root / 'SOURCE_MANIFEST.json').read_text(encoding='utf-8'))
    if digest(args.python_zip) != EMBEDDED_SHA256:
        raise ValueError('Embedded Python checksum differs from the pinned official input')
    for name in manifest['files']:
        parts = relative_path(name).parts
        if parts[0].lower() in ('data', 'runtime', '_runtime', '.git') or Path(name).name in ('.env', '.python-path'):
            raise ValueError('Private application path in source manifest')
        path = (root / name).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            raise ValueError('Source manifest is incomplete or crosses its root')
    example = (root / '.env.example').read_text(encoding='utf-8-sig')
    if any(line.strip().startswith('LLM_API_KEY=') and line.split('=', 1)[1].strip() for line in example.splitlines()):
        raise ValueError('The example API key must be blank')
    locked = {}
    for line in (root / 'requirements-lock.txt').read_text(encoding='utf-8').splitlines():
        if '==' in line and not line.lstrip().startswith('#'):
            name, version = line.strip().split('==')
            locked[normalize(name)] = version
    installed = {}
    for path in args.dependencies.glob('*.dist-info/METADATA'):
        info = email.parser.Parser().parsestr(path.read_text(encoding='utf-8'))
        installed[normalize(info['Name'])] = info['Version']
    if any(installed.get(name) != version for name, version in locked.items()):
        raise ValueError('Dependencies do not match the application lock file')
    model_inputs = {}
    for name in ('bge-small-zh-v1.5', 'bge-reranker-base'):
        directory = args.models / name
        info = json.loads((directory / 'manifest.json').read_text(encoding='utf-8'))
        for filename, expected in info['files'].items():
            relative_path(filename)
            path = (directory / filename).resolve()
            if not path.is_relative_to(directory.resolve()) or digest(path) != expected['sha256']:
                raise ValueError('Model input checksum mismatch')
        model_inputs[name] = info
    launcher_sha = digest(args.launcher)
    if launcher_sha != args.launcher_sha256.lower():
        raise ValueError('Launcher differs from the reviewed build input')
    materials = json.loads(args.materials.read_text(encoding='utf-8-sig'))
    items = materials['files']
    destinations = set()
    for item in items:
        name = item['destination']
        relative_path(name)
        if not name.startswith(('licenses/', '对应源码/')) or name in destinations:
            raise ValueError('Material destination must be unique and under licenses or 对应源码')
        if digest(Path(item['source'])) != item['sha256']:
            raise ValueError('Third-party material checksum mismatch')
        destinations.add(name)
    return root, manifest, locked, model_inputs, items, launcher_sha


def copy_file(source, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-root', type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument('--python-zip', type=Path, required=True)
    parser.add_argument('--dependencies', type=Path, required=True)
    parser.add_argument('--models', type=Path, required=True)
    parser.add_argument('--launcher', type=Path, required=True)
    parser.add_argument('--launcher-sha256', required=True)
    parser.add_argument('--materials', type=Path, required=True,
                        help='JSON: files=[{source,destination,sha256,component,upstream_url}]')
    parser.add_argument('--output-folder', type=Path, required=True)
    parser.add_argument('--output-zip', type=Path, required=True)
    parser.add_argument('--version', required=True)
    parser.add_argument('--validate-only', action='store_true')
    args = parser.parse_args()
    root, manifest, locked, models, materials, launcher_sha = validate(args)
    if args.validate_only:
        print(json.dumps({'validated': True, 'source_files': len(manifest['files']),
                          'locked_packages': len(locked), 'third_party_materials': len(materials)}))
        return
    package = args.output_folder.resolve()
    target = args.output_zip.resolve()
    if package.exists() or target.exists():
        raise ValueError('Keep existing versions; choose new output paths')
    if package == root or package.is_relative_to(root) or root.is_relative_to(package):
        raise ValueError('The package must be separate from its source input')
    offer = runpy.run_path(str(root / 'prepare_source_offer.py'))['prepare'](root)
    package.mkdir(parents=True)
    with zipfile.ZipFile(args.python_zip) as archive:
        for entry in archive.infolist():
            relative_path(entry.filename)
            if '/' in entry.filename or entry.is_dir():
                raise ValueError('Unexpected embedded runtime archive layout')
        archive.extractall(package / '_runtime')
    (package / '_runtime/python312._pth').write_text('python312.zip\n.\n../app\n../app/runtime\n', encoding='ascii')
    for name in manifest['files']:
        copy_file(root / name, package / 'app' / name)
    copy_file(offer, package / 'app/frontend/source.zip')
    shutil.copytree(args.dependencies, package / 'app/runtime',
                    ignore=shutil.ignore_patterns('__pycache__', '*.pyc', '*.pyo', 'tests', 'test', '.env', '.python-path'))
    for name, info in models.items():
        for filename in ('manifest.json', *info['files']):
            copy_file(args.models / name / filename, package / 'app/data/models' / name / filename)
    copy_file(args.launcher, package / '知序.exe')
    for name in ('LICENSE', 'COPYRIGHT.md', 'SOURCE_AVAILABILITY.md'):
        copy_file(root / name, package / name)
    for item in materials:
        copy_file(Path(item['source']), package / item['destination'])
    public_materials = [{key: value for key, value in item.items() if key != 'source'} for item in materials]
    inputs = {'version': args.version, 'python_url': EMBEDDED_URL, 'python_zip_sha256': EMBEDDED_SHA256,
              'launcher_sha256': launcher_sha, 'models': models, 'dependencies': locked,
              'application_source_sha256': digest(offer), 'materials': public_materials,
              'publication_approved_by_build': False}
    (package / 'build-inputs.json').write_text(json.dumps(inputs, ensure_ascii=False, indent=2), encoding='utf-8')
    (package / '便携版说明.md').write_text(
        '# 知序 Windows 免安装候选版\n\n版本：' + args.version + '\n\n'
        '完整解压到可写目录，双击知序.exe；不要在压缩包内运行或只复制EXE。\n'
        '网页小齿轮配置自己的API。初始资料为空，旧版本和数据保留，不自动合并。\n'
        '本机数据位于app/data，配置位于app/.env；关闭网页不等于停服，请使用启动器。\n'
        '应用源码见app/frontend/source.zip；第三方对应源码及来源/构建说明见“对应源码/”和build-inputs.json。\n'
        '许可证见LICENSE及licenses，各组件保留原条款。构建成功不等于完整验收或批准公开。\n', encoding='utf-8')
    entries = []
    for path in sorted(package.rglob('*')):
        if not path.is_file():
            continue
        name = path.relative_to(package).as_posix()
        if path.is_symlink() or path.name in ('.env', '.python-path', 'portable-session.json'):
            raise ValueError('Private state or linked file in package')
        if name.startswith('app/data/') and not name.startswith('app/data/models/'):
            raise ValueError('Learning data must not be packaged')
        entries.append({'path': name, 'bytes': path.stat().st_size, 'sha256': digest(path)})
    (package / '文件清单.json').write_text(json.dumps({'version': args.version, 'files': entries,
        'kind': 'local-portable-candidate', 'source_sha256': digest(offer)}, ensure_ascii=False, indent=2), encoding='utf-8')
    target.parent.mkdir(parents=True, exist_ok=True)
    print('Compressing the assembled candidate.', flush=True)
    with zipfile.ZipFile(target, 'x', compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for path in sorted(package.rglob('*')):
            if path.is_file():
                archive.write(path, (PurePosixPath(package.name) / path.relative_to(package).as_posix()).as_posix())
    result = {'version': args.version, 'files': len(entries) + 1, 'bytes': target.stat().st_size,
              'sha256': digest(target), 'source_sha256': digest(offer), 'materials': len(materials),
              'public_distribution_approved': False}
    target.with_suffix('.sha256.txt').write_text(result['sha256'] + '  ' + target.name + '\n', encoding='utf-8')
    target.with_suffix('.result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result), flush=True)


if __name__ == '__main__':
    main()
