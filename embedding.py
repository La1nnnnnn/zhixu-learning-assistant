import hashlib,json,threading
import numpy as np
import onnxruntime as ort
from tokenizers import Tokenizer
from config import MODEL,MODEL_NAME
class Encoder:
    def __init__(self):self.lock=threading.RLock();self.session=None
    def ready(self):return (MODEL/'onnx/model.onnx').is_file() and (MODEL/'tokenizer.json').is_file()
    def load(self):
        if self.session is not None:return
        if not self.ready():raise ValueError('本地模型未准备好，请先运行 setup.ps1')
        self.tokenizer=Tokenizer.from_file(str(MODEL/'tokenizer.json'))
        self.tokenizer.no_padding();self.tokenizer.no_truncation()
        opts=ort.SessionOptions();opts.intra_op_num_threads=4
        opts.add_session_config_entry('session.intra_op.allow_spinning','0')
        opts.add_session_config_entry('session.inter_op.allow_spinning','0')
        self.session=ort.InferenceSession(str(MODEL/'onnx/model.onnx'),sess_options=opts,providers=['CPUExecutionProvider'])
    def version(self):
        if not self.ready():return 'missing-model'
        manifest=MODEL/'manifest.json'
        identity=manifest.read_bytes() if manifest.exists() else (MODEL/'onnx/model.onnx').read_bytes()
        return MODEL_NAME+'-'+hashlib.sha256(identity).hexdigest()[:12]+'-chunks-v2'
    def split(self,text):
        with self.lock:
            self.load();self.tokenizer.no_truncation();self.tokenizer.no_padding()
            output=[];start=0
            while start<len(text):
                rest=text[start:];encoded=self.tokenizer.encode(rest,add_special_tokens=False)
                end=start+(encoded.offsets[199][1] if len(encoded.ids)>200 else len(rest))
                if end<=start:break
                piece=text[start:end].strip()
                if piece:output.append(piece)
                if end==len(text):break
                start=max(start+1,end-30)
            return output
    def encode(self,texts,query=False):
        with self.lock:
            self.load();tok=self.tokenizer
            tok.enable_padding(pad_id=tok.token_to_id('[PAD]'),pad_token='[PAD]');tok.enable_truncation(max_length=512 if MODEL_NAME.startswith('bge') else 256)
            output=[]
            for start in range(0,len(texts),16):
                batch=texts[start:start+16]
                if query and MODEL_NAME.startswith('bge'):batch=['为这个句子生成表示以用于检索相关文章：'+x for x in batch]
                enc=tok.encode_batch(batch)
                inputs={'input_ids':np.array([e.ids for e in enc],dtype=np.int64),'attention_mask':np.array([e.attention_mask for e in enc],dtype=np.int64),'token_type_ids':np.array([e.type_ids for e in enc],dtype=np.int64)}
                hidden=self.session.run(None,{i.name:inputs[i.name] for i in self.session.get_inputs()})[0]
                if MODEL_NAME.startswith('bge'):pooled=hidden[:,0,:]
                else:
                    mask=inputs['attention_mask'][...,None];pooled=(hidden*mask).sum(1)/np.maximum(mask.sum(1),1)
                pooled/=np.maximum(np.linalg.norm(pooled,axis=1,keepdims=True),1e-12)
                output.extend(pooled.astype('float32').tolist())
            return output
encoder=Encoder()
