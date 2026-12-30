"""Build and validate the paired source archive. No network or discovery walks."""
import hashlib
import json
from pathlib import Path
import re
import zipfile


def skip_component(path):
    # Windows x64 uses the WebView2 backend only. Its python binding locates
    # all three architecture paths, so retain the three official SDK loaders.
    return path in {
        'webview/lib/pywebview-android.jar',
        'webview/lib/WebBrowserInterop.x86.dll',
        'webview/lib/WebBrowserInterop.x64.dll',
    }


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(value, issue):
    if not value:
        raise ValueError(issue)


def source_archive(root, inputs, dest):
    spec = json.loads((root/'notices/sources.json').read_text('utf8'))
    require(spec['archive'] == 'Zhixu-portable-beta1-third-party-source.zip', 'Unexpected source attachment')
    companion = dest/spec['archive']
    temporary = companion.with_suffix('.zip.partial')
    require(not companion.exists(), 'Use a fresh release directory')
    with zipfile.ZipFile(temporary, 'x') as out:
        for name, entry in spec['sources'].items():
            require(re.fullmatch(r'[a-zA-Z0-9_.-]+\.tar\.gz', name), name)
            file = inputs/name
            require(file.resolve() == file, name)
            content = file.read_bytes()
            require(digest(content) == entry['sha256'], name)
            out.writestr('sources/'+name, content)
        for name, expected in spec['notices'].items():
            require(re.fullmatch(r'[A-Za-z0-9_.-]+\.txt', name), name)
            content = (root/'notices'/name).read_bytes()
            require(digest(content) == expected, name)
            out.writestr('notices/'+name, content)
        for file in ('notices/BUILD.md','notices/packages.json','notices/sources.json','LICENSE',
                     'THIRD_PARTY_NOTICES.md','app/SOURCE_AVAILABILITY.md'):
            out.write(root/file, file)
        out.write(root/'app/frontend/source.zip', 'zhixu-application-source.zip')
    with zipfile.ZipFile(temporary) as z:
        require(z.testzip() is None, 'Corrupt source archive')
    temporary.rename(companion)
    with companion.open('rb') as f:
        checksum = hashlib.file_digest(f,'sha256').hexdigest()
    companion.with_suffix('.zip.sha256').write_text(f'{checksum}  {companion.name}\n', encoding='ascii')
    return companion


def verify_program(z, companion):
    root='知序/program/'
    def read(path):
        return z.read(root+path)
    spec=json.loads(read('notices/sources.json'))
    require(companion.name == spec['archive'], 'Wrong companion')
    with zipfile.ZipFile(companion) as src:
        for name, entry in spec['sources'].items():
            require(digest(src.read('sources/'+name)) == entry['sha256'], name)
        for name, expected in spec['notices'].items():
            require(digest(read('notices/'+name)) == expected and digest(src.read('notices/'+name)) == expected, name)
        require(read('app/frontend/source.zip') == src.read('zhixu-application-source.zip'), 'Source mismatch')
        for path in ('notices/BUILD.md','notices/packages.json','notices/sources.json','THIRD_PARTY_NOTICES.md'):
            require(read(path)==src.read(path),path)
    for name, expected in spec['sdk_hashes'].items():
        require(digest(read(name))==expected, name)
    for path in z.namelist():
        require(not skip_component(path.removeprefix(root+'desktop/deps/')), path)
    packages=json.loads(read('notices/packages.json'))
    expected=set()
    for group, lock in [('app/runtime/','app/requirements-lock.txt'),('desktop/deps/','desktop/requirements.txt')]:
        for line in read(lock).decode('utf-8-sig').splitlines():
            if line.strip() and not line.startswith('#'):
                name,version=line.strip().split('==')
                expected.add((group,re.sub('[-_.]+','-',name).lower(),version))
    require(len(expected)==len(packages) and expected=={
        (x['group'],x['name'],x['version']) for x in packages},'Dependency inventory is stale')
    for pkg in packages:
        require(pkg['license_summary'] and pkg['evidence'],pkg['name'])
        for proof in pkg['evidence']:
            require(read(proof).strip(), proof)
    print(f'Verified {len(packages)} dependency records and {len(spec["sources"])} source archives.', flush=True)
