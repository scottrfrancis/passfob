# Passfob -- Circuit Playground Express
# https://circuitpython.org/board/circuitplayground_express/
#
# Button A types a stored password over USB.  Touch pad A1 or A2 to pick which
# slot is armed; the NeoPixel beside that pad lights BLUE.  A slot with no file
# sends ENTER, which is enough to wake a sleeping machine.  Slide the switch to
# the RIGHT to mute the pixels and let the mouse wiggler run.
#
# RAM on this board is the limit, not flash: the heap starts around 15 KB and
# compiling this source on the device does not fit, so it ships precompiled as
# passfob.mpy with code.py as the launcher.  Keep new identifiers and string
# literals few anyway, each one costs a slot in the qstr pool at load time.
#
# The board pins are driven directly rather than through the
# adafruit_circuitplayground library, which costs 5.5 KB of this heap on 9.2.0
# just to give a nicer name for the strip, button, switch and LED, and gives
# nothing back: the accelerometer, speaker and capacitive touch pins it sets up
# are all unused here.

import gc
import random
from adafruit_hid.keyboard import Keyboard
from adafruit_hid.keyboard_layout_us import KeyboardLayoutUS
from adafruit_hid.keycode import Keycode
from adafruit_hid.mouse import Mouse
import board
import digitalio
import neopixel
import time
import touchio
import usb_hid

kbd = Keyboard(usb_hid.devices)
layout = KeyboardLayoutUS(kbd)
mouse = Mouse(usb_hid.devices)

# input pins, wired the way the CircuitPlayground library wires them so the
# switch and button read the same way they used to
btn_a = digitalio.DigitalInOut(board.BUTTON_A)
btn_a.direction = digitalio.Direction.INPUT
btn_a.pull = digitalio.Pull.DOWN

btn_b = digitalio.DigitalInOut(board.BUTTON_B)
btn_b.direction = digitalio.Direction.INPUT
btn_b.pull = digitalio.Pull.DOWN

slide = digitalio.DigitalInOut(board.SLIDE_SWITCH)
slide.direction = digitalio.Direction.INPUT
# pull up, not down: the library's switch reads True with the lever to the left,
# next to the music notes, which is the position that enables the animations,
# and a floating middle position has to read as quiet rather than dance
slide.pull = digitalio.Pull.UP

def send_key(key):
    kbd.send(*layout.keycodes(key))

def send_enter():
    kbd.send(Keycode.ENTER)

def send_shift():
    # both shifts, since a few remote desktop setups ignore one side, and a lone
    # modifier puts no character into any field.  This is the wake key: button B
    # exists to rouse a sleeping machine without going anywhere near a password,
    # so it never reads a slot file and never changes which slot is armed.
    # The names matter: this firmware's Keycode has LEFT_SHIFT and RIGHT_SHIFT.
    # SHIFT exists as an alias for LEFT_SHIFT, but there is no SHIFT_RIGHT, and
    # asking for it raises AttributeError deep inside a button press, which took
    # the whole program down.
    kbd.send(Keycode.LEFT_SHIFT, Keycode.RIGHT_SHIFT)

def button_pressed():
    return btn_a.value

def wake_pressed():
    return btn_b.value

last_move = time.monotonic()
move_interval = random.randint(5, 300)

def wiggle_mouse():
    # True only on an actual move, so the caller flashes for the event instead
    # of flashing on every pass through the loop
    global last_move, move_interval

    if time.monotonic() - last_move <= move_interval:
        return False
    last_move = time.monotonic()
    move_interval = random.randint(5, 300)
    mouse.move(random.randint(-800, 800), random.randint(-800, 800))
    return True

def switch_active():
    return slide.value

# no heartbeat LED any more, the breathing armed pixel is the sign of life, and
# it is the one that says which slot is armed
red_led = digitalio.DigitalInOut(board.LED)
red_led.direction = digitalio.Direction.OUTPUT
red_led.value = False


