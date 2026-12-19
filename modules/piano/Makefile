CXX ?= g++
CXXFLAGS ?= -std=c++11 -O2 -Wall -Wextra -pedantic
build/libpiano.so: core.cpp
	mkdir -p build
	$(CXX) $(CXXFLAGS) -fPIC -shared $< -o $@
build/refs.jsonl:
	mkdir -p build
	node reference.cjs > build/refs.jsonl.tmp
	mv build/refs.jsonl.tmp build/refs.jsonl
test: build/libpiano.so build/refs.jsonl
	python3 -B test_piano.py -v
.PHONY: test
