"""The One RFID feeder's LED display: scrolling text, built-in icons and animations (LPW-107).

ADAPTED FROM smcneece/petlibro-local (MIT, copyright (c) 2026 Shawn McNeece): `addon/app/display_matrix.py` (the
3 x 5 font, the built-in icon bitmaps captured through the vendor app, the text-to-frames scroller) and
`addon/app/animations.py` (the 26 x 7 canvas helpers, the sprites and the six presets), and the shape of the
`DISPLAY_MATRIX_SERVICE` messages from `addon/app/devices.py`. The pixel data and the message fields are theirs,
kept as they are, because they were worked out against a real One RFID that nobody here owns. What changed is the
packaging: LocalPaw's names and typing, a `Burst` for a command that is several messages, and no globals. The licence
text is in THIRD_PARTY.md.

Everything here is `reported`: nothing has run on a One RFID in this repository. Their notes: a frame is 7 ints, one per
row of a 26 by 7 display, bit 25 the leftmost pixel; text is 5 rows of a 3-pixel font and scrolls left when it is wider
than the display; frames go 20 to a message with the same `msgId` (`subNum`, `subIndex`), and the feeder does not
report what is on it, so the entities show the last thing we sent. More than 140 frames spills into the feeder's
pet-name storage, so nothing here makes more.
"""
from __future__ import annotations

import math
import time
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from . import protocol

DISPLAY_WIDTH = 26
WIDTH = 26
HEIGHT = 7
MAX_FRAMES = 140
DEFAULT_INTERVAL = 4
TEXT_INTERVAL = 2
CHUNK = 20
MAX_TEXT = 20
#: Seconds between the messages of one text, and of one animation (their text pace, and the pace of a Reddit
#: reporter's spec for animations, unverified).
TEXT_GAP = 0.15
ANIMATION_GAP = 1.0

FONT: dict[str, list[int]] = {
    ' ': [0, 0, 0, 0, 0],
    'A': [2, 5, 7, 5, 5],   #  # / # # / ### / # # / # #
    'B': [3, 5, 3, 5, 3],   # ##  / # # / ##  / # # / ##
    'C': [6, 1, 1, 1, 6],   #  ## / #   / #   / #   /  ##
    'D': [3, 5, 5, 5, 3],   # ##  / # # / # # / # # / ##
    'E': [7, 1, 3, 1, 7],   # ### / #   / ##  / #   / ###
    'F': [7, 1, 3, 1, 1],   # ### / #   / ##  / #   / #
    'G': [6, 1, 5, 5, 6],   #  ## / #   / # # / # # /  ##
    'H': [5, 5, 7, 5, 5],   # # # / # # / ### / # # / # #
    'I': [7, 2, 2, 2, 7],   # ### /  #  /  #  /  #  / ###
    'J': [4, 4, 4, 5, 2],   #   # /   # /   # / # # /  #
    'K': [5, 3, 1, 3, 5],   # # # / ##  / #   / ##  / # #
    'L': [1, 1, 1, 1, 7],   # #   / #   / #   / #   / ###
    'M': [5, 7, 5, 5, 5],   # # # / ### / # # / # # / # #
    'N': [5, 7, 7, 5, 5],   # # # / ### / ### / # # / # #
    'O': [2, 5, 5, 5, 2],   #  #  / # # / # # / # # /  #
    'P': [3, 5, 3, 1, 1],   # ##  / # # / ##  / #   / #
    'Q': [2, 5, 5, 3, 6],   #  #  / # # / # # / ##  /  ##
    'R': [3, 5, 3, 5, 5],   # ##  / # # / ##  / # # / # #
    'S': [6, 1, 2, 4, 3],   #  ## / #   /  #  /   # / ##
    'T': [7, 2, 2, 2, 2],   # ### /  #  /  #  /  #  /  #
    'U': [5, 5, 5, 5, 2],   # # # / # # / # # / # # /  #
    'V': [5, 5, 5, 2, 2],   # # # / # # / # # /  #  /  #
    'W': [5, 5, 7, 5, 5],   # # # / # # / ### / # # / # #
    'X': [5, 5, 2, 5, 5],   # # # / # # /  #  / # # / # #
    'Y': [5, 5, 2, 2, 2],   # # # / # # /  #  /  #  /  #
    'Z': [7, 4, 2, 1, 7],   # ### /   # /  #  / #   / ###
    '0': [2, 5, 5, 5, 2],   #  #  / # # / # # / # # /  #
    '1': [2, 3, 2, 2, 7],   #  #  / ##  /  #  /  #  / ###
    '2': [3, 4, 6, 1, 7],   # ##  /   # /  ## / #   / ###
    '3': [3, 4, 6, 4, 3],   # ##  /   # / ##  /   # / ##
    '4': [5, 5, 7, 4, 4],   # # # / # # / ### /   # /   #
    '5': [7, 1, 3, 4, 3],   # ### / #   / ##  /   # / ##
    '6': [2, 1, 3, 5, 2],   #  #  / #   / ##  / # # /  #
    '7': [7, 4, 2, 2, 2],   # ### /   # /  #  /  #  /  #
    '8': [2, 5, 2, 5, 2],   #  #  / # # /  #  / # # /  #
    '9': [2, 5, 6, 4, 2],   #  #  / # # /  ## /   # /  #
}


