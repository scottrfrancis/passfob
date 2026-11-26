# Passfob - an insecure password keyfob

A simple [CircuitPython](https://learn.adafruit.com/welcome-to-circuitpython/overview) app to help me enter passwords using the Adafruit [Circuit Playground Express](https://www.adafruit.com/product/3333) (CPX).

See [doc](https://docs.circuitpython.org/projects/bundle/en/latest/drivers.html) for the python library.

### Motivation

If you have some environment where you need to

* change passwords frequently
* have long, complex passwords
* have to enter them A LOT

This project allows you to save the ___CLEAR TEXT___ password on the CPX and enter it when you push the 'A' Button.

___WARNING: THIS IS HIGHLY INSECURE AS THE PASSWORD IS STORED AS PLAIN TEXT AND CAN EASILY BE RECOVERED. NO AUTHENTICATION IS DONE FOR THE BUTTON PUSH. ANYONE WHO HAS PHYSICAL POSSESSION OF THE CPX CAN USE THE PASSWORD___

## Setup

With a Circuit Playground Express

1. Update to the latest version of [CircuitPython](https://circuitpython.org/board/circuitplayground_express/).  _This project was developed with verion 9.2.0_
2. Build the program and copy two files to the CPX.  The heap on the CPX cannot hold this much source and the parser at the same time, so the program ships precompiled:

   ```
   make          # cross compiles to passfob.mpy
   make test     # runs the state machine against stubbed hardware, no board needed
   make deploy   # copies passfob.mpy and code.py to the CPX
   ```

   or by hand, `mpy-cross -o passfob.mpy passfob.py` then copy both files over.  `make` looks for `mpy-cross` on the `PATH` and falls back to `/tmp/cp92/mpy-cross/build/mpy-cross`; point it elsewhere with `make MPY_CROSS=/path/to/mpy-cross`.

   `code.py` in this repo is the launcher: a dozen import lines and `import passfob`.  It stays source because it is small enough to compile on the device, and it has to do the importing itself -- importing a library from inside a `.mpy` recurses one native frame deeper per nesting level than importing from source, which runs out of stack inside the accelerometer driver with `maximum recursion depth exceeded`, and CircuitPython has no `sys.setrecursionlimit` to work around that.  The imports in the launcher must match the ones in `passfob.py`, otherwise the missing ones get loaded from inside the `.mpy` and hit that same wall.

   Neither file imports `adafruit_circuitplayground`.  On 9.2.0 that library costs 5536 bytes of this heap just to name the strip, button, switch and LED, and `del cp; gc.collect()` returns 80 of them because the pins it claimed stay claimed.  `passfob.py` drives those four pins with `neopixel` and `digitalio` instead, for about 600 bytes.  The library's own wiring is copied exactly: button A pulled down, slide switch pulled up, the LED on `board.LED`.

   There is no Homebrew formula for `mpy-cross`, and the `mpy-cross` wheel on PyPI is *MicroPython's*, whose output this firmware refuses.  Build CircuitPython's own tool from the tag that matches the firmware, 9.2.0 here:

   ```
   git clone --depth 1 --branch 9.2.0 https://github.com/adafruit/circuitpython.git
   python3 -m venv /tmp/mpyenv && /tmp/mpyenv/bin/pip install huffman
   make -C circuitpython/mpy-cross -j8 PYTHON=/tmp/mpyenv/bin/python CFLAGS_EXTRA=-Wno-error
   ```

   `huffman` is needed only to generate the compressed message tables, and `-Wno-error` is for recent clang, which promotes two old warnings to errors.  `mpy-cross --version` should report that it emits mpy v6.3, which is what 9.2.0 accepts; a mismatched file is refused on the device with `Incompatible .mpy file`.

   On the CPX, `lib/` may be empty: this firmware already carries the CircuitPlayground and HID libraries.
3. Put a password in `.password1` and/or `.password2` on the CPX.  The names follow the pads, so slot 2 is always `.password2`.  If you are updating a fob that predates two slots, its `.password` file is not read any more: copy it to `.password1`.  It may be easiest to do this using a terminal program.  Only the end of line is dropped, so a space at either end is taken as part of the password.

A slot with no file (or an empty one) is not an error -- it still sends ENTER.  See Usage below.

4. On boot the program prints one line of five numbers to the serial console (115200 baud, `cu.usbmodem*`): the length of each slot's password, then each pad's calibrated touch threshold, then the bytes left on the heap.  A missing file shows as `0`, which is a slot that only sends ENTER, not a failure.  That last number is the one to watch; this program has died at the password read with about 500 bytes left, and 5952 is what it reports with the pins driven directly.

___NB___: some systems may restrict this kind of access and/or block mounting the CPX as read-write. In which case, you may need to do this setup on another computer.

## Usage

Two slots, one per capacitive touch pad:

| slot | touch pad | password file | BLUE pixel |
|---|---|---|---|
| 1 | A1 (a.k.a `D6`), lower right pad | `.password1` | 6 |
| 2 | A2 (a.k.a `D9`), upper right pad | `.password2` | 8 |

Facing the board with the micro USB connector at the top, pads A1 and A2 are the two on the right, A1 just below the centre line and A2 just above it.  The pixels are numbered 0-9 counter-clockwise from the top left pixel next to the USB connector, so pixel 6 is beside A1 and pixel 8 beside A2.

The boot report is the first thing on the console after a reset, five numbers on one line, and it is
the only window into what actually loaded: two slot lengths in characters, then the two calibrated pad
thresholds, then the bytes free on the heap once everything is built. `14 14 908 914 5472` means both
slots hold a 14 character password and there is room to spare. A zero where a length should be means
that slot's file was missing, not empty, which is a different problem from running out of memory; when
the heap runs out the read fails and says so rather than reporting a zero quietly. A `0 0` report after
an update usually means the files on the volume do not have the names this program opens.

1. connect the CPX to the system you need to log in to.  _Assure the switch is to the LEFT_.
1b. button B is the wake button: on release it sends both shift keys and pulses the ring blue once.  It never reads a password file and never changes which slot is armed, so it cannot cause a wrong password to be typed afterwards.  One press is one pulse however long you hold it, and a held shift is never left down.  The pulse shows in either switch position, because it is the only evidence a bare modifier gives: the rule this program follows is that a light acknowledging your input ignores the mute and a decorative light obeys it.
2. the CPX pixels will flash briefly, then blank
3. It is normal for there to be a red flash when first powering on the CPX.
4. the small red led stays dark.  The breathing BLUE pixel is the sign of life, and it is also the one that says which slot is armed.
5. the pixels will rotate around clockwise in green.  One pixel breathes, fading up and down over about five and a half seconds, the one next to the pad whose slot is armed.  Slot 1 is armed when the CPX powers up.
6. touch pad A1 or A2 for about a quarter second to arm that slot.  The BLUE dot moves to the pixel next to the pad you touched, and flashes there once at full brightness even when the pixels are muted.  A brush shorter than that does nothing, on purpose.
7. Push the 'A' Button (aka `D4` to the left of the reset button) -- the pixels will blank while it is held.
8. When the 'A' Button is released, the password of the armed slot will be spooled out one char at a time and the pixels will rotate in BLUE.  Arming a different slot by touch while the password is going out does not affect the send.
9. if the armed slot has no password, only a ENTER is sent.  That is enough to wake up a sleeping system.
10. both password files are read again after every send, so you can change them without pressing reset.  The rotating green dots come back.

### quiet mode / mouse wiggler

Having the rotating lights can be kind of annoying.  Slide the switch to the RIGHT to mute the pixels, etc.  Slide it back to the LEFT to enable all the LED animations, etc.  The 'A' button will send the password in either case.

The armed pixel is the one exception to the mute: it keeps breathing at a quarter of the brightness, so you can still read which slot is armed in the dark without the animation.  Touching a pad still flashes full brightness once at that pad, which is how you know the touch registered.

When the Switch is to the RIGHT, the mouse wiggler will randomly move the mouse up/down, left/right by a random amount of up to 800 pixels. This movement will be randomly repeated every 5 s to 5 minutes to keep a screen from sleeping, etc.  All LEDs will flash green briefly when this happens.  The wiggler pauses while the password is being typed, so a mouse movement never lands in the middle of the password.

## Notes

* Button B sends `Keycode.LEFT_SHIFT` and `Keycode.RIGHT_SHIFT` in one HID report.  The names are not interchangeable in this firmware: `SHIFT` exists as an alias for `LEFT_SHIFT`, but there is no `SHIFT_RIGHT`, and asking for a missing attribute raises `AttributeError` inside the button path, which stops the main loop and takes the pixels and both passwords down with it.  `from adafruit_hid.keycode import Keycode as K; print(K.LEFT_SHIFT, K.RIGHT_SHIFT)` at the REPL settles any such question in seconds.  A lone modifier cannot put a character into a field, which is what makes it safe to fire at a lock screen, and both sides are sent because a few remote desktop setups ignore one of them.  It is polled inside the idle loop as well as once per tick, so a press registers within about 10 mS rather than up to half a second.
* Since the CPX enumerates as a keyboard, this device can also be used to 'wake' a sleeping system.  Button B is the wake button and does not depend on the slots at all.  An empty slot still works as one too, so a fob with no password files is a dedicated wake fob.  To see a wake press on a machine that is already awake, open the macOS Keyboard Viewer and press B: both shift keys light together and nothing is typed, which is the only way to see a bare modifier on a live system.
* The touch pads are calibrated at boot: each pad's threshold is its resting reading plus 10 counts, and a press has to stay above that for 25 readings in a row, a quarter second.  The margin comes from measurements on this board, not taste: idle readings wander by 6 counts and a fingertip adds 14 to 86, and `touchio` fires only when `raw_value` is strictly greater than `threshold`, so 10 puts the faintest press over the line and the noise under it.  `touchio`'s own auto threshold lands about 99 counts above resting on this board, which a light fingertip never reaches, so it is overridden rather than tuned.  The CircuitPlayground library's touch properties are not used at all: they are plain `True`/`False` with no `raw_value` to calibrate against.  The quarter second hold, not the threshold, is what keeps a pocket from silently arming the wrong slot: a brush against fabric lasts hundreds of milliseconds no matter where the threshold sits, while a deliberate select is longer still.  The pads are polled at 100 Hz while idle for the same reason -- at two samples a second a half-second press is a single reading.  Do not hold the fob by the pads when plugging it in, because the highest of the first eight readings is taken as resting.
* RAM is what limits this program, not flash.  CircuitPython compiles source on the device at every boot, out of a heap that starts around 15 KB, and it allocates the source plus a pool entry for every identifier and string literal that is new to the firmware.  A program that needs more than is left fails to start with a bare `MemoryError` and no traceback, because there is no code object yet to point a line number at.  That is what forced the `.mpy` build above: the launcher is the only source the device still has to compile.  Reusing names and literals that already exist in the firmware costs less than deleting comments, comments being free at compile time; the boot report prints numbers instead of labels for that reason.  A degraded heap makes this worse, so a file that started fine once can fail after a long session of editing and auto-reloads -- unplug and replug the fob before concluding the program is too big.
* A `MemoryError` with no traceback is the compile running out; one *with* a traceback is the running program running out, and the two need different fixes.  The second kind happened here at the password read, asking for 256 bytes, and the cure was not a shorter program but a cheaper import: the boot report's last number is `gc.mem_free()` at that point, so the margin is visible at every boot.  It went from around 500 bytes to 5952 by dropping `adafruit_circuitplayground`, which is also why the report carries five numbers rather than four.
* The breathing dot has 25 values to work with, and that is the whole budget for smoothness.  `pixels.brightness` is applied as an integer multiply of each colour component, so a full colour behind a brightness of 0.1 *is* 25, and asking for 26 through 29 lights the same 25.  The colours are therefore pre-scaled and brightness left at 1.0, which puts the program in charge of the 25 values it actually has.  The breath then walks a ladder spaced by constant ratio, because the eye works logarithmically: an evenly spaced ladder puts its biggest jumps at the dim end, where 4 to 5 is a quarter more light, and its smallest at the top, which is the lopsidedness that reads as jumping.  There is deliberately no temporal dithering: alternating between neighbours fuses into an in-between brightness only if it alternates *every* frame, and a duty pattern held for several frames is a low frequency pulse, which reads as flickering.  A smoother ramp and a brighter pixel are the same knob, `breath_ladder`; nothing else can buy resolution an 8 bit output does not have.
* `passfob_sim.py` runs the real `do_work()` on CPython against stubbed `board`, `touchio`, `digitalio`, `neopixel`, `usb_hid` and the HID libraries, with a clock that advances when the program sleeps, so 800 ticks of wiggler timing cost nothing.  It caught things the bench could not, including a stale assertion that assumed the rotating dot never lands on the armed pixel, and it pins the breath shape: a rung must last its full 16 frames and no value outside the ladder may appear, which is exactly the flicker that was reported from the bench.  Write a test before changing the animation.
* Setting a 'pin' with the touchpads would also be a good idea.