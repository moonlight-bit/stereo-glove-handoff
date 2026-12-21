CXX ?= g++
CXXFLAGS ?= -std=c++11 -O2 -Wall -Wextra -pedantic
ifeq ($(shell uname -m),armv7l)
CXXFLAGS += -mcpu=cortex-a9 -mfpu=neon -fno-strict-aliasing
endif
build/libpiano.so: core.cpp hand565.cpp
	mkdir -p build
	$(CXX) $(CXXFLAGS) -fPIC -shared $^ -o $@
build/refs.jsonl:
	mkdir -p build
	node reference.cjs > build/refs.jsonl.tmp
	mv build/refs.jsonl.tmp build/refs.jsonl
test: build/libpiano.so build/refs.jsonl
	python3 -B -m unittest -v test_piano test_paper test_screen test_music test_four test_capacity test_mat test_wide
.PHONY: test