# Built-in icon bitmaps, captured through the vendor app: [0, r1..r5, ...] as the feeder expects them.
ICON_FRAMES: dict[int, list[int]] = {
    5: [0, 55296,  130048, 130048, 130048, 63488,  28672,  8192],   # Heart
    6: [0, 16384,  245760, 246016, 32256,  32256,  16896,  50688],  # Dog
    7: [0, 69632,  126976, 86016,  58368,  17408,  62464,  130048], # Cat
    8: [0, 540672, 1032192,196608, 522240, 260096, 174080, 174080], # Elk
}
#: Icon name -> built-in id. The "Petlibro Salute" has no id: it is a custom frame, sent as one.
ICON_IDS: dict[str, int] = {"Heart": 5, "Dog": 6, "Cat": 7, "Elk": 8}
SALUTE_FRAME = [0, 128 << 7, 128 << 7, 448 << 7, 480 << 7, 224 << 7, 0]
ICON_NAMES = (*ICON_IDS, "Petlibro Salute")
#: Home Assistant reads a select state of "None" as unknown, so the resting options have names of their own.
NO_ICON = "No icon"
NO_ANIMATION = "No animation"

_CHAR_WIDTH = 3   # visible pixel columns per character
_LOOP_GAP = 4     # blank columns after the last character before a scrolling text loops


def _build_strips(text: str) -> list[list[int]]:
    """Build per-row pixel lists from text.

    Each strip entry is 0 or 1.  Characters are appended left-column-first so
    column 0 (leftmost) enters the display window first (from the right edge).
    A _LOOP_GAP of extra blank columns follows the last character so the circular
    scroll has a visible pause between repetitions of the text.
    """
    strips: list[list[int]] = [[] for _ in range(5)]
    for ch in text:
        glyph = FONT.get(ch, FONT[' '])
        for r in range(5):
            row_val = glyph[r]
            for col in range(_CHAR_WIDTH):
                strips[r].append((row_val >> col) & 1)
            strips[r].append(0)  # inter-character gap
    for r in range(5):
        strips[r].extend([0] * _LOOP_GAP)  # loop gap before restart
    return strips


def text_to_frames(text: str) -> list[list[int]]:
    """Return frames for the given text string.

    Each frame is [0, r1, r2, r3, r4, r5, 0] matching DISPLAY_MATRIX_SERVICE.

    Short text (fits within DISPLAY_WIDTH): one centered static frame.
    Longer text: one full loop cycle using circular (modular) strip indexing so
    the animation loops seamlessly with no blank gap between repetitions.
    Pair scrolling frames with loopDisplay=true on the feeder.
    """
    if not text:
        return []
    text = text.upper()
    char_pixel_width = len(text) * (_CHAR_WIDTH + 1)  # text pixels only (no loop gap)
    strips = _build_strips(text)
    n = len(strips[0])  # total strip length including loop gap

    if char_pixel_width <= DISPLAY_WIDTH:
        # ── Static centered frame ─────────────────────────────────────────────
        # Build the frame as if text is fully entered and right-justified
        # (frame index = n-1), then shift left to center in the display.
        margin = (DISPLAY_WIDTH - char_pixel_width) // 2
        row_vals: list[int] = []
        for r in range(5):
            val = 0
            for col in range(char_pixel_width):
                pos = (n - _LOOP_GAP - 1) - col  # skip loop gap; start at last char column
                if 0 <= pos < n:
                    val |= strips[r][pos] << col
            row_vals.append(val << margin)
        return [[0] + row_vals + [0]]

    # ── Circular scrolling frames ─────────────────────────────────────────────
    # Circular indexing makes the loop seamless: as the last pixel of the text
    # exits the left edge, the first pixel immediately re-enters the right edge.
    frames: list[list[int]] = []
    for i in range(n):
        row_vals = []
        for r in range(5):
            val = 0
            for col in range(DISPLAY_WIDTH):
                pos = (i - col) % n  # wrap around the strip
                val |= strips[r][pos] << col
            row_vals.append(val)
        frames.append([0] + row_vals + [0])
    return frames


