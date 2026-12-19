# -*- coding: utf-8 -*-
"""
CONTINUOUS TEXTURE  -  tool for 3ds Max 2021 or newer (Python 3)
Charstin Company

Takes the model you select and unrolls it, so one image runs over the legs, round
corners, top, edges and inside without a break. Image position is live.
PRINT EXPORT writes every surface as a true-size image for UV printing.
SOFTWARE UPDATE brings new versions from the internet by itself.
Install: Scripting > Run Script > INSTALL.ms  (one time)
"""
VERSION = '2.0.0'

import heapq, math, os, sys, tempfile, time, traceback

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:
    from PySide2 import QtCore, QtGui, QtWidgets
try:
    import pymxs
    rt = pymxs.runtime
except ImportError:            # lets the calculation be tested outside 3ds Max
    pymxs = rt = None


try:
    import ct_print, ct_update
except ImportError:            # files started without the installer
    ct_print = ct_update = None


# ------------------------------------------------------------------ small vector helpers
def sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])
def size(a): return math.sqrt(dot(a, a))


def unit(a):
    n = size(a)
    return (a[0] / n, a[1] / n, a[2] / n) if n > 1e-12 else (0.0, 0.0, 0.0)


def area_vec(P):
    x = y = z = 0.0
    for k in range(len(P)):
        c = cross(sub(P[k], P[0]), sub(P[(k + 1) % len(P)], P[0]))
        x, y, z = x + c[0], y + c[1], z + c[2]
    return (x / 2, y / 2, z / 2)


def dist2(a, b): return math.hypot(a[0] - b[0], a[1] - b[1])


# ------------------------------------------------------------------ unrolling (all in mm)
class Result(object):
    """pts = flat positions (s along the shape, d across it); faces = indices into pts, one list per polygon."""
    kind, pts, faces, box, note = '', None, None, None, ''
    thick = 0.0
    prof = axes = None
    groups = None              # per face: outside / inside / edge / end / side


TOL = 0.02                     # mm: points closer than this are the same point


def unroll(V, F, method='auto'):
    N = []
    for f in F:
        a = area_vec([V[i] for i in f])
        N.append((unit(a), size(a)))
    if sum(a for _, a in N) <= 0:
        raise ValueError('This object has no surface.')
    if method != 'fold':
        best = None
        for ax in axes(N):
            pr = Profile(V, F, N, ax)
            if not pr.ok:
                continue
            if best is None or pr.score > best.score:
                best = pr
        if best:
            return best.result()
        if method == 'profile':
            raise ValueError('This shape does not have one constant profile. Use the method "Fold face by face".')
    return fold(V, F, N)


def axes(N):
    """Directions along which the shape could be one constant profile."""
    tot = sum(a for _, a in N)
    cand = {}
    for n, a in N:
        if a <= 0:
            continue
        if n < (0.0, 0.0, 0.0):
            n = (-n[0], -n[1], -n[2])
        k = tuple(int(round(c * 200)) for c in n)
        e = cand.setdefault(k, [n, 0.0])
        e[1] += a
    big = sorted(cand.values(), key=lambda e: -e[1])[:24]
    L = [e[0] for e in big]
    for i in range(min(6, len(big))):              # open shells have no end faces: use cross products
        for j in range(i):
            c = cross(big[i][0], big[j][0])
            if size(c) > 0.2:
                L.append(unit(c))
    out = []
    for ax in L:
        if any(abs(dot(ax, b)) > 0.99999 for b in out):
            continue
        good = sum(a for n, a in N if abs(dot(n, ax)) < 0.01 or abs(dot(n, ax)) > 0.9999)
        side = sum(a for n, a in N if abs(dot(n, ax)) < 0.01)
        if good > 0.96 * tot and side > 0:
            out.append(ax)
    return out


