"""Pinned, cancellable pack download. No synthesis text leaves the computer."""
import hashlib
import os
from pathlib import Path
import subprocess
import threading
import urllib.request

URL = 'https://github.com/korosmezeydavid/SuperDL/releases/download/mod-supertts-1.0.0/SuperDL-Magyar-Hangok-1.5.1.exe'
SHA256 = '078a1cb4b1d89163b2252100df67d8e0d716997812384435348ae9a2bbb8b29c'
SIZE = 864323590
_lock = threading.Lock()


class Cancelled(Exception):
    pass


def home():
    return Path.home() / '.superdl'


def ready():
    import json
    try:
        value = json.loads((home() / 'magyar-hangok' / 'READY.json').read_text(encoding='utf-8'))
        return value.get('version') == '1.5.1' and value.get('profiles') == 40 and (home() / 'magyar-hangok' / 'runtime' / 'SuperDLHungarianTTS' / 'SuperDLHungarianTTS.exe').is_file()
    except (OSError, ValueError, AttributeError):
        return False


def download(target, cancel, progress, *, url=URL, sha256=SHA256, size=SIZE, opener=None):
    target = Path(target)
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix('.part')
    opener = opener or urllib.request.urlopen
    count = 0
    digest = hashlib.sha256()
    try:
        request = urllib.request.Request(url, headers={'User-Agent': 'SuperDL-SuperTTS/1.0'})
        with opener(request, timeout=30) as response, partial.open('wb') as out:
            while True:
                if cancel.is_set():
                    raise Cancelled('A letöltés megszakítva.')
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                count += len(chunk)
                if count > size:
                    raise ValueError('A letöltés nagyobb a hiteles csomagnál.')
                out.write(chunk)
                digest.update(chunk)
                progress(count, size)
        if cancel.is_set():
            raise Cancelled('A letöltés megszakítva.')
        if count != size or digest.hexdigest() != sha256:
            raise ValueError('A hangcsomag mérete vagy SHA-256 ellenőrzőösszege hibás. Nem indítottam el.')
        os.replace(partial, target)
        return target
    finally:
        partial.unlink(missing_ok=True)


def install(cancel, progress, status):
    if not _lock.acquire(blocking=False):
        raise RuntimeError('A hangcsomag telepítése már folyamatban van.')
    target = home() / 'downloads' / 'supertts' / Path(URL).name
    try:
        status('A teljes hangcsomag letöltése…')
        download(target, cancel, progress)
        if cancel.is_set():
            raise Cancelled('A letöltés megszakítva.')
        status('A 40 hangprofil és a motorok telepítése. Ez néhány percig tarthat…')
        # Installation must finish atomically; cancellation is for the download only.
        process = subprocess.run([str(target), '/VERYSILENT', '/SUPPRESSMSGBOXES',
            '/NORESTART', '/SP-', '/DIR=' + str(home())],
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), check=False)
        if process.returncode not in (0, 3010) or not ready():
            raise RuntimeError('A telepítő nem fejezte be a hangcsomagot. Hibakód: ' + str(process.returncode))
        return True
    finally:
        try:
            target.unlink(missing_ok=True)
        finally:
            _lock.release()
