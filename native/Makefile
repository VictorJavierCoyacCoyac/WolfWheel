CC ?= gcc
CFLAGS ?= -O2 -Wall
PKGS = libgpod-1.0 glib-2.0
TARGET = libwolfwheel_gpod.so

$(TARGET): wolfwheel_gpod.c
	$(CC) $(CFLAGS) -fPIC -shared -fvisibility=hidden -o $@ $< $$(pkg-config --cflags --libs $(PKGS))

.PHONY: clean
clean:
	$(RM) $(TARGET)
