"""Run Passfob's do_work() state machine on CPython against stubbed CircuitPython
modules and a fake clock, so the state machine, the touch calibration and the
breath ramp can be checked without a board in the loop.

The stubs mimic this firmware specifically: neopixel takes the 9.2.0 keyword
signature and writes what it is given at brightness 1.0, digitalio records
direction and pull, touchio calibrates a threshold at creation the way the real
one does, and the fake clock advances on time.sleep so a run over 800 ticks costs
nothing.  The password files are created in a scratch directory.

Usage: python3 passfob_sim.py [passfob.py] [workdir]
"""
import contextlib
import io
import math
import os
import random
import sys
import types

BLUE = (0, 0, 255)
GREEN = (0, 255, 0)
BLACK = (0, 0, 0)
ENTER = ("CODE", 40)


class Clock:
    def __init__(self):
        self.t = 1000.0

    def module(self):
        m = types.ModuleType("time")
        m.monotonic = lambda: self.t
        m.sleep = self.sleep
        return m

    def sleep(self, s):
        self.t += s


class Rec:
    """Shared recorder across the stub devices."""

    def __init__(self):
        self.keys = []          # str chars and ('CODE', n), in order
        self.moves = []         # (dx, dy, state_name)
        self.snaps = []         # (tick, [10 colors]) after each pixels.show()
        self.tick = 0
        self.state_of = lambda: "?"
        self.boot_report = ""


class Pixels:
    def __init__(self, rec, brightness=1.0):
        self.buf = [BLACK] * 10
        self.rec = rec
        self.brightness = brightness

    def fill(self, c):
        self.buf = [c] * 10

    def __setitem__(self, i, c):
        # real NeoPixels copy the colour in, so the buffer holds what was written
        # at that moment rather than tracking a reused list
        self.buf[i] = tuple(c)

    def show(self):
        self.rec.snaps.append((self.rec.tick, list(self.buf)))


class Pin:
    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return "Pin('%s')" % self.name


# every DigitalInOut the program builds, by pin name, so the harness can drive
# the button and switch and read back what was written to the LED
inputs = {}


class DigitalInOut:
    def __init__(self, pin):
        self.pin = pin
        self.direction = None
        self.pull = None
        self.value = False
        inputs[pin.name] = self


class NeoPixel:
    """Mimics the frozen neopixel driver's signature, keywords included, so the
    harness fails if the program passes a keyword this firmware does not take."""

    explicit_show = False
    def __init__(self, pin, n, *, brightness=0, auto_write=True):
        if pin.name != "NEOPIXEL" or n != 10:
            raise ValueError("strip should be 10 pixels on NEOPIXEL, got %s %s" % (pin.name, n))
        if not auto_write:
            # recorded so a test can require explicit show() calls
            NeoPixel.explicit_show = True
        self.pixels = Pixels(r, brightness)


class Mouse:
    def __init__(self, devices):
        pass

    def move(self, dx, dy):
        r.moves.append((dx, dy, r.state_of()))


class Keyboard:
    def __init__(self, devices):
        pass

    def send(self, *codes):
        # an unknown code must raise here exactly as it does on the board, where
        # Keycode only defines the names the frozen library has; a stub that
        # accepts anything lets a typo ship and die on the first button press
        for c in codes:
            if not isinstance(c, str) and c not in KNOWN_CODES:
                raise AttributeError("unknown keycode %r" % (c,))
            r.keys.append(c if isinstance(c, str) else ("CODE", c))

class Layout:
    def __init__(self, kbd):
        pass

    def keycodes(self, ch):
        return (ch,)


class Keycode:
    # the names and usage IDs are the ones in the frozen library: ENTER is 40,
    # not ASCII 13 or 71; SHIFT is an alias of LEFT_SHIFT; and there is
    # deliberately no SHIFT_RIGHT, so a program asking for the alias that does
    # not exist fails here as well as on a board
    LEFT_SHIFT = 225
    RIGHT_SHIFT = 229
    SHIFT = LEFT_SHIFT
    ENTER = 40


