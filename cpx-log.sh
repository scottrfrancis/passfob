#!/bin/sh
# Capture the CPX console into /tmp/cpx-console.log with a single reader.
# Two readers split the byte stream and garble it, and the shell builtin cat
# does not block on the device, so use the real binary.
: > /tmp/cpx-console.log
while :; do
  /bin/cat -u /dev/cu.usbmodem103401 >> /tmp/cpx-console.log
  sleep 0.5
done
