# -*- coding: utf-8 -*-
"""Continuous Texture - PDF print report (Charstin layout) and cut-line DXF."""
import math, os, time

try:
    from PySide6 import QtCore, QtGui
except ImportError:
    from PySide2 import QtCore, QtGui


def f1(v):
    s = '%.1f' % v
    return s[:-2] if s.endswith('.0') else s


def chains(lines):
    """Joins single outline lines into closed lines."""
    key = lambda p: (round(p[0], 2), round(p[1], 2))
    nb, pt = {}, {}
    for a, b in lines:
        u, v = key(a), key(b)
        if u != v:
            pt[u], pt[v] = a, b
            nb.setdefault(u, []).append(v)
            nb.setdefault(v, []).append(u)
    out = []
    while nb:
        s = next(iter(nb))
        c, i = [s], s
        while nb.get(i):
            j = nb[i].pop()
            nb[j].remove(i)
            if not nb[i]:
                del nb[i]
            if not nb.get(j):
                nb.pop(j, None)
            i = j
            c.append(i)
        q = [pt[k] for k in (c[:-1] if c[0] == c[-1] else c)]
        r = []                                      # leave out points in the middle of a straight line
        for k in range(len(q)):
            a, b, d = q[k - 1], q[k], q[(k + 1) % len(q)]
            L = math.hypot(d[0] - a[0], d[1] - a[1]) or 1.0
            if abs((b[0] - a[0]) * (d[1] - a[1]) - (b[1] - a[1]) * (d[0] - a[0])) / L > 0.005:
                r.append(b)
        if len(r) > 2:
            out.append(r)
    return out


def dxf(path, items, extra):
    """items = [(name, piece, folder)]. Faces in true size, one folder per row."""
    o = []

    def g(*a):
        for k in range(0, len(a), 2):
            o.append('%d\n%s' % (a[k], ('%.4f' % a[k + 1]) if isinstance(a[k + 1], float) else a[k + 1]))

    def poly(P, lay):
        g(0, 'POLYLINE', 8, lay, 66, 1, 10, 0.0, 20, 0.0, 30, 0.0, 70, 1)
        for x, y in P:
            g(0, 'VERTEX', 8, lay, 10, float(x), 20, float(y), 30, 0.0)
        g(0, 'SEQEND', 8, lay)
    lay = [('FACE_SIZE', 1), ('PRINT_SIZE', 8), ('TEXT', 7)]
    g(0, 'SECTION', 2, 'HEADER', 9, '$ACADVER', 1, 'AC1009', 0, 'ENDSEC', 0, 'SECTION', 2, 'TABLES',
      0, 'TABLE', 2, 'LTYPE', 70, 1, 0, 'LTYPE', 2, 'CONTINUOUS', 70, 0, 3, 'Solid line', 72, 65, 73, 0, 40, 0.0, 0, 'ENDTAB',
      0, 'TABLE', 2, 'LAYER', 70, len(lay))
    for n, c in lay:
        g(0, 'LAYER', 2, n, 70, 0, 62, c, 6, 'CONTINUOUS')
    g(0, 'ENDTAB', 0, 'ENDSEC', 0, 'SECTION', 2, 'ENTITIES')
    rows = {}
    for it in items:
        rows.setdefault((it[2], it[1].folder), []).append(it)
    y = 0.0
    for r in rows.values():
        h, x = max(p.h for _, p, _ in r), 0.0
        for name, p, _ in r:
            for c in chains(p.outline):
                poly([(x + a, y - b) for a, b in c], 'FACE_SIZE')
            if extra:
                e = extra
                poly([(x - e, y - p.h - e), (x + p.w + e, y - p.h - e), (x + p.w + e, y + e), (x - e, y + e)], 'PRINT_SIZE')
            t = '%s  %s x %s' % (name.encode('ascii', 'replace').decode(), f1(p.w), f1(p.h))
            g(0, 'TEXT', 8, 'TEXT', 10, float(x), 20, float(y + extra + 12), 30, 0.0, 40, 14.0, 1, t)
            x += max(p.w, 9.5 * len(t)) + 120
        y -= h + 160
    g(0, 'ENDSEC', 0, 'EOF')
    with open(path, 'w') as f:
        f.write('\n'.join(o) + '\n')


