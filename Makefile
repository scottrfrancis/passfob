# Passfob builds into one file the CPX can actually load.  The board cannot
# compile this much source and run the parser in its 15 KB heap at the same time,
# so passfob.py is cross compiled to passfob.mpy and code.py stays a small source
# launcher.  See README.md for building mpy-cross itself; there is no Homebrew
# formula and the PyPI wheel is MicroPython's, whose output 9.2.0 refuses.

MPY_CROSS := $(shell command -v mpy-cross 2>/dev/null || echo /tmp/cp92/mpy-cross/build/mpy-cross)
CPX ?= /Volumes/CIRCUITPY
PYTHON ?= python3

all: passfob.mpy

passfob.mpy: passfob.py
	$(MPY_CROSS) -o $@ $<

# The state machine, the touch calibration and the breath ramp, checked against
# stubbed CircuitPython modules and a fake clock.  No board needed.
test: passfob.py
	$(PYTHON) passfob_sim.py passfob.py

deploy: all
	cp passfob.mpy code.py $(CPX)/
	sync

clean:
	rm -rf passfob.mpy sim-run __pycache__

.PHONY: all test deploy clean
