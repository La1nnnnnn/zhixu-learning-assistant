"""Non-secret launcher metadata for the bundled portable interpreter."""
import hashlib,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parent
sys.path.insert(0,str(ROOT/'runtime'))
from config import ROOT,DATA,MODEL,MODEL_NAME,PORT
def metadata():
    return {'root':str(ROOT),'data':str(DATA),'model':str(MODEL),'model_name':MODEL_NAME,
            'model_ready':all((MODEL/name).is_file() for name in ['onnx/model.onnx','tokenizer.json']),
            'port':PORT,'instance_id':hashlib.sha256((str(ROOT.resolve()).casefold()+'\n'+str(DATA.resolve()).casefold()).encode()).hexdigest()[:16],
            'python_version':sys.version.split()[0],'python_executable':sys.executable}
if __name__=='__main__':print(json.dumps(metadata(),ensure_ascii=True))
