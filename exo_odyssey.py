"""Educational lunar landing model and handheld display."""
from dataclasses import dataclass
from math import atan, cos, degrees, radians, sin
from time import monotonic

from exo_render.lunar_terrain import height, slope

STEP = .02
GRAVITY = 1.62
DRY_MASS = 1050
THRUST = 6500
EXHAUST = 2900


@dataclass(frozen=True)
class Preset:
    name: str
    x: float
    altitude: float
    vx: float
    vy: float
    fuel: float
    zone: float


PRESETS = (
    Preset("Training", 0, 36, 0, -2, 55, 24),
    Preset("Standard", -34, 94, 4, -7, 66, 17),
    Preset("Emergency", 48, 132, -8, -13, 38, 12),
)


class Descent:
    def __init__(self, difficulty=0):
        self.difficulty = difficulty
        self.restart()

    def restart(self):
        self.preset = PRESETS[self.difficulty]
        p = self.preset
        self.x, self.altitude = p.x,p.altitude+height(p.x)
        self.vx,self.vy,self.fuel = p.vx,p.vy,p.fuel
        self.cockpit = False
        self.failure = ""
        self.angle = 0
        self.throttle = 0
        self.steps = 0
        self.status = "READY"
        self.accum = 0.
        self.clock = None
        self.next_draw = 0.

    @property
    def seconds(self):
        return self.steps*STEP

    @property
    def clearance(self):
        return max(0.,self.altitude-height(self.x))

    def flight_view(self):
        return (self.x, self.altitude, self.vx, self.angle,
                self.throttle/100 if self.fuel and self.status=="DESCENT" else 0.,
                self.preset.zone, int(self.cockpit))

    def toggle(self):
        if self.status in ("LANDED","CRASH"):
            return
        self.status = "PAUSED" if self.status=="DESCENT" else "DESCENT"
        self.clock = None
        self.accum = 0.

    def steer(self, step):
        self.angle = min(50,max(-50,self.angle+step*5))

    def power(self, step):
        self.throttle = min(100,max(0,self.throttle+step*5))

    def step(self):
        if self.status!="DESCENT":
            return
        requested = THRUST*self.throttle/100
        used = min(self.fuel,requested/EXHAUST*STEP)
        force = used*EXHAUST/STEP
        mass = DRY_MASS+self.fuel-used/2
        self.fuel -= used
        a = radians(self.angle)
        ax = force*sin(a)/mass
        ay = force*cos(a)/mass-GRAVITY
        # Detect contact against the same height samples used by the GPU.
        def position(dt):
            return (self.x+self.vx*dt+ax*dt**2/2,
                    self.altitude+self.vy*dt+ay*dt**2/2)

        dt = STEP
        x,y = position(dt)
        contact = y<=height(x)
        if contact:
            low,high = 0.,STEP
            for _ in range(10):
                middle = (low+high)/2
                mx,my = position(middle)
                if my>height(mx):
                    low = middle
                else:
                    high = middle
            dt = high
            x,y = position(dt)
        self.x,self.altitude = x,height(x) if contact else y
        self.vx += ax*dt
        self.vy += ay*dt
        self.steps += 1
        if abs(self.x)>303:
            self.status,self.failure = "CRASH","Outside flight area"
        elif contact:
            grade = slope(self.x)
            normal_speed = (self.vy-grade*self.vx)/(1+grade*grade)**.5
            attitude = abs(self.angle+degrees(atan(grade)))
            if abs(self.x)>self.preset.zone/2:
                self.failure = "Outside marked landing zone"
            elif abs(grade)>.21 or attitude>12:
                self.failure = "Unsafe landing attitude or slope"
            elif abs(normal_speed)>2.5 or abs(self.vx)>2:
                self.failure = "Excess touchdown speed"
            self.status = "CRASH" if self.failure else "LANDED"

    def update(self, now):
        if self.status!="DESCENT":
            return False
        if self.clock is None:
            self.clock = now
            return True
        self.accum += min(.20,max(0.,now-self.clock))
        self.clock = now
        while self.accum>=STEP and self.status=="DESCENT":
            self.step()
            self.accum -= STEP
        if self.status!="DESCENT" or now>=self.next_draw:
            self.next_draw = now+.26
            return True
        return False

    def score(self):
        if self.status!="LANDED":
            return 0
        fuel = self.fuel/self.preset.fuel
        precision = 1-abs(self.x)/(self.preset.zone/2)
        speed = 1-abs(self.vy)/2.5
        return round(400 + 200*(fuel+precision+speed))


def viewport(panel):
    return (getattr(panel, "atlas_gpu_active",False) and not panel.page and
            panel.descent.status in ("DESCENT","PAUSED") and
            not (panel.modal or panel.editor or panel.overlay))


