# -*- coding: utf-8 -*-
"""Continuous Texture - export of every surface as a true-size image for UV printing."""
import csv, math, os, re, struct

try:
    from PySide6 import QtCore, QtGui
except ImportError:
    from PySide2 import QtCore, QtGui

KEY = 0.02                     # mm, points closer than this are the same point
SMOOTH = math.cos(math.radians(35))
FLAT = math.cos(math.radians(0.3))
PX = {'2K': 2048, '4K': 4096, '8K': 8192}


def f1(v):
    s = '%.1f' % v
    return s[:-2] if s.endswith('.0') else s


# ------------------------------------------------------------------ separate the surfaces
class Piece(object):
    """One surface: tris = [((x, y) mm * 3, (u, v) * 3)], x right, y down, 0,0 = top left corner of the surface."""
    name = folder = group = up = ''
    w = h = 0.0
    tris = outline = ids = None
    note = ''


def surfaces(core, V, F, R, mode):
    """mode 'flat': flat parts and round corners apart. mode 'roll': parts joined by a round corner stay one piece."""
    key, grid = [], {}
    for v in V:
        c = tuple(int(math.floor(a / KEY)) for a in v)
        hit = None
        for i in (-1, 0, 1):
            for j in (-1, 0, 1):
                for k in (-1, 0, 1):
                    for q in grid.get((c[0] + i, c[1] + j, c[2] + k), ()):
                        if core.size(core.sub(V[q], v)) < KEY:
                            hit = key[q]
        key.append(len(key) if hit is None else hit)
        grid.setdefault(c, []).append(len(key) - 1)
    N, A = [], []
    for f in F:
        a = core.area_vec([V[i] for i in f])
        N.append(core.unit(a))
        A.append(core.size(a))
    edge = {}
    for fi, f in enumerate(F):
        if A[fi] <= 1e-6:
            continue
        for k in range(len(f)):
            a, b = key[f[k]], key[f[(k + 1) % len(f)]]
            if a != b:
                edge.setdefault((min(a, b), max(a, b)), []).append((fi, k))
    link = [[] for _ in F]
    for L in edge.values():
        if len(L) == 2:
            (a, _), (b, _) = L
            c = core.dot(N[a], N[b])
            if c > SMOOTH:
                link[a].append((b, c))
                link[b].append((a, c))

    def flood(ok):
        lab, n = [-1] * len(F), 0
        for s in sorted(range(len(F)), key=lambda i: -A[i]):
            if lab[s] >= 0 or A[s] <= 1e-6:
                continue
            lab[s], st = n, [s]
            while st:
                i = st.pop()
                for j, c in link[i]:
                    if lab[j] < 0 and ok(s, i, j, c):
                        lab[j] = n
                        st.append(j)
            n += 1
        return lab, n
    flat, n = flood(lambda s, i, j, c: core.dot(N[s], N[j]) > FLAT)
    area = [0.0] * n
    for i, l in enumerate(flat):
        if l >= 0:
            area[l] += A[i]
    small = [None] * n                              # smallest smooth neighbour of every flat part
    for i in range(len(F)):
        for j, _ in link[i]:
            if flat[i] != flat[j]:
                a = area[flat[j]]
                small[flat[i]] = a if small[flat[i]] is None else min(a, small[flat[i]])
    curve = [small[l] is not None and area[l] < 3 * small[l] for l in range(n)]
    if mode == 'roll':
        lab, n = flood(lambda s, i, j, c: True)
    else:
        lab, n = flood(lambda s, i, j, c: flat[i] == flat[j] or (curve[flat[i]] and curve[flat[j]]))
    parts = [[] for _ in range(n)]
    for i, l in enumerate(lab):
        if l >= 0:
            parts[l].append(i)
    return key, N, A, edge, parts, [l >= 0 and curve[l] for l in flat]


def double_curved(core, V, F, key, edge, ids):
    """True when the surface cannot be laid flat without tearing (ball, cushion...)."""
    inn, ang, use = set(ids), {}, {}
    for i in ids:
        f = F[i]
        for k in range(len(f)):
            a, b = core.unit(core.sub(V[f[k - 1]], V[f[k]])), core.unit(core.sub(V[f[(k + 1) % len(f)]], V[f[k]]))
            ang[key[f[k]]] = ang.get(key[f[k]], 0.0) + math.acos(max(-1.0, min(1.0, core.dot(a, b))))
            e = (min(key[f[k]], key[f[(k + 1) % len(f)]]), max(key[f[k]], key[f[(k + 1) % len(f)]]))
            use[e] = use.get(e, 0) + 1
    rim = set(k for e, c in use.items() if c == 1 for k in e)
    return any(abs(a - 2 * math.pi) > 0.01 for k, a in ang.items() if k not in rim)


