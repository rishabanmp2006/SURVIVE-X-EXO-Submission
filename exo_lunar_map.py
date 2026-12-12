"""North-up lunar landmark navigation, using a spherical azimuthal equidistant view."""
from contextlib import closing
from functools import lru_cache
import math
import sqlite3
import time

from exo_geodesy import LUNAR_MEAN_RADIUS_M, normalize_lon_signed
from exo_systems import LANDMARK_DB

W, H, Y = 288, 144, 29
CX, CY = W//2, H//2
GOLD, PAPER, GREEN = (255,184,72), (238,230,215), (104,224,166)
GRID, FIELD = (77,66,48), (20,19,17)
RADIUS_KM = LUNAR_MEAN_RADIUS_M / 1000


def viewport(lat, lon, zoom):
    return max(-90,min(90,lat)),normalize_lon_signed(lon),max(1/128,min(32,zoom))


def project(view, lat, lon):
    """Return map pixels. Radial distance from center is true spherical distance."""
    cy,cx,z=view
    phi,origin,dl=map(math.radians,(lat,cy,normalize_lon_signed(lon-cx)))
    east=math.cos(phi)*math.sin(dl)
    north=math.cos(origin)*math.sin(phi)-math.sin(origin)*math.cos(phi)*math.cos(dl)
    dot=math.sin(origin)*math.sin(phi)+math.cos(origin)*math.cos(phi)*math.cos(dl)
    magnitude=math.hypot(east,north)
    if magnitude<1e-12:
        return (CX,CY) if dot>0 else (math.inf,math.inf)
    scale=RADIUS_KM*z*math.atan2(magnitude,dot)/magnitude
    return CX+scale*east,CY-scale*north


def coordinates(view,x,y):
    lat,lon,z=view
    dx,dy=x-CX,CY-y
    length=math.hypot(dx,dy)
    if length==0:return lat,lon
    arc=length/(z*RADIUS_KM)
    phi=math.radians(lat)
    north,east=dy/length,dx/length
    forward=math.cos(arc)*math.cos(phi)-math.sin(arc)*north*math.sin(phi)
    side=math.sin(arc)*east
    up=math.cos(arc)*math.sin(phi)+math.sin(arc)*north*math.cos(phi)
    return math.degrees(math.atan2(up,math.hypot(forward,side))),normalize_lon_signed(lon+math.degrees(math.atan2(side,forward)))


def pan(panel,dx,dy):
    view=panel.map_view
    lat,lon=coordinates(view,CX-dx,CY-dy)
    panel.map_view=viewport(lat,lon,view[2])


@lru_cache(maxsize=12)
def labels(view):
    lat,lon,zoom=view
    span=math.degrees(math.hypot(CX,CY)/(zoom*RADIUS_KM))
    with closing(sqlite3.connect(LANDMARK_DB.as_uri()+"?mode=ro",uri=True)) as db:
        rows=db.execute("""SELECT clean_name,lat,lon FROM lunar_features
            WHERE lat BETWEEN ? AND ? AND category IN ('Mare','Crater','Oceanus')
            ORDER BY diameter_km DESC""",(lat-span,lat+span))
        visible=[]
        for name,la,lo in rows:
            x,y=project(view,la,lo)
            if 6<x<W-8 and 8<y<H-10:
                visible.append(dict(name=name,lat=la,lon=lo))
                if len(visible)==16:break
    return visible


def segment(display,a,b):
    """Clip the direction connector to the plotting rectangle."""
    if not all(math.isfinite(v) for v in (*a,*b)):return
    dx,dy=b[0]-a[0],b[1]-a[1]
    lo,hi=0.,1.
    for p,q in ((-dx,a[0]),(dx,W-1-a[0]),(-dy,a[1]),(dy,H-1-a[1])):
        if p<0:lo=max(lo,q/p)
        elif p>0:hi=min(hi,q/p)
        elif q<0:return
    if lo<=hi:
        display.draw_line(round(a[0]+lo*dx),Y+round(a[1]+lo*dy),
                          round(a[0]+hi*dx),Y+round(a[1]+hi*dy),GOLD)


def pointer(display, x, y, dx, dy, color):
    length = math.hypot(dx, dy)
    if not length or not math.isfinite(length):
        return
    ux, uy = dx / length, dy / length
    points = [(round(x + ux * along - uy * across), Y + round(y + uy * along + ux * across))
              for along, across in ((6, 0), (-4, 4), (-2, 0), (-4, -4))]
    display.draw_polygon(points, color, 1)


def navigation_symbols(display, origin, destination):
    if destination:
        x, y = destination
        if 6 <= x < W - 6 and 6 <= y < H - 6:
            display.draw_circle(round(x), Y + round(y), 5, GOLD, 1)
            display.draw_rect(round(x)-1, Y+round(y)-1, 3, 3, GOLD)
        elif math.isfinite(x) and math.isfinite(y):
            dx, dy = x - CX, y - CY
            factor = 1 / max(abs(dx) / (CX - 7), abs(dy) / (CY - 7))
            pointer(display, CX + factor*dx, CY + factor*dy, dx, dy, GOLD)
        else:
            display.draw_text(W-86, Y+2, "Antipodal fix", "small", GOLD)
    if origin:
        x, y = origin
        if 6 <= x < W - 6 and 6 <= y < H - 6:
            display.draw_circle(round(x), Y + round(y), 3, GREEN, 1)
            if destination:
                pointer(display, x, y, destination[0] - x, destination[1] - y, GREEN)


