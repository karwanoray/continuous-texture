# -*- coding: utf-8 -*-
"""Continuous Texture - look of the window and the live layout view."""
import base64, math, os, tempfile

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets

YEL, DARK = '#ffcc00', '#1c1c1e'
QSS = '''
QDialog, QWidget#page { background:#232326; }
QWidget { color:#e6e6e8; font-family:"Segoe UI","Inter","Arial"; font-size:12px; }
QWidget#head { background:#1c1c1e; border-bottom:2px solid #ffcc00; }
QLabel { background:transparent; }
QLabel#title { font-size:17px; font-weight:600; color:#ffffff; }
QLabel#sub, QLabel#dim { color:#9a9aa0; font-size:11px; }
QLabel#ver { color:#1c1c1e; background:#ffcc00; border-radius:9px; padding:2px 9px; font-weight:600; font-size:11px; }
QLabel#cap { color:#ffcc00; font-size:11px; font-weight:600; }
QLabel#stat { background:#1c1c1e; border:1px solid #37373b; border-radius:5px; padding:7px 10px; }
QTabWidget::pane { border:0; border-top:1px solid #3a3a3e; }
QTabBar { background:transparent; }
QTabBar::tab { background:transparent; color:#9a9aa0; padding:9px 13px; font-weight:600; font-size:11px; border-bottom:2px solid transparent; }
QTabBar::tab:hover { color:#ffffff; }
QTabBar::tab:selected { color:#ffffff; border-bottom:2px solid #ffcc00; }
QLineEdit, QDoubleSpinBox, QSpinBox, QComboBox, QPlainTextEdit, QTableWidget {
  background:#18181a; border:1px solid #3f3f44; border-radius:4px; padding:4px 7px; selection-background-color:#ffcc00; selection-color:#1c1c1e; }
QLineEdit:focus, QDoubleSpinBox:focus, QSpinBox:focus, QComboBox:focus { border:1px solid #ffcc00; }
QLineEdit:disabled, QDoubleSpinBox:disabled, QSpinBox:disabled, QComboBox:disabled { color:#66666c; background:#202022; }
QComboBox::drop-down { border:0; width:20px; }
QComboBox::down-arrow { image:url(%ARROW%); width:9px; height:6px; }
QComboBox QAbstractItemView { background:#18181a; border:1px solid #3f3f44; selection-background-color:#ffcc00; selection-color:#1c1c1e; outline:0; }
QCheckBox { spacing:8px; background:transparent; }
QCheckBox:disabled { color:#66666c; }
QCheckBox::indicator, QTableWidget::indicator { width:14px; height:14px; border:1px solid #66666c; border-radius:3px; background:#18181a; }
QCheckBox::indicator:checked, QTableWidget::indicator:checked { background:#ffcc00; border:1px solid #ffcc00; image:url(%CHECK%); }
QPushButton { background:#343438; border:1px solid #46464b; border-radius:4px; padding:6px 12px; }
QPushButton:hover { background:#3f3f44; border:1px solid #5a5a60; }
QPushButton:pressed { background:#2a2a2d; }
QPushButton:disabled { color:#66666c; background:#28282b; border:1px solid #343438; }
QPushButton#main { background:#ffcc00; color:#1c1c1e; border:0; font-weight:600; font-size:13px; padding:10px; }
QPushButton#main:hover { background:#ffd83d; }
QPushButton#main:pressed { background:#e0b400; }
QPushButton#main:disabled { background:#4a4530; color:#85806a; }
QPushButton#flat { background:transparent; border:0; color:#9a9aa0; padding:5px 6px; }
QPushButton#flat:hover { color:#ffcc00; }
QPushButton#flat:disabled { color:#505055; }
QSlider { background:transparent; }
QSlider::groove:horizontal { height:4px; background:#3f3f44; border-radius:2px; }
QSlider::sub-page:horizontal { background:#3f3f44; border-radius:2px; }
QSlider::handle:horizontal { width:12px; height:12px; margin:-4px 0; border-radius:6px; background:#ffcc00; }
QProgressBar { background:#18181a; border:0; border-radius:3px; height:6px; max-height:6px; }
QProgressBar::chunk { background:#ffcc00; border-radius:3px; }
QTableWidget { padding:0; gridline-color:#2c2c30; }
QTableWidget::item { padding:2px 4px; }
QTableWidget::item:selected { background:#3a3728; color:#ffffff; }
QHeaderView { background:#18181a; }
QHeaderView::section { background:#2a2a2d; color:#9a9aa0; border:0; padding:5px; font-size:11px; }
QScrollBar:vertical { background:#1c1c1e; width:9px; margin:0; }
QScrollBar::handle:vertical { background:#4a4a50; border-radius:4px; min-height:24px; }
QScrollBar::add-line, QScrollBar::sub-line { height:0; width:0; }
QToolTip { background:#1c1c1e; color:#e6e6e8; border:1px solid #ffcc00; padding:4px; }
'''


