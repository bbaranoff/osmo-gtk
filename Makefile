# osmo-gtk - make install: the commands in BINDIR (symbolic links to this tree)
BINDIR ?= /usr/local/bin
WINDOW := osmo-gtk constellation iq-visual osmo-ms-pont
C123   := c123 osmo-c123

.PHONY: install uninstall check
install:
	install -d $(BINDIR)
	chmod 755 tools/osmo-ms-pont.py tools/osmo-c123-gtk.py tools/IC-gtk.py tools/osmo-gtk-presentation.py
	for c in $(WINDOW); do ln -sfn $(CURDIR)/tools/osmo-ms-pont.py $(BINDIR)/$$c; done
	for c in $(C123); do ln -sfn $(CURDIR)/tools/osmo-c123-gtk.py $(BINDIR)/$$c; done
	ln -sfn $(CURDIR)/tools/IC-gtk.py $(BINDIR)/IC-gtk
	@echo "osmo-gtk : $(WINDOW) $(C123) IC-gtk -> $(BINDIR)"

# removes only the links that point into this tree
uninstall:
	for c in $(WINDOW) $(C123) IC-gtk; do \
	  case "$$(readlink $(BINDIR)/$$c)" in $(CURDIR)/*) unlink $(BINDIR)/$$c ;; esac; done

check:
	for f in tools/*.py; do python3 -m py_compile $$f || exit 1; done
	@echo "syntaxe : ok"
