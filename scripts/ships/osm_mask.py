import os
from pathlib import Path as _Path
os.chdir(_Path(__file__).resolve().parents[2])  # paths below are relative to the repository root
import json, numpy as np, cv2
from shapely.geometry import LineString, Polygon, box, Point
from shapely.ops import polygonize, unary_union, transform
from pyproj import Transformer
from rasterio.features import rasterize
from rasterio.transform import from_bounds
g=json.load(open('work/ships/grid/grid.json')); b=g['bounds_3857']; W,H=g['width'],g['height']; from affine import Affine; T=Affine(*g['true_transform'])
to3857=Transformer.from_crs(4326,3857,always_xy=True).transform
d=json.load(open('work/ships/osm.json'))
coast=[transform(to3857,LineString([(p['lon'],p['lat']) for p in e['geometry']])) for e in d['elements'] if e['tags'].get('natural')=='coastline']
frame=box(b[0]-2000,b[1]-2000,b[2]+2000,b[3]+2000)
pieces=list(polygonize(unary_union(coast+[frame.exterior])))
seed=transform(to3857,Point(-16.735,28.05))  # open Atlantic west of the coast
sea=[p for p in pieces if p.contains(seed)]
# Coastline ways keep land on the left; a piece is sea if a point just right of a coastline segment lies in it.
def right_point(line):
    (x0,y0),(x1,y1)=line.coords[0],line.coords[1]; dx,dy=x1-x0,y1-y0; n=np.hypot(dx,dy)
    return Point((x0+x1)/2+dy/n*3,(y0+y1)/2-dx/n*3)
for l in coast:
    for p in pieces:
        if p.contains(right_point(l)) and p not in sea: sea.append(p)
sea=unary_union(sea)
struct=[]
for e in d['elements']:
    if e['tags'].get('man_made') in ('pier','breakwater','groyne'):
        pts=[(p['lon'],p['lat']) for p in e['geometry']]; geom=transform(to3857,LineString(pts))
        struct.append(Polygon(geom.coords).buffer(4) if pts[0]==pts[-1] and len(pts)>3 else geom.buffer(8))
sea=sea.difference(unary_union(struct)).buffer(-12)   # ~10 m ground clearance from shore and structures
m=rasterize([(sea,1)],out_shape=(H,W),transform=T,fill=0,dtype='uint8').astype(bool)
np.save('work/ships/grid/sea.npy',m); print('sea fraction',m.mean().round(3),'pieces',len(pieces))
med=np.load('work/ships/grid/median.npy'); lo,hi=np.nanpercentile(med,[1,99.8]); v=(np.clip((med-lo)/(hi-lo),0,1)**0.6*255).astype('uint8')
rgb=np.dstack([v,v,v]); rgb[~m]=(rgb[~m]*0.55+np.array([0,60,120])*0.45).astype('uint8')
cv2.imwrite('work/ships/mask-view.png',cv2.resize(rgb,(W//3,H//3))); cv2.imwrite('work/ships/mask-harbor.png',rgb[1150:1850,600:1500])