def ears(P):
    """Triangles of a flat polygon (index triples)."""
    n = len(P)
    if n == 3:
        return [(0, 1, 2)]
    cr = lambda a, b, c: (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    s = 1 if sum(P[i][0] * P[(i + 1) % n][1] - P[(i + 1) % n][0] * P[i][1] for i in range(n)) > 0 else -1
    L, out = list(range(n)), []
    while len(L) > 3:
        best = None
        for k in range(len(L)):
            a, b, c = L[k - 1], L[k], L[(k + 1) % len(L)]
            q = s * cr(P[a], P[b], P[c])
            if q < 1e-9:
                if q > -1e-9:
                    best = (9e9, k)
                    break
                continue
            if any(s * cr(P[a], P[b], P[i]) > 1e-9 and s * cr(P[b], P[c], P[i]) > 1e-9 and s * cr(P[c], P[a], P[i]) > 1e-9
                   for i in L if i not in (a, b, c)):
                continue
            d = math.hypot(P[a][0] - P[c][0], P[a][1] - P[c][1])
            if best is None or d < best[0]:
                best = (d, k)
        if best is None:
            break
        k = best[1]
        t = (L[k - 1], L[k], L[(k + 1) % len(L)])
        if abs(cr(*[P[i] for i in t])) > 1e-9:
            out.append(t)
        del L[k]
    if len(L) == 3:
        out.append(tuple(L))
    return out


def strips(R, step=2.0):
    """Fine triangles for the front / back edge of a bent board: exact pattern in the round corners."""
    pr = R.prof
    O, I = pr.out, pr.inn
    so = [(pr.sd[k][0], pr.pt[k]) for k in O]
    si = sorted((pr.sd[k][0], pr.pt[k]) for k in I)

    def at(L, s):
        if s <= L[0][0]:
            return L[0][1]
        for (a, p), (b, q) in zip(L, L[1:]):
            if s <= b:
                t = (s - a) / (b - a) if b > a else 0
                return p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t
        return L[-1][1]
    S = sorted(set(round(s, 6) for s, _ in so + si))
    S = [s for k, s in enumerate(S) if k == 0 or s - S[k - 1] > 1e-4]
    fine = [S[0]]
    for a, b in zip(S, S[1:]):
        la = core_len(at(si, a), at(si, b))
        n = 1 if abs(la - (b - a)) < 1e-3 else max(1, int(math.ceil((b - a) / step)))
        fine += [a + (b - a) * k / n for k in range(1, n + 1)]
    out = []
    for a, b in zip(fine, fine[1:]):
        m = 4 if b - a <= step and step < 5 else 1
        pa, qa, pb, qb = at(so, a), at(si, a), at(so, b), at(si, b)
        mix = lambda p, q, t: (p[0] + (q[0] - p[0]) * t, p[1] + (q[1] - p[1]) * t)
        for k in range(m):
            t, u = k / float(m), (k + 1) / float(m)
            c = [(mix(pa, qa, t), a, t), (mix(pb, qb, t), b, t), (mix(pb, qb, u), b, u), (mix(pa, qa, u), a, u)]
            out += [(c[0], c[1], c[2]), (c[0], c[2], c[3])]
    return out


def core_len(a, b): return math.hypot(a[0] - b[0], a[1] - b[1])


NAMES = {(0, 1): 'RIGHT', (0, -1): 'LEFT', (1, 1): 'TOP', (1, -1): 'BOTTOM', (2, 1): 'FRONT', (2, -1): 'BACK'}


def build(core, V, F, R, pl, mode, step=2.0):
    """All surfaces of one model as Piece objects. pl = placement of the image (flat mm -> u, v)."""
    key, N, A, edge, parts, curve = surfaces(core, V, F, R, mode)
    ax = getattr(R, 'axes', None) or ((1.0, 0.0, 0.0), (0.0, 0.0, 1.0), (0.0, -1.0, 0.0))     # right, up, front
    lo = [min(core.dot(v, a) for v in V) for a in ax]
    hi = [max(core.dot(v, a) for v in V) for a in ax]
    out = []
    for ids in parts:
        p = Piece()
        p.ids, p.tris = ids, []
        tot = sum(A[i] for i in ids)
        grp = {}
        for i in ids:
            grp[R.groups[i]] = grp.get(R.groups[i], 0) + A[i]
        p.group = max(grp, key=grp.get)
        p.curved = any(curve[i] for i in ids)
        # true-size flat shape
        sub_f = [F[i] for i in ids]
        fr = core.fold(V, sub_f, [(N[i], A[i]) for i in ids])
        P = [[fr.pts[k] for k in g] for g in fr.faces]
        p.ball = len(ids) > 1 and double_curved(core, V, F, key, edge, ids)
        # direction of the pattern (flat s axis) on the sheet, and main edge direction
        gx = gy = 0.0
        dirs = {}
        for i, q in zip(ids, P):
            t = [R.pts[k] for k in R.faces[i]]
            for a, b, c in ears(q):
                x1, y1, x2, y2 = q[b][0] - q[a][0], q[b][1] - q[a][1], q[c][0] - q[a][0], q[c][1] - q[a][1]
                d = x1 * y2 - x2 * y1
                if abs(d) < 1e-9:
                    continue
                s1, s2 = t[b][0] - t[a][0], t[c][0] - t[a][0]
                gx += (s1 * y2 - s2 * y1) / d * abs(d)
                gy += (x1 * s2 - x2 * s1) / d * abs(d)
        use = {}
        for q, i in zip(P, ids):
            f = F[i]
            for k in range(len(f)):
                e = tuple(sorted((key[f[k]], key[f[(k + 1) % len(f)]])))
                use.setdefault(e, []).append((q[k], q[(k + 1) % len(f)]))
        for L in use.values():
            if len(L) == 1:
                (a, b) = L[0]
                g = core_len(a, b)
                if g > 1e-6:
                    w = int(round(math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) * 20)) % 1800
                    e = dirs.setdefault(w, [0.0, 0.0])
                    e[0] += g
                    t = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])) % 90
                    e[1] += g * (t - 90 if w < 900 and t > 89 else t)
        want = math.degrees(math.atan2(gy, gx)) if math.hypot(gx, gy) > 1e-6 * tot else 0.0
        if dirs:
            b = max(dirs.values(), key=lambda e: e[0])
            base = b[1] / b[0]
            ang = base + 90 * round((want - base) / 90.0)
        else:
            ang = want
        ca, sa = math.cos(math.radians(-ang)), math.sin(math.radians(-ang))
        P = [[(x * ca - y * sa, x * sa + y * ca) for x, y in q] for q in P]
        x0, y0 = min(x for q in P for x, _ in q), min(y for q in P for _, y in q)
        P = [[(x - x0, y - y0) for x, y in q] for q in P]
        p.w, p.h = max(x for q in P for x, _ in q), max(y for q in P for _, y in q)
        p.poly = P
        # triangles with the model UVs
        cap = p.group == 'edge' and getattr(R, 'prof', None) is not None and R.prof.closed and R.kind == 'board' and not p.curved \
            and all(abs(core.dot(N[i], R.prof.f)) > 0.9999 for i in ids) and abs(tot - R.prof.area) < 1e-3 * tot
        if cap:
            front = core.dot(N[ids[0]], R.prof.f) > 0
            # profile plane -> sheet, from the points of the polygon
            src = [R.prof.p[k] for i in ids for k in F[i]]
            to = affine(src, [c for q in P for c in q])
            D, T = R.prof.D, R.prof.T
            for tr in strips(R, step):
                xy = [to(c[0]) for c in tr]
                p.tris.append((xy, [pl.uv((c[1], D + T * c[2] if front else -T * c[2])) for c in tr]))
        else:
            for i, q in zip(ids, P):
                t = [pl.uv(R.pts[k]) for k in R.faces[i]]
                for a in ears(q):
                    p.tris.append(([q[k] for k in a], [t[k] for k in a]))
        p.outline = []
        for q, i in zip(P, ids):
            f = F[i]
            for k in range(len(f)):
                if len(use[tuple(sorted((key[f[k]], key[f[(k + 1) % len(f)]])))]) == 1:
                    p.outline.append((q[k], q[(k + 1) % len(f)]))
        # name and folder
        n = [sum(N[i][c] * A[i] for i in ids) / tot for c in range(3)]
        nb = [core.dot(n, a) for a in ax]
        cen = [sum(core.dot(V[k], ax[c]) * A[i] / len(F[i]) for i in ids for k in F[i]) / tot for c in range(3)]
        pos = [(cen[c] - (lo[c] + hi[c]) / 2) / max(hi[c] - lo[c], 1e-6) * 2 for c in range(3)]
        m = max(range(3), key=lambda c: abs(nb[c]))
        inside = p.group == 'inside'
        corner = p.curved and mode != 'roll'
        if p.group == 'end':
            p.folder = 'EDGES'
            p.base = ('FOOT_' if nb[1] < -0.9 else 'END_') + ('LEFT' if pos[0] < 0 else 'RIGHT')
        elif corner or abs(nb[m]) < 0.9 * core.size(n):
            s = -1 if inside else 1
            q = [NAMES[(c, 1 if nb[c] * s > 0 else -1)] for c in (1, 0, 2) if core.size(n) > 0.2 and abs(nb[c]) > 0.35 * core.size(n)]
            p.folder = 'EDGES'
            p.base = ('CURVE_' if p.curved else 'SLOPE_') + '_'.join(q or ['ROUND'])
        else:
            s = 1 if nb[m] > 0 else -1
            if inside and m != 1:
                s = -s                              # the inside of the left leg belongs to LEFT
            p.folder = p.base = NAMES[(m, s)]
        p.base += {'inside': '_INSIDE', 'outside': '_OUTSIDE', 'edge': '_EDGE'}.get(p.group, '')
        if mode == 'roll' and p.curved:
            p.base += '_UNROLLED'
        # which way is up on the sheet
        i = max(range(len(ids)), key=lambda q: A[ids[q]])
        f, q = F[ids[i]], P[i]
        best = max(ears(q), key=lambda t: abs((q[t[1]][0] - q[t[0]][0]) * (q[t[2]][1] - q[t[0]][1]) - (q[t[2]][0] - q[t[0]][0]) * (q[t[1]][1] - q[t[0]][1])))
        a, b, c = best
        x1, y1, x2, y2 = q[b][0] - q[a][0], q[b][1] - q[a][1], q[c][0] - q[a][0], q[c][1] - q[a][1]
        d = x1 * y2 - x2 * y1
        e1, e2 = core.sub(V[f[b]], V[f[a]]), core.sub(V[f[c]], V[f[a]])
        upv = tuple(-(x1 * e2[k] - x2 * e1[k]) / d for k in range(3))
        ub = [core.dot(upv, a_) for a_ in ax]
        m = max(range(3), key=lambda k: abs(ub[k]))
        p.up = NAMES[(m, 1 if ub[m] > 0 else -1)]
        p.sort = (list(('TOP', 'BOTTOM', 'FRONT', 'BACK', 'LEFT', 'RIGHT', 'EDGES')).index(p.folder), p.base, -tot)
        out.append(p)
    out.sort(key=lambda p: p.sort)
    cnt = {}
    for p in out:
        cnt[p.base] = cnt.get(p.base, 0) + 1
    num = {}
    for p in out:
        num[p.base] = num.get(p.base, 0) + 1
        p.name = p.base + ('_%02d' % num[p.base] if cnt[p.base] > 1 else '')
    return out