# ── canvas helpers ─────────────────────────────────────────────────────────

def _blank():
    return [[0] * WIDTH for _ in range(HEIGHT)]


def _blit(canvas, sprite, x, y):
    """Draw an ASCII sprite with its top-left at (x, y); clipped to the display."""
    for r, line in enumerate(sprite):
        for c, ch in enumerate(line):
            if ch == "#":
                px, py = x + c, y + r
                if 0 <= px < WIDTH and 0 <= py < HEIGHT:
                    canvas[py][px] = 1


def _erase(canvas, x, y, w, h):
    for py in range(y, y + h):
        for px in range(x, x + w):
            if 0 <= px < WIDTH and 0 <= py < HEIGHT:
                canvas[py][px] = 0


def _to_frame(canvas):
    out = []
    for row in canvas:
        v = 0
        for c, bit in enumerate(row):
            if bit:
                v |= 1 << (WIDTH - 1 - c)
        out.append(v)
    return out


# ── sprites ────────────────────────────────────────────────────────────────
# Kitten facing right, 10 wide x 6 tall. Two walk poses, a crouch and a sit.

KITTEN_WALK_A = [
    "......#.#.",
    "#.....###.",
    "#########.",
    ".########.",
    "..#.#..#.#",
    "..#.#..#.#",
]
KITTEN_WALK_B = [
    "......#.#.",
    "......###.",
    "#########.",
    "#########.",
    "...##..##.",
    "...##..##.",
]
# Pounce wind-up: body low, legs tucked away, tail wagging between two heights.
KITTEN_CROUCH_A = [
    "..........",
    "......#.#.",
    "#.....###.",
    "##########",
    ".#########",
    "..........",
]
KITTEN_CROUCH_B = [
    "#.........",
    "#.....#.#.",
    "#.....###.",
    "##########",
    ".#########",
    "..........",
]
KITTEN_SIT = [
    "..#.#.",
    "..###.",
    "..###.",
    ".####.",
    "#####.",
    "#####.",
]
KITTEN_SIT_LOOK_UP = [
    "..#.#.",
    "..###.",
    "...##.",
    ".####.",
    "#####.",
    "#####.",
]
KITTEN_SLEEP_A = [
    "..........",
    "..#.#.....",
    ".#######..",
    "#########.",
    "#########.",
]
KITTEN_SLEEP_B = [
    "..#.#.....",
    ".#######..",
    "#########.",
    "#########.",
    "..........",
]

BALL = ["##", "##"]
BIRD_UP = [".#.#.", "#####", "..#.."]
BIRD_DOWN = ["..#..", "#####", ".#.#."]
Z_SMALL = ["###", ".#.", "###"]
Z_TINY = ["##", "#."]
HEART_SMALL = [".#.#.", "#####", ".###.", "..#.."]
HEART_BIG = ["..##.##..", ".#######.", ".#######.", "..#####..", "...###...", "....#...."]
HEART_TINY = [".#.#", "####", ".##.", "..#."]
EXCLAIM = ["#", "#", "#", ".", "#"]
QUESTION = ["##.", "..#", ".#.", "...", ".#."]


# ── animations ─────────────────────────────────────────────────────────────

