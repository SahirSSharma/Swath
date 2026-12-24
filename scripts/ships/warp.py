import os
from pathlib import Path as _Path
os.chdir(_Path(__file__).resolve().parents[2])  # paths below are relative to the repository root
import json, numpy as np, rasterio
from pathlib import Path
from rasterio.warp import reproject, transform_bounds, Resampling
from rasterio.transform import from_bounds
from rasterio.control import GroundControlPoint
from PIL import Image
B=[-16.74,28.02,-16.67,28.085]; RAW=Path('work/ships/raw'); OUT=Path('work/ships/grid'); OUT.mkdir(exist_ok=True)
b=transform_bounds('EPSG:4326','EPSG:3857',*B); px=2.8
W,H=round((b[2]-b[0])/px),round((b[3]-b[1])/px); T=from_bounds(*b,W,H); print(W,H)
stack=[]
for meta in sorted(RAW.glob('*.json')):
    m=json.loads(meta.read_text()); a=np.load(meta.with_suffix('.npy')).astype('float32')
    g=[GroundControlPoint(row=r,col=c,x=x,y=y) for r,c,x,y in m['gcps']]
    dst=np.full((H,W),np.nan,'float32')
    reproject(a,dst,gcps=g,src_crs=m['crs'],dst_crs='EPSG:3857',dst_transform=T,src_nodata=0,dst_nodata=np.nan,resampling=Resampling.bilinear)
    np.save(OUT/f"{m['id']}.npy",dst); stack.append(dst); print(m['datetime'][:10], np.isnan(dst).mean().round(4))
med=np.nanmedian(np.stack(stack),axis=0); np.save(OUT/'median.npy',med)
json.dump({'bbox':B,'bounds_3857':list(b),'width':W,'height':H,'pixel_m_3857':px},open(OUT/'grid.json','w'))
lo,hi=np.nanpercentile(med,[1,99.8]); Image.fromarray((np.clip((np.nan_to_num(med)-lo)/(hi-lo),0,1)*255).astype('uint8')).resize((W//3,H//3)).save('work/ships/median-view.png')