def render(panel,display,state,back,row,button,line):
    pos,target,base=(state[k] for k in ("position","target","base"))
    anchor=pos or target or base
    if getattr(panel,"map_view",None) is None:
        zoom=1.
        if state["guidance"]:
            km=state["guidance"]["distance_m"]/1000
            zoom=2**math.floor(math.log2(53/max(km,1)))
        panel.map_view=viewport(anchor["lat"] if anchor else 0,anchor["lon"] if anchor else 0,zoom)
    view=panel.map_view
    back("Lunar navigation",action=("Options",("exo_page",4)))
    display.draw_rect(0,Y,W,H,FIELD)
    for r in (28,56):
        display.draw_circle(CX,Y+CY,r,GRID,1)
    display.draw_line(CX-4,Y+CY,CX+4,Y+CY,GRID)
    display.draw_line(CX,Y+CY-4,CX,Y+CY+4,GRID)
    display.draw_text(5,Y+3,"N ^", "small",GOLD)
    display.draw_text(5,Y+H-13,f"Rings {28/view[2]:g} / {56/view[2]:g} km","small",PAPER)
    def xy(item):return project(view,item["lat"],item["lon"])
    if pos and target:segment(display,xy(pos),xy(target))
    occupied=[(0,0,30,16),(0,H-15,117,H)]
    def mark(item,label,color,selectable=False):
        if not item:return
        x,y=xy(item)
        if not (2<=x<W-3 and 3<=y<H-3):return
        x,y=round(x),round(y)
        if item is not pos and item is not target:
            display.draw_rect(x-2,Y+y-2,5,5,color)
        width=min(105,display.measure_text(label,"small")+4)
        for dy in (-13,4,-25,15):
            l=max(0,min(W-width,x+4));t=y+dy
            if t<0 or t+11>H:continue
            rect=(l,t,l+width,t+11)
            if any(l<r and l+width>a and t<b and t+11>c for a,c,r,b in occupied):continue
            occupied.append(rect)
            focused=selectable and len(panel.targets)==panel.focus
            display.draw_rect(l,Y+t,width,11,(66,49,27) if focused else FIELD)
            display.draw_text(l+2,Y+t,display.fit_text(label,width-3,"small"),"small",color)
            if selectable:panel.targets.append((l,Y+t,width,12,("exo_target",item)))
            return
    for item,name,color in ((pos,"You",GREEN),(target,(target or {}).get("name","Target"),GOLD),(base,"Base",PAPER)):
        mark(item,name,color)
    for item in state["waypoints"][:100]:
        if not any(other and (other["lat"],other["lon"])==(item["lat"],item["lon"]) for other in (target,base,pos)):
            mark(item,item["name"],(145,201,218),True)
        if len(occupied)>=8:break
    for item in labels(view):
        if target and item["name"] == target["name"]:
            continue
        mark(item,item["name"],(181,170,146),True)
        if len(occupied)>=9:break
    navigation_symbols(display, xy(pos) if pos else None, xy(target) if target else None)
    pan_focused=len(panel.targets)==panel.focus
    panel.targets.append((0,Y,W,H,"exo_pan_mode"))
    button(290,34,28,40,"+",("exo_zoom",2))
    button(290,77,28,37,"Ctr","exo_recenter")
    button(290,117,28,40,"-",("exo_zoom",0.5))
    g=state["guidance"]
    destination = target["name"] if target else "No destination"
    source = pos["source"] if pos else "Set position in Options"
    line(176, f"{destination}  /  {source}", "small")
    bearing = g["bearing_deg"] if g else None
    if g:
        direction = f"{bearing:.0f} deg course" if bearing is not None else "Course undefined"
        summary = f"{g['distance_m']/1000:.2f} km  /  {direction}"
    else:
        summary = "North-up landmark map"
    hint = " / Pan" if panel.map_panning else " / Select to pan" if pan_focused else ""
    line(191, summary + hint, "small")
    row(207,[("Search",("exo_edit","search")),("Compass","compass_dial"),("To base","exo_return")],30)


def guidance(panel,display,state,back,row,line):
    target=state["target"]
    back("Guidance",action=("Map",("exo_page",0)))
    g=state["guidance"]
    bearing=g["bearing_deg"] if g else None
    line(34,(target or {}).get("name","No destination"))
    now=time.monotonic()
    shown=getattr(panel,"guide_shown",None)
    if bearing is not None:
        if shown is None:shown=bearing
        dt=max(0,now-getattr(panel,"guide_tick",now))
        delta=(bearing-shown+180)%360-180
        shown=(shown+delta*min(1,dt*8))%360 if abs(delta)>.5 else bearing
    else:shown=None
    panel.guide_shown,panel.guide_tick=shown,now
    panel.guide_moving=bearing is not None and abs((bearing-shown+180)%360-180)>.5
    line(55,"N","small",x=70)
    display.draw_nav_arrow(74,115,49,shown,"OK" if shown is not None else "UNKNOWN","")
    line(74,f"{g['distance_m']/1000:.2f} km" if g else "Distance unknown","large",x=138,width=178)
    line(112,f"{bearing:.1f} deg initial" if bearing is not None else "Bearing undefined",x=138,width=178)
    pos=state["position"]
    line(141,(pos or {}).get("source","Unknown")+" position","small",x=138,width=178)
    line(169,"North-up · lunar heading unavailable","small")
    line(186,"Direct bearing · terrain clearance unchecked","small")
    row(207,[("Back to map",("exo_page",0)),("Stop guidance","exo_stop_guidance")],30)
