# osmo_gtk_markdown.py - notebooks and Markdown: the kernel, Pango markup, syntax colours.


# Part of osmo-gtk's window (tools/osmo-ms-pont.py), taken out of it on 2026-12-12: the code is


# unchanged, only split.


import os
import re

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import GLib, Gtk, Pango  # noqa: E402

import osmo_gtk_style as style  # noqa: E402


# the notebook kernel (see _onglet_notebooks)
NOYAU = r'''
import ast, json, os, subprocess, sys, tempfile, traceback, types
ns = {"__name__": "__main__"}


def display(*objs, **_kw):
    """IPython.display.display, for the window: an image (PIL) goes to the cell as a picture."""
    for o in objs:
        if hasattr(o, "save") and hasattr(o, "size"):
            f = tempfile.NamedTemporaryFile(prefix="constellation-", suffix=".png", delete=False)
            o.save(f, "PNG")
            f.close()
            os.chmod(f.name, 0o644)         # the kernel may be root, the window is not
            print("\x00IMG " + f.name, flush=True)
        else:
            print(o if isinstance(o, str) else repr(o), flush=True)


try:
    import IPython.display  # noqa: F401  (the real one when installed)
except ImportError:
    _ip, _ipd = types.ModuleType("IPython"), types.ModuleType("IPython.display")
    _ipd.display = display
    _ip.display = _ipd
    sys.modules["IPython"], sys.modules["IPython.display"] = _ip, _ipd
ns["display"] = display
while True:
    try:
        ligne = sys.stdin.readline()
    except KeyboardInterrupt:
        continue
    if not ligne:
        break
    m = json.loads(ligne)
    code, rc = m["code"], 0
    try:
        if code.lstrip().startswith("%%bash"):
            corps = code.lstrip().split("\n", 1)
            rc = subprocess.run(["bash", "-c", corps[1] if len(corps) > 1 else ""]).returncode
        else:
            t = ast.parse(code)
            fin = t.body.pop() if t.body and isinstance(t.body[-1], ast.Expr) else None
            exec(compile(t, "<cellule %d>" % m["id"], "exec"), ns)
            if fin is not None:
                v = eval(compile(ast.Expression(fin.value), "<cellule %d>" % m["id"], "eval"), ns)
                if v is not None:
                    display(v)
    except KeyboardInterrupt:
        print("interrompu"); rc = 130
    except SystemExit as e:
        rc = e.code if isinstance(e.code, int) else 1
    except BaseException:
        traceback.print_exc(); rc = 1
    sys.stdout.flush(); sys.stderr.flush()
    print("\x00FIN %d %d" % (m["id"], rc), flush=True)
'''


def _rgba(c):
    from gi.repository import Gdk
    r = Gdk.RGBA()
    r.parse(style.t(c))
    return r


def _inline_pango(t):
    t = GLib.markup_escape_text(t)
    t = re.sub(r"`([^`]+)`", style.tm(r'<tt><span background="#2b303b" foreground="#e6e9ef">\1</span></tt>'), t)
    t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\w*])\*([^*\s][^*]*)\*(?!\w)", r"<i>\1</i>", t)
    t = re.sub(r"\[([^\]]+)\]\(([^)]+)\)", style.tm(r'<span foreground="#6cb0ff">\1</span>'), t)
    return t


def md_pango(src):
    """Markdown of a notebook cell -> Pango markup (headers, code, bold, lists)."""
    out, bloc = [], False
    for l in src.splitlines():
        if l.strip().startswith("```"):
            bloc = not bloc
            continue
        if bloc:
            out.append(style.tm('<tt><span background="#2b303b" foreground="#e6e9ef">%s</span></tt>') % GLib.markup_escape_text(l))
            continue
        m = re.match(r"^(#{1,6})\s+(.*)", l)
        if m:
            taille = {1: "x-large", 2: "large", 3: "medium"}.get(len(m.group(1)), "medium")
            out.append('<span size="%s"><b>%s</b></span>' % (taille, _inline_pango(m.group(2))))
        elif re.match(r"^\s*[-*]\s+", l):
            out.append("  • " + _inline_pango(re.sub(r"^\s*[-*]\s+", "", l)))
        else:
            out.append(_inline_pango(l))
    return "\n".join(out)


