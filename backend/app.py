"""Compatible structured application entrypoint: python backend/app.py."""
import runpy,sys
from pathlib import Path
root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(root))
if __name__=='__main__':runpy.run_path(str(root/'server.py'),run_name='__main__')