class Profile(object):
    """A constant profile pulled along one axis: tables, boards, L / C / Z shapes, tubes, boxes."""

    def __init__(self, V, F, N, ax):
        self.ok, self.V, self.F, self.N = False, V, F, N
        up = (0.0, 0.0, 1.0)
        # f = front direction, w = up in the profile plane, r = right when seen from the front
        f = ax
        if abs(f[2]) > 0.7:
            f = f if f[2] > 0 else (-f[0], -f[1], -f[2])
            w = unit(sub((0.0, 1.0, 0.0), tuple(f[1] * c for c in f)))
        else:
            if f[1] > 1e-6 or (abs(f[1]) <= 1e-6 and f[0] < 0):
                f = (-f[0], -f[1], -f[2])
            w = unit(sub(up, tuple(f[2] * c for c in f)))
        r = cross(w, f)
        self.f, self.w, self.r = f, w, r
        y = [-dot(v, f) for v in V]
        hi = max(y)
        self.y = [hi - c for c in y]               # 0 = back line, D = front line
        self.D = max(self.y)
        o = V[F[0][0]]
        self.p = [(dot(sub(v, o), r), dot(sub(v, o), w)) for v in V]
        if not self.chain():
            return
        self.ok = True
        self.board = self.split()
        n = len(self.loop)
        turn = sum(1 for k in range(n) if abs(self.turn(k)) > 0.02)
        self.score = (1000 if self.board else 0) + turn + self.per * 1e-6

    def chain(self):
        """Joins the side faces, seen along the axis, into one line (closed or open)."""
        self.key, pts, grid = [], [], {}
        for q in self.p:
            c = (int(math.floor(q[0] / TOL)), int(math.floor(q[1] / TOL)))
            hit = None
            for i in (-1, 0, 1):
                for j in (-1, 0, 1):
                    for k in grid.get((c[0] + i, c[1] + j), ()):
                        if dist2(pts[k], q) < TOL:
                            hit = k
            if hit is None:
                hit = len(pts)
                pts.append(q)
                grid.setdefault(c, []).append(hit)
            self.key.append(hit)
        self.pt = pts
        seg = set()
        for f, (n, a) in zip(self.F, self.N):
            if a > 0 and abs(dot(n, self.f)) < 0.01:
                k = sorted(set(self.key[i] for i in f), key=lambda i: pts[i])
                if len(k) < 2:
                    continue
                d = (pts[k[-1]][0] - pts[k[0]][0], pts[k[-1]][1] - pts[k[0]][1])
                k.sort(key=lambda i: pts[i][0] * d[0] + pts[i][1] * d[1])
                for a_, b_ in zip(k, k[1:]):
                    seg.add((min(a_, b_), max(a_, b_)))
        # a long face can pass over points used by its neighbours: cut it there
        nb = {}
        used = sorted(set(i for s in seg for i in s))
        if len(used) < 2 or len(used) > 6000:
            return False
        fine = set()
        for a, b in seg:
            A, B = pts[a], pts[b]
            L = dist2(A, B)
            on = []
            if len(seg) < 1500:
                for i in used:
                    if i != a and i != b:
                        t = ((pts[i][0] - A[0]) * (B[0] - A[0]) + (pts[i][1] - A[1]) * (B[1] - A[1])) / L
                        if TOL < t < L - TOL and abs((pts[i][0] - A[0]) * (B[1] - A[1]) - (pts[i][1] - A[1]) * (B[0] - A[0])) / L < TOL:
                            on.append((t, i))
            q = [a] + [i for _, i in sorted(on)] + [b]
            fine.update((min(x, z), max(x, z)) for x, z in zip(q, q[1:]))
        for a, b in fine:
            nb.setdefault(a, set()).add(b)
            nb.setdefault(b, set()).add(a)
        if any(len(s) > 2 for s in nb.values()):
            return False
        ends = [i for i, s in nb.items() if len(s) == 1]
        if len(ends) not in (0, 2):
            return False
        self.closed = not ends
        st = ends[0] if ends else min(nb, key=lambda i: (round(pts[i][1], 2), pts[i][0]))
        loop, prev = [st], None
        while True:
            nx = [i for i in nb[loop[-1]] if i != prev]
            if not nx:
                break
            prev = loop[-1]
            if nx[0] == st:
                break
            loop.append(nx[0])
        if len(loop) != len(nb):
            return False                            # more than one loop (holes)
        if self.closed and sum(pts[a][0] * pts[b][1] - pts[b][0] * pts[a][1] for a, b in zip(loop, loop[1:] + loop[:1])) > 0:
            loop.reverse()                          # clockwise: the top runs to the right
        if not self.closed and pts[loop[0]][0] > pts[loop[-1]][0] + TOL:
            loop.reverse()
        self.loop = loop
        self.per = sum(dist2(pts[a], pts[b]) for a, b in zip(loop, loop[1:] + (loop[:1] if self.closed else [])))
        return True

    def turn(self, k):
        n, L, P = len(self.loop), self.loop, self.pt
        if not self.closed and k in (0, n - 1):
            return 0.0
        a, b, c = P[L[k - 1]], P[L[k]], P[L[(k + 1) % n]]
        d = math.atan2(c[1] - b[1], c[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0])
        return (d + math.pi) % (2 * math.pi) - math.pi

    def split(self):
        """Board of constant thickness: find both ends, the outside line and the inside line."""
        if not self.closed:
            self.out, self.inn, self.T = self.loop, [], 0.0
            self.measure()
            return True
        L, P, n = self.loop, self.pt, len(self.loop)
        ar = abs(sum(P[a][0] * P[b][1] - P[b][0] * P[a][1] for a, b in zip(L, L[1:] + L[:1]))) / 2
        q = self.per ** 2 / 4 - 4 * ar
        if q <= 0:
            return False
        T = (self.per / 2 - math.sqrt(q)) / 2
        if self.per / 2 - T < 2.5 * T:
            return False
        tn = [self.turn(k) for k in range(n)]
        win = []
        for k in range(n):                          # an end turns 180 degrees within about one thickness
            run, ang, j = 0.0, tn[k], k
            while True:
                m = (j + 1) % n
                run += dist2(P[L[j % n]], P[L[m]])
                if run > 1.3 * T or m == k:
                    break
                j = m
                ang += tn[m]
                if abs(ang) > 2.6:                  # 150 degrees
                    win.append((abs(abs(ang) - math.pi) + 1e-3 * ((j - k) % n), k, j))
                    break
        win.sort()
        ends = []
        for _, a, b in win:
            s = set((a + i) % n for i in range((b - a) % n + 1))
            if all(not (s & e[2]) for e in ends):
                ends.append((a, b, s))
            if len(ends) == 2:
                break
        if len(ends) < 2:
            return False
        (a0, a1, sa), (b0, b1, sb) = ends

        def walk(i, j):
            o = [L[i]]
            while i != j:
                i = (i + 1) % n
                o.append(L[i])
            return o
        c1, c2 = walk(a1, b0), walk(b1, a0)
        ln = lambda c: sum(dist2(P[x], P[z]) for x, z in zip(c, c[1:]))
        mid = lambda c: sum((P[x][1] + P[z][1]) / 2 * dist2(P[x], P[z]) for x, z in zip(c, c[1:])) / max(ln(c), 1e-9)
        l1, l2 = ln(c1), ln(c2)
        first = l1 > l2 if abs(l1 - l2) > 0.2 * T else mid(c1) > mid(c2)
        self.out, self.inn = (c1, c2) if first else (c2, c1)
        e1, e2 = walk(a0, a1), walk(b0, b1)
        self.T = T
        A, B = P[self.out[0]], P[self.out[-1]]
        if (A[0], A[1]) > (B[0], B[1]) if abs(A[0] - B[0]) > TOL else A[1] > B[1]:
            self.out, self.inn = self.out[::-1], self.inn
        else:
            self.inn = self.inn[::-1]
        if dist2(P[self.inn[0]], P[self.out[0]]) > dist2(P[self.inn[-1]], P[self.out[0]]):
            self.inn = self.inn[::-1]
        self.ends = [e1, e2]
        self.measure()
        bad = [k for k in self.inn if not 0.8 * T < self.sd[k][1] < 1.6 * T]
        return not bad

    def measure(self):
        """(position s, depth t under the outside line) for every profile point."""
        P, O = self.pt, self.out
        acc = [0.0]
        for a, b in zip(O, O[1:]):
            acc.append(acc[-1] + dist2(P[a], P[b]))
        self.len, self.sd = acc[-1], {}
        sharp = {}

        def ang(c, i):
            if i in (0, len(c) - 1):
                return 0.0
            a, b, d = P[c[i - 1]], P[c[i]], P[c[i + 1]]
            v = math.atan2(d[1] - b[1], d[0] - b[0]) - math.atan2(b[1] - a[1], b[0] - a[0])
            return (v + math.pi) % (2 * math.pi) - math.pi
        cor = [(i, ang(O, i)) for i in range(len(O)) if abs(ang(O, i)) > 0.5]
        for j in range(len(self.inn)):              # sharp corner inside belongs to the sharp corner outside
            v = ang(self.inn, j)
            if abs(v) > 0.5:
                for i, u in cor:
                    if abs(u - v) < 0.2 and dist2(P[O[i]], P[self.inn[j]]) < 1.15 * self.T / math.cos(u / 2):
                        sharp[self.inn[j]] = acc[i]
        pos = dict((k, acc[i]) for i, k in enumerate(O))

        def near(q):
            best = None
            for i in range(len(O) - 1):
                A, B = P[O[i]], P[O[i + 1]]
                h = acc[i + 1] - acc[i]
                t = min(1.0, max(0.0, ((q[0] - A[0]) * (B[0] - A[0]) + (q[1] - A[1]) * (B[1] - A[1])) / (h * h)))
                d = math.hypot(q[0] - A[0] - t * (B[0] - A[0]), q[1] - A[1] - t * (B[1] - A[1]))
                if best is None or d < best[0] - 1e-6:
                    best = (d, acc[i] + t * h)
            return best
        C = self.inn
        for j in range(1, len(C) - 1):              # go straight through the board from every inside point
            if C[j] in sharp:
                continue
            a, b, d = P[C[j - 1]], P[C[j]], P[C[j + 1]]
            l1, l2 = dist2(a, b), dist2(b, d)
            u, v = ((b[0] - a[0]) / l1, (b[1] - a[1]) / l1), ((d[0] - b[0]) / l2, (d[1] - b[1]) / l2)
            if l1 > 1.5 * l2:
                w, k = u, 1.0
            elif l2 > 1.5 * l1:
                w, k = v, 1.0
            else:
                w = (u[0] + v[0], u[1] + v[1])
                k = math.hypot(*w)
                w, k = (w[0] / k, w[1] / k), 2.0 / k
            hit = min(near((b[0] - z * w[1] * self.T * k, b[1] + z * w[0] * self.T * k)) for z in (1, -1))
            if hit[0] < 0.1 * self.T:
                sharp[C[j]] = hit[1]
        for k in range(len(P)):
            if k in pos:
                self.sd[k] = (pos[k], 0.0)
                continue
            q, best = P[k], None
            for i in range(len(O) - 1):
                A, B = P[O[i]], P[O[i + 1]]
                h = acc[i + 1] - acc[i]
                t = ((q[0] - A[0]) * (B[0] - A[0]) + (q[1] - A[1]) * (B[1] - A[1])) / (h * h)
                t = min(1.0, max(0.0, t))
                d = math.hypot(q[0] - A[0] - t * (B[0] - A[0]), q[1] - A[1] - t * (B[1] - A[1]))
                if best is None or d < best[0] - 1e-6:
                    best = (d, acc[i] + t * h)
            self.sd[k] = (sharp.get(k, best[1]), best[0])

    def result(self):
        R = Result()
        R.pts, R.faces, R.groups, R.thick = [], [], [], self.T if self.board else 0.0
        R.prof, R.axes = self, (self.r, self.w, self.f)
        P_ = [self.pt[k] for k in self.loop]
        self.area = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(P_, P_[1:] + P_[:1]))) / 2
        D = self.D
        if self.board:
            R.kind = 'board'
            T, inn = self.T, set(self.inn)
            gam = (D + 2 * T) / D
            for i in range(len(self.V)):            # one flat point per model point: no break is possible
                k, y = self.key[i], self.y[i]
                s, t = self.sd[k]
                if k in inn:
                    d = D + T - (D - y) * gam
                elif t <= TOL:
                    d = y
                else:
                    d = y + t if y > D / 2 else y - t
                R.pts.append((s, d))
            es = [set(e) for e in getattr(self, 'ends', [])] if self.closed else []
            A = self.pt[self.out[0]]
            for f, (n, a) in zip(self.F, self.N):
                ks = [self.key[i] for i in f]
                side = abs(dot(n, self.f)) < 0.5
                e = [x for x in es if side and all(k in x for k in ks)]
                if e:                               # feet / ends: go on past the end of the outside
                    first = min(dist2(self.pt[k], A) for k in e[0]) < TOL
                    o = self.pt[self.out[0 if first else -1]]
                    g = []
                    for i, k in zip(f, ks):
                        x = dist2(self.pt[k], o)
                        g.append(len(R.pts))
                        R.pts.append((-x if first else self.len + x, self.y[i]))
                    R.faces.append(g)
                    R.groups.append('end')
                    continue
                R.faces.append(list(f))
                R.groups.append('inside' if side and all(k in inn for k in ks) else
                                'outside' if side and all(self.sd[k][1] <= TOL for k in ks) else 'edge')
            R.box = (0.0, -T, self.len, D + T)
            R.note = 'Bent board, %s mm thick. Outside length %s mm, depth %s mm.' % (f1(T), f1(self.len), f1(D)) if self.closed else \
                     'Open surface. Length %s mm, depth %s mm.' % (f1(self.len), f1(D))
            return R
        # solid profile (box, tube...): wrap around it, one joint at the lowest line
        R.kind = 'solid'
        L, P = self.loop, self.pt
        acc = [0.0]
        for a, b in zip(L, L[1:] + L[:1]):
            acc.append(acc[-1] + dist2(P[a], P[b]))
        at = dict((k, i) for i, k in enumerate(L))
        top = max(p[1] for p in (P[k] for k in L))
        ti = max(range(len(L)), key=lambda i: (P[L[i]][1] + P[L[(i + 1) % len(L)]][1], acc[i + 1] - acc[i]))
        s0, x0 = acc[ti], P[L[ti]][0]
        for f, (n, a) in zip(self.F, self.N):
            c = dot(n, self.f)
            g = []
            if abs(c) > 0.7:
                for i in f:
                    g.append((s0 + self.p[i][0] - x0, D + top - self.p[i][1] if c > 0 else self.p[i][1] - top))
                R.groups.append('edge')
            else:
                idx = [at.get(self.key[i]) for i in f]
                kn = [j for j in idx if j is not None]
                wrap = kn and 0 in kn and max(kn) > len(L) / 2
                for i, j in zip(f, idx):
                    s = acc[j] if j is not None else min(((dist2(P[q], self.p[i]), acc[m]) for m, q in enumerate(L)))[1]
                    g.append((acc[-1] if wrap and j == 0 else s, self.y[i]))
                R.groups.append('side')
            R.faces.append(list(range(len(R.pts), len(R.pts) + len(g))))
            R.pts += g
        h = top - min(P[k][1] for k in L)
        R.box = (0.0, -h, acc[-1], D + h)
        R.note = 'Solid shape. The image goes around it, with one joint at the bottom line. The end faces follow the top edge only.'
        return R