NB_CSS = style.tm(b"""
.nb-fond { background-color: transparent; }
.nb-md, .nb-md text { background-color: transparent; }
.nb-carte { background-color: #20242c; border: 1px solid #343a46; border-radius: 10px;
            box-shadow: 0 1px 3px rgba(27,31,36,0.12); }
.nb-carte.nb-encours { border-color: #d4a72c; box-shadow: 0 0 0 2px rgba(212,167,44,0.35); }
.nb-carte.nb-ok { border-left: 4px solid #2da44e; }
.nb-carte.nb-ko { border-left: 4px solid #cf222e; }
.nb-entete { padding: 4px 8px; }
.nb-num { font-family: "Ubuntu Mono", monospace; color: #8b94a5; }
button.nb-run { border-radius: 16px; min-width: 30px; min-height: 30px; padding: 0;
                background-image: none; background-color: #1f6feb; color: #ffffff; border: none; }
button.nb-run:hover { background-color: #388bfd; }
.nb-code, .nb-code text { background-color: #16181d; color: #d7dce5; }
.nb-code { border-radius: 6px; padding: 8px 10px; font-family: "Ubuntu Mono", monospace; }
.nb-sortie, .nb-sortie text { background-color: #101216; color: #d7dce5; }
.nb-sortie { border-radius: 6px; padding: 8px 10px; font-family: "Ubuntu Mono", monospace; }
.nb-barre { padding: 0 0 8px 0; border-bottom: 1px solid @borders; }
.nb-pastille { border-radius: 10px; padding: 2px 10px; background-color: alpha(@theme_fg_color, 0.07); }
""")


_PY_MOTS = (r"\b(?:False|None|True|and|as|assert|async|await|break|class|continue|def|del|elif|else|except|"
            r"finally|for|from|global|if|import|in|is|lambda|nonlocal|not|or|pass|raise|return|try|while|with|yield)\b")


_Q3, _A3 = '"' * 3, "'" * 3


_PY_JETONS = re.compile(
    r"(?P<com>#[^\n]*)"
    r"|(?P<chaine>[rbfRBF]{0,2}(?:" + _Q3 + r"[\s\S]*?" + _Q3 + "|" + _A3 + r"[\s\S]*?" + _A3
    + r"|\"(?:\\.|[^\"\\\n])*\"|'(?:\\.|[^'\\\n])*'))"
    r"|(?P<magie>^[ \t]*[!%][^\n]*)"
    r"|(?P<mot>" + _PY_MOTS + r")"
    r"|(?P<nombre>\b0[xX][0-9a-fA-F]+\b|\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b)"
    r"|(?P<appel>\b[A-Za-z_]\w*(?=\())", re.M)


_PY_COUL = {"com": style.tm("#6c7086"), "chaine": style.tm("#a6e3a1"), "magie": style.tm("#f9e2af"), "mot": style.tm("#cba6f7"),
            "nombre": style.tm("#fab387"), "appel": style.tm("#89b4fa"), "var": style.tm("#f5c2e7")}


_SH_MOTS = (r"\b(?:if|then|else|elif|fi|for|in|do|done|while|until|case|esac|function|return|exit|local|export|"
            r"set|unset|source|cd|echo|printf|test|sudo|trap|shift|read|eval|exec)\b")


_SH_JETONS = re.compile(
    r"(?P<magie>^%%[^\n]*)"
    r"|(?P<com>(?:^|(?<=\s))#[^\n]*)"
    r"|(?P<chaine>\"(?:\\.|[^\"\\])*\"|'[^']*')"
    r"|(?P<var>\$\{[^}]*\}|\$[A-Za-z_]\w*|\$[0-9@#?*!$-])"
    r"|(?P<mot>" + _SH_MOTS + r")"
    r"|(?P<nombre>(?<![\w.-])\d+(?![\w.-]))", re.M)


def py_colorer(buf):
    """Syntax colours of a code cell (Python; lines starting with ! or % as shell)."""
    tt = buf.get_tag_table()
    for nom, coul in _PY_COUL.items():
        if not tt.lookup("py-" + nom):
            buf.create_tag("py-" + nom, foreground=coul,
                           **({"style": Pango.Style.ITALIC} if nom == "com" else {}))
    a, z = buf.get_start_iter(), buf.get_end_iter()
    for nom in _PY_COUL:
        buf.remove_tag_by_name("py-" + nom, a, z)
    txt = buf.get_text(a, z, False)
    jetons = _SH_JETONS if re.match(r"\s*%%(bash|sh|script)", txt) else _PY_JETONS
    for m in jetons.finditer(txt):
        buf.apply_tag_by_name("py-" + m.lastgroup, buf.get_iter_at_offset(m.start()), buf.get_iter_at_offset(m.end()))


