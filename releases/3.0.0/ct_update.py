# -*- coding: utf-8 -*-
"""Continuous Texture - settings and safe automatic updates (no 3ds Max calls in here)."""
import hashlib, json, os, re, shutil, ssl, threading, time
from urllib.request import Request, urlopen

HOME = os.environ.get('CT_HOME') or os.path.join(os.environ.get('APPDATA') or os.path.expanduser('~'), 'Charstin', 'ContinuousTexture')
MAIN = 'continuous_texture.py'
SOURCE = 'karwanoray/continuous-texture'                    # update address built into this release, for example  owner/repository
OK_NAME = re.compile(r'^[A-Za-z0-9_]+\.py$')
LIMIT = 5 * 1024 * 1024


def at(*a): return os.path.join(HOME, *a)


def num(v):
    """'1.10.2' -> (1, 10, 2)"""
    m = re.match(r'^\s*v?(\d+)\.(\d+)(?:\.(\d+))?\s*$', str(v or ''))
    return tuple(int(x or 0) for x in m.groups()) if m else (0, 0, 0)


def load(path, default):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return default


def save(path, data):
    d = os.path.dirname(path)
    if not os.path.isdir(d):
        os.makedirs(d)
    with open(path + '.tmp', 'w', encoding='utf-8') as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(path + '.tmp', path)


class Settings(object):
    """User settings. Kept in their own file, an update never touches it."""
    path = property(lambda s: at('settings.json'))

    def __init__(self): self.d = load(self.path, {})
    def get(self, k, default=None): return self.d.get(k, default)

    def put(self, **k):
        self.d.update(k)
        try:
            save(self.path, self.d)
        except OSError as e:
            print('Continuous Texture: settings not saved. %s' % e)


def address(src):
    """'owner/repository' on GitHub, or a full https folder address."""
    s = (src or '').strip().rstrip('/')
    s = re.sub(r'\.git$', '', s)
    m = re.match(r'^(?:https?://)?(?:www\.)?github\.com/([\w.-]+)/([\w.-]+)(?:/tree/([\w./-]+))?$', s) or re.match(r'^([\w-]+)/([\w.-]+)()$', s)
    if m:
        return 'https://raw.githubusercontent.com/%s/%s/%s' % (m.group(1), m.group(2), m.group(3) or 'main')
    if re.match(r'^https://[\w.-]+(:\d+)?(/\S*)?$', s) or re.match(r'^http://127\.0\.0\.1:\d+(/\S*)?$', s):
        return s
    raise ValueError('Write the address as  owner/repository  (GitHub) or a full https:// address.')


def fetch(url, tick=None, limit=LIMIT):
    r = urlopen(Request(url, headers={'User-Agent': 'ContinuousTexture', 'Cache-Control': 'no-cache'}), timeout=15)
    try:
        if not (r.geturl().startswith('https://') or r.geturl().startswith('http://127.0.0.1:')):
            raise ValueError('The server sent the download to an unsafe address.')
        o = b''
        while True:
            b = r.read(32768)
            if not b:
                return o
            o += b
            if len(o) > limit:
                raise ValueError('The file on the server is too big.')
            if tick:
                tick(len(b))
    finally:
        r.close()


def check_manifest(m):
    if not isinstance(m, dict) or num(m.get('version')) == (0, 0, 0):
        raise ValueError('version.json on the server is not correct.')
    names = [f.get('name') for f in m.get('files', [])]
    if MAIN not in names or len(set(names)) != len(names):
        raise ValueError('version.json on the server has no correct file list.')
    for f in m['files']:
        if not OK_NAME.match(str(f['name'])) or not re.match(r'^[0-9a-f]{64}$', str(f.get('sha256'))):
            raise ValueError('version.json on the server has a wrong file entry.')
    return m


def verify(folder, m):
    """Every file complete, unchanged and readable as Python, with the promised version inside."""
    for f in m['files']:
        with open(os.path.join(folder, f['name']), 'rb') as h:
            b = h.read()
        if hashlib.sha256(b).hexdigest() != f['sha256']:
            raise ValueError('%s did not arrive complete. Try again in a few minutes.' % f['name'])
        t = b.decode('utf-8')
        code = compile(t, f['name'], 'exec')
        need = {'ct_loader.py': ('start', 'main', 'install'), 'ct_update.py': ('install_pending', 'go_back', 'recover', 'Updater')}.get(f['name'])
        if need:                                    # these two must work, they repair everything else: try them now
            g = {'__name__': 'check', '__file__': f['name']}
            exec(code, g)
            if not all(callable(g.get(k)) for k in need):
                raise ValueError('%s in the download is not complete.' % f['name'])
        if f['name'] == MAIN:
            v = re.search(r"^VERSION = '([\d.]+)'", t, re.M)
            if not v or num(v.group(1)) != num(m['version']):
                raise ValueError('The version inside the download does not match version.json.')


def installed():
    try:
        with open(at(MAIN), encoding='utf-8') as f:
            v = re.search(r"^VERSION = '([\d.]+)'", f.read(), re.M)
        return v.group(1) if v else '0.0.0'
    except OSError:
        return '0.0.0'


def pending():
    """Version that is downloaded and waits to be installed, or None."""
    m = load(at('pending', 'READY.json'), None)
    return m['version'] if m else None


def backups():
    d = at('backup')
    L = [v for v in (os.listdir(d) if os.path.isdir(d) else []) if os.path.isfile(os.path.join(d, v, 'READY.json'))]
    return sorted(L, key=num)