def fold(V, F, N):
    """Any other shape: start at the biggest top face and fold the faces out one by one."""
    key, grid = [], {}
    for v in V:
        key.append(grid.setdefault(tuple(int(round(c / TOL)) for c in v), len(grid)))
    edge = {}
    for fi, f in enumerate(F):
        for k in range(len(f)):
            a, b = key[f[k]], key[f[(k + 1) % len(f)]]
            if a != b:
                edge.setdefault((min(a, b), max(a, b)), []).append((fi, k))
    R = Result()
    R.kind, R.groups, uv = 'fold', ['side'] * len(F), [None] * len(F)
    left = set(i for i in range(len(F)) if N[i][1] > 0)
    off, links = 0.0, 0
    while left:
        seed = max(left, key=lambda i: N[i][1] * (1.0 + max(0.0, N[i][0][2])))
        n = N[seed][0]
        e = sub((1.0, 0.0, 0.0), tuple(n[0] * c for c in n)) if abs(n[0]) < 0.9 else sub((0.0, 1.0, 0.0), tuple(n[1] * c for c in n))
        e = unit(e)
        g = cross(n, e)
        o = V[F[seed][0]]
        uv[seed] = [(dot(sub(V[i], o), e), -dot(sub(V[i], o), g)) for i in F[seed]]
        part, heap, cnt = [seed], [], 0
        left.discard(seed)

        def push(fi):
            f = F[fi]
            for k in range(len(f)):
                a, b = key[f[k]], key[f[(k + 1) % len(f)]]
                for fj, m in edge.get((min(a, b), max(a, b)), ()):
                    if fj in left:
                        bend = 1 - dot(N[fi][0], N[fj][0])
                        heapq.heappush(heap, (round(bend, 3), -size(sub(V[f[k]], V[f[(k + 1) % len(f)]])), fj, fi, k, m))
        push(seed)
        while heap:
            _, _, fj, fi, k, m = heapq.heappop(heap)
            if fj not in left:
                continue
            f, g_ = F[fi], F[fj]
            A, B = uv[fi][k], uv[fi][(k + 1) % len(f)]
            i0, i1 = g_[m], g_[(m + 1) % len(g_)]
            if key[i0] != key[f[k]]:
                A, B = B, A
            x = unit(sub(V[i1], V[i0]))
            yv = cross(N[fj][0], x)
            h = math.hypot(B[0] - A[0], B[1] - A[1]) or 1.0
            c, s = (B[0] - A[0]) / h, (B[1] - A[1]) / h
            uv[fj] = []
            for i in g_:
                d = sub(V[i], V[i0])
                p, q = dot(d, x), dot(d, yv)
                uv[fj].append((A[0] + p * c + q * s, A[1] + p * s - q * c))
            left.discard(fj)
            part.append(fj)
            links += 1
            push(fj)
        xs = [p[0] for i in part for p in uv[i]]
        sh = off - min(xs)
        for i in part:
            uv[i] = [(p[0] + sh, p[1]) for p in uv[i]]
        off += max(xs) - min(xs) + 10
    R.pts, R.faces, joint = [], [], 0
    for fi, f in enumerate(F):
        u = uv[fi] or [(0.0, 0.0)] * len(f)
        R.faces.append(list(range(len(R.pts), len(R.pts) + len(f))))
        R.pts += u
    for e, L in edge.items():
        if len(L) == 2:
            q = []
            for fi, k in L:
                f = F[fi]
                a, b = R.pts[R.faces[fi][k]], R.pts[R.faces[fi][(k + 1) % len(f)]]
                q.append((a, b) if key[f[k]] == e[0] else (b, a))
            if max(dist2(q[0][0], q[1][0]), dist2(q[0][1], q[1][1])) > 0.5:
                joint += 1
    X, Y = [p[0] for p in R.pts], [p[1] for p in R.pts]
    R.box = (min(X), min(Y), max(X), max(Y))
    R.note = 'Folded face by face. %d of %d model edges have a visible joint.' % (joint, len(edge))
    return R


