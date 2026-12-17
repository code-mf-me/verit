PY := python3
VERIT := dist/verit

.PHONY: all selfhost test examples clean

all: $(VERIT)

# Bootstrap the native verit binary once, using the Python toolchain.
$(VERIT): cli.verit
	mkdir -p dist
	$(PY) bin/verit build cli.verit -o $(VERIT)

# Rebuild the native binary with itself (dogfooding; needs an existing binary).
selfhost: $(VERIT)
	$(VERIT) build cli.verit -o $(VERIT).new
	mv $(VERIT).new $(VERIT)

test: test-py test-verit

test-py:
	$(PY) -m unittest discover -s tests

# Run the verit-native test suite with the native binary.
test-verit: $(VERIT)
	$(VERIT) test tests/tests.verit

# Cross-compile a Windows x86-64 binary with mingw-w64 (needs: apt install mingw-w64).
# The generated C is portable C99; on Windows, `check`/`ast`/`show`/`--version` work
# standalone, while `build`/`run`/`test` need a C toolchain on the Windows machine.
WINDOWS_CC := x86_64-w64-mingw32-gcc
windows: $(VERIT)
	$(VERIT) emit cli.verit -o dist/verit-windows.c
	$(WINDOWS_CC) dist/verit-windows.c -o dist/verit-windows-x86_64.exe

examples: $(VERIT)
	$(VERIT) build examples/hello/hello.verit -o dist/hello
	$(VERIT) build examples/echo/echo.verit -o dist/echo
	$(VERIT) build examples/wordcount/wordcount.verit -o dist/wordcount
	$(VERIT) build examples/listmap.verit -o dist/listmap

clean:
	rm -rf dist
