"""Offline ATLAS catalogue, interactive handheld camera, and vector fallback."""
from contextlib import closing
from functools import lru_cache
from math import cos, sin, radians
import sqlite3
from pathlib import Path
from exo_planets import BODIES, SITES

from exo_systems import LANDMARK_DB


@lru_cache(maxsize=1)
def catalogue():
    with closing(sqlite3.connect(LANDMARK_DB.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        return tuple(dict(row) for row in db.execute("""
            SELECT mission_name AS name, lat, lon, landing_type AS kind,
                   agency || ' / ' || coalesce(mission_date, 'undated') AS detail
            FROM landing_sites
            UNION ALL
            SELECT clean_name, lat, lon, category, printf('Diameter %.1f km', diameter_km)
            FROM lunar_features WHERE clean_name IN
                ('Tycho','Shackleton','Copernicus','Mare Imbrium','Mare Orientale',
                 'Mare Tranquillitatis','Tsiolkovskiy','Von Kármán','Plato')
            AND diameter_km IS NOT NULL LIMIT 64
        """))


def project(point, center):
    """Orthographic east, north, depth in lunar radii."""
    a = radians(point["lon"] - center["lon"])
    b, c = radians(point["lat"]), radians(center["lat"])
    z = cos(a) * cos(b)
    return sin(a)*cos(b), cos(c)*sin(b)-sin(c)*z, sin(c)*sin(b)+cos(c)*z


def choose(panel, body_id):
    body = BODIES[body_id]
    panel.atlas_body = body_id
    try:
        panel.atlas_sites = catalogue() if body_id=="moon" else SITES[body_id]
    except sqlite3.Error:
        panel.atlas_sites = ()
    panel.atlas_index = panel.atlas_list_offset = 0
    panel.atlas_zoom = .58
    first = next(iter(panel.atlas_sites), {"lat":0, "lon":0})
    panel.atlas_lat, panel.atlas_lon = first["lat"], first["lon"]
    asset = Path(__file__).parent/body.texture
    expected = 524288 if body_id=="moon" else 512*256*3
    try:
        panel.atlas_asset_ok = asset.stat().st_size==expected
    except OSError:
        panel.atlas_asset_ok = False


def zoom_level(zoom):
    return "far" if zoom<.80 else ("medium" if zoom<1.40 else "near")


def finder(panel, display, back, line, button, accent, muted):
    sites = panel.atlas_sites
    body = BODIES[getattr(panel, "atlas_body", "moon")]
    page = getattr(panel, "page", 0)

    if page == 3:
        back("Select a body")
        for index, item in enumerate(BODIES.values()):
            button(6 + index%3*105, 37 + index//3*53, 99, 46,
                   ("* " if item==body else "") + item.name, ("atlas_body",item.id))
        line(208, "Joy / Dial: Move   Select: Open", "small", muted)
        return

    if page in (4,5,6):
        if page==4:
            back(body.name + " Facts")
            reference = " at 1 bar" if body.giant else ""
            orbit = "Earth orbit" if body.id=="moon" else "Year"
            facts = (body.classification, f"Mean radius  {body.radius:,} km",
                     f"Gravity{reference}  {body.gravity:g} m/s2",
                     f"Mean temp{reference}  ~{body.temperature} C",
                     f"Rotation  {abs(body.rotation_hours):g} h" + (" retrograde" if body.rotation_hours<0 else ""),
                     f"{orbit}  {body.orbit_days:g} Earth days",
                     f"Air  {body.air}", "Approx. values | NASA fact sheet")
        elif page==5:
            back("Environment")
            accessibility = "No solid landing surface" if body.giant else "Solid surface"
            breathable = "Breathable near sea level" if body.id=="earth" else "No breathable air"
            facts = (body.name, accessibility, breathable, body.pressure, body.hazards, body.equipment)
        else:
            back("Feature Details")
            selected = sites[panel.atlas_index] if sites else None
            facts = (selected["name"], selected["kind"], selected["detail"],
                     (f"{selected['lat']:+.2f} lat, {selected['lon']:+.2f} lon"
                      if not body.giant else "Atmospheric feature"),
                     "Globe imagery only") if selected else ("Catalogue unavailable",)
        y = 37
        for fact in facts:
            for part in display.wrap_text(fact, 300, "small"):
                line(y, part, "small", accent if y==37 else None)
                y += 15
        button(8, 196, 147, 35, "ATLAS Menu", "atlas_menu")
        button(164, 196, 148, 35, "Globe", "atlas_resume")
        return

    if page == 2:
        back("ATLAS Menu")
        for i,(label,command) in enumerate((
                ("Browse Sites" if not body.giant else "Cloud Features","atlas_sites_open"), ("Choose Body","atlas_selector"),
                ("Planet Facts","atlas_facts"), ("Environment","atlas_environment"),
                ("Selected Detail","atlas_details"), ("Reset Camera","atlas_reset"),
                ("Resume Globe","atlas_resume"), ("Return to Home","home"))):
            button(8+i%2*155,33+i//2*45,148,39,label,command)
        return

    if not sites:
        back(body.name, action=("Menu","atlas_menu"))
        line(85, "Feature catalogue unavailable")
        button(8,186,148,42,"Choose Body","atlas_selector")
        return

    selected = sites[panel.atlas_index % len(sites)]
    lon = getattr(panel, "atlas_lon", selected["lon"])
    lat = getattr(panel, "atlas_lat", selected["lat"])
    zoom = getattr(panel, "atlas_zoom", 0.58)

    if page == 1:
        back("Cloud Features" if body.giant else body.name + " Sites")
        offset = getattr(panel, "atlas_list_offset", 0)
        visible = 4
        for row_i, idx in enumerate(range(offset, min(len(sites), offset + visible))):
            s = sites[idx]
            marker = "* " if idx == panel.atlas_index else ""
            button(6, 32 + row_i * 38, 308, 34, (f"{marker}{s['name']}" if body.giant else f"{marker}{s['name']} ({s['lat']:+.1f}, {s['lon']:+.1f})"), ("atlas_pick", idx))
        button(6, 192, 98, 36, "Prev", ("atlas_page", -visible))
        button(111, 192, 98, 36, "Next", ("atlas_page", visible))
        button(216, 192, 98, 36, "Globe", "atlas_resume")
        return

    # Page 0: Primary Interactive Lunar Exploration View
    gpu_active = bool(getattr(panel, "atlas_gpu_active", False) and getattr(panel,"atlas_asset_ok",True))
    back(f"ATLAS / {body.name}", action=("Menu", "atlas_menu"))
    level = zoom_level(zoom)
    if level=="far":
        summary=f"{body.classification} | Radius {body.radius:,} km"
    elif level=="medium" and not body.giant:
        summary=f"{selected['name']} | {selected['lat']:+.1f} lat {selected['lon']:+.1f} lon"
    else:
        summary=f"{selected['name']} | {selected['kind']}   Menu: Detail"

    if gpu_active:
        # Exclusive GPU viewport y=26..185 (SPI3 composites Moon directly here).
        display.draw_rect(0, 26, 320, 159, (8, 9, 13))
        line(188, summary, "small", accent, 6, 308)
        line(206, f"Cam {lat:+.1f}, {lon:+.1f}E  Z{zoom:.2f}x", "small", muted, 6, 308)
        line(221, "Joy: Rotate  Dial: Zoom  Hold Joy: Home", "small", muted, 6, 308)
        return

    # Vector fallback when SPI3 is unavailable or recovering.
    center = {"lat": lat, "lon": lon}
    radius = max(24, min(68, round(54 * (zoom / 0.58))))
    cx, cy = 67, 102
    display.draw_circle(cx, cy, radius, muted)
    for site in sites:
        east, north, depth = project(site, center)
        if depth > 0 and not body.giant:
            px = cx + round((radius - 2) * east)
            py = cy - round((radius - 2) * north)
            if 4 <= px < 130 and 30 <= py < 176:
                display.draw_rect(px - 1, py - 1, 3, 3, accent if site is selected else muted)
    display.draw_line(cx - 7, cy, cx + 7, cy, accent)
    display.draw_line(cx, cy - 7, cx, cy + 7, accent)
    line(34, f"SITE {panel.atlas_index+1:02}/{len(sites):02}", "small", accent, 138, 176)
    line(52, selected["name"], "med", None, 138, 176)
    line(76, body.classification if level=="far" else selected["kind"], "small", muted, 138, 176)
    line(94, f"Cam {lat:+.1f}, {lon:+.1f}E", "small", None, 138, 176)
    line(112, f"Zoom {zoom:.2f}x (Vector)", "small", muted, 138, 176)
    if level=="near":
        line(129, "Menu > Selected Detail", "small", accent, 138, 176)
    line(144, "Joy: Rotate  Dial: Zoom", "small", muted, 138, 176)
    line(154, "D2: Menu   Hold Joy: Home", "small", muted, 138, 176)
    button(8, 186, 98, 42, "Sites", "atlas_sites_open")
    button(111, 186, 98, 42, "Menu", "atlas_menu")
    button(214, 186, 98, 42, "Next", ("atlas_step", 1))