_MD_EN_LIGNE = re.compile(
    r"`([^`]+)`"                                   # 1 code
    r"|!\[([^\]]*)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)"   # 2,3 image
    r"|\[((?:[^\]\[]|\[[^\]]*\])+)\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)"   # 4,5 link
    r"|\*\*(.+?)\*\*|__(.+?)__"                    # 6,7 bold
    r"|~~(.+?)~~"                                  # 8 strike
    r"|(?<![\w*])\*([^*\s](?:[^*]*[^*\s])?)\*(?!\w)"   # 9 italic
    r"|(?<![\w_])_([^_\s](?:[^_]*[^_\s])?)_(?!\w)"     # 10 italic
    r"|<(https?://[^>\s]+)>"                       # 11 bare link
    r"|<img\s[^>]*?src=\"([^\"]+)\"[^>]*>"         # 12 html image
    r"|<br\s*/?>"                                  # line break
    r"|</?[a-zA-Z][^>]*>")                         # any other html tag: dropped


def md_segments(t, tags=()):
    """One line of Markdown -> [(text, tags, link, image)]: the inline marks
    interpreted, nested ones included (a link inside bold...)."""
    out, pos = [], 0
    for m in _MD_EN_LIGNE.finditer(t):
        if m.start() > pos:
            out.append((t[pos:m.start()], tags, None, None))
        pos = m.end()
        g = m.groups()
        if g[0] is not None:
            out.append((g[0], tags + ("code",), None, None))
        elif g[2] is not None:
            out.append((g[1] or "", tags, None, g[2]))
        elif g[4] is not None:
            out += [(x, tg + ("lien",), g[4], im) for x, tg, _l, im in md_segments(g[3], tags)]
        elif g[5] is not None or g[6] is not None:
            out += md_segments(g[5] if g[5] is not None else g[6], tags + ("gras",))
        elif g[7] is not None:
            out += md_segments(g[7], tags + ("barre",))
        elif g[8] is not None or g[9] is not None:
            out += md_segments(g[8] if g[8] is not None else g[9], tags + ("ital",))
        elif g[10] is not None:
            out.append((g[10], tags + ("lien",), g[10], None))
        elif g[11] is not None:
            out.append(("", tags, None, g[11]))
        elif m.group(0).lower().startswith("<br"):
            out.append(("\n", tags, None, None))
    if pos < len(t):
        out.append((t[pos:], tags, None, None))
    return out


def md_markup(t):
    """One line of Markdown -> Pango markup for a Gtk.Label (table cells):
    links are real <a href>."""
    out = []
    for txt, tags, lien, image in md_segments(t):
        if image and not txt:
            txt = "[image]"
        x = GLib.markup_escape_text(txt)
        if "code" in tags:
            x = style.tm('<tt><span background="#2b303b" foreground="#e6e9ef">%s</span></tt>') % x
        if "gras" in tags:
            x = "<b>%s</b>" % x
        if "ital" in tags:
            x = "<i>%s</i>" % x
        if "barre" in tags:
            x = "<s>%s</s>" % x
        if lien:
            x = '<a href="%s">%s</a>' % (GLib.markup_escape_text(lien), x)
        out.append(x)
    return "".join(out)


def md_tags(buf):
    """The tags md_buffer writes with (created once per buffer)."""
    if buf.get_tag_table().lookup("h1"):
        return
    mono = "Ubuntu Mono"
    buf.create_tag("h1", weight=Pango.Weight.BOLD, scale=1.7, pixels_above_lines=14, pixels_below_lines=8)
    buf.create_tag("h2", weight=Pango.Weight.BOLD, scale=1.4, pixels_above_lines=14, pixels_below_lines=6)
    buf.create_tag("h3", weight=Pango.Weight.BOLD, scale=1.18, pixels_above_lines=10, pixels_below_lines=4)
    buf.create_tag("h4", weight=Pango.Weight.BOLD, pixels_above_lines=8, pixels_below_lines=2)
    buf.create_tag("code", family=mono, background=style.tm("#2b303b"), foreground=style.tm("#e6e9ef"))
    buf.create_tag("bloc", family=mono, paragraph_background=style.tm("#20242c"), foreground=style.tm("#d7dce5"),
                   wrap_mode=Gtk.WrapMode.NONE, left_margin=28, right_margin=16)
    buf.create_tag("table", family=mono, wrap_mode=Gtk.WrapMode.NONE)
    buf.create_tag("gras", weight=Pango.Weight.BOLD)
    buf.create_tag("ital", style=Pango.Style.ITALIC)
    buf.create_tag("barre", strikethrough=True)
    buf.create_tag("lien", foreground=style.tm("#6cb0ff"), underline=Pango.Underline.SINGLE)
    buf.create_tag("cite", left_margin=34, style=Pango.Style.ITALIC, foreground=style.tm("#a9b1c0"),
                   paragraph_background=style.tm("#20242c"), pixels_above_lines=3, pixels_below_lines=3)
    buf.create_tag("regle", foreground=style.tm("#586070"), justification=Gtk.Justification.CENTER)
    buf.create_tag("para", pixels_below_lines=7)
    for k in range(4):
        buf.create_tag("puce%d" % k, left_margin=30 + 24 * k, indent=-14, pixels_below_lines=2)
    buf.create_tag("trouve", background=style.tm("#ffe066"), foreground=style.tm("#16181d"))