def stretch(V, F, R):
    """Biggest size change of the pattern per group, in percent, measured on the model edges."""
    o = {}
    for f, g, n in zip(F, R.faces, R.groups):
        for k in range(len(f)):
            j = (k + 1) % len(f)
            a = size(sub(V[f[k]], V[f[j]]))
            if a > 1:
                o[n] = max(o.get(n, 0.0), abs(dist2(R.pts[g[k]], R.pts[g[j]]) / a - 1) * 100)
    return o


def f1(v):
    return ('%.1f' % v).replace('.0', '') if abs(v - round(v)) < 0.05 else '%.1f' % v


class Placement(object):
    """Places the image on the unrolled shape."""

    def __init__(self, box, px, fit=True, width=0.0, scale=100.0, angle=0.0, dx=0.0, dy=0.0, mirror=False, flip=False):
        self.cx, self.cy = (box[0] + box[2]) / 2, (box[1] + box[3]) / 2
        a = math.radians(angle)
        self.c, self.s = math.cos(a), math.sin(a)
        w, h = box[2] - box[0] + 22, box[3] - box[1] + 2
        if fit:                                     # cover everything: the image is never repeated
            W, H = abs(w * self.c) + abs(h * self.s), abs(w * self.s) + abs(h * self.c)
            mm = max(W / px[0], H / px[1])
        else:
            mm = max(width, 1.0) / px[0]
        mm *= scale / 100.0
        self.w, self.h, self.mm = px[0] * mm, px[1] * mm, mm
        self.dx, self.dy, self.mx, self.my = dx, dy, -1 if mirror else 1, -1 if flip else 1

    def uv(self, p):
        x, y = (p[0] - self.cx) * self.mx - self.dx, (p[1] - self.cy) * self.my - self.dy
        return 0.5 + (x * self.c + y * self.s) / self.w, 0.5 - (y * self.c - x * self.s) / self.h

    def repeated(self, pts):
        return any(not (-1e-6 <= c <= 1 + 1e-6) for p in pts for c in self.uv(p))


def grid_image(path, pl, cell):
    """Numbered check squares with the same size as the image, to see breaks and stretch."""
    W = 2400
    H = max(16, int(round(W * pl.h / pl.w)))
    if H > 6000:
        W, H = int(W * 6000.0 / H), 6000
    k = W / pl.w
    im = QtGui.QImage(W, H, QtGui.QImage.Format_RGB32)
    p = QtGui.QPainter(im)
    ft = QtGui.QFont('Arial')
    ft.setPixelSize(max(6, int(cell * k * 0.3)))
    p.setFont(ft)
    for j in range(int(pl.h / cell) + 1):
        for i in range(int(pl.w / cell) + 1):
            r = QtCore.QRectF(i * cell * k, j * cell * k, cell * k + 1, cell * k + 1)
            p.fillRect(r, QtGui.QColor.fromHsv((i * 9) % 360, 70 if (i + j) % 2 else 160, 235 if (i + j) % 2 else 190))
            p.drawText(r, QtCore.Qt.AlignCenter, '%d.%d' % (i, j))
    p.end()
    im.save(path)


# ------------------------------------------------------------------ 3ds Max part
def mm_unit():
    return float(rt.units.decodeValue('1mm'))


def read_model(ob):
    po, mm = rt.polyop, mm_unit()
    po.collapseDeadStructs(ob)
    V = []
    for i in range(1, int(po.getNumVerts(ob)) + 1):
        v = po.getVert(ob, i)
        V.append((v.x / mm, v.y / mm, v.z / mm))
    F = [[int(k) - 1 for k in po.getFaceVerts(ob, i)] for i in range(1, int(po.getNumFaces(ob)) + 1)]
    return V, F


class Job(object):
    """One model with its unrolled points."""

    def __init__(self, src, method, copy):
        self.src = src if copy else None
        self.ob = ob = rt.copy(src) if copy else src
        try:
            rt.convertToPoly(ob)
            if copy:
                ob.name = rt.uniqueName(str(src.name) + ' CONTINUOUS ')
            self.V, self.F = read_model(ob)
            if len(self.F) > 60000:
                raise ValueError('This model has too many faces (%d). Use a lighter model.' % len(self.F))
            self.R = unroll(self.V, self.F, method)
        except Exception:
            if copy:
                rt.delete(ob)
            raise
        self.st = stretch(self.V, self.F, self.R)
        self.seen = [self.R.pts[k] for f, g in zip(self.R.faces, self.R.groups) if g != 'end' for k in f]
        self.ch = None
        if copy:
            src.isHidden = True

    def put(self, pl, ch):
        po, ob, R = rt.polyop, self.ob, self.R
        if self.ch != ch:
            po.setMapSupport(ob, ch, True)
            po.defaultMapFaces(ob, ch)
            po.setNumMapVerts(ob, ch, max(len(R.pts), len(self.V)), keep=True)
            for i, f in enumerate(R.faces):
                po.setMapFace(ob, ch, i + 1, rt.Array(*[k + 1 for k in f]))
            self.ch = ch
        for i, p in enumerate(R.pts):
            u, v = pl.uv(p)
            po.setMapVert(ob, ch, i + 1, rt.Point3(u, v, 0))
        rt.update(ob)


def bitmaps(mat):
    """(map, property with the file name) for every bitmap in a material, V-Ray and Corona too."""
    o = []
    for cls, prop in (('BitmapTexture', 'fileName'), ('CoronaBitmap', 'filename'), ('VRayBitmap', 'HDRIMapName'), ('VRayHDRI', 'HDRIMapName')):
        try:
            for m in rt.getClassInstances(getattr(rt, cls), target=mat):
                o.append((m, prop))
        except Exception:
            pass
    return o


def prepare_map(tex, ch, mirror):
    """Explicit channel, no extra tiling, offset or rotation in the map itself."""
    c = getattr(tex, 'coords', None)
    if c is None:
        return False
    for k, v in (('realWorldScale', False), ('mappingType', 0), ('mapping', 0), ('mapChannel', ch), ('U_Offset', 0.0), ('V_Offset', 0.0),
                 ('U_Tiling', 1.0), ('V_Tiling', 1.0), ('U_Angle', 0.0), ('V_Angle', 0.0), ('W_Angle', 0.0),
                 ('U_Mirror', mirror), ('V_Mirror', mirror), ('U_Tile', not mirror), ('V_Tile', not mirror)):
        try:
            setattr(c, k, v)
        except Exception:
            pass
    return True