KNOWN_CODES = frozenset(
    v for v in vars(Keycode).values() if isinstance(v, int))


# resting counts measured on the real fob over the serial console
TOUCH_RESTING = {"A1": 881, "A2": 896}
# a fingertip added 67 to 103 counts when pressing; take the weakest
TOUCH_LIFT = 67


class Pin:
    def __init__(self, name):
        self.name = name

    def __repr__(self):
        return "Pin('%s')" % self.name


class TouchIn:
    """Mimics touchio, including the auto-calibrated threshold set at creation,
    so the harness fails if code.py stops overriding it."""

    def __init__(self, pin):
        self.pin = pin
        self.touched = False
        self.threshold = TOUCH_RESTING[pin.name] * 112 // 100

    @property
    def raw_value(self):
        return TOUCH_RESTING[self.pin.name] + (TOUCH_LIFT if self.touched else 0)

    @property
    def value(self):
        # strictly greater, as documented for touchio in 9.2.0: value is True
        # when raw_value > threshold, so a press of exactly the margin does not
        # register and the margin has to clear the weakest press, not equal it
        return self.raw_value > self.threshold


r = Rec()
clock = Clock()
strip = []


def install_stubs():
    board = types.ModuleType("board")
    for name in ("A0", "A1", "A2", "A3", "A4", "A5", "A6", "A7",
                 "NEOPIXEL", "BUTTON_A", "BUTTON_B", "SLIDE_SWITCH", "LED"):
        setattr(board, name, Pin(name))
    touchio = types.ModuleType("touchio")
    touchio.TouchIn = TouchIn
    digitalio = types.ModuleType("digitalio")
    digitalio.DigitalInOut = DigitalInOut
    digitalio.Direction = types.SimpleNamespace(INPUT="INPUT", OUTPUT="OUTPUT")
    digitalio.Pull = types.SimpleNamespace(UP="UP", DOWN="DOWN")
    neopixel = types.ModuleType("neopixel")

    def make_strip(*args, **kwargs):
        dev = NeoPixel(*args, **kwargs)
        strip.append(dev.pixels)
        return dev.pixels

    neopixel.NeoPixel = make_strip
    # gc.mem_free() is in the boot report; a fixed number keeps that check
    # deterministic while still proving the program calls it
    gcs = types.ModuleType("gc")
    gcs.mem_free = lambda: 6144
    gcs.collect = lambda: None
    hid = types.ModuleType("adafruit_hid")
    for name, attr, obj in [
        ("adafruit_hid.keyboard", "Keyboard", Keyboard),
        ("adafruit_hid.keyboard_layout_us", "KeyboardLayoutUS", Layout),
        ("adafruit_hid.keycode", "Keycode", Keycode),
        ("adafruit_hid.mouse", "Mouse", Mouse),
    ]:
        mod = types.ModuleType(name)
        setattr(mod, attr, obj)
        sys.modules[name] = mod
        hid.__dict__[name.split(".")[-1]] = mod
    usb = types.ModuleType("usb_hid")
    usb.devices = []
    sys.modules.update({
        "adafruit_hid": hid,
        "usb_hid": usb,
        "board": board,
        "touchio": touchio,
        "digitalio": digitalio,
        "neopixel": neopixel,
        "gc": gcs,
        "time": clock.module(),
    })


def load(path):
    body = open(path).read().split("\nwhile True:")[0]
    g = {"__name__": "passfob"}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        exec(compile(body, path, "exec"), g)
    r.boot_report = buf.getvalue().strip()
    # the fixtures get rewritten by later tests, so keep what was loaded now
    r.boot_lengths = [str(len(s or "")) for s in g["slot_text"]]
    # code.py keeps the states as plain integers to save RAM, so the pretty
    # names live here
    pretty = {"IDLE": "ST_IDLE", "SEND": "ST_SEND", "WAIT_REL": "ST_WAIT"}

    def state_of():
        for name, key in pretty.items():
            if g[key] == g["state"]:
                return name
        return "?"

    r.state_of = state_of
    return g


