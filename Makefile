# osmo-gtk - make install: the commands in BINDIR (symbolic links to this tree)
BINDIR ?= /usr/local/bin
WINDOW := osmo-gtk constellation iq-visual osmo-ms-pont
C123   := c123 osmo-c123

.PHONY: install uninstall check
install:
	install -d $(BINDIR)
	chmod 755 tools/osmo-ms-pont.py tools/osmo-c123-gtk.py tools/IC-gtk.py tools/osmo-gtk-presentation.py tools/osmo-gtk-run.py tools/osmo-gtk-instances.sh tools/osmo-web
	for c in $(WINDOW); do ln -sfn $(CURDIR)/tools/osmo-ms-pont.py $(BINDIR)/$$c; done
	for c in $(C123); do ln -sfn $(CURDIR)/tools/osmo-c123-gtk.py $(BINDIR)/$$c; done
	ln -sfn $(CURDIR)/tools/IC-gtk.py $(BINDIR)/IC-gtk
	ln -sfn $(CURDIR)/tools/cours-sb-film $(BINDIR)/cours-sb-film
	ln -sfn $(CURDIR)/tools/osmo-web $(BINDIR)/osmo-web
	for c in presentation run instances; do f=$$(ls tools/osmo-gtk-$$c.*); ln -sfn $(CURDIR)/$$f $(BINDIR)/osmo-gtk-$$c; done
	@echo "osmo-gtk : $(WINDOW) $(C123) IC-gtk osmo-gtk-presentation osmo-gtk-run osmo-gtk-instances -> $(BINDIR)"

# removes only the links that point into this tree
uninstall:
	for c in $(WINDOW) $(C123) IC-gtk cours-sb-film osmo-web osmo-gtk-presentation osmo-gtk-run osmo-gtk-instances; do \
	  case "$$(readlink $(BINDIR)/$$c)" in $(CURDIR)/*) unlink $(BINDIR)/$$c ;; esac; done

check:
	for f in tools/*.py; do python3 -m py_compile $$f || exit 1; done
	for f in tools/*.sh; do bash -n $$f || exit 1; done
	@echo "syntaxe : ok"

# make deb: the package osmo-gtk into dist/ (Ubuntu 24.04; needs dpkg-dev and debhelper).
# Built in a copy: nothing is left beside the repository. -d: nothing is compiled, no build-essential needed.
.PHONY: deb
deb:
	@command -v dpkg-buildpackage >/dev/null || { echo "sudo apt install dpkg-dev debhelper"; exit 1; }
	@D="$$(mktemp -d)" && mkdir "$$D/src" \
	  && tar --exclude=./dist --exclude=./.git -cf - . | tar -C "$$D/src" -xf - \
	  && (cd "$$D/src" && dpkg-buildpackage -us -uc -b -d >"$$D/build.log" 2>&1 || { tail -20 "$$D/build.log"; exit 1; }) \
	  && mkdir -p dist && cp "$$D"/osmo-gtk_*.deb dist/ && rm -r "$$D"
	@ls -1 dist/osmo-gtk_*.deb