def style():
    """Style text, with two small pictures written to the temp folder."""
    d = os.path.join(tempfile.gettempdir(), 'continuous_texture_ui')
    if not os.path.isdir(d):
        os.makedirs(d)
    q = QSS
    for n, pts, col, w, h in (('ARROW', ((1, 1), (9, 10), (17, 1)), '#9a9aa0', 18, 12), ('CHECK', ((5, 14), (11, 20), (23, 7)), DARK, 28, 28)):
        im = QtGui.QImage(w, h, QtGui.QImage.Format_ARGB32_Premultiplied)
        im.fill(QtGui.QColor(0, 0, 0, 0))
        p = QtGui.QPainter(im)
        p.setRenderHint(QtGui.QPainter.Antialiasing)
        pen = QtGui.QPen(QtGui.QColor(col))
        pen.setWidthF(3.2)
        p.setPen(pen)
        p.drawPolyline(QtGui.QPolygonF([QtCore.QPointF(*a) for a in pts]))
        p.end()
        f = os.path.join(d, n.lower() + '.png')
        im.save(f)
        q = q.replace('%' + n + '%', f.replace('\\', '/'))
    return q


def logo(assets):
    im = QtGui.QImage()
    im.loadFromData(QtCore.QByteArray(base64.b64decode(assets.LOGO)))
    return im


def pretty(s): return s.replace('_', ' ')


class Layout(object):
    """Outline of one unrolled model, prepared once for drawing."""

    def __init__(self, job, pieces):
        self.box, self.kind = job.R.box, job.R.kind
        self.path, self.lines, self.labels = QtGui.QPainterPath(), [], []
        self.path.setFillRule(QtCore.Qt.WindingFill)
        key = lambda p: (round(p[0], 2), round(p[1], 2))
        for pc in pieces:
            if pc.group in ('inside', 'end'):
                continue                            # the inside lies behind the outside on the flat pattern
            use, n, cx, cy = {}, 0, 0.0, 0.0
            for i in pc.ids:
                q = [job.R.pts[k] for k in job.R.faces[i]]
                a = sum(q[k - 1][0] * q[k][1] - q[k][0] * q[k - 1][1] for k in range(len(q)))
                self.path.addPolygon(QtGui.QPolygonF([QtCore.QPointF(*c) for c in (q if a > 0 else q[::-1])]))
                self.path.closeSubpath()
                for k in range(len(q)):
                    e = tuple(sorted((key(q[k - 1]), key(q[k]))))
                    use[e] = use.get(e, 0) + 1
            E = [e for e, c in use.items() if c == 1]
            self.lines += E
            X, Y = [p[0] for e in E for p in e], [p[1] for e in E for p in e]
            if X:
                self.labels.append(((min(X) + max(X)) / 2, (min(Y) + max(Y)) / 2, max(X) - min(X), max(Y) - min(Y), pretty(pc.base).replace(' OUTSIDE', '')))


