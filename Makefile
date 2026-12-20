VERIT := dist/verit
RELEASE_URL := https://github.com/code-mf-me/verit/releases/latest/download/verit-linux-x86_64
FALLBACK_URL := https://github.com/code-mf-me/verit/releases/download/v0.1.3/verit-linux-x86_64

.PHONY: all selfhost test examples clean windows

all: $(VERIT)

# Bootstrap: download the latest release binary, then use it to build cli.verit.
# After this, dist/verit is self-hosted and rebuilds itself from cli.verit.
$(VERIT): cli.verit
	mkdir -p dist
	curl -fsSL $(RELEASE_URL) -o $(VERIT).bootstrap || curl -fsSL $(FALLBACK_URL) -o $(VERIT).bootstrap
	chmod +x $(VERIT).bootstrap
	$(VERIT).bootstrap build cli.verit -o $(VERIT)
	rm $(VERIT).bootstrap

# Rebuild the native binary with itself (dogfooding; needs an existing binary).
selfhost: $(VERIT)
	$(VERIT) build cli.verit -o $(VERIT).new
	mv $(VERIT).new $(VERIT)

test: test-verit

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