def md_buffer(buf, texte, vue=None, base=None, ouvrir=None):
    """Markdown page -> TextBuffer, INTERPRETED: headings, paragraphs (soft
    line breaks joined), bold/italic/strike/code, links (clickable through
    buf.md_liens: tag -> target), quotes, rules, nested and numbered lists,
    task boxes, fenced code, images (local files, shown in the page) and
    TABLES - real grids of cells when the view is given (child anchors),
    aligned text otherwise. base: directory the page's relative paths start
    from. ouvrir(target): called by a click on a link in a table cell."""
    md_tags(buf)
    buf.set_text("")
    buf.md_liens = {}
    largeur = 900

    def fin():
        return buf.get_end_iter()

    def image(src, alt):
        if re.match(r"^[a-z]+://", src):
            return False
        f = os.path.normpath(os.path.join(base or "", src.split("#")[0]))
        try:
            from gi.repository import GdkPixbuf
            pb = GdkPixbuf.Pixbuf.new_from_file(f)
            if pb.get_width() > largeur:
                pb = pb.scale_simple(largeur, int(pb.get_height() * largeur / pb.get_width()),
                                     GdkPixbuf.InterpType.BILINEAR)
            buf.insert_pixbuf(fin(), pb)
            return True
        except Exception:                                    # noqa: BLE001 - no image: its caption
            return False

    def ecrire(t, *tags):
        if tags:
            buf.insert_with_tags_by_name(fin(), t, *tags)
        else:
            buf.insert(fin(), t)

    def en_ligne(t, *tags):
        for txt, tg, lien, img in md_segments(t):
            if img is not None and image(img, txt):
                continue
            if img is not None:
                txt, tg = "[%s]" % (txt or os.path.basename(img)), tg + ("ital",)
                lien = lien or img
            if not txt:
                continue
            noms = list(dict.fromkeys(tags + tg))
            if lien:
                tag = buf.create_tag(None)
                buf.md_liens[tag] = lien
                buf.insert_with_tags(fin(), txt, tag, *[buf.get_tag_table().lookup(n) for n in noms])
            else:
                ecrire(txt, *noms)

    def cellules(l):
        l = l.strip()
        l = l[1:] if l.startswith("|") else l
        l = l[:-1] if l.endswith("|") and not l.endswith("\\|") else l
        return [c.strip().replace("\\|", "|") for c in re.split(r"(?<!\\)\|", l)]

    def tableau(lignes):
        def sep(l):
            return re.match(r"^\s*\|?[\s:|-]*-[\s:|-]*\|?\s*$", l) is not None

        rangs = [cellules(l) for l in lignes if not sep(l)]
        entete = len(lignes) > 1 and sep(lignes[1])
        if entete and rangs and not any(rangs[0]):          # « | | | » : a table without header
            rangs, entete = rangs[1:], False
        if not rangs:
            return
        ncol = max(len(r) for r in rangs)
        if vue is None:
            brut = [[re.sub(r"<[^>]+>", "", "".join(x for x, *_ in md_segments(c))) for c in r] for r in rangs]
            larg = [max(len(r[i]) if i < len(r) else 0 for r in brut) for i in range(ncol)]
            for k, r in enumerate(brut):
                ecrire("  ".join((r[i] if i < len(r) else "").ljust(larg[i]) for i in range(ncol)).rstrip() + "\n",
                       *(("table", "gras") if entete and k == 0 else ("table",)))
            return
        grille = Gtk.Grid(column_spacing=0, row_spacing=0)
        grille.get_style_context().add_class("md-table")
        # a wrapped label takes its MINIMUM width inside a text view: each
        # column is given its width in characters - its longest cell, within
        # a budget shared in proportion when the table is too wide
        def large(c):          # code is set in a wider face than the text the widths are counted in
            return int(sum(len(x) * (1.3 if "code" in tg else 1.0) for x, tg, *_ in md_segments(c)))

        longs = [max([large(r[i]) if i < len(r) else 0 for r in rangs] + [3]) + 2 for i in range(ncol)]
        budget = 118 - 2 * ncol
        if sum(longs) > budget:
            longs = [max(8, min(n, int(budget * n / sum(longs)))) for n in longs]
        for k, r in enumerate(rangs):
            for i in range(ncol):
                c = r[i] if i < len(r) else ""
                lab = Gtk.Label(xalign=0, yalign=0, wrap=True, selectable=True)
                lab.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
                lab.set_width_chars(longs[i])
                lab.set_max_width_chars(longs[i])
                lab.set_markup(("<b>%s</b>" % md_markup(c)) if entete and k == 0 else md_markup(c))
                if ouvrir:
                    lab.connect("activate-link", lambda _l, uri: (ouvrir(uri), True)[1])
                cadre = Gtk.EventBox()
                cadre.get_style_context().add_class("md-tete" if entete and k == 0 else
                                                    ("md-pair" if k % 2 else "md-impair"))
                lab.set_margin_start(8), lab.set_margin_end(8), lab.set_margin_top(5), lab.set_margin_bottom(5)
                cadre.add(lab)
                grille.attach(cadre, i, k, 1, 1)
        ancre = buf.create_child_anchor(fin())
        vue.add_child_at_anchor(grille, ancre)
        grille.show_all()
        ecrire("\n")

    lignes = texte.replace("\r\n", "\n").split("\n")
    para, n, i = [], len(lignes), 0

    def vider():
        if para:
            en_ligne(" ".join(x.strip() for x in para), "para")
            ecrire("\n", "para")
            del para[:]

    while i < n:
        l = lignes[i]
        nu = l.strip()
        if nu.startswith("```") or nu.startswith("~~~"):
            vider()
            cloture = nu[:3]
            i += 1
            while i < n and not lignes[i].strip().startswith(cloture):
                ecrire(lignes[i] + "\n", "bloc")
                i += 1
            i += 1
            ecrire("\n")
            continue
        if nu.startswith("<!--"):
            vider()
            while i < n and "-->" not in lignes[i]:
                i += 1
            i += 1
            continue
        if not nu:
            vider()
            i += 1
            continue
        m = re.match(r"^(#{1,6})\s+(.*?)\s*#*\s*$", l)
        if m:
            vider()
            h = {1: "h1", 2: "h2", 3: "h3"}.get(len(m.group(1)), "h4")
            en_ligne(m.group(2), h)
            ecrire("\n", h)
            i += 1
            continue
        if re.match(r"^\s*([-*_])(\s*\1){2,}\s*$", l):
            vider()
            ecrire("─" * 60 + "\n", "regle")
            i += 1
            continue
        if nu.startswith("|") or (i + 1 < n and "|" in l and re.match(r"^\s*\|?\s*:?-{2,}[\s:|-]*$", lignes[i + 1])):
            vider()
            bloc = []
            while i < n and lignes[i].strip() and "|" in lignes[i]:
                bloc.append(lignes[i])
                i += 1
            tableau(bloc)
            continue
        if nu.startswith(">"):
            vider()
            cit = []
            while i < n and lignes[i].strip().startswith(">"):
                cit.append(re.sub(r"^\s*>\s?", "", lignes[i]))
                i += 1
            en_ligne(" ".join(x.strip() for x in cit), "cite")
            ecrire("\n", "cite")
            ecrire("\n")
            continue
        m = re.match(r"^(\s*)([-*+]|\d+[.)])\s+(.*)", l)
        if m:
            vider()
            niveau = min(3, len(m.group(1).replace("\t", "    ")) // 2)
            corps = m.group(3)
            # continuation lines of the item
            while i + 1 < n and lignes[i + 1].strip() and re.match(r"^\s+\S", lignes[i + 1]) \
                    and not re.match(r"^\s*([-*+]|\d+[.)])\s+", lignes[i + 1]) \
                    and not lignes[i + 1].strip().startswith(("```", "|", ">")):
                i += 1
                corps += " " + lignes[i].strip()
            marque = "•◦▪▫"[niveau] if m.group(2) in "-*+" else m.group(2)
            c = re.match(r"^\[([ xX])\]\s+(.*)", corps)
            if c:
                marque, corps = ("☑" if c.group(1) != " " else "☐"), c.group(2)
            en_ligne("%s %s" % (marque, corps), "puce%d" % niveau)
            ecrire("\n", "puce%d" % niveau)
            i += 1
            continue
        para.append(l)
        i += 1
    vider()
