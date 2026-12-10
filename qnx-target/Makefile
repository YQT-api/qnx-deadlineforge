# QNX SDP 8.0 build (run on a host with qcc from QNX Everywhere / SDP 8.0)
#   make            -> aarch64le (Raspberry Pi 5 / QEMU virt)
#   make ARCH=x86_64
ARCH ?= aarch64le
ifeq ($(ARCH),x86_64)
  VARIANT = gcc_ntox86_64
else
  VARIANT = gcc_ntoaarch64le
endif
brake_ecu: brake_ecu.c
	qcc -V$(VARIANT) -O2 -Wall -Wextra -o $@ $<
clean:
	rm -f brake_ecu
