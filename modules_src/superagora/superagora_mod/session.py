"""User-bound Windows storage for the rotating Agora refresh token."""
import base64
import json
import msvcrt
from pathlib import Path

from superdl import store


class SavedSession:
    def __init__(self, root=None):
        self.root = Path(root) if root is not None else store.CONFIG_DIR
        self.path = self.root / 'superagora-session.json'
        self.lock = None

    def acquire(self):
        if self.lock is not None:
            return
        self.root.mkdir(parents=True, exist_ok=True)
        handle = (self.root / 'superagora-session.lock').open('a+b')
        try:
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            handle.close()
            raise
        self.lock = handle

    def take(self):
        self.acquire()
        try:
            encrypted = json.loads(self.path.read_text(encoding='utf-8'))['__dpapi__']
        except FileNotFoundError:
            return None
        data = json.loads(store._dpapi_unprotect(base64.b64decode(encrypted, validate=True)))
        if not isinstance(data.get('refresh_token'), str) or not isinstance(data.get('sub'), str):
            raise ValueError('Invalid saved session')
        # A timeout can mean the token was already rotated. Never replay it on restart.
        self.clear()
        return data

    def save(self, refresh_token, subject):
        self.acquire()
        store.save_secret_json(self.path, {'refresh_token': refresh_token, 'sub': subject})

    def clear(self):
        self.path.unlink(missing_ok=True)

    def release(self):
        if self.lock is not None:
            self.lock.close()
            self.lock = None