# ------------------------------------------------------------------ window
class Window(QtWidgets.QDialog):
    def __init__(self, parent=None):
        super(Window, self).__init__(parent)
        self.setWindowTitle('Continuous Texture  -  Charstin')
        self.jobs, self.px, self.mat, self.tex, self.upd, self.busy = [], None, None, None, None, False
        self.set = ct_update.Settings() if ct_update else None
        both = QtWidgets.QHBoxLayout(self)
        left = QtWidgets.QWidget()
        left.setMinimumWidth(440)
        both.addWidget(left, 1)
        L = QtWidgets.QVBoxLayout(left)
        L.setContentsMargins(0, 0, 0, 0)

        def group(t):
            b = QtWidgets.QGroupBox(t)
            L.addWidget(b)
            return QtWidgets.QGridLayout(b)

        def combo(*a):
            c = QtWidgets.QComboBox()
            c.addItems(a)
            return c
        g = group('1.  Image')
        self.path = QtWidgets.QLineEdit()
        self.path.setPlaceholderText('Empty = take the image from the model material')
        b = QtWidgets.QPushButton('Choose...')
        b.clicked.connect(self.choose)
        g.addWidget(self.path, 0, 0)
        g.addWidget(b, 0, 1)
        self.newmat = QtWidgets.QCheckBox('Make a new material (off = keep my material, only fix the mapping)')
        g.addWidget(self.newmat, 1, 0, 1, 2)
        g = group('2.  Model')
        self.method = combo('Automatic', 'Bent board / constant profile', 'Fold face by face')
        self.copy = QtWidgets.QCheckBox('Work on a copy and hide the original')
        self.copy.setChecked(True)
        self.ch = QtWidgets.QSpinBox()
        self.ch.setRange(1, 99)
        g.addWidget(QtWidgets.QLabel('Method'), 0, 0)
        g.addWidget(self.method, 0, 1)
        g.addWidget(QtWidgets.QLabel('Map channel'), 0, 2)
        g.addWidget(self.ch, 0, 3)
        g.addWidget(self.copy, 1, 0, 1, 4)
        self.go = QtWidgets.QPushButton('Make texture continuous on selected model')
        self.go.setMinimumHeight(36)
        self.go.clicked.connect(self.apply)
        L.addWidget(self.go)
        g = group('3.  Image position  (live)')
        self.fit = combo('Fit whole image, no repeat', 'Real image width')
        self.wid = self.spin(1, 2000, 185, ' cm', 1)
        self.rep = combo('Repeat', 'Repeat mirrored')
        g.addWidget(QtWidgets.QLabel('Size'), 0, 0)
        g.addWidget(self.fit, 0, 1)
        g.addWidget(self.wid, 0, 2)
        g.addWidget(QtWidgets.QLabel('If too small'), 1, 0)
        g.addWidget(self.rep, 1, 1)
        self.v = {}
        for k, (key, t, lo, hi, d, suf) in enumerate((('scale', 'Scale', 10, 400, 100, ' %'), ('angle', 'Rotate', -180, 180, 0, u'\u00b0'),
                                                      ('dx', 'Move along', -200, 200, 0, ' cm'), ('dy', 'Move across', -200, 200, 0, ' cm'))):
            s = self.spin(lo, hi, d, suf, 2)
            sl = QtWidgets.QSlider(QtCore.Qt.Horizontal)
            sl.setRange(lo, hi)
            sl.setValue(d)
            sl.valueChanged.connect(s.setValue)
            s.valueChanged.connect(lambda x, q=sl: (q.blockSignals(True), q.setValue(int(round(x))), q.blockSignals(False)))
            g.addWidget(QtWidgets.QLabel(t), k + 2, 0)
            g.addWidget(sl, k + 2, 1)
            g.addWidget(s, k + 2, 2)
            self.v[key] = s
        self.mir, self.flp, self.grid = (QtWidgets.QCheckBox(t) for t in ('Mirror left / right', 'Mirror front / back', 'Show check squares (5 cm)'))
        g.addWidget(self.mir, 6, 1)
        g.addWidget(self.flp, 7, 1)
        g.addWidget(self.grid, 8, 1)
        b = QtWidgets.QPushButton('Reset position')
        b.clicked.connect(self.reset)
        g.addWidget(b, 6, 2)
        self.info = QtWidgets.QLabel('Select your model and press the button.')
        self.info.setWordWrap(True)
        self.info.setMinimumHeight(90)
        self.info.setAlignment(QtCore.Qt.AlignTop)
        L.addWidget(self.info)
        self.back = QtWidgets.QPushButton('Cancel: delete the copy and show the original')
        self.back.setEnabled(False)
        self.back.clicked.connect(self.restore)
        L.addWidget(self.back)
        self.tm = QtCore.QTimer(self)
        self.tm.setSingleShot(True)
        self.tm.setInterval(40)
        self.tm.timeout.connect(self.live)
        for w in (self.mir, self.flp, self.grid):
            w.toggled.connect(lambda *_: self.tm.start())
        for w in (self.fit, self.rep):
            w.currentIndexChanged.connect(lambda *_: self.tm.start())
        self.fit.currentIndexChanged.connect(lambda i: self.wid.setEnabled(i == 1))
        self.wid.setEnabled(False)
        self.ch.valueChanged.connect(lambda *_: self.tm.start())
        if ct_print and ct_update:
            right = QtWidgets.QWidget()
            right.setMinimumWidth(400)
            both.addWidget(right, 1)
            self.right(QtWidgets.QVBoxLayout(right), combo)
            self.load_state()
        for b in self.findChildren(QtWidgets.QPushButton):
            b.setAutoDefault(False)                 # Enter in a number field must not press a button

    # ---------------------------------------------------------- PRINT EXPORT and SOFTWARE UPDATE
    def right(self, L, combo):
        L.setContentsMargins(0, 0, 0, 0)
        lab = QtWidgets.QLabel

        def num(lo, hi, v, suf, dec=0):
            s = QtWidgets.QDoubleSpinBox()
            s.setRange(lo, hi)
            s.setDecimals(dec)
            s.setSuffix(suf)
            s.setValue(v)
            s.valueChanged.connect(self.hint)
            return s
        b = QtWidgets.QGroupBox('PRINT EXPORT')
        L.addWidget(b)
        g = QtWidgets.QGridLayout(b)
        self.pmode = combo('Every face apart', 'Unrolled (sheet bends round the corner)')
        self.pfmt = combo('PNG', 'TIFF', 'JPG')
        self.pres = combo('Print dpi', '2K', '4K', '8K', 'Own pixels')
        self.pdpi, self.ppx = num(20, 600, 150, ' dpi'), num(256, 30000, 6000, ' px')
        self.pext = num(0, 50, 2, ' mm', 1)
        self.psame = QtWidgets.QCheckBox('Same dpi for all faces (recommended)')
        self.psame.setChecked(True)
        self.pcan = QtWidgets.QCheckBox('Own sheet')
        self.pcw, self.pch = num(1, 1000, 244, ' cm', 1), num(1, 1000, 122, ' cm', 1)
        g.setColumnMinimumWidth(0, 100)
        g.setColumnStretch(1, 1)
        g.setColumnStretch(3, 1)
        g.addWidget(lab('Pieces'), 0, 0)
        g.addWidget(self.pmode, 0, 1, 1, 3)
        g.addWidget(lab('File type'), 1, 0)
        g.addWidget(self.pfmt, 1, 1)
        g.addWidget(lab('Extra each side'), 1, 2)
        g.addWidget(self.pext, 1, 3)
        g.addWidget(lab('Resolution'), 2, 0)
        g.addWidget(self.pres, 2, 1)
        g.addWidget(self.pdpi, 2, 2, 1, 2)
        g.addWidget(self.ppx, 2, 2, 1, 2)
        g.addWidget(self.psame, 3, 1, 1, 3)
        g.addWidget(self.pcan, 4, 0)
        g.addWidget(self.pcw, 4, 1)
        g.addWidget(lab('x'), 4, 2, QtCore.Qt.AlignCenter)
        g.addWidget(self.pch, 4, 3)
        self.phint = lab('Make the texture continuous first, then export.')
        self.phint.setWordWrap(True)
        self.phint.setMinimumHeight(48)
        g.addWidget(self.phint, 5, 0, 1, 4)
        self.pgo = QtWidgets.QPushButton('Export Faces for Printing...')
        self.pgo.setMinimumHeight(34)
        self.pgo.clicked.connect(self.export_faces)
        g.addWidget(self.pgo, 6, 0, 1, 4)
        self.pbar = QtWidgets.QProgressBar()
        g.addWidget(self.pbar, 7, 0, 1, 4)
        for w in (self.pmode, self.pres):
            w.currentIndexChanged.connect(self.hint)
        for w in (self.psame, self.pcan):
            w.toggled.connect(self.hint)

        b = QtWidgets.QGroupBox('SOFTWARE UPDATE')
        L.addWidget(b)
        g = QtWidgets.QGridLayout(b)
        self.unow, self.ulat = lab('<b>%s</b>' % VERSION), lab('not checked yet')
        g.addWidget(lab('Installed version'), 0, 0)
        g.addWidget(self.unow, 0, 1)
        g.addWidget(lab('Latest version'), 1, 0)
        g.addWidget(self.ulat, 1, 1)
        self.usrc = QtWidgets.QLineEdit()
        self.usrc.setPlaceholderText('owner/repository  on GitHub')
        g.addWidget(lab('Update address'), 2, 0)
        g.addWidget(self.usrc, 2, 1, 1, 2)
        self.uauto = QtWidgets.QCheckBox('Check when 3ds Max starts')
        self.uinst = QtWidgets.QCheckBox('Download and install by itself')
        g.addWidget(self.uauto, 3, 0, 1, 2)
        g.addWidget(self.uinst, 4, 0, 1, 2)
        self.ubar = QtWidgets.QProgressBar()
        g.addWidget(self.ubar, 5, 0, 1, 3)
        self.utxt = lab('')
        self.utxt.setWordWrap(True)
        self.utxt.setMinimumHeight(34)
        g.addWidget(self.utxt, 6, 0, 1, 3)
        self.uchk, self.uins = QtWidgets.QPushButton('Check for Updates'), QtWidgets.QPushButton('Install and reload')
        self.uhis, self.uold = QtWidgets.QPushButton('Update history'), QtWidgets.QPushButton('Back to previous version')
        for b, f, p in ((self.uchk, self.check_update, (7, 0, 1, 1)), (self.uins, self.install_update, (7, 1, 1, 2)),
                        (self.uhis, self.history, (8, 0, 1, 1)), (self.uold, self.previous, (8, 1, 1, 2))):
            b.clicked.connect(f)
            g.addWidget(b, *p)
        L.addStretch(1)
        self.ut = QtCore.QTimer(self)
        self.ut.setInterval(150)
        self.ut.timeout.connect(self.update_tick)

    KEEP = ('newmat', 'method', 'copy', 'ch', 'fit', 'wid', 'rep', 'pmode', 'pfmt', 'pres', 'pdpi', 'ppx', 'pext', 'psame', 'pcan', 'pcw', 'pch', 'uauto', 'uinst')

    def save_state(self):
        o = {}
        for k in self.KEEP:
            w = getattr(self, k)
            o[k] = w.isChecked() if isinstance(w, QtWidgets.QCheckBox) else w.currentIndex() if isinstance(w, QtWidgets.QComboBox) else w.value()
        src = self.usrc.text().strip()
        self.set.d = ct_update.Settings().d         # the updater may have written its own values meanwhile
        self.set.put(window=o, source='' if src == ct_update.SOURCE else src, auto=self.uauto.isChecked(), install=self.uinst.isChecked(),
                     pos=[self.x(), self.y()], image=self.path.text())

    def load_state(self):
        d = self.set.d
        self.uauto.setChecked(d.get('auto', True))
        self.uinst.setChecked(d.get('install', True))
        self.usrc.setText(d.get('source') or ct_update.SOURCE)
        for k, v in (d.get('window') or {}).items():
            w = getattr(self, k, None) if k in self.KEEP else None
            try:
                if isinstance(w, QtWidgets.QCheckBox):
                    w.setChecked(bool(v))
                elif isinstance(w, QtWidgets.QComboBox):
                    w.setCurrentIndex(int(v))
                elif w is not None:
                    w.setValue(type(w.value())(v))
            except (TypeError, ValueError):
                pass
        if os.path.isfile(d.get('image') or ''):
            self.path.setText(d['image'])
        p = d.get('pos')
        if p and QtWidgets.QApplication.primaryScreen().virtualGeometry().contains(QtCore.QRect(p[0], p[1], 200, 100)):
            self.move(p[0], p[1])
        self.hint()
        w = ct_update.pending()
        self.uins.setEnabled(bool(w))
        self.uold.setEnabled(any(v != VERSION for v in ct_update.backups()))
        if w:
            self.ulat.setText('<b>%s</b>' % w)
            self.utxt.setText('Version %s is downloaded. It is installed the next time you open this window, or press "Install and reload".' % w)
        elif d.get('news') == VERSION:
            self.ulat.setText('<b>%s</b>' % VERSION)
            self.utxt.setText('<b>Updated to version %s.</b> Press "Update history" to see what is new.' % VERSION)
            self.set.put(news=None)
        elif not self.usrc.text():
            self.utxt.setText('Write the update address one time. It is saved.')

    def done(self, r):
        self.leave()
        super(Window, self).done(r)

    def closeEvent(self, e):
        self.leave()
        super(Window, self).closeEvent(e)

    def leave(self):
        if self.set is not None:
            self.ut.stop()
            self.save_state()

    def options(self):
        i = self.pres.currentIndex()
        return dict(mode=('flat', 'roll')[self.pmode.currentIndex()], fmt=self.pfmt.currentText(), res=('dpi', '2K', '4K', '8K', 'px')[i],
                    dpi=self.pdpi.value(), px=int(self.ppx.value()), same=self.psame.isChecked(), extra=self.pext.value(),
                    canvas=(self.pcw.value() * 10, self.pch.value() * 10) if self.pcan.isChecked() else None)

    def hint(self, *_):
        i = self.pres.currentIndex()
        self.pdpi.setVisible(i == 0)
        self.ppx.setVisible(i == 4)
        self.psame.setEnabled(i != 0)
        self.pcw.setEnabled(self.pcan.isChecked())
        self.pch.setEnabled(self.pcan.isChecked())
        jobs = [j for j in self.jobs if hasattr(j, 'pl')]
        if not jobs:
            return self.phint.setText('Make the texture continuous first, then export.')
        try:
            o, P = self.options(), []
            for j in jobs:
                c = j.__dict__.setdefault('pieces', {})
                if o['mode'] not in c:
                    c[o['mode']] = [q for q in ct_print.build(sys.modules[__name__], j.V, j.F, j.R, j.pl, o['mode'])]
                P += c[o['mode']]
            P = [q for q in P if not q.ball and min(q.w, q.h) >= 1]
            if not P:
                return self.phint.setText('No flat or simply curved surface found.')
            d = ct_print.resolution(P, o)
            b, e = max(zip(P, d), key=lambda t: t[0].w * t[0].h), 2 * o['extra']
            w, h = o['canvas'] or (b[0].w + e, b[0].h + e)
            t = '%d faces. Biggest: %s x %s mm = %d x %d pixels, %d dpi.' % (len(P), f1(w), f1(h), round(w * b[1] / 25.4), round(h * b[1] / 25.4), b[1])
            if min(d) < 100:
                t += ' <b>Low for printing:</b> use 150 dpi.'
            self.phint.setText(t)
        except Exception as e:
            self.phint.setText('%s' % e)

    def export_faces(self):
        jobs = [j for j in self.jobs if rt.isValidNode(j.ob)]
        if not jobs:
            return self.say('Select your model and press "Make texture continuous on selected model" first.')
        d = QtWidgets.QFileDialog.getExistingDirectory(self, 'Save the print images in', self.set.get('folder', '') or '')
        if not d:
            return
        self.set.put(folder=d)
        self.live()                                 # the exported position is exactly the one on the model
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        self.setEnabled(False)
        self.busy = True
        msg = None
        try:
            L, names = [], {}
            for j in jobs:
                V, F = read_model(j.ob)
                if [len(f) for f in F] != [len(f) for f in j.F] or any(
                        abs(size(sub(V[f[0]], V[k])) - size(sub(j.V[f[0]], j.V[k]))) > 0.01 for f in j.F for k in f[1:]):
                    raise ValueError('"%s" was changed after the mapping. Press "Make texture continuous on selected model" again, then export.' % j.ob.name)
                n = str((j.src or j.ob).name)
                names[n] = names.get(n, 0) + 1
                L.append((n if names[n] == 1 else '%s (%d)' % (n, names[n]), j.V, j.F, j.R, j.pl, j.pl.repeated(j.seen)))
            out, k = os.path.join(d, 'PRINT FACES'), 2
            while os.path.exists(out):
                out, k = os.path.join(d, 'PRINT FACES %d' % k), k + 1

            def step(a, b, t):
                self.pbar.setMaximum(b)
                self.pbar.setValue(a)
                self.phint.setText(t)
                QtWidgets.QApplication.processEvents()
            a = time.time()
            _, rows, warn = ct_print.export(sys.modules[__name__], L, self.img, self.rep.currentIndex() == 1, out, self.options(), step)
            msg = '%d images saved in:\n%s\n\nSizes are in PRINT LIST.csv. Print at 100 %%, no "fit to page".\nTime: %d seconds.' % (len(rows), out, time.time() - a)
            if warn:
                msg += '\n\nNot exported:\n' + '\n'.join(warn[:8])
        except Exception as e:
            if not isinstance(e, ValueError):
                print(traceback.format_exc())
            msg = str(e)
        finally:
            self.busy = False
            self.setEnabled(True)
            QtWidgets.QApplication.restoreOverrideCursor()
            self.pbar.reset()
            self.hint()
        self.say(msg)

    def check_update(self):
        if self.upd and self.upd.state == 'busy':
            return
        if not self.usrc.text().strip():
            return self.utxt.setText('Write the update address first:  owner/repository')
        self.save_state()
        self.upd = ct_update.Updater(self.usrc.text(), download=True, manual=True)
        self.uchk.setEnabled(False)
        self.ut.start()

    def update_tick(self):
        u = self.upd
        self.ubar.setValue(u.percent)
        self.utxt.setText(u.text)
        if u.latest:
            self.ulat.setText('<b>%s</b>' % u.latest)
        if u.state == 'busy':
            return
        self.ut.stop()
        self.uchk.setEnabled(True)
        if u.history:
            self.set.d = ct_update.Settings().d
            self.set.put(history=u.history)
        self.uins.setEnabled(u.state == 'ready')
        if u.state == 'ready':
            self.utxt.setText(u.text + ' Press "Install and reload", or it is installed the next time you open this window.')

    def reload(self, install):
        """Closes this window and opens the tool again from the files on disk."""
        self.close()
        p = ct_update.at('ct_loader.py')
        g = {'__name__': 'ct_loader', '__file__': p}
        with open(p, encoding='utf-8') as f:
            exec(compile(f.read(), p, 'exec'), g)
        g['start'](install).show()

    def install_update(self):
        if self.busy:
            return
        if self.jobs and QtWidgets.QMessageBox.question(self, 'Continuous Texture', 'The window will restart. Your models keep their texture, but the live sliders '
                                                       'stop for them.\n\nInstall now?') != QtWidgets.QMessageBox.Yes:
            return
        self.utxt.setText('Installing...')
        self.ubar.setValue(98)
        self.reload(True)

    def previous(self):
        L = [v for v in ct_update.backups() if v != VERSION]
        if not L or QtWidgets.QMessageBox.question(self, 'Continuous Texture', 'Go back to the version before %s?' % VERSION) != QtWidgets.QMessageBox.Yes:
            return
        self.save_state()
        try:
            ct_update.go_back()
        except Exception as e:
            return self.say('The previous version could not be restored.\n%s' % e)
        self.reload(False)

    def history(self):
        H = ct_update.Settings().get('history') or HISTORY
        if ct_update.num(H[0].get('version')) < ct_update.num(VERSION):
            H = HISTORY
        d = QtWidgets.QDialog(self)
        d.setWindowTitle('Update history')
        d.resize(460, 420)
        t = QtWidgets.QPlainTextEdit('\n\n'.join('VERSION %s   %s\n%s' % (h.get('version', ''), h.get('date', ''), '\n'.join('- %s' % n for n in h.get('notes', []))) for h in H))
        t.setReadOnly(True)
        QtWidgets.QVBoxLayout(d).addWidget(t)
        (d.exec_ if hasattr(d, 'exec_') else d.exec)()

    def spin(self, lo, hi, val, suf, dec):
        s = QtWidgets.QDoubleSpinBox()
        s.setRange(lo, hi)
        s.setDecimals(dec)
        s.setSuffix(suf)
        s.setValue(val)
        s.valueChanged.connect(lambda *_: self.tm.start())
        return s

    def choose(self):
        p = QtWidgets.QFileDialog.getOpenFileName(self, 'Choose the image', self.path.text(), 'Images (*.png *.jpg *.jpeg *.tif *.tiff *.bmp)')[0]
        if p:
            self.path.setText(p)
            self.newmat.setChecked(True)

    def say(self, t):
        QtWidgets.QMessageBox.information(self, 'Continuous Texture', t)

    def reset(self):
        for k, s in self.v.items():
            s.setValue(100 if k == 'scale' else 0)
        self.mir.setChecked(False)
        self.flp.setChecked(False)

    def place(self, box):
        return Placement(box, self.px, self.fit.currentIndex() == 0, self.wid.value() * 10, self.v['scale'].value(), self.v['angle'].value(),
                         self.v['dx'].value() * 10, self.v['dy'].value() * 10, self.mir.isChecked(), self.flp.isChecked())

    def apply(self):
        sel = [o for o in rt.selection if rt.superClassOf(o) == rt.GeometryClass]
        if not sel:
            return self.say('Select your model first.')
        for j in self.jobs:                          # pressed again: start from the original, replace the copy
            if j.src is not None and rt.isValidNode(j.src) and rt.isValidNode(j.ob):
                for k, o in enumerate(sel):
                    if o == j.ob:
                        j.src.isHidden = False
                        rt.delete(j.ob)
                        sel[k] = j.src
                        break
        QtWidgets.QApplication.setOverrideCursor(QtCore.Qt.WaitCursor)
        msg = None
        try:
            img = self.path.text().strip()
            if not img:
                for m, prop in bitmaps(sel[0].material) if sel[0].material is not None else ():
                    q = str(getattr(m, prop) or '')
                    if os.path.isfile(q):
                        img = q
                        break
                if not img:
                    raise ValueError('No image was found in the material. Choose the image first.')
            z = QtGui.QImageReader(img).size()
            if z.width() <= 0:
                raise ValueError('This image cannot be read:\n' + img)
            self.img, self.px = img, (z.width(), z.height())
            with pymxs.undo(True, 'Continuous Texture'):
                jobs = []
                for o in sel:
                    jobs.append(Job(o, ('auto', 'profile', 'fold')[self.method.currentIndex()], self.copy.isChecked()))
                self.jobs, self.tex, self.mat = jobs, None, None
                if self.newmat.isChecked() or sel[0].material is None:
                    self.tex = rt.BitmapTexture(fileName=img)
                    self.mat = rt.StandardMaterial(name='CONTINUOUS TEXTURE')
                    self.mat.diffuseMap = self.tex
                    for j in jobs:
                        j.ob.material = self.mat
                self.keep = [j.ob.material for j in jobs]
                rt.select(rt.Array(*[j.ob for j in jobs]))
                self.live(False)
            self.back.setEnabled(self.copy.isChecked())
        except Exception as e:
            if not isinstance(e, ValueError):
                print(traceback.format_exc())
            msg = str(e) if isinstance(e, ValueError) else 'Error: %s\n\nThe full text is in the MAXScript Listener (F11).' % e
        finally:
            QtWidgets.QApplication.restoreOverrideCursor()
        if msg:
            self.say(msg)

    def live(self, guard=True):
        if not self.jobs:
            return
        try:
            alive = [j for j in self.jobs if rt.isValidNode(j.ob)]
            if not alive:
                self.jobs = []
                return
            ch, mirror, txt = self.ch.value(), self.rep.currentIndex() == 1, []
            for n, j in enumerate(alive):
                pl = self.place(j.R.box)
                if guard:
                    with pymxs.undo(False):
                        j.put(pl, ch)
                else:
                    j.put(pl, ch)
                names = (('outside', 'outside'), ('edge', 'edges'), ('inside', 'inside'), ('side', 'sides'))
                txt.append('<b>%s</b><br>%s<br>Image: %d dpi at this size%s.<br>Biggest stretch: %s.%s' % (
                    j.ob.name, j.R.note, round(25.4 / pl.mm), ', <b>repeated</b>' if pl.repeated(j.seen) else ', not repeated',
                    ', '.join('%s %.1f %%' % (t, j.st[k]) for k, t in names if k in j.st),
                    ' (Only in the round corner, where the inside line is shorter.)' if j.st.get('inside', 0) > 12 else ''))
                j.pl = pl
            for m in self.keep:
                for tex, _ in bitmaps(m) if m is not None else ():
                    if not prepare_map(tex, ch, mirror):
                        txt.append('Set tiling 1 and map channel %d in your bitmap map by hand.' % ch)
            self.check(alive, ch)
            if self.tex is not None:
                rt.showTextureMap(self.mat, self.tex, True)
            self.info.setText('<br>'.join(txt))
            if ct_print and ct_update:
                self.hint()
            rt.redrawViews()
        except Exception as e:
            if not guard:
                raise
            print(traceback.format_exc())
            self.info.setText('Error: %s' % e)

    def check(self, jobs, ch):
        """Check squares on / off."""
        if self.grid.isChecked():
            self.gn = getattr(self, 'gn', 0) + 1
            for k, j in enumerate(jobs):
                f = os.path.join(tempfile.gettempdir(), 'continuous_check_%d_%d.png' % (k, self.gn % 2))
                grid_image(f, j.pl, 50.0)
                t = rt.BitmapTexture(fileName=f)
                prepare_map(t, ch, False)
                m = rt.StandardMaterial(name='CHECK SQUARES')
                m.diffuseMap = t
                m.selfIllumAmount = 60
                j.ob.material = m
                rt.showTextureMap(m, t, True)
            self.shown = True
        elif getattr(self, 'shown', False):
            for j, m in zip(self.jobs, self.keep):
                if rt.isValidNode(j.ob):
                    j.ob.material = m
            self.shown = False

    def restore(self):
        with pymxs.undo(True, 'Continuous Texture cancel'):
            for j in self.jobs:
                if j.src is not None and rt.isValidNode(j.src):
                    j.src.isHidden = False
                    if rt.isValidNode(j.ob):
                        rt.delete(j.ob)
        self.jobs = []
        self.back.setEnabled(False)
        self.info.setText('The original model is back.')
        rt.redrawViews()


