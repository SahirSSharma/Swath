"""Register the SAR grid to the OSM coastline. GRD GCPs sit at one 537 m reference height,
so sea-level targets are displaced by roughly 537 m / tan(incidence) in the range direction."""
import os
from pathlib import Path as _Path
os.chdir(_Path(__file__).resolve().parents[2])  # paths below are relative to the repository root
import json, numpy as np, cv2
from shapely.geometry import LineString, box, Point
from shapely.ops import polygonize, unary_union, transform
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import from_bounds
from affine import Affine
g=json.load(open('work/ships/grid/grid.json')); b=g['bounds_3857']; W,H=g['width'],g['height']; T=from_bounds(*b,W,H)
to3857=Transformer.from_crs(4326,3857,always_xy=True).transform
d=json.load(open('work/ships/osm.json'))
coast=[transform(to3857,LineString([(p['lon'],p['lat']) for p in e['geometry']])) for e in d['elements'] if e['tags'].get('natural')=='coastline']
frame=box(b[0]-4000,b[1]-4000,b[2]+4000,b[3]+4000); pieces=list(polygonize(unary_union(coast+[frame.exterior])))
def right_point(l):
    (x0,y0),(x1,y1)=l.coords[0],l.coords[1]; dx,dy=x1-x0,y1-y0; n=np.hypot(dx,dy); return Point((x0+x1)/2+dy/n*3,(y0+y1)/2-dx/n*3)
sea_poly=unary_union([p for p in pieces if any(p.contains(right_point(l)) for l in coast)])
# SAR water from the temporal median (blurred, dark)
med=np.load('work/ships/grid/median.npy'); lo,hi=np.nanpercentile(med,[1,99.8]); n=np.clip((med-lo)/(hi-lo),0,1)
s=cv2.GaussianBlur(n,(0,0),6); sar=(s<np.percentile(s,30)*1.6).astype('float32')
from scipy import ndimage as ndi
lab,nl=ndi.label(sar>0); sizes=ndi.sum(sar>0,lab,range(1,nl+1)); sar=(lab==1+int(np.argmax(sizes))).astype('uint8')
def edges(m,blur): e=cv2.morphologyEx(m.astype('uint8'),cv2.MORPH_GRADIENT,np.ones((3,3),np.uint8)).astype('float32'); return cv2.GaussianBlur(e,(0,0),blur)
pad=900; Tbig=T*Affine.translation(-pad,-pad)
lines=rasterize([(l.buffer(2),1) for l in coast],out_shape=(H+2*pad,W+2*pad),transform=Tbig,fill=0,dtype='uint8')
E_osm=cv2.GaussianBlur(lines.astype('float32'),(0,0),8); E_sar=edges(sar,8)
r=cv2.matchTemplate(E_osm,E_sar,cv2.TM_CCORR_NORMED); _,mx2,_,l2=cv2.minMaxLoc(r)
sx,sy=l2[0]-pad,l2[1]-pad
E_osm=cv2.GaussianBlur(lines.astype('float32'),(0,0),2); E_sar=edges(sar,2)
win=E_osm[pad+sy-20:pad+sy+H+20,pad+sx-20:pad+sx+W+20]; r=cv2.matchTemplate(win,E_sar,cv2.TM_CCORR_NORMED); _,mx2,_,l3=cv2.minMaxLoc(r)
sx,sy=sx-20+l3[0],sy-20+l3[1]
gx,gy=sx*(b[2]-b[0])/W, sy*(b[1]-b[3])/H
lat=np.radians(28.05); print('shift px',sx,sy,'score',round(mx2,3),'ground m east',round(gx*np.cos(lat)),'north',round(gy*np.cos(lat)),'total',round(np.hypot(gx,gy)*np.cos(lat)))
Ttrue=T*Affine.translation(sx,sy); g['true_transform']=list(Ttrue)[:6]; g['registration']={'shift_px':[int(sx),int(sy)],'score':round(float(mx2),3),'method':'normalized cross-correlation of the 19-day median water mask against the OpenStreetMap coastline'}
json.dump(g,open('work/ships/grid/grid.json','w'))
