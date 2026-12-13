"""The sampled ODYSSEY terrain shared by flight physics and the GPU mesh."""
from array import array
from functools import lru_cache
from math import cos, exp, floor, hypot, sin

SIDE = 129
STEP_M = 5
HALF_M = (SIDE//2)*STEP_M
CRATERS = ((-37, -26, 14, 4), (27, -44, 17, 5), (68, -78, 25, 8),
           (-69, -115, 33, 12), (-16, -121, 24, 7), (109, -156, 39, 13),
           (-154, -211, 45, 13), (16, -237, 48, 17), (-103, 45, 29, 10),
           (39, 36, 19, 5), (182, -39, 42, 14))


def sample(x, z):
    ridge = 11*sin(x*.018+z*.009) + 9*cos(z*.041-x*.018)
    ridge += 4*sin(x*.071+z*.042) + 1.8*cos(x*.19-z*.12)
    for cx,cz,radius,depth in CRATERS:
        d = hypot(x-cx,z-cz)/radius
        if d<1.8:
            floor_depth = -depth * max(0,1-d*d)**1.45
            ridge += floor_depth + depth*.40*exp(-((d-.94)/.23)**2)
    ramp = min(1,max(0,(hypot(x,z)-16)/37))
    return ridge*ramp*ramp*(3-2*ramp)


@lru_cache(maxsize=1)
def grid():
    return tuple(sample(x,z) for z in range(-HALF_M,HALF_M+1,STEP_M)
                 for x in range(-HALF_M,HALF_M+1,STEP_M))


def pack():
    return array("f",grid()).tobytes()


def height(x):
    """Interpolated elevation beneath the flight plane z=0, in metres."""
    col = min(SIDE-1.,max(0.,(x+HALF_M)/STEP_M))
    i = min(floor(col),SIDE-2)
    row = (SIDE//2)*SIDE
    a,b = grid()[row+i:row+i+2]
    return a+(b-a)*(col-i)


def slope(x):
    return (height(x+.5)-height(x-.5))
