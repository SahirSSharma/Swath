"""Align every scene to the stack median (sub-pixel phase correlation), then rebuild the median."""
import os
from pathlib import Path as _Path
os.chdir(_Path(__file__).resolve().parents[2])  # paths below are relative to the repository root
import numpy as np, cv2, json
from pathlib import Path
G=Path('work/ships/grid'); files=sorted(G.glob('ICEYE*.npy'))
def prep(a):
    a=np.nan_to_num(a); lo,hi=np.percentile(a,[1,99.9]); x=np.clip((a-lo)/(hi-lo),0,1).astype('float32')
    return cv2.GaussianBlur(x,(0,0),2)
shifts={}
for it in range(2):
    med=np.load(G/'median.npy'); ref=prep(med); win=cv2.createHanningWindow(ref.shape[::-1],cv2.CV_32F); stack=[]
    for f in files:
        a=np.load(f); (dx,dy),resp=cv2.phaseCorrelate(prep(a),ref,win)
        M=np.float32([[1,0,dx],[0,1,dy]]); al=cv2.warpAffine(np.nan_to_num(a).astype('float32'),M,a.shape[::-1],flags=cv2.INTER_LINEAR,borderMode=cv2.BORDER_REFLECT)
        np.save(f,al); stack.append(al); shifts.setdefault(f.stem,[0,0]); shifts[f.stem][0]+=dx; shifts[f.stem][1]+=dy
        if it==0 or abs(dx)>0.3 or abs(dy)>0.3: print(it,f.stem[13:21],round(dx,2),round(dy,2),round(resp,3))
    np.save(G/'median.npy',np.median(np.stack(stack),axis=0))
g=json.load(open(G/'grid.json')); g['coalign_shift_px']={k:[round(v[0],2),round(v[1],2)] for k,v in shifts.items()}; json.dump(g,open(G/'grid.json','w'))