def _chase_ball():
    frames = []
    for t in range(0, 70):
        cv = _blank()
        walking = t < 28
        kx = -9 + int(t * 0.7) if walking else -9 + int(28 * 0.7)
        ball_x = 14 + int(min(t, 28) * 0.25)
        bounce = abs(math.sin(math.pi * t / 7.0))
        ball_y = 5 - int(round(bounce * 4))
        if t < 28:
            sprite = KITTEN_WALK_A if (t // 3) % 2 == 0 else KITTEN_WALK_B
            _blit(cv, sprite, kx, 1)
            _blit(cv, BALL, ball_x, ball_y)
        elif t < 42:
            # Crouch with a wagging tail while the ball keeps bouncing; "!" appears.
            sprite = KITTEN_CROUCH_A if (t // 2) % 2 == 0 else KITTEN_CROUCH_B
            _blit(cv, sprite, kx, 1)
            _blit(cv, BALL, ball_x, ball_y)
            if t >= 32:
                _blit(cv, EXCLAIM, kx + 8, 0)
        elif t < 50:
            # Pounce: kitten leaps forward onto the ball.
            _blit(cv, KITTEN_WALK_A, kx + (t - 41), 1)
        else:
            # Caught it: kitten sits, a heart floats up.
            _blit(cv, KITTEN_SIT, ball_x - 4, 1)
            hy = max(0, 3 - (t - 50) // 3)
            _blit(cv, HEART_TINY, ball_x - 10, hy)
        frames.append(_to_frame(cv))
    return frames


def _chase_bird():
    frames = []
    for t in range(0, 72):
        cv = _blank()
        flap = BIRD_UP if (t // 2) % 2 == 0 else BIRD_DOWN
        if t < 40:
            kx = -9 + int(t * 0.45)
            bx = 8 + int(t * 0.35)
            by = 1 + int(round(1.0 * math.sin(t / 3.0)))
            _blit(cv, KITTEN_WALK_A if (t // 3) % 2 == 0 else KITTEN_WALK_B, kx, 1)
            _blit(cv, flap, bx, by)
        elif t < 56:
            # Bird speeds off the right edge, kitten stops and watches it go.
            kx = -9 + int(40 * 0.45)
            bx = 8 + int(40 * 0.35) + (t - 40) * 2
            _blit(cv, KITTEN_SIT, kx + 2, 1)
            _blit(cv, flap, bx, max(0, 2 - (t - 40) // 4))
        else:
            # Kitten looks up at the empty sky, "?" appears, then a small shrug.
            kx = -9 + int(40 * 0.45)
            _blit(cv, KITTEN_SIT_LOOK_UP if (t // 4) % 2 == 0 else KITTEN_SIT, kx + 2, 1)
            if t >= 60:
                _blit(cv, QUESTION, kx + 9, 0)
        frames.append(_to_frame(cv))
    return frames


def _catnap():
    frames = []
    for t in range(0, 60):
        cv = _blank()
        breathe = (t // 6) % 2
        _blit(cv, KITTEN_SLEEP_A if breathe == 0 else KITTEN_SLEEP_B, 3, 2 if breathe == 0 else 1)
        # Three z's drift up and to the right, staggered, growing as they rise.
        for k in range(3):
            phase = (t + k * 8) % 24
            zy = 4 - phase // 5
            zx = 14 + phase // 3 + k
            if zy < 0 or zx > WIDTH - 1:
                continue
            _blit(cv, Z_SMALL if phase > 8 else Z_TINY, zx, zy)
        frames.append(_to_frame(cv))
    return frames


def _fish():
    frames = []
    fish_a = [
        "..##....",
        ".#####.#",
        "########",
        ".#####.#",
        "..##....",
    ]
    fish_b = [
        "..##....",
        ".#####..",
        "########",
        ".#####..",
        "..##..#.",
    ]
    for t in range(0, 60):
        cv = _blank()
        x = -9 + int(t * 0.6)
        y = 1 + int(round(0.9 * math.sin(t / 4.0)))
        spr = fish_a if (t // 3) % 2 == 0 else fish_b
        _blit(cv, [line[::-1] for line in spr], x, y)   # flipped: head on the right, tail trailing
        # A bubble rises from the fish's mouth now and then.
        for k in range(2):
            phase = (t + k * 10) % 20
            by = 5 - phase // 4
            if by >= 0 and x + 9 < WIDTH:
                _blit(cv, ["#"], x + 9 + (phase // 8), by)
        frames.append(_to_frame(cv))
    return frames


def _heartbeat():
    frames = []
    seq = [HEART_TINY, HEART_SMALL, HEART_BIG, HEART_SMALL, HEART_TINY, HEART_TINY]
    for _ in range(4):
        for spr in seq:
            for _ in range(2):
                cv = _blank()
                w = max(len(line) for line in spr)
                _blit(cv, spr, (WIDTH - w) // 2, (HEIGHT - len(spr)) // 2)
                frames.append(_to_frame(cv))
    return frames


def _display_test():
    """Border plus an X. A first check that all 7 rows and 26 columns light."""
    a = _blank()
    for c in range(WIDTH):
        a[0][c] = a[HEIGHT - 1][c] = 1
    for r in range(HEIGHT):
        a[r][0] = a[r][WIDTH - 1] = 1
    b = _blank()
    for r in range(HEIGHT):
        b[r][r * 3] = 1
        b[r][WIDTH - 1 - r * 3] = 1
    return [_to_frame(a)] * 6 + [_to_frame(b)] * 6


@lru_cache(maxsize=None)
def _preset(name: str) -> tuple[tuple[int, ...], ...]:
    return tuple(tuple(frame) for frame in _BUILDERS[name]())


_BUILDERS = {"Kitten chases a ball": _chase_ball, "Kitten watches a bird": _chase_bird, "Catnap": _catnap,
             "Fish swimming": _fish, "Heartbeat": _heartbeat, "Display test (border and X)": _display_test}
#: The animation names a select offers (after `NO_ANIMATION`).
ANIMATION_NAMES = tuple(_BUILDERS)


def animation_frames(name: str) -> list[list[int]]:
    """The frames of a preset by name; KeyError for one that is not."""
    return [list(frame) for frame in _preset(name)]


def validate_frames(frames: Any) -> bool:
    """Frames must be 1..MAX_FRAMES lists of exactly 7 ints in 0..2^26-1."""
    if not isinstance(frames, list) or not 1 <= len(frames) <= MAX_FRAMES:
        return False
    return all(isinstance(f, list) and len(f) == HEIGHT
               and all(isinstance(v, int) and not isinstance(v, bool) and 0 <= v < (1 << WIDTH) for v in f)
               for f in frames)


@dataclass(frozen=True)
class Burst:
    """A command that is several messages (a long text or an animation goes 20 frames at a time): the bodies, and the
    seconds to wait between them."""
    bodies: tuple[bytes, ...]
    gap: float


def _messages(frames: list[list[int]], msg_id: str, *, icon_id: int = 0, interval: int, loop: bool,
              gap: float) -> Burst:
    n = len(frames)
    chunks = [frames[i:i + CHUNK] for i in range(0, n, CHUNK)]
    ts = int(time.time() * 1000)
    bodies = []
    for index, chunk in enumerate(chunks):
        fields: dict[str, Any] = {"screenDisplayMatrix": chunk, "screenDisplayNumber": n, "screenDisplayId": icon_id,
                                  "screenDisplayInterval": interval, "displayScene": "USER_CUSTOM",
                                  "subNum": len(chunks), "subIndex": index}
        if loop:
            fields["loopDisplay"] = True
        bodies.append(protocol.message("DISPLAY_MATRIX_SERVICE", msg_id=msg_id, ts=ts, **fields))
    return Burst(tuple(bodies), gap)


def show_text(text: str, msg_id: str) -> Burst:
    """Scrolling (or, when it fits, centred and still) text. Cut to `MAX_TEXT` characters and, if that still makes more
    than `MAX_FRAMES` frames, shorter."""
    text = text.upper()[:MAX_TEXT]
    frames = text_to_frames(text)
    while len(frames) > MAX_FRAMES and len(text) > 1:
        text = text[:-1]
        frames = text_to_frames(text)
    if not frames:
        raise protocol.Refused("there is no text to show")
    return _messages(frames, msg_id, interval=TEXT_INTERVAL, loop=len(frames) > 1, gap=TEXT_GAP)


def show_icon(name: str, msg_id: str) -> Burst:
    """A built-in icon (by id, with its bitmap) or the custom Salute frame (id 0, not looped)."""
    if name == "Petlibro Salute":
        return _messages([SALUTE_FRAME], msg_id, interval=TEXT_INTERVAL, loop=False, gap=0)
    icon_id = ICON_IDS.get(name)
    if icon_id is None:
        raise protocol.Refused(f"unknown icon {name!r}")
    return _messages([ICON_FRAMES[icon_id]], msg_id, icon_id=icon_id, interval=TEXT_INTERVAL, loop=True, gap=0)


def icon_frame(rows: list[int]) -> list[int]:
    """A saved icon's five rows of a 12-column grid as the display's frame (theirs: `[0] + [r << 7 ...] + [0]`)."""
    return [0] + [r << 7 for r in rows] + [0]


def show_custom_icon(rows: list[int], msg_id: str) -> Burst:
    """A saved icon: one frame, id 0, not looped (as the Salute is)."""
    return _messages([icon_frame(rows)], msg_id, interval=TEXT_INTERVAL, loop=False, gap=0)


def show_frames(frames: list[list[int]], interval: int, msg_id: str) -> Burst:
    """A saved animation: its own frames at its own speed, looped."""
    if not validate_frames(frames):
        raise protocol.Refused("those frames are not a valid animation")
    return _messages(frames, msg_id, interval=max(1, min(10, interval)), loop=True, gap=ANIMATION_GAP)


def show_animation(name: str, msg_id: str) -> Burst:
    """One of the presets, looped, at the speed it was drawn for."""
    if name not in _BUILDERS:
        raise protocol.Refused(f"unknown animation {name!r}")
    return _messages(animation_frames(name), msg_id, interval=DEFAULT_INTERVAL, loop=True, gap=ANIMATION_GAP)