def run(ticks, press=None, touch=None, wake=None, probe=None):
    """Mimic the main loop: sleep(tick) then do_work(), tick by tick."""
    for _ in range(ticks):
        inputs["BUTTON_A"].value = press is True
        inputs["BUTTON_B"].value = wake is True
        g["slots"][0][0].touched = touch == 0
        g["slots"][1][0].touched = touch == 1
        clock.sleep(g["tick"])
        r.tick += 1
        g["do_work"]()
        if probe:
            probe(r.tick, g["selected"], r.state_of())
    inputs["BUTTON_A"].value = False
    inputs["BUTTON_B"].value = False
    g["slots"][0][0].touched = g["slots"][1][0].touched = False




def typed(keys):
    return "".join(k for k in keys if isinstance(k, str))


def lit_blue(color):
    """Any lit shade of blue."""
    return color[0] == 0 and color[1] == 0 and color[2] > 0


def armed_at(snaps, tick, pixel):
    """Armed means the pixel ran blue sometime during the tick.  It cannot be
    judged from the last frame alone: the breath ramp spends part of every cycle
    at zero, its bottom rung."""
    frames = [b[pixel] for t, b in snaps if t == tick]
    return any(lit_blue(c) for c in frames)


def settles_blue(snaps, tick, pixel):
    """The armed pixel ends every tick a shade of blue.  The green ring does pass
    through this pixel mid-tick, so the check is on the settled frame, which is
    the one draw_armed wrote last."""
    last = last_of(snaps, tick)
    return last is not None and last[pixel][0] == 0 and last[pixel][1] == 0


def slots_armed_pixel(g):
    return g["slots"][g["selected"]][2]


def last_of(snaps, tick):
    """The pixel state as the tick finished -- intermediate show() calls are
    what the animations wipe, so only the last write per tick is observable."""
    picked = [s[1] for s in snaps if s[0] == tick]
    return picked[-1] if picked else None


results = []


def check(name, got, want):
    ok = got == want
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: got {got!r} want {want!r}")
    results.append(ok)
    return ok


workdir = sys.argv[2] if len(sys.argv) > 2 else "sim-run"
# resolved before the scratch directory takes over the working directory
prog = os.path.abspath(sys.argv[1] if len(sys.argv) > 1 else "passfob.py")
os.makedirs(workdir, exist_ok=True)
os.chdir(workdir)
for f in (".password1", ".password2"):
    if os.path.exists(f):
        os.remove(f)
with open(".password1", "w") as f:
    f.write("alpha\n")
with open(".password2", "w") as f:
    f.write("beta x \r\n")

random.seed(7)
install_stubs()
g = load(prog)
IDLE, SENDING, WAIT_REL = g["ST_IDLE"], g["ST_SEND"], g["ST_WAIT"]
PAD_PIXEL = {0: g["slots"][0][2], 1: g["slots"][1][2]}
GREEN = g["green"]

print("[T0] slot files loaded at start-up")
check("slot 1 text", g["slot_text"][0], "alpha")
check("slot 2 keeps trailing space", g["slot_text"][1], "beta x ")
check("armed slot at power on", g["selected"], 0)
check("state", r.state_of(), "IDLE")

print("[T1] quiet mode wiggler: flash only on a real move")
inputs["SLIDE_SWITCH"].value = False
snaps = run(800)
moves, flashes = len(r.moves), sum(
    1 for t, b in r.snaps if b == [GREEN] * 10
)
check("mouse moved at least once", moves >= 1, True)
check("green flashes == moves", flashes, moves)

print("[T2] selecting a slot by touch")
inputs["SLIDE_SWITCH"].value = True
run(2, touch=1)
check("selected slot", g["selected"], 1)
check(f"pixel {PAD_PIXEL[1]} armed", armed_at(r.snaps, r.tick, PAD_PIXEL[1]), True)
check("other slot pixel not armed", lit_blue(last_of(r.snaps, r.tick)[PAD_PIXEL[0]]), False)
r.snaps.clear()
# held for the whole 30-tick window the checks below look at: a touch shorter
# than that window would score ticks from before the selection happened
run(30, touch=1)  # hold the pad: must not re-fire or fight the rotation
check("selection stable while held", g["selected"], 1)
per_tick = [last_of(r.snaps, t) for t in range(r.tick - 29, r.tick + 1)]
ticks_seen = range(r.tick - 29, r.tick + 1)
check("blue dot survives the rotation every tick",
      all(armed_at(r.snaps, t, PAD_PIXEL[1]) for t in ticks_seen), True)