pixel_cursor = 0
# brightness 1.0 with the colours pre-scaled, rather than full colours behind a
# brightness of 0.1: the driver multiplies each component by brightness as an
# integer, so a full red at 0.1 is 25, and asking for anything between 26 and 29
# would light exactly the same 25.  Writing the values this strip can actually
# distinguish is what leaves the breath ramp 25 rungs to spend.
pixels = neopixel.NeoPixel(board.NEOPIXEL, 10, brightness=1.0, auto_write=False)

red = (25, 0, 0)
green = (0, 25, 0)
blue = (0, 0, 25)
black = (0, 0, 0)

def set_all_pixels(color, force=False):
    # force bypasses the mute, since the wiggler only runs with the switch on
    # the muted side and needs to flash anyway
    if not (switch_active() or force):
        color = black
    pixels.fill(color)
    pixels.show()
set_all_pixels(red)

def set_pixel(index, color):
    if not switch_active():
        color = black
    pixels[index] = color
    pixels.show()

def rotate_pixels(color):
    global pixel_cursor

    set_pixel(pixel_cursor, black)
    pixel_cursor -= 1
    if pixel_cursor < 0:
        pixel_cursor = 9
    set_pixel(pixel_cursor, color)
    pixels.show()

# The armed pixel breathes.  25 values is all this pixel has to work with at the
# brightness it is run at, which is the hard ceiling on how smooth the ramp can
# be, so the rungs are placed by perceived brightness instead of evenly.  Evenly
# spaced values bunch their visible change near the top and go flat at the
# bottom, which is what read as chunky.  There is deliberately no temporal
# dithering here: alternating between neighbours fuses into an in-between
# brightness only when it alternates every frame, and a held pattern is a low
# frequency pulse, which is what read as flickering.
# Spacing is by constant ratio rather than constant difference, because the eye
# works logarithmically: an evenly spaced ladder puts its *biggest* jumps at the
# dim end, where 4 to 5 is a quarter more light, and its smallest at the top,
# which is the lopsidedness that reads as jumping.  Twelve rungs at about 1.18
# times each is the most even split 4 to 25 allows without repeating a value, and
# the floor is 4 so the pixel never goes out and never crawls out of the dark.
breath_ladder = (4, 5, 6, 7, 8, 9, 11, 13, 15, 18, 21, 25)
breath_frames = 24        # frames per rung, one visible step per 240 mS
breath_pos = 0            # twenty fourths of a rung
breath_dir = 1
armed_color = [0, 0, breath_ladder[0]]

