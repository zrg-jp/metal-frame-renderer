CXX = clang++
CXXFLAGS ?= -O3
PNG_FLAGS = $(shell pkg-config --cflags --libs libpng)
PYTHON ?= python3

.PHONY: all demo test test-core test-gpu
all: build/mfr

build:
	mkdir -p build

build/embedded.inc: src/renderer.metal | build
	{ printf '%s\n' 'R"MFR('; cat $<; printf '%s\n' ')MFR"'; } > $@

build/mfr: src/main.mm src/options.hpp src/scene.hpp src/image.hpp build/embedded.inc
	@pkg-config --exists libpng || { echo "Install libpng and pkg-config first." >&2; exit 1; }
	$(CXX) -std=c++17 -fobjc-arc -fobjc-arc-exceptions -Wall -Wextra $(CXXFLAGS) \
		-Ibuild $< -framework Metal -framework Foundation $(PNG_FLAGS) -o $@

demo: build/mfr
	$(PYTHON) examples/orrery.py build/scene
	$< --size 1280x720 --samples 32 --resume build/scene build/frames 0

build/test-core: tests/core.cpp src/options.hpp src/scene.hpp | build
	$(CXX) -std=c++17 -Wall -Wextra $(CXXFLAGS) -Isrc $< -o $@

test-core: build/test-core
	$(PYTHON) tests/check.py Core

test: build/mfr test-core
	$(PYTHON) tests/check.py
	$(PYTHON) docs/adr/experiments/20261220-0514/gate.py

test-gpu: build/mfr
	$(PYTHON) tests/check.py --gpu