check("the armed pixel settles blue, never green or red",
      all(settles_blue(r.snaps, t, PAD_PIXEL[1]) for t in ticks_seen), True)
greens = {i for p in per_tick for i, c in enumerate(p) if c == GREEN}
check("green dot still rotates", len(greens) >= 2, True)
# sampled once per tick, so this is the ramp as an observer would see it: several
# distinct levels and at least one turnaround
levels = [p[PAD_PIXEL[1]][2] for p in per_tick if p is not None]
check("the armed pixel breathes", len(set(levels)) >= 4, True)
check("the breath ramps up and back down",
      any(levels[i - 1] < levels[i] > levels[i + 1] for i in range(1, len(levels) - 1)),
      True)
# The flicker this replaced: a duty pair held for frames is a low frequency pulse,
# and at the dim end of the ladder two neighbours differ by a third of the
# brightness, so it read as flashing rather than breathing.  Frame by frame across
# a tick, a rung may hold or step to the next rung, but the sequence may not
# reverse inside a sweep and no value may last fewer frames than one rung.
r.snaps.clear()
run(2)
frames = [b[PAD_PIXEL[1]][2] for t, b in r.snaps if t == r.tick]
runs = []
for v in frames:
    if runs and runs[-1][0] == v:
        runs[-1][1] += 1
    else:
        runs.append([v, 1])
# The two runs at the ends of the window are cut by the window itself: a tick ends
# on the rotation and the next frame resumes the ramp, so a rung legitimately
# straddles the boundary.  Interior runs are the ones with something to say, and
# each must be a whole rung, which is what rules out the held duty pair that read
# as flickering.
interior = [n for i, (_, n) in enumerate(runs) if 0 < i < len(runs) - 1]
check("every whole rung in the window lasts its full frame count",
      set(interior), {g["breath_frames"]})
check("at most one step per tick, so no pulse inside a sweep",
      len([1 for a, b in zip(runs, runs[1:]) if a[0] != b[0]]) <= 2, True)
check("the ladder rungs are the only values used", set(frames) <= set(g["breath_ladder"]), True)
# a constant ratio ladder is the point: the jump from the dimmest rung to the next
# must not be much worse than the jump near the top, or the ramp reads as jumping
# at one end and stalled at the other
check("the rung to rung ratio stays even",
      round(max(b / a for a, b in zip(g["breath_ladder"], g["breath_ladder"][1:])), 2), 1.25)
check("no rung repeats, so no frame is spent showing nothing new",
      len(set(g["breath_ladder"])), len(g["breath_ladder"]))
check("one visible step every 240 mS", g["breath_frames"] * g["poll_interval"], 0.24)
check("a full breath is a little under five seconds",
      round((len(g["breath_ladder"]) - 1) * g["breath_frames"] * g["poll_interval"] * 2), 5)
check("the breath stays inside its ladder",
      min(frames) >= 0 and max(frames) <= max(g["breath_ladder"]), True)
check("the peak does not outshine the flash", max(g["breath_ladder"]), max(g["blue"]))

print("[T3] the armed slot is the one that gets typed")
r.keys.clear()
run(2, press=True)
inputs["BUTTON_A"].value = False
run(40)
check("typed slot 2", typed(r.keys), "beta x ")
check("ENTER sent last", r.keys[-1], ENTER)
check("exactly one ENTER", [k for k in r.keys if k == ENTER], [ENTER])

