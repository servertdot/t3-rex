.PHONY: build test install dist
GOFLAGS_BUILD := -trimpath -buildvcs=false -ldflags="-s -w"
BIN := $(HOME)/.local/bin

build:
	mkdir -p build
	CGO_ENABLED=0 go build $(GOFLAGS_BUILD) -o build/t3-rex .

test:
	go vet ./...
	go test ./...

install: build
	install -d "$(BIN)"
	install -m 700 build/t3-rex "$(BIN)/.t3-rex.new"
	mv -f "$(BIN)/.t3-rex.new" "$(BIN)/t3-rex"
	ln -sfn t3-rex "$(BIN)/t3-rex-forward"

dist:
	mkdir -p build
	for arch in arm64 amd64; do \
		CGO_ENABLED=0 GOOS=darwin GOARCH=$$arch go build $(GOFLAGS_BUILD) -o build/t3-rex-darwin-$$arch . || exit 1; \
	done
	cd build && shasum -a 256 t3-rex-darwin-arm64 t3-rex-darwin-amd64 > SHA256SUMS
