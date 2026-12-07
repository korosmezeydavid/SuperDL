import hashlib
import io
import threading
import pytest
from modules_src.supertts.supertts_mod import pack


def test_verified_download_atomically_replaces_target(tmp_path):
    data = b'fixture installer'
    target = tmp_path / 'pack.exe'
    target.write_bytes(b'old')
    progress = []
    pack.download(target, threading.Event(), lambda n, total: progress.append((n, total)),
        sha256=hashlib.sha256(data).hexdigest(), size=len(data),
        opener=lambda *a, **k: io.BytesIO(data))
    assert target.read_bytes() == data
    assert not target.with_suffix('.part').exists()
    assert progress[-1] == (len(data), len(data))


@pytest.mark.parametrize('data', [b'bad', b'too much data'])
def test_corrupt_download_never_replaces_executable(tmp_path, data):
    target = tmp_path / 'pack.exe'
    target.write_bytes(b'original')
    with pytest.raises(ValueError):
        pack.download(target, threading.Event(), lambda *a: None,
            size=3, sha256=hashlib.sha256(b'yes').hexdigest(),
            opener=lambda *a, **k: io.BytesIO(data))
    assert target.read_bytes() == b'original'
    assert not target.with_suffix('.part').exists()


def test_cancel_removes_partial(tmp_path):
    stop = threading.Event()
    stop.set()
    target = tmp_path / 'pack.exe'
    with pytest.raises(pack.Cancelled):
        pack.download(target, stop, lambda *a: None,
            opener=lambda *a, **k: io.BytesIO(b'data'))
    assert not target.exists()
    assert not target.with_suffix('.part').exists()


def test_bad_download_never_launches_installer(tmp_path, monkeypatch):
    monkeypatch.setattr(pack, 'home', lambda: tmp_path)
    monkeypatch.setattr(pack, 'download', lambda *a: (_ for _ in ()).throw(ValueError('bad hash')))
    monkeypatch.setattr(pack.subprocess, 'run', lambda *a, **k: pytest.fail('must not launch'))
    with pytest.raises(ValueError):
        pack.install(threading.Event(), lambda *a: None, lambda *a: None)
    assert not pack._lock.locked()


def test_install_exit_and_readiness_checked(tmp_path, monkeypatch):
    monkeypatch.setattr(pack, 'home', lambda: tmp_path)
    monkeypatch.setattr(pack, 'download', lambda *a: None)
    commands = []
    def run(command, **kwargs):
        commands.append(command)
        return type('Result', (), {'returncode': 0})()
    monkeypatch.setattr(pack.subprocess, 'run', run)
    monkeypatch.setattr(pack, 'ready', lambda: False)
    with pytest.raises(RuntimeError):
        pack.install(threading.Event(), lambda *a: None, lambda *a: None)
    assert '/DIR=' + str(tmp_path) in commands[0]
    assert not pack._lock.locked()
