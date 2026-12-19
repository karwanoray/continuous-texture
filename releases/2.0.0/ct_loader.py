# -*- coding: utf-8 -*-
"""Continuous Texture - starts the tool, installs waiting updates first, and goes back if an update does not work."""
import os, shutil, sys, traceback, types

HOME = os.environ.get('CT_HOME') or os.path.join(os.environ.get('APPDATA') or os.path.expanduser('~'), 'Charstin', 'ContinuousTexture')
ORDER = ('ct_update', 'ct_print', 'continuous_texture')


def module(name, folder=HOME):
    """Always reads the file again, so an update works without restarting 3ds Max."""
    p = os.path.join(folder, name + '.py')
    with open(p, encoding='utf-8') as f:
        code = compile(f.read(), p, 'exec')
    m = types.ModuleType(name)
    m.__file__ = p
    old = sys.modules.get(name)
    sys.modules[name] = m
    try:
        exec(code, m.__dict__)
    except BaseException:
        if old is not None:
            sys.modules[name] = old
        else:
            sys.modules.pop(name, None)
        raise
    return m


def start(install=True):
    """Loads the tool. Returns the main module."""
    new = None
    up = module('ct_update')
    up.recover()
    if install:
        try:
            new = up.install_pending()
        except Exception:
            print('Continuous Texture: the update was not installed, the current version stays.\n' + traceback.format_exc())
    try:
        m = [module(n) for n in ORDER][-1]
        m.Window                                    # the new file must really contain the tool
    except Exception:
        print(traceback.format_exc())
        back = up.go_back()
        if not back:
            raise
        print('Continuous Texture: the new version did not start. Version %s is back.' % back)
        m = [module(n) for n in ORDER][-1]
    m.JUST_UPDATED = new if new == m.VERSION else None
    return m


STARTUP = u'''-- CONTINUOUS TEXTURE - Charstin Company. Made by the installer, do not edit.
-- Delete this file to stop the tool from loading when 3ds Max starts.
macroScript ContinuousTexture category:"Charstin" buttonText:"Continuous Texture" toolTip:"Continuous Texture"
(
	on execute do
	(
		::CT_MODE = "open"
		python.ExecuteFile ((systemTools.getEnvVariable "APPDATA") + "\\\\Charstin\\\\ContinuousTexture\\\\ct_loader.py")
	)
)
(
	local f = (systemTools.getEnvVariable "APPDATA") + "\\\\Charstin\\\\ContinuousTexture\\\\ct_loader.py"
	if ::CT_MODE != "install" and doesFileExist f do
	(
		::CT_MODE = "startup"
		python.ExecuteFile f
	)
)
'''


def install(src, rt):
    """First installation, from the unzipped folder."""
    up = module('ct_update', src)
    files = [n for n in os.listdir(src) if up.OK_NAME.match(n)]
    if not os.path.isdir(HOME):
        os.makedirs(HOME)
    with open(os.path.join(src, up.MAIN), encoding='utf-8') as f:
        ver = up.re.search(r"^VERSION = '([\d.]+)'", f.read(), up.re.M).group(1)
    if up.num(ver) >= up.num(up.installed()):       # never put an older file over a newer update
        if up.num(up.installed()) > (0, 0, 0) and ver != up.installed():
            up._backup()
        for n in files:
            shutil.copyfile(os.path.join(src, n), os.path.join(HOME, n + '.new'))
            os.replace(os.path.join(HOME, n + '.new'), os.path.join(HOME, n))
    d = str(rt.getDir(rt.Name('userStartupScripts')))
    if not os.path.isdir(d):
        os.makedirs(d)
    p = os.path.join(d, 'charstin_continuous_texture.ms')
    with open(p, 'w', encoding='utf-8-sig') as f:
        f.write(STARTUP)
    rt.fileIn(p)


def main():
    import pymxs
    rt = pymxs.runtime
    mode = str(rt.CT_MODE or 'open')
    try:
        if mode == 'install':
            install(str(rt.CT_SRC), rt)
            start().show()
        elif mode == 'startup':
            if not rt.maxops.isInNonInteractiveMode():      # never on render nodes
                start().startup()
        else:
            start().show()
    except Exception as e:
        print(traceback.format_exc())
        if mode != 'startup':
            rt.messageBox('Continuous Texture could not start.\n\n%s\n\nThe full text is in the MAXScript Listener (F11).' % e, title='Continuous Texture')


if __name__ == '__main__':
    main()
