"""Local non-secret Agora sound preferences."""
from superdl import store

DEFAULTS = {'message_sounds': False, 'notification_sounds': False, 'read_messages': True}


def load():
    raw = store.load_json(store.CONFIG_DIR / 'superagora-settings.json', {})
    if not isinstance(raw, dict):
        raw = {}
    return {key: raw.get(key) if isinstance(raw.get(key), bool) else default
            for key, default in DEFAULTS.items()}


def save(values):
    # The dedicated settings file never contains profile data or tokens.
    cleaned = {key: bool(values.get(key, default)) for key, default in DEFAULTS.items()}
    store.save_json(store.CONFIG_DIR / 'superagora-settings.json', cleaned)