def breathe():
    # Advance one frame and return the colour value for it.  Monotonic within a
    # sweep by construction: the value only changes when a rung boundary is
    # crossed, never between one frame and the next.
    global breath_pos, breath_dir

    breath_pos += breath_dir
    top = len(breath_ladder) - 1
    if breath_pos >= top * breath_frames or breath_pos <= 0:
        breath_dir = -breath_dir
        breath_pos += breath_dir
    value = breath_ladder[breath_pos // breath_frames]
    if not switch_active():
        # round up, so the bottom of the ramp still shows a faint mark in the dark
        value = (value + 3) // 4
    return value

# The armed pixel does not go through set_pixel, because it is the one thing
# allowed to light with the switch on the quiet side, so the whole brightness
# decision lives in breathe().  Written straight to the strip for the same
# reason.
def draw_armed():
    armed_color[2] = breathe()
    pixels[slots[selected][2]] = armed_color
    pixels.show()

# states as plain integers, a dict of names costs RAM to build and hold
ST_IDLE = 0
ST_SEND = 1
ST_WAIT = 2
# button B has a state of its own rather than sharing ST_WAIT with A, so pressing
# both cannot make one send feed the other
ST_WAKE = 3
# one pulse per press: the send happens on release, so a held button does not
# repeat shift at the USB auto-repeat rate into whatever has focus
state = ST_IDLE

tick = 0.1
# a send ticks every 100 mS and moving the ring every tick is exactly one turn
# per second, which the eye reads as stalled or running backwards, so the send
# rotation takes every other tick
send_step = False

# each slot is a touch pad, its password file, and the nearest NeoPixel -- pads
# A1 and A2 sit beside pixels 6 and 8, index order runs counter clockwise.  The
# sensors are made here rather than taken from the CircuitPlayground library's
# touch_A1, because that one is a plain True/False property with no raw_value to
# calibrate against.
# The names follow the pads: slot 1 is .password1, slot 2 is .password2.  The
# legacy single-slot .password is deliberately not read any more; it is identical
# to .password1 on this fob, so nothing is lost, and reading three names for two
# slots is how you end up unable to tell which slot sent what.
slots = (
    (touchio.TouchIn(board.A1), ".password1", 6),
    (touchio.TouchIn(board.A2), ".password2", 8),
)
# Measured on these pads: the idle readings wander by 6 counts, a fingertip adds
# +14 to +86.  touchio's value is True only when raw_value is strictly greater
# than threshold, so the margin has to land between those two numbers rather than
# on one of them: 10 means the faintest press measured (+14) fires with four
# counts to spare, while the wander (6) is four counts short of firing.  A margin
# of 25, as this file used before, needed a deliberately firm press and made the
# unpressed pad look dead.  touchio's own threshold of resting plus 100 is not
# reachable by a fingertip at all here.
touch_margin = 10
# two readings is 20 mS, which is how long a brush against a pocket lining lasts.
# 25 readings is a quarter of a second: long enough that nothing selects the wrong
# slot by accident, short enough that no one notices the delay when choosing one
# on purpose.  The threshold makes a light touch work; this makes a stray one not.
touch_streak = 25
slot_text = [None] * len(slots)
selected = 0
# what is left to type in the current send, empty means ENTER only
pending = ""

def load_slots():
    for index in range(len(slots)):
        try:
            with open(slots[index][1], "r") as file:
                # drop the end of line only, a leading or trailing space can be
                # part of the password, so no plain strip() here
                slot_text[index] = file.read().rstrip("\r\n")
        except OSError:
            slot_text[index] = None

def calibrate_touches():
    # takes the highest of the first readings as resting, so do not hold the
    # fob by the pads when plugging it in
    for index in range(len(slots)):
        sensor = slots[index][0]
        resting = 0
        for _ in range(8):
            if sensor.raw_value > resting:
                resting = sensor.raw_value
        sensor.threshold = resting + touch_margin

calibrate_touches()

# how many readings in a row each pad has been over its threshold
touch_count = [0] * len(slots)

def pad_touched(index):
    if slots[index][0].value:
        if touch_count[index] < touch_streak:
            touch_count[index] += 1
        return touch_count[index] >= touch_streak
    touch_count[index] = 0
    return False

# a new selection has to show even with the switch muted, so this writes the
# pixel next to the pad directly instead of going through set_pixel
def flash_slot(index):
    # a short bright acknowledgement rather than half a second of steady blue:
    # the breathing armed dot is blue too, so a long steady blue here reads as
    # the same thing twice, and the sleep in the middle of the poll loop also
    # stopped the fob noticing anything else for half a second.  The palette is
    # pre-scaled for the 25 values the breath shares, so there is no white here
    # to flash; full blue for a tenth of a second is the flash.
    pixel = slots[index][2]
    pixels[pixel] = blue
    pixels.show()
    time.sleep(0.1)
    if not switch_active():
        pixels[pixel] = black
        pixels.show()

# The wake pulse is the whole point of button B, and it must not be confused with
# a slot: the ring pulses blue once and goes back to what it was doing, rather
# than lighting a pixel that would look like an armed slot.  It forces past the
# mute, because it is an acknowledgement that the press registered rather than
# decoration.  That is the same rule the pad flash follows, and it is the only
# reason either of them ignores the switch.
def pulse_ring():
    set_all_pixels(blue, force=True)
    time.sleep(0.15)
    set_all_pixels(black, force=True)

load_slots()
# the console is the only way to see what the fob loaded: two slot lengths, the
# two calibrated pad thresholds, and the bytes left on the heap now that
# everything is running.  Numbers only, since every new string literal costs a
# slot in the qstr pool, which is what ran the heap out here.  The last number is
# the one to watch: it was around 500 when the file reads started failing.
print(len(slot_text[0] or ""), len(slot_text[1] or ""),
      slots[0][0].threshold, slots[1][0].threshold, gc.mem_free())

# How often the idle loop runs, in seconds.  It sets both the pad sampling rate
# and the breath animation rate.  0.05 gave a chunky breath, about 3 visible
# steps a second, so this is 0.01: 100 frames a second and 100 pad samples a
# second.  A 10 pixel strip updates in about 300 uS, well inside a 10 mS frame.
poll_interval = 0.01

def do_work():
    global pending, selected, state, tick, send_step

    if state == ST_IDLE:
        tick = 0.5
        # the pads are polled at 100 Hz inside this tick instead of once per
        # tick: a press held half a second is a single sample at 500 mS, which
        # is how real presses were being missed on the bench.  The two-reading
        # streak in pad_touched means a press has to be held about 20 mS, which
        # is a debounce of one tenth of what it was at 20 Hz; false triggers here
        # came from the threshold, never from sample count.
        deadline = time.monotonic() + tick
        while True:
            for index in range(len(slots)):
                if index != selected and pad_touched(index):
                    # the pixel beside the old pad stops marking the armed
                    # slot, and nothing else clears it until the rotation
                    # happens to wander by
                    set_pixel(slots[selected][2], black)
                    selected = index
                    flash_slot(index)
                    deadline = time.monotonic() + tick
            if button_pressed() or wake_pressed() or time.monotonic() >= deadline:
                break
            # this is also what animates the armed pixel
            draw_armed()
            time.sleep(poll_interval)
        rotate_pixels(green)
        # the rotation may have just blanked this pixel, so draw it last, at the
        # current point of the breath ramp so the ramp is not interrupted
        draw_armed()
    elif state == ST_WAIT:
        tick = 0.05
        set_all_pixels(black)
    elif state == ST_WAKE:
        tick = 0.05
        set_all_pixels(black)
    elif state == ST_SEND:
        send_step = not send_step
        if send_step:
            rotate_pixels(blue)
        if pending:
            send_key(pending[0])
            pending = pending[1:]
        else:
            # an empty slot still sends ENTER, and the files get read again so
            # they can be edited without a reset
            send_enter()
            load_slots()
            state = ST_IDLE
        tick = 0.1

    # order matters here.  A wins if both are somehow held: a wake pulse is
    # harmless, and the one that types a password has to be the deliberate one
    if button_pressed():
        state = ST_WAIT
    elif wake_pressed():
        state = ST_WAKE
    elif state == ST_WAIT:
        # released, so arm whatever the selected slot holds right now
        pending = slot_text[selected] or ""
        state = ST_SEND
    elif state == ST_WAKE:
        # one shift pulse per press, and the files are left alone entirely
        send_shift()
        pulse_ring()
        state = ST_IDLE
    elif state == ST_SEND:
        pass
    else:
        state = ST_IDLE

    # the wiggler runs with the switch muted and never while a password is
    # going out, since a mouse move between two keystrokes would land in the
    # middle of the password
    if (not switch_active() and state != ST_WAIT and state != ST_SEND
            and state != ST_WAKE):
        if wiggle_mouse():
            set_all_pixels(green, force=True)
            time.sleep(0.1)
            set_all_pixels(black, force=True)

while True:
    time.sleep(tick)
    do_work()
