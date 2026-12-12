"""
SURVIVE-X: EXO — Lunar Amber Theme & UI Styling
Approved deep-space obsidian and Lunar Amber/Gold palette
with rounded glassmorphic cards and vector icons for 320x240 TFT.
"""

from enum import Enum, auto
from typing import Optional, Tuple

# ==============================================================================
# Palette Constants (Stage 02 — SURVIVE-X: EXO LUNAR AMBER)
# ==============================================================================

BLACK = (0, 0, 0)                  # Pure black (preserved for canvas assertions)
DEEP_SPACE = (8, 9, 13)            # #08090D Deep-space background
MIDNIGHT = (8, 9, 13)              # #08090D Primary dark canvas alias
BG = (8, 9, 13)                    # #08090D Primary background
SURFACE = (24, 21, 18)             # #181512 Subtle obsidian card fill
PANEL = (37, 33, 28)               # #25211C Approved panel color
PANEL_ALT = (52, 45, 37)           # #342D25 Elevated / pressed panel
EDGE = (74, 62, 48)                # #4A3E30 Warm bronze card border / divider
BORDER = (255, 181, 71)            # #FFB547 Primary Amber active border
PURPLE = (180, 122, 44)            # #B47A2C Warm bronze-amber structural accent
PURPLE_DARK = (37, 33, 28)         # #25211C Dark panel alias
HEADER_BG = (12, 13, 18)           # #0C0D12 Top status bar background
FOOTER_BG = (10, 11, 16)           # #0A0B10 Bottom action bar background
DIVIDER = (74, 62, 48)             # #4A3E30 Header/footer divider line

TEXT_WHITE = (245, 242, 234)       # #F5F2EA Main text
MUTED = (166, 156, 140)            # #A69C8C Muted text
TEXT_MUTED = (166, 156, 140)       # #A69C8C Alias for app.py compatibility
TEXT_DARK = (112, 102, 88)         # #706658 Dim footnote text

PRIMARY_AMBER = (255, 181, 71)     # #FFB547 Primary amber
GOLD = (255, 216, 138)             # #FFD88A Secondary gold
NEON_LIME = (255, 181, 71)         # #FFB547 Mapped to Primary Amber for compatibility
CYAN = (255, 216, 138)              # #FFD88A Mapped to Secondary Gold for compatibility
CYAN_DIM = (74, 58, 34)            # Subtle amber-gold dim fill
PINK = (245, 139, 54)              # #F58B36 Warm highlight / warning orange
EMBER = (245, 139, 54)             # #F58B36 Warm accent alias
CREAM = (245, 242, 234)            # #F5F2EA Soft warm press highlight

GREEN = (66, 211, 146)             # #42D392 Operational green
GREEN_DIM = (20, 56, 40)           # Dark operational green badge background
AMBER = (245, 139, 54)             # #F58B36 Warning orange
AMBER_DIM = (64, 38, 18)           # Dark warning orange badge background
RED = (255, 69, 69)                # #FF4545 Critical red
RED_DIM = (68, 22, 22)             # Dark critical red badge background

SEL_BG = (58, 46, 32)              # Selected item background
SEL_BORDER = (255, 181, 71)        # Selected item highlight border


class UIState(Enum):
    NORMAL = auto()
    FOCUSED = auto()
    PRESSED = auto()
    DISABLED = auto()
    WARNING = auto()


# ==============================================================================
# Geometric Primitives & Drawing Helpers
# ==============================================================================