HISTORY = [
    {'version': '2.0.0', 'date': '2026-12-19', 'notes': ['New: PRINT EXPORT. Every face as a true-size image for UV printing.',
                                                          'New: SOFTWARE UPDATE. New versions arrive by themselves.',
                                                          'The window remembers your settings.',
                                                          'Better: exact pattern position where the inside curve starts.']},
    {'version': '1.0.0', 'date': '2026-12-19', 'notes': ['First version: continuous mapping on your own model with live position.']},
]


def startup():
    """Runs when 3ds Max starts: quiet check in the background, no window."""
    if not ct_update:
        return
    st = ct_update.Settings()
    src = st.get('source') or ct_update.SOURCE
    if not src or not st.get('auto', True):
        return
    u = ct_update.Updater(src, download=st.get('install', True))
    tm = QtCore.QTimer()
    tm.setInterval(500)

    def tick():
        if u.state == 'busy':
            return
        tm.stop()
        if u.state == 'ready':
            w = getattr(sys, '_continuous_texture', None)
            try:
                used = w is not None and w.isVisible()
            except RuntimeError:
                used = False
            if not used:                            # nobody is using the tool: replace the files now
                try:
                    v = ct_update.install_pending()
                    if v:
                        print('Continuous Texture: updated to version %s.' % v)
                except Exception as e:
                    print('Continuous Texture: the update is installed later. %s' % e)
        elif u.state == 'found':
            print('Continuous Texture: %s' % u.text)
    tm.timeout.connect(tick)
    tm.start()
    sys._continuous_texture_startup = (tm, u)


def show():
    parent = None
    try:
        import qtmax
        parent = qtmax.GetQMaxMainWindow()
    except Exception:
        pass
    old = getattr(sys, '_continuous_texture', None)
    if old is not None:
        try:
            old.close()
        except Exception:
            pass
    sys._continuous_texture = w = Window(parent)
    w.show()
    return w


if __name__ == '__main__' and rt is not None:
    show()