def render(panel, display, back, line, button, accent, muted):
    sim = panel.descent
    back("ODYSSEY",action=("Menu","descent_menu"))
    if panel.page==1:
        label = "Resume" if sim.status=="PAUSED" else "Start Descent"
        button(8,33,148,36,label,"descent_toggle")
        button(164,33,148,36,"Retry","descent_retry")
        for i,preset in enumerate(PRESETS):
            button(8+i*103,79,98,40,("* " if i==sim.difficulty else "")+preset.name,("descent_preset",i))
        button(8,130,304,36,"Return to Home","home")
        line(185,"Safe: pad, <=2.5 m/s down, <=2 lateral", "small", muted)
        line(205,"Keep lander within 12 deg of vertical", "small", muted)
        return
    if sim.status=="READY":
        line(39,"LUNAR DESCENT", "large", accent)
        line(73,"Joystick left / right   Tilt thrust")
        line(94,"Encoder rotation       Change throttle")
        line(115,"Joystick press         Pause or resume")
        line(136,"Joy up: Cockpit  Down: Chase  Dial: Menu")
        line(157,"Hold joystick          Return Home")
        line(175,"Training: 25% descent, raise thrust to brake", "small", muted)
        button(8,195,148,36,"Start","descent_toggle",prominent=True)
        button(164,195,148,36,"Difficulty","descent_menu")
        return
    if sim.status in ("LANDED","CRASH"):
        line(39,"TOUCHDOWN" if sim.status=="LANDED" else "LANDER LOST", "large",accent)
        line(78,f"Vertical {sim.vy:+.1f} m/s   Lateral {sim.vx:+.1f} m/s")
        line(100,f"Pad error {abs(sim.x):.1f} m   Tilt {sim.angle:+d} deg")
        line(122,f"Fuel {sim.fuel:.1f} kg   Time {sim.seconds:.1f} s")
        line(146,f"Score {sim.score()} / 1000", "med", accent)
        line(170,sim.failure or "Base 400 + fuel, accuracy, softness", "small", muted)
        button(8,194,148,38,"Retry","descent_retry",prominent=True)
        button(164,194,148,38,"Home","home")
        return

    if viewport(panel):
        display.draw_rect(0,26,320,159,(5,8,14))
        fuel = 100*sim.fuel/sim.preset.fuel
        line(187,f"AGL {sim.clearance:5.1f}m    V {sim.vy:+5.1f}   H {sim.vx:+5.1f} m/s","small",accent)
        line(199,f"FUEL {fuel:3.0f}%   THR {sim.throttle:3d}%   T+{sim.seconds:5.1f}s   {sim.angle:+d}deg","small")
        x = 282
        display.draw_line(x-17,220,x+17,220,muted)
        a = radians(sim.angle)
        dx,dy = round(14*cos(a)), round(14*sin(a))
        display.draw_line(x-dx,220+dy,x+dx,220-dy,accent)
        display.draw_rect(x-1,219,3,3,accent)
        pad = "PAD CENTER" if abs(sim.x)<1 else f"PAD {'L' if sim.x>0 else 'R'} {abs(sim.x):.0f}m"
        warning = ("PAUSED" if sim.status=="PAUSED" else "FUEL LOW" if fuel<15 else
                   "BRAKE" if sim.clearance<24 and sim.vy<-2.5 else pad)
        line(220,warning,"small",(255,174,79),8,102)
        button(133,212,108,24,"Cockpit" if sim.cockpit else "Chase", "descent_camera")
        return

    sky, ground, amber = (9,13,24),(39,46,60),(255,174,79)
    display.draw_rect(6,31,308,130,sky)
    for x,y in ((22,47),(73,76),(106,52),(143,69),(205,43),(279,83),(303,56)):
        display.draw_rect(x,y,2,2,muted)
    display.draw_rect(6,136,308,25,ground)
    for x in (20,44,235,267):
        display.draw_line(x,148,x+12,144,muted)
    pad = max(24,round(sim.preset.zone*2))
    display.draw_rect(160-pad//2,135,pad,4,accent)
    display.draw_rect(157,142,6,3,accent)
    x = 160+round(max(-134,min(134,sim.x*2)))
    y = 126-round(min(74,sim.clearance*.56))
    a = radians(sim.angle)
    def point(dx,dy):
        return x+round(dx*cos(a)-dy*sin(a)),y+round(dx*sin(a)+dy*cos(a))
    hull = [point(*pt) for pt in ((-8,4),(-6,-5),(0,-10),(6,-5),(8,4))]
    for start,end in zip(hull,hull[1:]+hull[:1]):
        display.draw_line(*start,*end,accent)
    for side in (-1,1):
        display.draw_line(*point(side*6,3),*point(side*12,8),accent)
        display.draw_line(*point(side*9,8),*point(side*14,8),accent)
    if sim.throttle and sim.fuel and sim.status=="DESCENT":
        for dx in (-4,0,4):
            display.draw_line(*point(dx,4),*point(0,6+sim.throttle//12),amber)
    line(34,f"ALT {sim.clearance:5.1f} m          T+ {sim.seconds:5.1f} s","small",accent,12)
    line(165,f"VERT {sim.vy:+5.1f} m/s      LAT {sim.vx:+5.1f} m/s", "small")
    fuel = 100*sim.fuel/sim.preset.fuel
    line(179,f"FUEL {fuel:3.0f}%   THR {sim.throttle:3d}%    TILT {sim.angle:+3d}", "small")
    warning = ("PAUSED" if sim.status=="PAUSED" else "FUEL LOW" if fuel<15 else
               "BRAKE" if sim.clearance<20 and sim.vy<-2.5 else
               f"PAD {sim.x:+.0f} m")
    line(194,warning,"small",amber)
    for i,(label,cmd) in enumerate((
            ("Tilt -",("descent_steer",-1)), ("Tilt +",("descent_steer",1)),
            ("Thr -",("descent_power",-1)), ("Thr +",("descent_power",1)))):
        button(6+i*78,209,73,26,label,cmd)