def affine(S, D):
    """Exact map between two sets of matching points of one flat surface."""
    a = S[0]
    b = max(range(len(S)), key=lambda i: core_len(S[i], a))
    c = max(range(len(S)), key=lambda i: abs((S[b][0] - a[0]) * (S[i][1] - a[1]) - (S[i][0] - a[0]) * (S[b][1] - a[1])))
    x1, y1, x2, y2 = S[b][0] - a[0], S[b][1] - a[1], S[c][0] - a[0], S[c][1] - a[1]
    d = x1 * y2 - x2 * y1

    def go(p):
        x, y = p[0] - a[0], p[1] - a[1]
        u, v = (x * y2 - x2 * y) / d, (x1 * y - x * y1) / d
        return tuple(D[0][k] + u * (D[b][k] - D[0][k]) + v * (D[c][k] - D[0][k]) for k in (0, 1))
    return go


# ------------------------------------------------------------------ draw one surface
def small(path, px=1400):
    """Reduced image for previews, ready for draw()."""
    s = Source(path, 0)
    if max(s.W, s.H) > px:
        s.im = s.im.scaled(px, px, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
        s.W, s.H = s.im.width(), s.im.height()
    return s


class Source(object):
    def __init__(self, path, need):
        """need = how many times the image should be enlarged to reach the print resolution."""
        try:
            QtGui.QImageReader.setAllocationLimit(0)
        except AttributeError:
            pass
        im = QtGui.QImage(path)
        if im.isNull():
            raise ValueError('This image cannot be read:\n%s' % path)
        im = im.convertToFormat(QtGui.QImage.Format_RGB32)
        F = min(4, max(1, int(math.ceil(need - 0.05))), max(1, 30000 // max(im.width(), im.height())))
        self.F, self.sharp = F, False
        if F > 1:
            im = im.scaled(im.width() * F, im.height() * F, QtCore.Qt.IgnoreAspectRatio, QtCore.Qt.SmoothTransformation)
            try:
                import numpy as np
                im = sharpen(im, F, np)
                self.sharp = True
            except ImportError:
                pass
        self.im, self.W, self.H = im, im.width(), im.height()


def sharpen(img, F, np):
    """Crisp edges after enlarging, limited to the colours around each pixel (no halos)."""
    h, w, r = img.height(), img.width(), F - 1
    src = np.array(np.frombuffer(img.constBits(), np.uint8, count=img.bytesPerLine() * h).reshape(h, -1)[:, :w * 4].reshape(h, w, 4))

    def run(a, fn, times=1):
        for ax in (0, 1) * times:
            p = np.pad(a, [(r, r) if k == ax else (0, 0) for k in range(3)], mode='edge')
            n, o = a.shape[ax], None
            for k in range(2 * r + 1):
                q = p[k:k + n] if ax == 0 else p[:, k:k + n]
                o = q if o is None else fn(o, q)
            a = o / np.float32(2 * r + 1) if fn is np.add else o
        return a
    for _ in range(2):
        dst, m = np.empty_like(src), 4 * F
        for y in range(0, h, 400):
            a, b = max(0, y - m), min(h, y + 400 + m)
            c = src[a:b, :, :3]
            f = c.astype(np.float32)
            o = np.clip(f * 1.8 - run(f, np.add, 2) * 0.8, run(c, np.minimum), run(c, np.maximum))
            dst[y:y + 400, :, :3] = (o + 0.5).astype(np.uint8)[y - a:min(h, y + 400) - a]
        src = dst
    src[:, :, 3] = 255
    return QtGui.QImage(src.tobytes(), w, h, w * 4, QtGui.QImage.Format_RGB32).copy()


def _tri(p, src, xy, uv, mirror, path):
    """Draws the image with the exact position of one triangle, inside path (pixels)."""
    br = path.boundingRect()
    x1, y1, x2, y2 = xy[1][0] - xy[0][0], xy[1][1] - xy[0][1], xy[2][0] - xy[0][0], xy[2][1] - xy[0][1]
    d = x1 * y2 - x2 * y1
    if abs(d) < 1e-9:
        return
    G = []
    for k in (0, 1):
        a, b = uv[1][k] - uv[0][k], uv[2][k] - uv[0][k]
        gx, gy = (a * y2 - b * y1) / d, (x1 * b - x2 * a) / d
        G.append((gx, gy, uv[0][k] - gx * xy[0][0] - gy * xy[0][1]))
    c = [(x, y) for x in (br.left(), br.right()) for y in (br.top(), br.bottom())]
    r = []
    for g in G:
        q = [g[0] * x + g[1] * y + g[2] for x, y in c]
        r.append((int(math.floor(min(q) + 1e-7)), int(math.ceil(max(q) - 1e-7))))
    if (r[0][1] - r[0][0]) * (r[1][1] - r[1][0]) > 4000:
        raise ValueError('The image is repeated too many times. Make the image size bigger.')
    W, H = src.W, src.H
    for i in range(r[0][0], max(r[0][1], r[0][0] + 1)):
        for j in range(r[1][0], max(r[1][1], r[1][0] + 1)):
            su, ou = (-W, W * (i + 1)) if mirror and i % 2 else (W, -W * i)
            sv, ov = (H, -H * j) if mirror and j % 2 else (-H, H * (j + 1))
            t = QtGui.QTransform(G[0][0] * su, G[1][0] * sv, G[0][1] * su, G[1][1] * sv, G[0][2] * su + ou, G[1][2] * sv + ov)
            inv, ok = t.inverted()
            if not ok:
                continue
            p.save()
            p.setClipPath(path)
            p.setTransform(inv)
            p.drawImage(0, 0, src.im)
            p.restore()


def draw(pc, src, dpi, extra, mirror, canvas=None, alpha=False):
    """Image of one surface. Scale is exact: 1 inch = dpi pixels in both directions."""
    k = dpi / 25.4
    cw, ch = canvas or (pc.w + 2 * extra, pc.h + 2 * extra)
    W, H = max(1, int(round(cw * k))), max(1, int(round(ch * k)))
    im = QtGui.QImage(W, H, QtGui.QImage.Format_ARGB32_Premultiplied if alpha else QtGui.QImage.Format_RGB32)
    if im.isNull():
        raise ValueError('Not enough memory for an image of %d x %d pixels. Use a lower resolution.' % (W, H))
    im.fill(QtGui.QColor(0, 0, 0, 0) if alpha else QtGui.QColor(255, 255, 255))
    ox, oy = (cw - pc.w) / 2.0, (ch - pc.h) / 2.0
    px = lambda q: ((q[0] + ox) * k, (q[1] + oy) * k)
    T = [([px(q) for q in xy], uv) for xy, uv in pc.tris]
    p = QtGui.QPainter(im)
    p.setRenderHint(QtGui.QPainter.SmoothPixmapTransform, True)
    # one exact position for the whole surface? then draw it in one go, no inner lines at all
    big = max(T, key=lambda t: abs((t[0][1][0] - t[0][0][0]) * (t[0][2][1] - t[0][0][1]) - (t[0][2][0] - t[0][0][0]) * (t[0][1][1] - t[0][0][1])))
    to = affine(big[0], big[1])
    one = all(abs(to(q)[0] - u[0]) * src.W < 0.05 and abs(to(q)[1] - u[1]) * src.H < 0.05 for xy, uv in T for q, u in zip(xy, uv))

    def stroke(a, b, w):
        d = core_len(a, b) or 1.0
        e, f = (b[0] - a[0]) / d * w, (b[1] - a[1]) / d * w
        q = QtGui.QPainterPath()
        q.addPolygon(QtGui.QPolygonF([QtCore.QPointF(x, y) for x, y in ((a[0] - e - f, a[1] - f + e), (b[0] + e - f, b[1] + f + e),
                                                                       (b[0] + e + f, b[1] + f - e), (a[0] - e + f, a[1] - f - e))]))
        q.closeSubpath()
        return q

    def poly(q, grow=0.0):
        t = QtGui.QPainterPath()
        if grow:
            cx, cy = sum(a[0] for a in q) / len(q), sum(a[1] for a in q) / len(q)
            q = [(a[0] + grow * (a[0] - cx) / (core_len(a, (cx, cy)) or 1), a[1] + grow * (a[1] - cy) / (core_len(a, (cx, cy)) or 1)) for a in q]
        t.addPolygon(QtGui.QPolygonF([QtCore.QPointF(*a) for a in q]))
        t.closeSubpath()
        return t
    lines = [(px(a), px(b)) for a, b in pc.outline]
    if one:
        path = QtGui.QPainterPath()
        path.setFillRule(QtCore.Qt.WindingFill)
        box = [(0, 0), (W, 0), (W, H), (0, H)]
        full = abs(sum(shoe(q) for q in pc.poly)) > 0.99999 * pc.w * pc.h and canvas is None
        if full:
            path.addPolygon(QtGui.QPolygonF([QtCore.QPointF(*a) for a in box]))
        else:
            for q in pc.poly:
                q = [px(a) for a in q]
                path.addPath(poly(q if shoe(q) > 0 else q[::-1]))
            for a, b in lines if extra else ():
                q = stroke(a, b, extra * k)
                path.addPath(q if shoe([(e.x(), e.y()) for e in q.toFillPolygon()]) > 0 else q.toReversed())
        _tri(p, src, big[0], big[1], mirror, path)
    else:
        if extra:                                   # extra pattern around the outline, continuing the nearest triangle
            for a, b in lines:
                n = max(1, int(core_len(a, b) / (4 * k))) if len(T) > 60 else 1
                for s in range(n):
                    q0 = (a[0] + (b[0] - a[0]) * s / n, a[1] + (b[1] - a[1]) * s / n)
                    q1 = (a[0] + (b[0] - a[0]) * (s + 1.0) / n, a[1] + (b[1] - a[1]) * (s + 1.0) / n)
                    m = ((q0[0] + q1[0]) / 2, (q0[1] + q1[1]) / 2)
                    t = min(T, key=lambda t: far(m, t[0]))
                    _tri(p, src, t[0], t[1], mirror, stroke(q0, q1, extra * k))
        for xy, uv in T:                            # 0.8 pixel overlap hides the lines between triangles
            _tri(p, src, xy, uv, mirror, poly(xy, 0.8))
    p.end()
    m = int(round(dpi / 0.0254))
    im.setDotsPerMeterX(m)
    im.setDotsPerMeterY(m)
    return im


def shoe(q):
    return sum(q[i][0] * q[(i + 1) % len(q)][1] - q[(i + 1) % len(q)][0] * q[i][1] for i in range(len(q))) / 2


def far(m, t):
    """Distance of a point to a triangle."""
    s, o = [], 9e9
    for i in range(3):
        a, b = t[i], t[(i + 1) % 3]
        s.append((b[0] - a[0]) * (m[1] - a[1]) - (b[1] - a[1]) * (m[0] - a[0]))
        L = (b[0] - a[0]) ** 2 + (b[1] - a[1]) ** 2
        u = min(1.0, max(0.0, ((m[0] - a[0]) * (b[0] - a[0]) + (m[1] - a[1]) * (b[1] - a[1])) / L)) if L else 0.0
        o = min(o, math.hypot(a[0] + u * (b[0] - a[0]) - m[0], a[1] + u * (b[1] - a[1]) - m[1]))
    return 0.0 if min(s) >= -1e-9 or max(s) <= 1e-9 else o


def write_tiff(path, im, dpi):
    """Plain RGB TIFF with the exact dpi. Written here because Max does not always have a TIFF writer."""
    im = im.convertToFormat(QtGui.QImage.Format_RGB888)
    w, h, bl = im.width(), im.height(), im.bytesPerLine()
    bits, n = memoryview(im.constBits()), w * 3
    tags = [(256, 4, 1, w), (257, 4, 1, h), (258, 3, 3, 8 + 2 + 12 * 13 + 4), (259, 3, 1, 1), (262, 3, 1, 2), (273, 4, 1, 0), (277, 3, 1, 3), (278, 4, 1, h),
            (279, 4, 1, n * h), (282, 5, 1, 8 + 2 + 12 * 13 + 4 + 6), (283, 5, 1, 8 + 2 + 12 * 13 + 4 + 14), (284, 3, 1, 1), (296, 3, 1, 2)]
    data = 8 + 2 + 12 * 13 + 4 + 6 + 16
    with open(path, 'wb') as f:
        f.write(struct.pack('<2sHIH', b'II', 42, 8, len(tags)))
        for t, ty, c, v in tags:
            v = data if t == 273 else v
            f.write(struct.pack('<HHI', t, ty, c) + (struct.pack('<HH', v, 0) if ty == 3 and c == 1 else struct.pack('<I', v)))
        f.write(struct.pack('<I3H4I', 0, 8, 8, 8, int(round(dpi * 100)), 100, int(round(dpi * 100)), 100))
        for y in range(h):
            f.write(bits[y * bl:y * bl + n])


# ------------------------------------------------------------------ export
def resolution(pieces, opt):
    """Whole dpi per surface, so the print size is exact in every file type."""
    size = lambda p: max(opt['canvas'] or (p.w + 2 * opt['extra'], p.h + 2 * opt['extra']))
    if opt['res'] == 'dpi':
        return [max(1, int(opt['dpi']))] * len(pieces)
    px = PX.get(opt['res'], opt.get('px', 4096))
    if opt['same']:
        return [max(1, min(2400, int(px * 25.4 / max(size(p) for p in pieces))))] * len(pieces)
    return [max(1, min(2400, int(px * 25.4 / size(p)))) for p in pieces]


def clean(s):
    return re.sub(r'[^\w .-]+', '', s, flags=re.UNICODE).strip(' .') or 'MODEL'


def export(core, jobs, image, mirror, folder, opt, step=lambda a, b, t: None):
    """jobs = [(name, V, F, R, placement, repeated)]. repeated = the image repeats on the visible model. opt: mode, fmt, res, dpi, px, same, extra, canvas (w, h) or None.
    opt['skip'] = set of (model number, face name) that are not wanted.
    Returns (folder, rows, warnings, pieces)."""
    rows, warn, work, done = [], [], [], []
    skip = opt.get('skip') or ()
    for jn, (name, V, F, R, pl, rep) in enumerate(jobs):
        P = [p for p in build(core, V, F, R, pl, opt['mode'])]
        for p in P:
            if (jn, p.name) in skip:
                continue
            if p.ball:
                warn.append('%s: %s is curved in two directions and cannot be printed flat. Skipped.' % (name, p.name))
            elif min(p.w, p.h) < 1:
                warn.append('%s: %s is smaller than 1 mm. Skipped.' % (name, p.name))
            elif opt['canvas'] and (p.w + 2 * opt['extra'] > opt['canvas'][0] + 0.01 or p.h + 2 * opt['extra'] > opt['canvas'][1] + 0.01):
                warn.append('%s: %s (%s x %s mm with the extra) is bigger than your own sheet size. Skipped.' % (
                    name, p.name, f1(p.w + 2 * opt['extra']), f1(p.h + 2 * opt['extra'])))
            else:
                # no repeat on the model: the extra past the image border is mirrored, never the other side of the image
                work.append((name, p, pl, mirror or (not rep and p.group != 'end')))
    if not work:
        raise ValueError('No surface can be exported.\n' + '\n'.join(warn[:8]))
    if len(work) > 400:
        raise ValueError('This model has %d separate surfaces. Use a simpler model or "Unrolled pieces".' % len(work))
    dpis = resolution([p for _, p, _, _ in work], opt)
    for (_, p, _, _), d in zip(work, dpis):
        a, b = opt['canvas'] or (p.w + 2 * opt['extra'], p.h + 2 * opt['extra'])
        if a * d / 25.4 > 32000 or b * d / 25.4 > 32000 or a * b * (d / 25.4) ** 2 > 4e8:
            raise ValueError('%s would be %d x %d pixels at %d dpi. That is too big. Use a lower resolution.' % (p.name, a * d / 25.4, b * d / 25.4, d))
    step(0, len(work) + 1, 'Preparing the image...')
    src = Source(image, max(d / (25.4 / pl.mm) for (_, _, pl, _), d in zip(work, dpis)))
    ext = {'PNG': 'png', 'TIFF': 'tif', 'JPG': 'jpg'}[opt['fmt']]
    for n, ((name, p, pl, mir), dpi) in enumerate(zip(work, dpis)):
        step(n + 1, len(work) + 1, 'Writing %s  (%d of %d)' % (p.name, n + 1, len(work)))
        d = os.path.join(folder, clean(name), p.folder)
        if not os.path.isdir(d):
            os.makedirs(d)
        im = draw(p, src, dpi, opt['extra'], mir, opt['canvas'], alpha=opt['fmt'] == 'PNG')
        fn = os.path.join(d, '%s_%sx%smm.%s' % (p.name, f1(p.w), f1(p.h), ext))
        tmp = fn + '.part'
        if opt['fmt'] == 'TIFF':
            write_tiff(tmp, im, dpi)
        elif not im.save(tmp, opt['fmt'], 96 if opt['fmt'] == 'JPG' else 60):
            raise IOError('Cannot write ' + fn)
        os.replace(tmp, fn)
        th = im.scaled(260, 260, QtCore.Qt.KeepAspectRatio, QtCore.Qt.SmoothTransformation)
        done.append((clean(name), p, th, dpi, im.width(), im.height()))
        cw, ch = opt['canvas'] or (p.w + 2 * opt['extra'], p.h + 2 * opt['extra'])
        rows.append([clean(name), p.folder, os.path.basename(fn), '%.2f' % p.w, '%.2f' % p.h, '%.2f' % cw, '%.2f' % ch, dpi, im.width(), im.height(), p.up])
    with open(os.path.join(folder, 'PRINT LIST.csv'), 'w', newline='', encoding='utf-8-sig') as f:
        w = csv.writer(f)
        w.writerow(['Model', 'Folder', 'File', 'Face width mm', 'Face height mm', 'Print width mm (with extra)', 'Print height mm (with extra)', 'dpi', 'Pixels wide', 'Pixels high', 'Top of the image points to'])
        w.writerows(rows)
        for t in warn:
            w.writerow(['NOT EXPORTED', t])
    return folder, rows, warn, done