def paint(p, rect, lay, pl, pic, mirror, light=False, dims=True):
    """Draws the image on the unrolled shape. Returns the scale (pixels per mm) and the offset."""
    x0, y0, x1, y1 = lay.box
    m = 46 if dims else 8
    k = min((rect.width() - 2 * m) / (x1 - x0), (rect.height() - 2 * m) / (y1 - y0))
    if k <= 0:
        return 1.0, 0.0, 0.0
    ox = rect.left() + (rect.width() - k * (x1 - x0)) / 2 - k * x0
    oy = rect.top() + (rect.height() - k * (y1 - y0)) / 2 - k * y0
    to = QtGui.QTransform(k, 0, 0, k, ox, oy)
    a, b, c = pl.flat(0, 1), pl.flat(1, 1), pl.flat(0, 0)           # image corners on the flat shape
    W, H = float(pic.width()), float(pic.height())
    cs = [pl.uv(q) for q in ((x0, y0), (x1, y0), (x0, y1), (x1, y1))]
    r = [(int(math.floor(min(q[i] for q in cs) - 0.02)), int(math.ceil(max(q[i] for q in cs) + 0.02))) for i in (0, 1)]
    if (r[0][1] - r[0][0]) * (r[1][1] - r[1][0]) > 900:
        r = [(0, 1), (0, 1)]

    def image():
        for i in range(*r[0]):
            for j in range(*r[1]):
                mi, mj = mirror and i % 2, mirror and j % 2
                ux, uy, vx, vy = b[0] - a[0], b[1] - a[1], c[0] - a[0], c[1] - a[1]
                sx, sy = a[0] + ux * (i + (1 if mi else 0)) - vx * (j - (1 if mj else 0)), a[1] + uy * (i + (1 if mi else 0)) - vy * (j - (1 if mj else 0))
                fi, fj = -1 if mi else 1, -1 if mj else 1
                p.save()
                p.setTransform(QtGui.QTransform(ux * fi / W, uy * fi / W, vx * fj / H, vy * fj / H, sx, sy) * to * base)
                p.drawImage(0, 0, pic)
                p.restore()
    base = p.transform()
    p.save()
    p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)
    if not light:
        p.setClipRect(rect)
        p.setOpacity(0.16)
        image()
        p.setOpacity(1)
    p.setClipPath(to.map(lay.path))
    image()
    p.restore()
    p.setRenderHint(QtGui.QPainter.Antialiasing, True)
    pen = QtGui.QPen(QtGui.QColor(YEL))
    pen.setWidthF(1.2)
    pen.setStyle(QtCore.Qt.DashLine)
    p.setPen(pen)
    for u, v in lay.lines:
        p.drawLine(to.map(QtCore.QPointF(*u)), to.map(QtCore.QPointF(*v)))
    f = QtGui.QFont(p.font())
    f.setPixelSize(max(9, int(11 * (rect.height() / 420.0 if light else 1))))
    p.setFont(f)
    fm = QtGui.QFontMetricsF(f)
    for x, y, w, h, s in lay.labels:
        tw, q = fm.boundingRect(s).width() + 12, to.map(QtCore.QPointF(x, y))
        turn = tw > w * k and h * k > tw
        if (tw > w * k and not turn) or min(w, h) * k < fm.height() * 0.9:
            continue
        p.save()
        p.translate(q)
        if turn:
            p.rotate(-90)
        g = QtCore.QRectF(-tw / 2, -fm.height() / 2, tw, fm.height())
        p.setPen(QtCore.Qt.NoPen)
        p.setBrush(QtGui.QColor(28, 28, 30, 190))
        p.drawRoundedRect(g, 3, 3)
        p.setPen(QtGui.QColor('#ffffff'))
        p.drawText(g, QtCore.Qt.AlignCenter, s)
        p.restore()
    if dims:
        d = [(0.0, lay.box[2] - lay.box[0])]
        A, B = to.map(QtCore.QPointF(x0, y0)), to.map(QtCore.QPointF(x1, y1))
        size_lines(p, A.x(), A.y(), B.x(), B.y(), x1 - x0, y1 - y0, '#333333' if light else '#b8b8be')
    return k, ox, oy


def size_lines(p, x0, y0, x1, y1, w, h, col):
    """Width above, height left."""
    f1 = lambda v: ('%.1f' % v).replace('.0', '') if abs(v - round(v)) < 0.05 else '%.1f' % v
    pen = QtGui.QPen(QtGui.QColor(col))
    pen.setWidthF(1)
    p.setPen(pen)
    L = lambda a, b, c, d: p.drawLine(QtCore.QPointF(a, b), QtCore.QPointF(c, d))
    g = p.fontMetrics().height()
    y, x = y0 - g, x0 - g
    L(x0, y, x1, y)
    L(x, y0, x, y1)
    for q in (x0, x1):
        L(q, y - 4, q, y + 4)
    for q in (y0, y1):
        L(x - 4, q, x + 4, q)
    p.drawText(QtCore.QRectF(x0 - 60, y - g - 4, x1 - x0 + 120, g + 2), QtCore.Qt.AlignCenter, f1(w) + ' mm')
    p.save()
    p.translate(x - g / 2.0 - 4, (y0 + y1) / 2)
    p.rotate(-90)
    p.drawText(QtCore.QRectF(-100, -g / 2.0 - 1, 200, g + 2), QtCore.Qt.AlignCenter, f1(h) + ' mm')
    p.restore()


