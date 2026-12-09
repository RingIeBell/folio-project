"""Offline multilingual sentence encoder; both artifacts are included at build time."""
from pathlib import Path

class LocalEncoder:
    def __init__(self, root):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        root=Path(root)
        opts=ort.SessionOptions()
        opts.intra_op_num_threads=2
        opts.inter_op_num_threads=1
        self.session=ort.InferenceSession(str(root/'model.onnx'),opts,providers=['CPUExecutionProvider'])
        self.names={i.name for i in self.session.get_inputs()}
        self.tokenizer=Tokenizer.from_file(str(root/'tokenizer.json'))
        self.tokenizer.enable_truncation(max_length=128)
        self.tokenizer.enable_padding(pad_id=self.tokenizer.token_to_id('<pad>') or 0)

    def encode(self, texts):
        import numpy as np
        vectors=[]
        for start in range(0,len(texts),24):
            batch=self.tokenizer.encode_batch(texts[start:start+24])
            ids=np.asarray([t.ids for t in batch],dtype=np.int64)
            mask=np.asarray([t.attention_mask for t in batch],dtype=np.int64)
            values={'input_ids':ids,'attention_mask':mask,'token_type_ids':np.zeros_like(ids)}
            hidden=self.session.run(None,{k:values[k] for k in self.names})[0]
            pooled=(hidden*mask[...,None]).sum(axis=1)/mask.sum(axis=1,keepdims=True).clip(min=1)
            normalized=pooled/np.linalg.norm(pooled,axis=1,keepdims=True).clip(min=1e-9)
            vectors.extend(normalized.tolist())
        return vectors