class Report(object):
    """A4 landscape pages with the dark Charstin band on the left."""

    def __init__(self, path, assets, logo, project):
        self.a, self.logo, self.project, self.n = assets, logo, project, 0
        self.w = QtGui.QPdfWriter(path)
        self.w.setResolution(254)                   # 10 dots = 1 mm
        self.w.setTitle(project)
        self.w.setPageLayout(QtGui.QPageLayout(QtGui.QPageSize(QtGui.QPageSize.A4), QtGui.QPageLayout.Landscape, QtCore.QMarginsF(0, 0, 0, 0)))
        self.p = QtGui.QPainter(self.w)
        self.p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        self.p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)

    def font(self, mm, bold=False):
        f = QtGui.QFont('Segoe UI')
        f.setStyleHint(QtGui.QFont.SansSerif)
        f.setPixelSize(int(mm * 10))
        f.setBold(bold)
        self.p.setFont(f)

    def text(self, x, y, w, h, s, mm=3.2, bold=False, col='#1c1c1e', al=QtCore.Qt.AlignLeft):
        self.font(mm, bold)
        self.p.setPen(QtGui.QColor(col))
        self.p.drawText(QtCore.QRectF(x * 10, y * 10, w * 10, h * 10), int(al) | int(QtCore.Qt.AlignVCenter) if isinstance(al, int) else al | QtCore.Qt.AlignVCenter, s)

    def fill(self, x, y, w, h, col): self.p.fillRect(QtCore.QRectF(x * 10, y * 10, w * 10, h * 10), QtGui.QColor(col))

    def page(self, title, sub):
        if self.n:
            self.w.newPage()
        self.n += 1
        self.fill(0, 0, 24, 210, '#1c1c1e')
        self.fill(24, 0, 1, 210, '#ffcc00')
        self.p.drawImage(QtCore.QRectF(30, 50, 180, 180), self.logo)
        for s, mm, b, c, y in ((self.a.COMPANY + '   |   ' + self.a.LINE, 2.9, True, '#ffffff', 76), (self.a.CONTACT, 2.2, False, '#ffcc00', 164)):
            self.p.save()
            self.p.translate(120, y * 10)
            self.p.rotate(-90)
            self.font(mm, b)
            self.p.setPen(QtGui.QColor(c))
            self.p.drawText(QtCore.QRectF(-600, -50, 1200, 100), QtCore.Qt.AlignCenter, s)
            self.p.restore()
        self.text(33, 9, 200, 9, title, 6.4, True)
        self.text(33, 18, 240, 6, sub, 3.1, col='#66666c')
        self.text(240, 9, 48, 9, 'Page %d' % self.n, 3.1, col='#66666c', al=QtCore.Qt.AlignRight)
        self.fill(33, 26, 255, 0.6, '#ffcc00')

    def cover(self, facts, draw):
        """facts = [(label, value)], draw(painter, rect) paints the unrolled layout."""
        self.page(self.project.upper(), 'UV PRINT PACKAGE')
        for k, (a, b) in enumerate(facts):
            x, y = 33 + (k % 4) * 64, 31 + (k // 4) * 12
            self.text(x, y, 62, 5, a, 2.6, col='#8a8a90')
            self.text(x, y + 4.5, 62, 6, b, 3.5, True)
        top = 34 + ((len(facts) + 3) // 4) * 12
        self.p.save()
        self.font(3)
        draw(self.p, QtCore.QRectF(330, top * 10, 2550, (200 - top) * 10))
        self.p.restore()

    def faces(self, rows):
        """rows = [(image, name, folder, w, h, print w, print h, dpi, px, py, up)]"""
        for s in range(0, len(rows), 8):
            self.page('FACES FOR PRINTING', self.project)
            for x, t in ((58, 'Face'), (124, 'Folder'), (148, 'Face size mm'), (184, 'Print size mm'), (220, 'Pixels'), (252, 'dpi'), (264, 'Top points to')):
                self.text(x, 28, 40, 7, t, 2.8, True, '#66666c')
            for k, r in enumerate(rows[s:s + 8]):
                y = 36 + k * 20.5
                if k % 2 == 0:
                    self.fill(33, y, 255, 20.5, '#f4f4f1')
                im = r[0]
                z = min(21.0 / im.width(), 17.5 / im.height())
                w, h = im.width() * z, im.height() * z
                self.p.drawImage(QtCore.QRectF((45.5 - w / 2) * 10, (y + 10.25 - h / 2) * 10, w * 10, h * 10), im)
                for x, t, b in ((58, r[1].replace('_', ' '), True), (124, r[2], False), (148, '%s x %s' % (f1(r[3]), f1(r[4])), True),
                                (184, '%s x %s' % (f1(r[5]), f1(r[6])), False), (220, '%d x %d' % (r[8], r[9]), False), (252, '%d' % r[7], False), (264, r[10], False)):
                    self.text(x, y, 66, 20.5, t, 3.1, b)
            self.text(33, 201, 255, 6, 'Print at 100 % size. No "fit to page", no mirror.', 3, True)

    def end(self): self.p.end()
