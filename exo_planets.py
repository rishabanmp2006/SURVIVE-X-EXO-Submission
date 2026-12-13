"""Local ATLAS fact cards. Numbers are representative, not mission limits."""
from dataclasses import dataclass

NASA = "https://nssdc.gsfc.nasa.gov/planetary/factsheet/"
USGS = "https://planetarynames.wr.usgs.gov/"
MAPS = "https://www.solarsystemscope.com/textures/"


@dataclass(frozen=True)
class Body:
    id: str
    name: str
    classification: str
    radius: int
    gravity: float
    rotation_hours: float
    orbit_days: float
    temperature: int
    air: str
    pressure: str
    hazards: str
    equipment: str

    @property
    def texture(self):
        return "data/lunar/lroc-1024.gray" if self.id=="moon" else f"data/planets/{self.id}.rgb"

    @property
    def giant(self):
        return self.classification in ("Gas giant","Ice giant")

    @property
    def provenance(self):
        return NASA, "NASA SVS/LROC" if self.id=="moon" else MAPS


BODIES = {body.id: body for body in (
    Body("mercury","Mercury","Rocky planet",2440,3.7,1407.6,88,167,"Trace exosphere",
         "Near vacuum", "Large day/night swings. Exposed to solar radiation.",
         "Pressure suit, thermal control and radiation shelter."),
    Body("venus","Venus","Rocky planet",6052,8.9,-5832.5,224.7,464,"CO2, nitrogen",
         "About 92 bar at surface", "Extreme heat and pressure. Acid clouds above.",
         "Remote survey. A surface vehicle needs heat and pressure protection."),
    Body("earth","Earth","Rocky planet",6371,9.8,23.9,365.2,15,"Nitrogen, oxygen",
         "About 1 bar at sea level", "Weather, altitude and local extremes.",
         "Breathable near sea level. Protection depends on location."),
    Body("moon","Moon","Rocky satellite",1737,1.62,655.7,27.3,-20,"Trace exosphere",
         "Near vacuum", "Abrasive dust, temperature extremes and exposed radiation.",
         "Pressure suit, dust seals, active cooling and radiation shelter."),
    Body("mars","Mars","Rocky planet",3390,3.7,24.6,687,-65,"CO2, nitrogen, argon",
         "About 0.006 bar at surface", "Cold, dust and elevated surface radiation.",
         "Pressure suit, oxygen, heating and radiation shelter."),
    Body("jupiter","Jupiter","Gas giant",69911,23.1,9.9,4331,-110,"Hydrogen, helium",
         "Pressure rises with depth", "No solid surface. Powerful radiation belts.",
         "Orbital survey with radiation protection."),
    Body("saturn","Saturn","Gas giant",58232,9.0,10.7,10747,-140,"Hydrogen, helium",
         "Pressure rises with depth", "No solid surface. Ring particles and high winds.",
         "Orbital survey with ring avoidance."),
    Body("uranus","Uranus","Ice giant",25362,8.7,-17.2,30589,-195,"Hydrogen, helium, methane",
         "Pressure rises with depth", "No accessible solid surface. Cold and high winds.",
         "Remote survey with thermal control."),
    Body("neptune","Neptune","Ice giant",24622,11.0,16.1,59800,-200,"Hydrogen, helium, methane",
         "Pressure rises with depth", "No accessible solid surface. Extreme winds.",
         "Remote survey with thermal control."),
)}


def site(name, lat, lon, kind, detail):
    return dict(name=name,lat=lat,lon=lon,kind=kind,detail=detail)


SITES = {
    "mars": (
        site("Olympus Mons",18.65,-133.8,"Shield volcano","A vast shield volcano in Tharsis."),
        site("Valles Marineris",-14,-59,"Canyon system","A continental-scale canyon system."),
        site("Gale Crater",-5.37,137.81,"Curiosity field site","Sediments preserve evidence of ancient lakes."),
        site("Jezero Crater",18.38,77.58,"Perseverance field site","An ancient lake basin with a preserved delta."),
        site("Hellas Planitia",-42.7,70,"Impact basin","A major southern impact basin."),
    ),
    "earth": (
        site("Mount Everest",27.99,86.93,"Mountain","The highest summit above sea level."),
        site("Challenger Deep",11.37,142.59,"Mariana Trench","The deepest known region of the ocean."),
        site("Sahara",24,13,"Desert region","A representative point in the hot desert."),
        site("South Pole",-90,0,"Antarctica","Longitude is conventional at the pole."),
    ),
    "mercury": (site("Caloris Basin",30.5,162.7,"Impact basin","A major impact structure."),),
    "venus": (site("Maxwell Montes",65.2,3.3,"Mountain range","A highland feature beneath the clouds."),),
    "jupiter": (site("Great Red Spot belt",-22,0,"Cloud latitude","Storm longitude drifts. No fixed marker."),),
    "saturn": (site("North polar hexagon",78,0,"Cloud latitude","A six-sided polar jet."),),
    "uranus": (site("North polar region",80,0,"Cloud latitude","Seasonal atmospheric changes."),),
    "neptune": (site("Southern cloud belt",-30,0,"Cloud latitude","Transient storms and bright clouds."),),
}