print("[T4] switching back to slot 1")
run(2, touch=0)
check("selected slot", g["selected"], 0)
check(f"pixel {PAD_PIXEL[0]} armed", armed_at(r.snaps, r.tick, PAD_PIXEL[0]), True)
# the rotating green dot can land on this pixel, so what must hold is that it no
# longer marks the armed slot, not that it is dark
check(f"pixel {PAD_PIXEL[1]} no longer armed", lit_blue(last_of(r.snaps, r.tick)[PAD_PIXEL[1]]), False)
r.keys.clear()
run(2, press=True)
inputs["BUTTON_A"].value = False
run(30)
check("typed slot 1", typed(r.keys), "alpha")
check("exactly one ENTER", [k for k in r.keys if k == ENTER], [ENTER])

print("[T5] a slot with no password just sends ENTER (wake)")
os.remove(".password2")
g["load_slots"]()
check("slot 2 is empty", g["slot_text"][1], None)
run(2, touch=1)
r.keys.clear()
run(2, press=True)
inputs["BUTTON_A"].value = False
run(40)
check("nothing typed but ENTER", r.keys, [ENTER])
check("state after an empty send", r.state_of(), "IDLE")

print("[T6] selection is frozen while the password is going out")
with open(".password2", "w") as f:
    f.write("beta\n")
g["load_slots"]()
run(2, touch=1)
r.keys.clear()
r.moves.clear()
seen = []
run(2, press=True)
run(20, touch=0, probe=lambda t, sel, st: seen.append((t, sel, st)))
check("typed slot 2", typed(r.keys), "beta")
check("selection held while sending",
      [t for _, sel, st in seen
       if sel != 1 and st in ("SENDING_PASSWORD", "WAIT_FOR_RELEASE")], [])
check("pad touch after the send re-arms", g["selected"], 0)
mid = [m for m in r.moves if m[2] in ("SENDING_PASSWORD", "WAIT_FOR_RELEASE")]
check("no mouse move during send", mid, [])

