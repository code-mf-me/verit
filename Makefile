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

test:
	$(PY) -m unittest discover -s tests

examples: $(VERIT)
	$(VERIT) build examples/hello/hello.verit -o dist/hello
	$(VERIT) build examples/echo/echo.verit -o dist/echo
	$(VERIT) build examples/wordcount/wordcount.verit -o dist/wordcount
	$(VERIT) build examples/listmap.verit -o dist/listmap

clean:
	rm -rf dist
