.PHONY: build test install uninstall doctor clean
build:
	./menubar/scripts/build.sh --bundle-id io.modelusage.bar --version "$$(cat VERSION)"
test:
	cd service && python3 -m unittest discover -s tests -v
	cd menubar && swift test
	python3 -m unittest discover -s packaging/tests -v
install:
	./install.sh
uninstall:
	./uninstall.sh
doctor:
	./scripts/doctor.sh
clean:
	rm -rf menubar/.build menubar/build/ModelUsageBar.app
