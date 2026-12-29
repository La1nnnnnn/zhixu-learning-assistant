"""Public tests are isolated and never use a personal database or paid API."""
import os
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / "runtime")]
_test_output = (ROOT / "test-output").resolve()
_test_output.mkdir(exist_ok=True)
_temporary = tempfile.TemporaryDirectory(prefix="zhixu-public-tests-", dir=_test_output)
TEMP = Path(_temporary.name).resolve()
assert TEMP.is_relative_to(_test_output), "Temporary cleanup must stay within test-output"
os.environ["LEARNING_DATA_DIR"] = str(TEMP / "data")
os.environ["LLM_API_KEY"] = ""
os.environ["ZHIXU_SKIP_BROWSER_ENV"] = "1"
os.environ["RERANK_ENABLED"] = "1"
os.environ["HF_HUB_OFFLINE"] = "1"
os.environ["TRANSFORMERS_OFFLINE"] = "1"
os.environ["ANONYMIZED_TELEMETRY"] = "False"