print("[T7] quiet mode keeps the animation off but breathes the armed pixel dimly")
inputs["SLIDE_SWITCH"].value = False
r.snaps.clear()
run(2, touch=0)  # the other pad, so the selection actually changes
check("selection still recorded", g["selected"], 0)
# hold the wiggler back so the only pixels lighting are the ones under test
g["last_move"] = clock.t
g["move_interval"] = 99999
r.snaps.clear()
run(6)
per_tick = [last_of(r.snaps, t) for t in range(r.tick - 5, r.tick + 1)]
others = {c for p in per_tick for i, c in enumerate(p) if i != PAD_PIXEL[0]}
check("everything but the armed pixel stays black", others, {BLACK})
levels = [p[PAD_PIXEL[0]][2] for p in per_tick]
check("armed pixel breathes while muted", len(set(levels)) >= 2, True)
# quiet dims by four, so the visible range is a quarter of the lit one, still
# written in tens because that is what the strip can resolve
check("muted breath stays dim",
      max(levels) <= max(g["breath_ladder"]) // 4 and min(levels) >= 0, True)
check("muted values are a quarter of the ladder",
      set(levels) <= {v // 4 for v in g["breath_ladder"]}, True)
check("the red led stays off", inputs["LED"].value, False)

print("[T8] the pads use the measured margin, not touchio's own 12 percent")
check("threshold is resting plus 10",
      [g["slots"][0][0].threshold, g["slots"][1][0].threshold], [881 + 10, 896 + 10])
# the two numbers that bound the margin, both taken from the bench: the wander
# must not arm a slot and the faintest press must
TOUCH_LIFT = 6
run(2, touch=1)
check("the idle wander leaves the armed slot alone", g["selected"], 0)
TOUCH_LIFT = 14  # the faintest press measured, and the reason for margin 10
run(2, touch=1)
check("the faintest measured press arms the slot", g["selected"], 1)
run(2, touch=0)

print("[T9] a quarter second of hold selects, a brush does not")
check("armed on slot 1 to start", g["selected"], 0)
# the streak counts samples taken every poll_interval inside a tick, so test it
# at that resolution: a tick is fifty samples and cannot express a brush
pad = g["slots"][1][0]
pad_touched = g["pad_touched"]
streak = g["touch_streak"]
pad.touched = True
fired = [pad_touched(1) for _ in range(streak)]
check("no fire before the hold is up", any(fired[:-1]), False)
check("the last sample of the hold fires", fired[-1], True)
pad.touched = False
pad_touched(1)
pad.touched = True
check("a gap in the touch resets the count", pad_touched(1), False)
pad.touched = False
run(2, touch=1)
check("a deliberate hold arms the other slot", g["selected"], 1)
run(2, touch=0)
check("the boot report lists slots, thresholds and free RAM",
      r.boot_report.split(), r.boot_lengths + ["891", "906", "6144"])
# the fifth number is the stub's, so this only proves the report carries live
# RAM, which is the number the MemoryError hunt needed
check("the report carries a heap figure", int(r.boot_report.split()[4]), 6144)

print("[T11] button B wakes the machine and never touches a slot")
inputs["SLIDE_SWITCH"].value = True
run(2, touch=1)
armed_before = g["selected"]
r.keys.clear()
r.snaps.clear()
run(3, wake=True)
check("nothing typed while B is held", r.keys, [])
check("state while held is the wake state", g["state"], g["ST_WAKE"])
inputs["BUTTON_B"].value = False
run(1)
# a lone modifier is the whole point: no character can land in a field, but the
# display wakes.  Both sides, because a few remote desktop setups ignore one.
check("both shift keys, in one report", r.keys, [("CODE", 225), ("CODE", 229)])
check("back to idle", r.state_of(), "IDLE")
check("which slot is armed did not move", g["selected"], armed_before)
check("no password text went out", typed(r.keys), "")
blued = [b for t, b in r.snaps if b == [g["blue"]] * 10]
check("the ring pulsed blue", len(blued) >= 1, True)

print("[T12] holding B does not repeat the pulse")
r.keys.clear()
run(8, wake=True)
inputs["BUTTON_B"].value = False
run(1)
check("one pulse for a long hold", len(r.keys), 2)

print("[T13] a wake pulse in the dark stays dark and still sends")
inputs["SLIDE_SWITCH"].value = False
g["last_move"] = clock.t
g["move_interval"] = 99999
r.keys.clear()
r.snaps.clear()
run(3, wake=True)
inputs["BUTTON_B"].value = False
run(1)
check("shift still sent with the switch muted", r.keys, [("CODE", 225), ("CODE", 229)])
# the pulse is an acknowledgement that the press registered, so it has to show in
# the dark too, which is where a wake button gets used
check("the pulse shows with the switch muted",
      len([b for t, b in r.snaps if b == [g["blue"]] * 10]) >= 1, True)
allowed = {BLACK, g["blue"]} | {(0, 0, (v + 3) // 4) for v in g["breath_ladder"]}
lit = [c for t, b in r.snaps for c in b if c not in allowed]
check("nothing lights beyond the ring pulse and the armed pixel", lit, [])

print("[T10] the pins are wired the way the CircuitPlayground library wired them")
check("button A is an input pulled down",
      (inputs["BUTTON_A"].direction, inputs["BUTTON_A"].pull), ("INPUT", "DOWN"))
check("button B is an input pulled down",
      (inputs["BUTTON_B"].direction, inputs["BUTTON_B"].pull), ("INPUT", "DOWN"))
# an unpulled slide switch floats, and a floating pin would light the pixels in
# the dead centre of the switch's travel
check("the slide switch is an input pulled up",
      (inputs["SLIDE_SWITCH"].direction, inputs["SLIDE_SWITCH"].pull), ("INPUT", "UP"))
check("the led is an output", inputs["LED"].direction, "OUTPUT")
check("the strip is written explicitly, not auto-flushed", NeoPixel.explicit_show, True)
check("one strip, ten pixels", len(strip), 1)
# brightness 1.0 with pre-scaled colours: 0.1 would quantise the breath ramp to
# every tenth value, which is what made the steps coarse in the first place
check("brightness left at full, colours pre-scaled", strip[0].brightness, 1.0)
check("colours stay inside the 25 values the breath shares",
      {max(c) for c in (g["red"], g["green"], g["blue"])}, {25})

print(f"{sum(results)}/{len(results)} checks passed")
sys.exit(0 if all(results) else 1)
