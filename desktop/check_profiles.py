"""Check browser and desktop settings isolation using disposable files only."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(prefix="zhixu-profiles-") as work:
    folder = Path(work)
    for name in ("config.py", "config_validation.py"):
        shutil.copyfile(ROOT / "app" / name, folder / name)
    browser = folder / ".env"
    original = b"LLM_API_KEY=browser-fixture\nLLM_MODEL=test-browser\nFLASK_PORT=18444\nLEARNING_DATA_DIR=browser-library\n"
    browser.write_bytes(original)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(
        ("LLM_", "EMBEDDING_", "LEARNING_", "FLASK_", "ZHIXU_"))}
    def check(body, **extra):
        subprocess.run([sys.executable, "-I", "-B", "-c",
                        "import sys; sys.path.insert(0, '.'); import config as c\n" + body],
                       cwd=folder, env={**env, **extra}, check=True)
    check("assert c.API_KEY=='browser-fixture' and c.PORT==18444 and c.DATA.name=='browser-library'")
    isolated = """
assert not c.API_KEY and not c.get_public_llm_config()['configured']
assert c.LLM_MODEL != 'test-browser' and c.PORT==5000 and c.DATA.name=='data'
try:
    c.save_llm_config({'api_key':'fixture'})
except ValueError:
    pass
else:
    raise AssertionError('Browser writes were enabled')
"""
    check(isolated, ZHIXU_SKIP_BROWSER_ENV="1")
    assert browser.read_bytes() == original
    browser.write_bytes(b"\xff\xff")  # importing the browser config would fail
    check(isolated, ZHIXU_SKIP_BROWSER_ENV="1")
    browser.write_bytes(original)
    check("assert c.API_KEY=='browser-fixture' and c.LLM_MODEL=='test-browser'")
print("Browser, isolated startup, unreadable .env and write protection OK")
