"""Fit temperature on half of validation; choose class thresholds on the other half."""
import argparse,json,math
from pathlib import Path
import numpy as np
import torch
from scipy.optimize import minimize_scalar
from sklearn.model_selection import train_test_split
from ml.emotion_data import load_jsonl
from ml.emotion_model import EmotionPredictor
from ml.train_textcnn import load,clean

parser=argparse.ArgumentParser()
parser.add_argument('--output',default='artifacts/emotion_cnn')
parser.add_argument('--val-jsonl',default=None)
args=parser.parse_args()
root=Path(__file__).resolve().parents[1]
out=root/args.output
torch.set_num_threads(4)
predictor=EmotionPredictor(out)
labels=list(predictor.config['labels'])
if args.val_jsonl:
 val_path=Path(args.val_jsonl)
 if not val_path.is_absolute(): val_path=root/val_path
 rows=[r for r in load_jsonl(val_path) if r.get('label') in labels]
else:
 rows,_=clean(load(sorted((root/'评测数据集/eval（刷榜数据集）').glob('*_labeled.txt'))))
y=np.array([labels.index(r['label']) for r in rows])
logits=predictor.logits_batch([r['text'] for r in rows],batch_size=64).numpy()
fit,select=train_test_split(np.arange(len(y)),test_size=.5,stratify=y,random_state=71)
def probs(a,t):
 z=a/t; z-=z.max(axis=1,keepdims=True); p=np.exp(z); return p/p.sum(axis=1,keepdims=True)
def nll(ids,t):
 p=probs(logits[ids],t); return float(-np.log(p[np.arange(len(ids)),y[ids]].clip(1e-12)).mean())
temp=math.exp(minimize_scalar(lambda l:nll(fit,math.exp(l)),bounds=(-2,3),method='bounded').x)
p=probs(logits[select],temp); pred=p.argmax(1); score=p.max(1); correct=pred==y[select]
thresholds=[]; details=[]
for k,label in enumerate(labels):
 ids=np.where(pred==k)[0]; ids=ids[np.argsort(-score[ids])]
 candidates=[]
 for n in range(20,len(ids)+1):
  threshold=float(score[ids[n-1]])
  chosen=ids[score[ids]>=threshold]
  precision=float(correct[chosen].mean())
  if precision>=.80: candidates.append((len(chosen),threshold,precision))
 if candidates:
  n,t,precision=max(candidates,key=lambda a:a[0]); thresholds.append(t)
  details.append({'label':label,'threshold':t,'selected':n,'precision':precision})
 else:
  thresholds.append(None); details.append({'label':label,'threshold':None,'selected':0,'precision':None})
result={'checkpoint_sha256':predictor.checkpoint_sha256(),'temperature':temp,'thresholds':thresholds,
 'class_details':details,'fit_count':len(fit),'threshold_selection_count':len(select),'target_precision':.8,'minimum_selected_per_class':20,
 'selection_nll_before':nll(select,1),'selection_nll_after':nll(select,temp),
 'scope':'Validation-only exploratory calibration; validation previously used for model selection. No test tuning. Threshold performance is not a guarantee on chat data; multi-message pooling is a heuristic, not calibrated conversation accuracy.'}
(out/'calibration.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(result,ensure_ascii=False,indent=2))