class Canvas(QtWidgets.QWidget):
    """Live view. Drag = move, wheel = scale, Ctrl + wheel = rotate, double click = reset."""
    moved = QtCore.Signal(float, float)
    scaled = QtCore.Signal(float)
    turned = QtCore.Signal(float)
    cleared = QtCore.Signal()

    def __init__(self, parent=None):
        super(Canvas, self).__init__(parent)
        self.setMinimumSize(480, 340)
        self.lay = self.pl = self.pic = self.face = None
        self.mirror, self.k, self.last, self.title = False, 1.0, None, ''
        self.setSizePolicy(QtWidgets.QSizePolicy.Expanding, QtWidgets.QSizePolicy.Expanding)

    def show_layout(self, lay, pl, pic, mirror):
        self.lay, self.pl, self.pic, self.mirror, self.face = lay, pl, pic, mirror, None
        self.setCursor(QtCore.Qt.OpenHandCursor)
        self.update()

    def show_face(self, piece, image, up):
        self.face, self.up = (piece, image), up
        self.setCursor(QtCore.Qt.ArrowCursor)
        self.update()

    def clear(self):
        self.lay = self.face = None
        self.setCursor(QtCore.Qt.ArrowCursor)
        self.update()

    def paintEvent(self, _):
        p = QtGui.QPainter(self)
        r = QtCore.QRectF(self.rect())
        p.fillRect(r, QtGui.QColor('#18181a'))
        p.setRenderHint(QtGui.QPainter.Antialiasing, True)
        small = QtGui.QColor('#808086')
        if self.face:
            pc, im = self.face
            q = r.adjusted(56, 62, -30, -44)
            k = min(q.width() / pc.w, q.height() / pc.h)
            g = QtCore.QRectF(q.center().x() - pc.w * k / 2, q.center().y() - pc.h * k / 2, pc.w * k, pc.h * k)
            p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)
            p.drawImage(g, im)
            size_lines(p, g.left(), g.top(), g.right(), g.bottom(), pc.w, pc.h, '#b8b8be')
            p.setPen(QtGui.QColor(YEL))
            p.drawText(r.adjusted(12, 8, -12, 0), QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop, pretty(pc.name))
            p.setPen(small)
            p.drawText(r.adjusted(12, 0, -12, -10), QtCore.Qt.AlignLeft | QtCore.Qt.AlignBottom, 'Seen from outside. Top of the image points to: %s' % pc.up)
        elif self.lay:
            self.k = paint(p, r.adjusted(0, 14, 0, -18), self.lay, self.pl, self.pic, self.mirror)[0]
            p.setPen(QtGui.QColor(YEL))
            p.drawText(r.adjusted(12, 8, -12, 0), QtCore.Qt.AlignLeft | QtCore.Qt.AlignTop, 'UNROLLED LAYOUT')
            p.setPen(small)
            p.drawText(r.adjusted(12, 0, -12, -8), QtCore.Qt.AlignLeft | QtCore.Qt.AlignBottom, 'Drag: move     Wheel: scale     Ctrl + wheel: rotate     Double click: reset')
        else:
            p.setPen(small)
            p.drawText(r, QtCore.Qt.AlignCenter, 'Select your model in 3ds Max\nand press  Make texture continuous')
        p.end()

    def mousePressEvent(self, e):
        if self.lay and not self.face and e.button() == QtCore.Qt.LeftButton:
            self.last = e.pos()
            self.setCursor(QtCore.Qt.ClosedHandCursor)

    def mouseMoveEvent(self, e):
        if self.last is not None:
            d = e.pos() - self.last
            self.last = e.pos()
            self.moved.emit(d.x() / self.k, d.y() / self.k)

    def mouseReleaseEvent(self, _):
        if self.last is not None:
            self.last = None
            self.setCursor(QtCore.Qt.OpenHandCursor)

    def mouseDoubleClickEvent(self, _):
        if self.lay and not self.face:
            self.last = None
            self.cleared.emit()

    def wheelEvent(self, e):
        if self.lay and not self.face:
            n = (e.angleDelta().y() or e.angleDelta().x()) / 120.0
            (self.turned if e.modifiers() & QtCore.Qt.ControlModifier else self.scaled).emit(n)
            e.accept()
