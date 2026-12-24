import os
from pathlib import Path as _Path
os.chdir(_Path(__file__).resolve().parents[2])  # paths below are relative to the repository root
import numpy as np, cv2, json, glob, sys
from pathlib import Path
from scipy import ndimage as ndi
G=Path('work/ships/grid'); sea=np.load(G/'sea.npy')
CHIPS={'A':(700,1250),'B':(1150,1400),'C':(250,1650),'D':(150,350)}; S=400
DATES=['20260211','20260214','20260217','20260220','20260224','20260228']
def stretch(a):
    lo=np.percentile(a[sea],1); hi=np.percentile(a,99.95); return (np.clip((a-lo)/(hi-lo),0,1)**0.5*255).astype('uint8')
cands={}
for date in DATES:
    a=np.load(glob.glob(str(G/f'ICEYE_*_{date}T*.npy'))[0]); v=stretch(a); mu,sd=a[sea].mean(),a[sea].std()
    for name,(x0,y0) in CHIPS.items():
        sub=a[y0:y0+S,x0:x0+S]; m=sea[y0:y0+S,x0:x0+S]; img=v[y0:y0+S,x0:x0+S]
        hit=(cv2.GaussianBlur(sub,(0,0),1)>mu+4*sd)&m; lab,n=ndi.label(cv2.dilate(hit.astype('uint8'),np.ones((5,5),np.uint8)))
        big=cv2.cvtColor(cv2.resize(img,(S*2,S*2),interpolation=cv2.INTER_NEAREST),cv2.COLOR_GRAY2BGR)
        mm=cv2.resize((~m).astype('uint8'),(S*2,S*2),interpolation=cv2.INTER_NEAREST); big[mm>0]=(big[mm>0]*0.6+np.array([0,40,90])*0.4).astype('uint8')
        lst=[]
        for i,sl in enumerate(ndi.find_objects(lab),1):
            y=(sl[0].start+sl[0].stop)//2; x=(sl[1].start+sl[1].stop)//2; lst.append([i,x,y,sl[1].start,sl[0].start,sl[1].stop,sl[0].stop])
            cv2.putText(big,str(i),(x*2+10,y*2-6),0,0.45,(0,255,255),1); cv2.circle(big,(x*2,y*2),16,(0,180,255),1)
        cands[f'{name}-{date}']=lst; cv2.imwrite(f'work/ships/label/{name}-{date}.png',big)
json.dump(cands,open('work/ships/label/candidates.json','w')); print({k:len(v) for k,v in cands.items()})