def _swap(folder, m):
    """Replaces files one by one. Each replacement is atomic, and an interrupted swap is repeated at the next start."""
    save(at('swap.json'), {'from': folder, 'manifest': m})
    for f in m['files']:
        tmp = at(f['name'] + '.new')
        shutil.copyfile(os.path.join(folder, f['name']), tmp)
        for k in range(10):                         # virus scanners can hold a file for a moment
            try:
                os.replace(tmp, at(f['name']))
                break
            except PermissionError:
                if k == 9:
                    raise
                time.sleep(0.2)
    os.remove(at('swap.json'))


def _backup():
    v = installed()
    if num(v) == (0, 0, 0):
        return
    d, tmp = at('backup', v), at('backup', v + '.tmp')
    shutil.rmtree(tmp, True)
    os.makedirs(tmp)
    L = []
    for n in sorted(os.listdir(HOME)):
        if OK_NAME.match(n):
            shutil.copyfile(at(n), os.path.join(tmp, n))
            with open(at(n), 'rb') as h:
                L.append({'name': n, 'sha256': hashlib.sha256(h.read()).hexdigest()})
    save(os.path.join(tmp, 'READY.json'), {'version': v, 'files': L})
    shutil.rmtree(d, True)
    os.rename(tmp, d)
    for old in backups()[:-3]:
        shutil.rmtree(at('backup', old), True)


def recover():
    """Finishes a swap that was interrupted (power cut, crash)."""
    s = load(at('swap.json'), None)
    if s:
        try:
            verify(s['from'], s['manifest'])
            _swap(s['from'], s['manifest'])
        except Exception as e:
            print('Continuous Texture: %s' % e)
            os.remove(at('swap.json'))


def install_pending():
    """Installs the waiting download. Returns the new version or None."""
    m = load(at('pending', 'READY.json'), None)
    if not m:
        return None
    try:
        if num(m['version']) > num(installed()):
            verify(at('pending'), m)
            _backup()
            _swap(at('pending'), m)
            st = Settings()
            st.put(history=m.get('history', []), news=m['version'], updated=time.strftime('%Y-%m-%d %H:%M'))
            return m['version']
    finally:
        shutil.rmtree(at('pending'), True)
    return None


def go_back(skip=True):
    """Puts the newest saved older version back. The bad version is not installed again by itself."""
    now = installed()
    L = [v for v in backups() if v != now]
    if not L:
        return None
    L = [v for v in L if num(v) < num(now)] or L
    d = at('backup', L[-1])
    m = load(os.path.join(d, 'READY.json'), None)
    verify(d, m)
    shutil.rmtree(at('pending'), True)
    _swap(d, m)
    if skip:
        Settings().put(skip=now)
    return m['version']


class Updater(object):
    """Works in the background. Read .state, .text, .percent, .latest from the window; no 3ds Max calls here."""

    def __init__(self, source, download=True, manual=False):
        self.source, self.download, self.manual = source, download, manual
        self.state, self.text, self.percent = 'busy', 'Checking for updates...', 0
        self.latest, self.history = None, []
        self.th = threading.Thread(target=self.run, name='ContinuousTextureUpdate')
        self.th.daemon = True
        self.th.start()

    def run(self):
        try:
            self.work()
        except ValueError as e:
            self.state, self.text = 'error', str(e)
        except ssl.SSLError:
            self.state, self.text = 'error', 'No safe connection to the server.'
        except OSError as e:
            c = getattr(e, 'code', None)
            self.state, self.text = 'error', 'Nothing found at this address (404). Check the name, and that the repository is public.' if c == 404 else \
                'No connection to the server%s.' % (' (%s)' % c if c else '')
        except Exception as e:
            self.state, self.text = 'error', 'Update error: %s' % e

    def work(self):
        base = address(self.source)
        m = check_manifest(json.loads(fetch('%s/version.json?t=%d' % (base, time.time())).decode('utf-8-sig')))
        self.latest, self.history = m['version'], m.get('history', [])
        now = installed()
        if num(m['version']) <= num(now):
            self.state, self.text, self.percent = 'latest', 'You have the latest version.', 100
            return
        if pending() == m['version']:
            self.state, self.text, self.percent = 'ready', 'Version %s is downloaded.' % m['version'], 100
            return
        if not self.manual and num(Settings().get('skip')) == num(m['version']):
            self.state, self.text = 'found', 'Version %s was removed by you. Press Check for updates to take it again.' % m['version']
            return
        if not self.download:
            self.state, self.text = 'found', 'Version %s is available.' % m['version']
            return
        tmp = at('download_%d' % os.getpid())
        shutil.rmtree(tmp, True)
        os.makedirs(tmp)
        try:
            tot, got = sum(int(f.get('size', 0)) for f in m['files']) or 1, [0]

            def tick(n):
                got[0] += n
                self.percent = min(95, int(95.0 * got[0] / tot))
                self.text = 'Downloading version %s...  %d %%' % (m['version'], self.percent)
            for f in m['files']:
                b = fetch('%s/releases/%s/%s' % (base, m['version'], f['name']), tick)
                with open(os.path.join(tmp, f['name']), 'wb') as h:
                    h.write(b)
            self.text = 'Checking the download...'
            verify(tmp, m)
            save(os.path.join(tmp, 'READY.json'), m)
            shutil.rmtree(at('pending'), True)
            os.rename(tmp, at('pending'))
        finally:
            shutil.rmtree(tmp, True)
        self.percent, self.text, self.state = 100, 'Version %s is downloaded.' % m['version'], 'ready'