def capsule(display, x: int, y: int, w: int, h: int, fill: Tuple[int, int, int],
            border_color: Optional[Tuple[int, int, int]] = None):
    """Draws a smooth pill/capsule button using native rounded rectangles."""
    r = max(2, min(h // 2, 12))
    display.draw_rect(x, y, w, h, fill, border_color=border_color, border_radius=r)


def draw_card(display, x: int, y: int, w: int, h: int,
              fill: Tuple[int, int, int] = SURFACE,
              border_color: Optional[Tuple[int, int, int]] = EDGE,
              focused: bool = False,
              pressed: bool = False,
              radius: int = 8):
    """Draws a rounded Lunar Amber container card with focus/press states."""
    color = PANEL_ALT if pressed else (PANEL if focused else fill)
    b_color = PRIMARY_AMBER if pressed else (GOLD if focused else border_color)
    display.draw_rect(x, y, w, h, color, border_color=b_color, border_radius=radius)


def draw_badge(display, x: int, y: int, text: str,
               bg_color: Tuple[int, int, int],
               text_color: Tuple[int, int, int] = TEXT_WHITE,
               size: str = 'small'):
    """Draws a compact pill status badge with centered text."""
    tw = display.measure_text(text, size)
    bw = tw + 10
    bh = 13 if size == 'small' else 16
    display.draw_rect(x, y, bw, bh, bg_color, border_radius=min(bh // 2, 6))
    display.draw_text(x + 5, y + 2, text, size=size, color=text_color)
    return bw


def draw_icon(display, icon: str, cx: int, cy: int, color: Tuple[int, int, int],
              bg_color: Tuple[int, int, int] = SURFACE, large: bool = False):
    """Draws crisp Lunar Amber vector icons (~16px default, ~24px when large=True)."""
    if large:
        if icon == 'mission_ai':
            # Mission checklist / command badge with status bar
            display.draw_rect(cx - 11, cy - 11, 22, 22, color, border_radius=6)
            display.draw_rect(cx - 8, cy - 8, 16, 16, bg_color, border_radius=4)
            display.draw_rect(cx - 5, cy - 5, 4, 4, PRIMARY_AMBER, border_radius=1)
            display.draw_line(cx + 1, cy - 3, cx + 6, cy - 3, GOLD)
            display.draw_rect(cx - 5, cy + 1, 4, 4, GREEN, border_radius=1)
            display.draw_line(cx + 1, cy + 3, cx + 6, cy + 3, TEXT_WHITE)
        elif icon == 'ai':
            # Knowledge AI chat bubble + dual amber/gold neural nodes
            display.draw_rect(cx - 12, cy - 10, 24, 17, color, border_radius=6)
            display.draw_rect(cx - 9, cy - 7, 18, 11, bg_color, border_radius=4)
            display.draw_line(cx - 7, cy + 6, cx - 3, cy + 11, color)
            display.draw_line(cx - 3, cy + 11, cx - 1, cy + 6, color)
            display.draw_rect(cx - 5, cy - 3, 3, 3, PRIMARY_AMBER, border_radius=1)
            display.draw_rect(cx + 2, cy - 3, 3, 3, GOLD, border_radius=1)
        elif icon == 'nav':
            # Crisp lunar/earth navigation chevron arrow
            display.draw_line(cx, cy - 12, cx + 10, cy + 10, color)
            display.draw_line(cx, cy - 12, cx - 10, cy + 10, color)
            display.draw_line(cx - 1, cy - 10, cx + 9, cy + 10, color)
            display.draw_line(cx + 1, cy - 10, cx - 9, cy + 10, color)
            display.draw_line(cx - 10, cy + 10, cx, cy + 4, color)
            display.draw_line(cx + 10, cy + 10, cx, cy + 4, color)
            display.draw_line(cx, cy - 7, cx, cy + 2, PRIMARY_AMBER)
        elif icon == 'resources':
            # Life-support gauge bars (O2 / H2O / Power)
            display.draw_rect(cx - 11, cy - 10, 22, 20, color, border_radius=5)
            display.draw_rect(cx - 8, cy - 7, 16, 14, bg_color, border_radius=3)
            display.draw_rect(cx - 6, cy - 2, 3, 7, GREEN, border_radius=1)
            display.draw_rect(cx - 1, cy - 5, 3, 10, PRIMARY_AMBER, border_radius=1)
            display.draw_rect(cx + 4, cy, 3, 5, AMBER, border_radius=1)
        elif icon == 'echo':
            # Radio / Echo Link signal arcs + center transceiver node
            display.draw_rect(cx - 3, cy + 3, 6, 6, PRIMARY_AMBER, border_radius=3)
            display.draw_line(cx - 6, cy + 1, cx, cy - 4, color)
            display.draw_line(cx, cy - 4, cx + 6, cy + 1, color)
            display.draw_line(cx - 10, cy - 2, cx, cy - 9, GOLD)
            display.draw_line(cx, cy - 9, cx + 10, cy - 2, GOLD)
            display.draw_line(cx, cy + 6, cx, cy + 11, color)
        elif icon == 'compass':
            # Large compass dial with two-tone needle
            display.draw_rect(cx - 11, cy - 11, 22, 22, color, border_radius=11)
            display.draw_rect(cx - 8, cy - 8, 16, 16, bg_color, border_radius=8)
            display.draw_line(cx, cy - 7, cx - 4, cy, RED)
            display.draw_line(cx, cy - 7, cx + 4, cy, RED)
            display.draw_line(cx, cy + 7, cx - 4, cy, GOLD)
            display.draw_line(cx, cy + 7, cx + 4, cy, GOLD)
            display.draw_rect(cx - 1, cy - 1, 3, 3, TEXT_WHITE, border_radius=1)
        elif icon == 'places':
            # Map pin
            display.draw_rect(cx - 9, cy - 11, 18, 15, color, border_radius=8)
            display.draw_rect(cx - 4, cy - 7, 8, 7, bg_color, border_radius=3)
            display.draw_line(cx - 6, cy + 3, cx, cy + 12, color)
            display.draw_line(cx + 6, cy + 3, cx, cy + 12, color)
        elif icon == 'blackbox':
            # Flight / Black Box recorder module
            display.draw_rect(cx - 12, cy - 9, 24, 18, color, border_radius=5)
            display.draw_rect(cx - 9, cy - 6, 18, 12, bg_color, border_radius=3)
            display.draw_rect(cx - 6, cy - 3, 4, 4, RED, border_radius=2)
            display.draw_rect(cx + 2, cy - 3, 4, 4, GREEN, border_radius=2)
            display.draw_line(cx - 5, cy + 3, cx + 5, cy + 3, color)
        elif icon == 'system':
            # Hardware core processor badge
            display.draw_rect(cx - 8, cy - 8, 16, 16, color, border_radius=4)
            display.draw_rect(cx - 4, cy - 4, 8, 8, bg_color, border_radius=2)
            for offset in (-5, 0, 5):
                display.draw_line(cx + offset, cy - 11, cx + offset, cy - 8, GOLD)
                display.draw_line(cx + offset, cy + 8, cx + offset, cy + 11, GOLD)
                display.draw_line(cx - 11, cy + offset, cx - 8, cy + offset, GOLD)
                display.draw_line(cx + 8, cy + offset, cx + 11, cy + offset, GOLD)
        else:
            draw_icon(display, icon, cx, cy, color, bg_color=bg_color, large=False)
        return

    if icon == 'mission_ai':
        display.draw_rect(cx - 7, cy - 7, 14, 14, color, border_radius=4)
        display.draw_rect(cx - 5, cy - 5, 10, 10, bg_color, border_radius=2)
        display.draw_rect(cx - 3, cy - 3, 3, 3, PRIMARY_AMBER)
        display.draw_rect(cx - 3, cy + 1, 3, 3, GREEN)
    elif icon == 'ai':
        display.draw_rect(cx - 8, cy - 7, 16, 12, color, border_radius=4)
        display.draw_rect(cx - 6, cy - 5, 12, 8, bg_color, border_radius=2)
        display.draw_line(cx - 5, cy + 4, cx - 2, cy + 7, color)
        display.draw_line(cx - 2, cy + 7, cx - 1, cy + 4, color)
        display.draw_rect(cx - 4, cy - 2, 2, 2, PRIMARY_AMBER)
        display.draw_rect(cx + 2, cy - 2, 2, 2, GOLD)
    elif icon == 'nav':
        display.draw_line(cx, cy - 8, cx + 7, cy + 7, color)
        display.draw_line(cx, cy - 8, cx - 7, cy + 7, color)
        display.draw_line(cx - 7, cy + 7, cx, cy + 2, color)
        display.draw_line(cx + 7, cy + 7, cx, cy + 2, color)
        display.draw_line(cx, cy - 5, cx, cy + 1, PRIMARY_AMBER)
    elif icon == 'resources':
        display.draw_rect(cx - 7, cy - 7, 14, 14, color, border_radius=3)
        display.draw_rect(cx - 5, cy - 5, 10, 10, bg_color, border_radius=2)
        display.draw_rect(cx - 4, cy - 1, 2, 5, GREEN)
        display.draw_rect(cx - 1, cy - 3, 2, 7, PRIMARY_AMBER)
        display.draw_rect(cx + 2, cy, 2, 4, AMBER)
    elif icon == 'echo':
        display.draw_rect(cx - 2, cy + 2, 4, 4, PRIMARY_AMBER, border_radius=2)
        display.draw_line(cx - 5, cy, cx, cy - 4, color)
        display.draw_line(cx, cy - 4, cx + 5, cy, color)
        display.draw_line(cx - 7, cy - 3, cx, cy - 8, GOLD)
        display.draw_line(cx, cy - 8, cx + 7, cy - 3, GOLD)
    elif icon == 'compass':
        display.draw_rect(cx - 8, cy - 8, 16, 16, color, border_radius=8)
        display.draw_rect(cx - 6, cy - 6, 12, 12, bg_color, border_radius=6)
        display.draw_line(cx, cy - 5, cx - 3, cy, RED)
        display.draw_line(cx, cy - 5, cx + 3, cy, RED)
        display.draw_line(cx, cy + 5, cx - 3, cy, GOLD)
        display.draw_line(cx, cy + 5, cx + 3, cy, GOLD)
        display.draw_rect(cx - 1, cy - 1, 2, 2, TEXT_WHITE)
    elif icon == 'places':
        display.draw_rect(cx - 6, cy - 8, 12, 11, color, border_radius=5)
        display.draw_rect(cx - 2, cy - 5, 4, 4, bg_color, border_radius=2)
        display.draw_line(cx - 4, cy + 2, cx, cy + 8, color)
        display.draw_line(cx + 4, cy + 2, cx, cy + 8, color)
    elif icon == 'blackbox':
        display.draw_rect(cx - 8, cy - 6, 16, 12, color, border_radius=3)
        display.draw_rect(cx - 6, cy - 4, 12, 8, bg_color, border_radius=2)
        display.draw_rect(cx - 4, cy - 2, 3, 3, RED)
        display.draw_rect(cx + 1, cy - 2, 3, 3, GREEN)
        display.draw_line(cx - 4, cy + 2, cx + 4, cy + 2, color)
    elif icon == 'system':
        display.draw_rect(cx - 6, cy - 6, 12, 12, color, border_radius=3)
        display.draw_rect(cx - 3, cy - 3, 6, 6, bg_color, border_radius=2)
        for offset in (-3, 3):
            display.draw_line(cx + offset, cy - 8, cx + offset, cy - 6, GOLD)
            display.draw_line(cx + offset, cy + 6, cx + offset, cy + 8, GOLD)
            display.draw_line(cx - 8, cy + offset, cx - 6, cy + offset, GOLD)
            display.draw_line(cx + 6, cy + offset, cx + 8, cy + offset, GOLD)
    elif icon == 'settings':
        display.draw_rect(cx - 7, cy - 6, 14, 12, color, border_radius=3)
        display.draw_rect(cx - 5, cy - 4, 10, 8, bg_color, border_radius=2)
        display.draw_line(cx - 4, cy - 1, cx + 4, cy - 1, MUTED)
        display.draw_rect(cx - 1, cy - 3, 3, 5, PRIMARY_AMBER)
    elif icon == 'lock':
        display.draw_rect(cx - 5, cy - 2, 10, 8, color, border_radius=2)
        display.draw_rect(cx - 3, cy - 7, 6, 6, bg_color, border_color=color, border_radius=3)
        display.draw_rect(cx - 1, cy + 1, 2, 3, bg_color)
    elif icon == 'back':
        display.draw_line(cx + 4, cy - 5, cx - 3, cy, color)
        display.draw_line(cx - 3, cy, cx + 4, cy + 5, color)
    elif icon == 'trash':
        display.draw_line(cx - 5, cy - 4, cx + 5, cy - 4, color)
        display.draw_rect(cx - 2, cy - 6, 4, 2, color)
        display.draw_rect(cx - 4, cy - 3, 8, 8, color, border_radius=1)
        display.draw_rect(cx - 2, cy - 1, 4, 5, bg_color)
    else:
        display.draw_rect(cx - 3, cy - 3, 6, 6, color, border_radius=2)


def _measure(display, text, size='med'):
    m = None
    if hasattr(display, 'measure_text'):
        try:
            m = display.measure_text(text, size)
        except Exception:
            m = None
    if isinstance(m, (int, float)):
        return int(m)
    return int(len(str(text)) * (5.5 if size == 'small' else 9.5 if size in ('large', 'huge') else 7))


def draw_tile(display, x: int, y: int, w: int, h: int,
              title: str, subtitle: Optional[str] = None,
              icon_name: Optional[str] = None,
              focused: bool = False, pressed: bool = False,
              badge: Optional[str] = None,
              badge_color: Tuple[int, int, int] = GREEN,
              accent_color: Optional[Tuple[int, int, int]] = None):
    """
    Renders a sleek Lunar Amber app launcher card with enlarged vector icon,
    crisp title, optional compact subtitle, and soft pill geometry.
    """
    bg = PANEL_ALT if pressed else (PANEL if focused else SURFACE)
    accent = accent_color or PRIMARY_AMBER
    border = GOLD if pressed else (PRIMARY_AMBER if focused else EDGE)
    display.draw_rect(x, y, w, h, bg, border_color=border, border_radius=11)

    if focused or pressed:
        display.draw_rect(x + 16, y + 2, max(10, w - 32), 2, PRIMARY_AMBER if pressed else accent)

    icon_color = TEXT_WHITE if pressed else (PRIMARY_AMBER if focused else accent)
    cx = x + w // 2
    if icon_name:
        draw_icon(display, icon_name, cx, y + 20, icon_color, bg_color=bg, large=True)

    t_color = GOLD if focused else TEXT_WHITE
    title_size = 'med' if _measure(display, title, 'med') <= w - 8 else 'small'
    tw = _measure(display, title, title_size)
    tx = x + max(3, (w - tw) // 2)
    display.draw_text(tx, y + 38, display.fit_text(title, w - 6, title_size),
                      size=title_size, color=t_color)

    if subtitle:
        s_color = PRIMARY_AMBER if focused else MUTED
        sw = _measure(display, subtitle, 'small')
        sx = x + max(3, (w - sw) // 2)
        display.draw_text(sx, y + 53, display.fit_text(subtitle, w - 6, 'small'),
                          size='small', color=s_color)

    if badge:
        bw = _measure(display, badge, 'small') + 6
        bx = x + w - bw - 5
        display.draw_rect(bx, y + 5, bw, 11, badge_color, border_radius=4)
        btxt = DEEP_SPACE if badge_color in (PRIMARY_AMBER, GOLD, GREEN) else TEXT_WHITE
        display.draw_text(bx + 3, y + 6, badge, size='small', color=btxt)
