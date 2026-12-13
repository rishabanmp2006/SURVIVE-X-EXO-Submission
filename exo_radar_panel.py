"""Native 320 × 240 proximity radar and Earth/Space navigation hub."""
import math
from functools import lru_cache
from exo_radar import marker_offset, SCOPE_RADIUS, RANGES, ENV_EARTH, ENV_SPACE, category_label, describe

CX,CY,R = 91,115,SCOPE_RADIUS
CYAN,YELLOW = (0,231,255),(255,225,28)
AMBER,GREEN,BLUE = (248,180,65),(74,233,155),(92,167,255)
GRID,WHITE,FIELD = (76,65,47),(217,214,200),(14,19,20)


def _marker_key(item):
    return (
        item.get("body", "Earth"),
        item.get("source", ""),
        round(float(item["lat"]), 5),
        round(float(item["lon"]), 5),
        item.get("name", ""),
    )


def _cardinal_short(deg):
    if deg is None:
        return ""
    dirs = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")
    return dirs[int(((float(deg) % 360.0) + 22.5) // 45) % 8]


def offset(angle, pixels):
    a = math.radians(angle or 0)
    return round(math.sin(a)*pixels),round(-math.cos(a)*pixels)


def marker(item, radius):
    x,y = marker_offset(item, radius)
    return CX+x,CY+y


@lru_cache(maxsize=1)
def grid():
    return tuple((CX+offset(a,r)[0], CY+offset(a,r)[1]) for r in (24,48,72) for a in range(0,360,15))


def dist(m):
    return f"{m/1000:.2f} km" if m >= 1000 else f"{m:.0f} m"


def handheld_position_label(report=None, state=None, *, short=False):
    """Return neutral user-facing positioning terminology for 320x240 handheld UI."""
    rep_state = (report.get("state") if isinstance(report, dict) else getattr(report, "state", None))
    if hasattr(rep_state, "value"):
        rep_state = rep_state.value
    rep_src = (report.get("source") if isinstance(report, dict) else getattr(report, "source", None))
    prov = (report.get("provenance") if isinstance(report, dict) else getattr(report, "provenance", None))
    gps = getattr(state, "gps", None) if state is not None else None
    mode_name = getattr(getattr(gps, "sensor_mode", None), "name", None)
    st_name = getattr(getattr(state, "position_status", None), "name", None)
    prov_str = str(prov or (getattr(gps, "provenance", "") if gps is not None else "") or "")

    if mode_name == "SIMULATED" or rep_src == "SIMULATED":
        if st_name == "OK" or rep_state == "VALID":
            return "Sim Pos" if short else "Simulated Position"
        if st_name == "STALE_GPS" or rep_state == "STALE":
            return "Lost" if short else "GPS Signal Lost"
        if st_name in ("POOR_ACCURACY", "INVALID_COORDS") or rep_state in ("REJECTED", "RECOVERING", "DEGRADED"):
            return "Unrel" if short else "Unreliable Position"
        return "No GPS" if short else "No position"

    if mode_name == "MANUAL" or rep_src == "MANUAL":
        if st_name == "OK" or rep_state == "VALID":
            return "Manual" if short else "Manual Position"
        return "Unset" if short else "No position"

    if rep_state == "DEGRADED" or st_name == "POOR_ACCURACY" or rep_state in ("REJECTED", "RECOVERING") or st_name == "INVALID_COORDS":
        return "Unrel" if short else "Unreliable Position"
    if rep_state == "STALE" or st_name == "STALE_GPS":
        return "Lost" if short else "GPS Signal Lost"
    if rep_state == "VALID" or st_name == "OK":
        is_fused = (rep_src == "PHONE_FUSED") or prov_str.startswith("MOBILE_FUSED")
        if is_fused:
            return "Pos Ok" if short else "Position Available"
        return "GPS Ok" if short else "GPS Available"
    return "No GPS" if short else "No position"


def handheld_aegis_nav_label(cap_text):
    """Map AEGIS internal navigation capability status to neutral handheld display text."""
    raw = str(cap_text or "").strip()
    upper = raw.upper()
    if upper.startswith("VALID"):
        return "Position Available" if "FUSED" in upper else "GPS Available"
    if upper.startswith("DEGRADED") or upper.startswith("SUPPRESSED"):
        return "Unreliable Position"
    if "STALE" in upper:
        return "GPS Signal Lost"
    if "UNAVAILABLE" in upper:
        return "No position"
    return raw.split("(")[0].strip().title() or "No position"


def identity(p):
    return {k:p[k] for k in ("name","category","source","body","lat","lon","place_id","region") if k in p}


def render(panel, display, back, row, button, line):
    radar = panel.ui.radar
    s = radar.snapshot()
    env = s.get("env_mode", ENV_EARTH)
    page = panel.page
    if page == 5:
        back("Nearby Places", action=("Name Find", "find"))
        integ = s.get("integrity")
        if s.get("guidance_allowed") and integ is None and s.get("position"):
            orig_lbl = "Manual Position" if str(s["position"].get("source", "")).startswith("Manual") else "Position Available"
        else:
            orig_lbl = handheld_position_label(report=integ)
        hdr_txt = f"{orig_lbl} | {s['limit']//1000} km radius" if s.get("guidance_allowed") else "No position - enter pos or Find"
        line(30, display.fit_text(hdr_txt, 304, "small"), "small")
        cats = radar.earth_categories() if hasattr(radar, "earth_categories") else [(None, "All Nearby", 0)]
        btns = [(f"{lbl} ({cnt})" if (cat is not None and cnt and len(f"{lbl} ({cnt})") <= 15) else lbl, ("exo_r_near_cat", cat)) for cat, lbl, cnt in cats]
        if len(btns)<8:
            btns.append(("Name Search", "find"))
        for idx in range(0, min(len(btns), 8), 2):
            row(48 + (idx // 2) * 41, btns[idx:idx + 2], 35)
        line(217, "OSM + GeoNames | Direct bearing", "small")
        return
    if page == 4:
        if env == ENV_SPACE:
            back("Space Nav Menu", action=("EARTH Mode", "exo_r_env"))
            row(34, [("Mode: SPACE", "exo_r_env"), ("Lunar Targets", "exo_r_near")], 34)
            row(73, [("ATLAS 3D", "atlas"), ("ODYSSEY", "odyssey")], 34)
            row(112, [("Manual Moon", ("exo_edit", "radar_moon")), ("Demo Moon", "exo_r_demo_moon")], 34)
            row(151, [("Clear Target", "exo_r_clear"), (f"Range: {s['limit']//1000} km", "exo_r_limit")], 34)
            line(196, "Space mode keeps lunar coords separate from Earth.", "small")
            line(214, "Switch to EARTH mode for live GPS & OSM places.", "small")
        else:
            back("Earth Nav Menu", action=("SPACE Mode", "exo_r_env"))
            row(34, [("Mode: EARTH", "exo_r_env"), ("Turn Arrow", "nav")], 34)
            row(73, [("Find Place", "find"), ("Nearby Cat", ("exo_page", 5))], 34)
            row(112, [("Earth Compass", "compass_dial"), ("Saved List", "saved")], 34)
            row(151, [("GPS & Signal", "sensors"), ("Manual Pos", ("exo_edit", "radar_position"))], 34)
            row(190, [("Clear Target", "exo_r_clear"), (f"Limit: {s['limit']//1000} km", "exo_r_limit")], 34)
        return
    if page == 1:
        list_title = getattr(panel, "exo_list_title", None) or "Places"
        plot = env == ENV_EARTH and not getattr(panel,"radar_search_results",False) and hasattr(panel,"radar_category")
        back(display.fit_text(list_title, 150 if plot else 240, "small"),
             action=("Plot dots", "exo_r_plot") if plot else None)
        items = panel.exo_results
        for i,item in enumerate(items[panel.exo_index:panel.exo_index+4]):
            info = describe(s["position"] if s.get("guidance_allowed") else None, item, s["limit"], body="Moon" if env == ENV_SPACE else "Earth")
            cat = category_label(item.get("category"))
            if "distance_m" in info:
                br = info.get("bearing_deg")
                c_dir = _cardinal_short(br)
                br_txt = f" | {br:.0f} deg {c_dir}".rstrip() if br is not None else ""
                detail = f"{dist(info['distance_m'])}{br_txt} | {cat}"
            elif info.get("kind") == "cross-body":
                detail = f"{item['body']} (cross-body)"
            else:
                detail = f"{item['body']} | {cat} | No position"
            button(5,36+i*38,310,34,item["name"],("exo_r_result",item),detail=detail)
        if not items:
            line(70, getattr(panel, "exo_empty_msg", None) or "No offline matches")
        nav_btns = []
        if len(items) > 4:
            nav_btns.extend([
                ("Prev", ("exo_offset", max(0, panel.exo_index - 4))),
                ("Next", ("exo_offset", min((len(items) - 1) // 4 * 4, panel.exo_index + 4))),
            ])
        if env == ENV_EARTH and not getattr(panel, "radar_search_results", False):
            nav_btns.append(("Categories", ("exo_page", 5)))
        if nav_btns:
            row(198, nav_btns, 32)
        return
    if page == 2:
        item = panel.radar_detail
        active_body = (s.get("position") or {}).get("body") or ("Moon" if env == ENV_SPACE else "Earth")
        info = describe(s["position"] if s.get("guidance_allowed") else None, item, s["limit"], body=active_body)
        if env==ENV_EARTH and item.get("body")=="Earth" and getattr(panel,"dot_detail",False):
            back("Location details")
            for i,part in enumerate(display.wrap_text(item["name"],300,"small")[:2]):
                line(34+i*15,part,"small",CYAN)
            line(68,category_label(item["category"]),"small")
            if "distance_m" in info:
                br = info["bearing_deg"]
                course = f"{br:.0f} deg {_cardinal_short(br)}" if br is not None else "At location"
                line(86,dist(info["distance_m"])+" / "+course,"med")
            else:
                line(86,"No trusted position","small",AMBER)
            line(110,f'{item["lat"]:.5f}, {item["lon"]:.5f}',"small")
            line(128,item["source"]+" / Earth","small")
            line(146,item.get("region") or "Direct bearing only","small")
            row(180,[("Navigate",("exo_r_navigate",item)),("Save waypoint",("exo_r_save",item))],44)
            return
        back("Location details")
        line(36,item["name"])
        line(64, f"{item['body']} / {category_label(item.get('category'))}", "small")
        line(83,f"{item['lat']:.5f}, {item['lon']:.5f}","small")
        line(102,item["source"],"small")
        line(124,info["message"].replace("≈","~").replace("–","-"),"small")
        if info["kind"]=="cross-body":
            line(146,"Local radar guidance unavailable","small")
        elif "distance_m" in info:
            bearing=info["bearing_deg"]
            c_dir = _cardinal_short(bearing)
            br_str = f" / {bearing:.0f} deg {c_dir}".rstrip() if bearing is not None else ""
            line(146,dist(info["distance_m"])+br_str,"small")
            line(166,"Straight-line distance and bearing only.","small")
        else:
            line(146,"Guidance starts when GPS locks","small")
        if info["kind"]!="cross-body":
            row(195,[("Set destination",("exo_r_target",item)),("Set as base",("exo_r_base",item))],38)
        return
    radar_title = "Earth Radar" if env == ENV_EARTH else "Space Radar"
    back(radar_title, action=("Menu", ("exo_page", 4)))
    display.draw_rect(2,29,177,172,FIELD)
    gridpts=grid()
    for i in range(0,72,24):
        ring=gridpts[i:i+24]
        for a,b in zip(ring,ring[1:]+ring[:1]):display.draw_line(*a,*b,GRID)
    for a in range(0,360,90):
        dx,dy=offset(a,R)
        display.draw_line(CX,CY,CX+dx,CY+dy,GRID)
    for x,y,t in ((88,31,"N"),(88,189,"S"),(6,110,"W"),(168,110,"E")):
        display.draw_text(x,y,t,"small",AMBER)
    spots = []
    for p in s["nearby"]:
        x, y = marker(p, s["range"])
        display.draw_rect(x - 2, y - 2, 5, 5, (255, 255, 255) if env == ENV_EARTH else WHITE)
        spots.append((x, y, identity(p)))
    for key, color in (("base", BLUE), ("target", YELLOW if env == ENV_EARTH else AMBER)):
        p = s[key]
        if not p or p["kind"] != "local":
            continue
        x, y = marker(p, s["range"])
        if key == "target":
            display.draw_line(CX, CY, x, y, color)
            if p["distance_m"] > s["range"]:
                for angle in (-30, 30):
                    dx, dy = offset(p["bearing_deg"] + 180 + angle, 9)
                    display.draw_line(x, y, x + dx, y + dy, color)
        display.draw_circle(x, y, 6 if key == "base" else 4, color, 1)
        if env == ENV_EARTH and key == "target":
            display.draw_rect(x - 2, y - 2, 5, 5, color)
        if not any((q["lat"], q["lon"]) == (p["lat"], p["lon"]) for _, _, q in spots):
            spots.append((x, y, identity(p)))
    sel_key = getattr(panel, "selected_marker_key", None)
    selected = None
    radar_markers = []
    for x, y, p in spots:
        group = [p] if env == ENV_EARTH else [q for a, b, q in spots if abs(a - x) <= 20 and abs(b - y) <= 20]
        mkey = _marker_key(p)
        radar_markers.append((x, y, group, p, mkey))
        if sel_key is not None and mkey == sel_key:
            selected = p
            display.draw_circle(x, y, 8, CYAN, 1)
            display.draw_rect(x - 2, y - 2, 5, 5, CYAN)
    panel.radar_markers = radar_markers
    panel.radar_keys = [m[4] for m in radar_markers]
    if sel_key is not None and selected is None:
        panel.selected_marker_key = None
    if s["heading"] is None:
        display.draw_circle(CX,CY,5,GREEN,1)
        display.draw_rect(CX-1,CY-1,3,3,GREEN)
    else:
        hdg = float(s["heading"]) % 360.0
        pts=[(CX+dx,CY+dy) for dx,dy in [offset(hdg+a,r) for a,r in ((0,9),(145,7),(180,3),(215,7))]]
        display.draw_polygon(pts,GREEN,1)
    def hud(y,t,color=WHITE):
        display.draw_text(186,y,display.fit_text(t,130,"small"),"small",color)
    integ = s.get("integrity")
    if env == ENV_SPACE:
        pos_status_lbl = (str(s["position"].get("source", "")) + " Moon") if (s.get("guidance_allowed") and s.get("position")) else "Moon Pos Unset"
    elif s.get("guidance_allowed") and integ is None and s.get("position"):
        # Manual supplied radar position or legacy dict fallback
        pos_status_lbl = "Manual Position" if str(s["position"].get("source", "")).startswith("Manual") else "Position Available"
    else:
        pos_status_lbl = handheld_position_label(report=integ)
    hud(37, pos_status_lbl, GREEN if s.get("guidance_allowed", True) else AMBER)
    c_state = s.get("compass_state", "UNAVAILABLE")
    if s.get("heading") is not None:
        hdg_txt = f"Heading {s['heading']:.0f} deg"
        hdg_col = WHITE
    elif env == ENV_SPACE:
        hdg_txt = "Mode: Lunar Frame"
        hdg_col = BLUE
    elif c_state == "DISTURBED":
        hdg_txt = "Heading Disturbed"
        hdg_col = AMBER
    elif c_state == "UNCALIBRATED":
        hdg_txt = "Compass Uncal"
        hdg_col = AMBER
    else:
        hdg_txt = "Heading Unavailable"
        hdg_col = WHITE
    hud(54, hdg_txt, hdg_col)
    if env == ENV_EARTH and integ and s.get("guidance_allowed"):
        acc_m = integ.get("uncertainty_m")
        age_s = integ.get("age_sec")
        acc_s = f"+/-{acc_m:.0f}m" if acc_m is not None else "--"
        age_txt = f"{max(0, int(round(age_s)))}s" if age_s is not None else "--"
        hud(68, f"Acc {acc_s} | Age {age_txt}")
    elif env == ENV_EARTH and c_state == "DISTURBED":
        hud(68, "Compass needs cal", AMBER)
    if selected:
        info = describe(s["position"],selected,s["limit"])
        bearing = info.get("bearing_deg")
        hud(82,"SELECTED",CYAN)
        hud(98,selected["name"],CYAN)
        hud(115,category_label(selected["category"]))
        hud(129,dist(info["distance_m"])+(f" / {bearing:.0f} {_cardinal_short(bearing)}" if bearing is not None else ""))
    elif env == ENV_EARTH and s.get("guidance_allowed") and not s["target"]:
        hud(82, category_label(getattr(radar, "dot_filter", None)).upper(), AMBER)
        hud(98, getattr(radar, "dot_status", "") or f'{len(s["nearby"])} dots')
        hud(115, "Dial: select dot")
        hud(129, "Details: open info")
    else:
        hud(82, "DESTINATION", AMBER)
        target = s["target"]
        hud(98, (target or {}).get("name", "None selected"))
        if target is None:
            hud(115, "Use Search or Near", AMBER)
        elif target["kind"] in ("local", "distant") and target.get("distance_m") is not None:
            br = target["bearing_deg"]
            hud(115, dist(target["distance_m"]) + (f" / {br:.0f} deg" if br is not None else ""))
            hud(129, "Direct (no route)" if target["kind"] == "local" else "Outside local range", AMBER)
        elif target["kind"] == "awaiting_origin":
            hud(115, "GPS Unavailable" if env == ENV_EARTH else "Moon Pos Unset", AMBER)
            hud(129, "Target saved", GREEN)
        elif target["kind"] == "suppressed":
            hud(115, pos_status_lbl, AMBER)
            hud(129, "Target saved", AMBER)
    hud(144,"Range "+dist(s["range"]),AMBER)
    button(185,162,40,32,"-",("exo_r_zoom",1))
    button(228,162,40,32,"+",("exo_r_zoom",-1))
    near_cmd = ("exo_page", 5) if env == ENV_EARTH else "exo_r_near"
    button(271,162,46,32,"Near" if env == ENV_EARTH else "List",near_cmd)
    if env == ENV_SPACE and not s.get("guidance_allowed"):
        mid_btn = ("Manual", ("exo_edit", "radar_moon"))
    else:
        mid_btn = ("Set base","exo_r_here") if s.get("guidance_allowed", True) else ("Ghost","nav")
    row(204,[("Details","exo_r_details"),("Search",("exo_edit","radar_search")),mid_btn,("Return","exo_r_return")],33)
    for x, y, group, _, _ in radar_markers:
        panel.targets.append((x - 11, y - 11, 23, 23, ("exo_r_spot", group)))


def activate(panel, command, args):
    radar=panel.ui.radar
    if command == "details":
        sel_key = getattr(panel, "selected_marker_key", None)
        markers = getattr(panel, "radar_markers", []) or []
        match = next((m for m in markers if m[4] == sel_key), None)
        if match is None:
            if markers:
                panel.ui.set_notification("Turn encoder to select a marker")
            else:
                panel.ui.set_notification("No visible markers in range")
            return
        group = match[2]
        if len(group) == 1:
            panel.dot_detail = (radar.env_mode() == ENV_EARTH and group[0].get("body") == "Earth")
            panel.radar_detail, panel.page = group[0], 2
        else:
            panel.dot_detail = False
            panel.exo_results, panel.exo_index, panel.page = group, 0, 1
            panel.exo_list_title = "Nearby"
            panel.exo_empty_msg = None
            panel.radar_search_results = False
        panel.focus = 0
        return
    if command == "env":
        nxt = ENV_SPACE if radar.env_mode() == ENV_EARTH else ENV_EARTH
        radar.change("env", {"value": nxt})
        panel.ui.set_notification(f"Navigation mode: {nxt}")
        panel.page = 0
    elif command == "demo_moon":
        radar.change("position", dict(name="Shackleton Base", lat=-89.67, lon=129.0, body="Moon", source="Simulated"))
        panel.ui.set_notification("Demo Moon position set")
        panel.page = 0
    elif command == "save":
        if radar.env_mode()!=ENV_EARTH or args[0].get("body")!="Earth":
            raise ValueError("Earth waypoint required")
        panel.waypoint_action(panel.ui.current_screen, radar_place=args[0])
        return
    elif command == "navigate":
        if panel.write is not None:
            panel.ui.set_notification("Saving location...")
            return
        item = args[0]
        radar.change("target",dict(item,name=item["name"][:80]))
        panel.back()
        return
    elif command == "plot":
        radar.dot_filter = panel.radar_category
        while panel.nav_stack and panel.nav_stack[-1][0]==panel.ui.current_screen:
            panel.nav_stack.pop()
        panel.page=0
    elif command == "near_cat":
        cat = args[0] if args else None
        panel.radar_category = cat
        items, coverage, ok = radar.nearby_earth(category=cat, limit=25)
        panel.exo_results = items
        panel.exo_index = 0
        panel.radar_search_results = False
        panel.exo_list_title = category_label(cat)
        if not ok:
            panel.exo_empty_msg = f"{coverage}. Use Find Place or Manual Pos."
        elif not items:
            panel.exo_empty_msg = f"No {category_label(cat)} within {radar.snapshot()['limit']//1000} km"
        else:
            panel.exo_empty_msg = None
        panel.page = 1
    elif command in ("spot","near"):
        if args:
            items = args[0]
            panel.exo_list_title = "Nearby"
        elif radar.env_mode() == ENV_SPACE:
            items = radar.nearby_space()
            panel.exo_list_title = "Lunar Targets"
        else:
            items = [identity(p) for p in radar.snapshot()["nearby"]]
            panel.exo_list_title = "Nearby Places"
        panel.dot_detail = command=="spot" and len(items)==1
        if panel.dot_detail:
            panel.radar_detail,panel.page=items[0],2
        else:
            panel.exo_results,panel.exo_index,panel.page=items,0,1
            panel.exo_empty_msg = None
        panel.radar_search_results=False
    elif command=="result":
        panel.dot_detail=False
        item=args[0]
        s=radar.snapshot()
        active_body = (s.get("position") or {}).get("body") or ("Moon" if s.get("env_mode") == ENV_SPACE else "Earth")
        info=describe(s["position"],item,s["limit"],body=active_body)
        if panel.radar_search_results and info["kind"] in ("local", "no_origin"):
            radar.change("target",item)
            panel.page=0
        else:
            panel.radar_detail,panel.page=item,2
    elif command=="limit":
        limits=(5000,25000,50000)
        current=radar.config().get("limit",25000)
        radar.change("limit",{"value":limits[(limits.index(current)+1)%len(limits)]})
        return
    elif command=="zoom":
        idx=RANGES.index(radar.config().get("range",1000))
        value=RANGES[max(0,min(len(RANGES)-1,idx+args[0]))]
        if value != RANGES[idx]:radar.change("range",{"value":value})
        return
    else:
        radar.change(command,args[0] if args else {})
        panel.page=0
    panel.focus=0
