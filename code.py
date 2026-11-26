# Passfob launcher.  The program itself lives in passfob.mpy, built from
# passfob.py, because the CPX heap cannot hold this much source and the parser
# at the same time -- it dies with a bare MemoryError and no traceback.
#
# Every import is done here, at source level, rather than left to the compiled
# module: importing a module from inside a .mpy runs out of stack deep in the
# accelerometer driver and dies with "maximum recursion depth exceeded", and
# CircuitPython has no sys.setrecursionlimit to work around it.  The imports
# below have to match the ones in passfob.py; anything it imports that is not
# already loaded here is loaded from inside the .mpy.  The CircuitPlayground
# library is deliberately absent, both because passfob.py no longer uses it and
# because it costs 5.5 KB of the heap that this program does not have.

import gc
import random
import time
import usb_hid
import board
import digitalio
import neopixel
import touchio
from adafruit_hid.keyboard import Keyboard
from adafruit_hid.keyboard_layout_us import KeyboardLayoutUS
from adafruit_hid.keycode import Keycode
from adafruit_hid.mouse import Mouse

import passfob
