"""Build and verify a local Super Agora ZIP. --stage prepares release files only."""
import json
import importlib.metadata
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from build_module import build


def main():
    import wx
    from superdl.coremod import WxHost
    from superdl.modkit import CoreContext, ModuleLoader, install_module_zip
    from unittest.mock import patch

    dist = importlib.metadata.distribution('PyJWT')
    if dist.version != '2.15.1':
        raise RuntimeError('A helyi csomagpróbához PyJWT 2.15.1 szükséges.')
    # Keep every trial separate and never overwrite a previous local package.
    stage = sys.argv[1:] == ['--stage']
    if sys.argv[1:] and not stage:
        raise SystemExit('Használat: build_superagora_trial.py [--stage]')
    source_dir = ROOT / 'modules_src/superagora'
    version = json.loads((source_dir / 'manifest.json').read_text(encoding='utf-8'))['version']
    output = (ROOT / 'release_staging' / ('superagora-' + version) if stage else
              ROOT / 'dist_modules' / ('superagora-proba-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f')))
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix='superagora-trial-', dir=output) as temp:
        root = Path(temp)
        source = root / 'source'
        shutil.copytree(ROOT / 'modules_src/superagora', source,
                        ignore=shutil.ignore_patterns('__pycache__'))
        vendor = source / 'superagora_mod/_vendor'
        shutil.copytree(dist.locate_file('jwt'), vendor / 'jwt',
                        ignore=shutil.ignore_patterns('__pycache__'))
        for file in dist.files or ():
            if file.name in {'LICENSE', 'AUTHORS.rst'} and 'licenses' in file.parts:
                shutil.copyfile(dist.locate_file(file), vendor / ('PyJWT-' + file.name))
        archive, digest, entry = build(str(source), str(output))
        modules = root / 'modules'
        previous_tempdir = tempfile.tempdir
        tempfile.tempdir = str(root)
        try:
            manifest = install_module_zip(archive.read_bytes(), digest, modules)
        finally:
            tempfile.tempdir = previous_tempdir
        app = wx.App(False)
        frame = wx.Frame(None, title='SuperDL modulbetöltési próba')
        host = WxHost(frame)
        loader = ModuleLoader(lambda m: CoreContext(m.id, host=host))
        if loader.load_dir(modules / manifest.id) is None:
            raise RuntimeError(loader.errors[manifest.id])
        from superdl import store as _store
        _store.CONFIG_DIR = root      # a valódi mentett belépéshez a próba nem nyúlhat
        window = host._openers['superagora_module']()
        from superagora_mod import auth
        assert auth.jwt.__name__.startswith('superagora_mod._vendor.')
        assert auth.jwt.algorithms.has_crypto
        from superagora_mod import blog, forum, rooms, direct_messages, members, friends, notifications, own_profile
        assert manifest.version == version and window.GetTitle() == 'Super Agora – A te közösséged!'
        assert window.sound_enabled.GetLabel() == 'Üzenethangok'
        from superagora_mod.session import SavedSession
        from superdl import store
        session = SavedSession(root)
        try:
            with patch.object(store, 'CONFIG_DIR', root):
                session.save('offline-trial-token', 'offline-trial-account')
            assert b'offline-trial-token' not in session.path.read_bytes()
            assert session.take()['refresh_token'] == 'offline-trial-token'
            assert not session.path.exists()
        finally:
            session.release()
        window.Close()
        loader.unload(manifest.id)
        frame.Destroy()
        app.Yield()
        if stage:
            (output / 'catalog-entry.json').write_text(
                json.dumps(entry, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
            (output / 'SHA256SUMS.txt').write_text(f'{digest}  {archive.name}\n', encoding='ascii')
        print('ZIP, SHA-256, modultelepítő, WxHost menü, ablak és DPAPI: OK')
        print('Csomag:', archive)
        print('SHA-256:', digest)


if __name__ == '__main__':
    main()
