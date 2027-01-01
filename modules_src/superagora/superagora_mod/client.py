"""Small HTTP adapter for the verified Agora Convex API; no automatic retries."""
import json
from .auth import http_json


class AgoraError(Exception):
    indok = None      # a szerver kóddal jelzett, kimondható oka


# Csak az ismert kódokat fordítjuk le; a szerver nyers szövegét soha nem írjuk ki.
INDOKOK = {
    'UNAUTHENTICATED': 'A belépésed lejárt. Lépj be újra.',
    'FORBIDDEN': 'Ehhez nincs jogosultságod, vagy ez a rész most ki van kapcsolva.',
    'RATE_LIMITED': 'Túl gyorsan egymás után. Várj egy kicsit, és próbáld újra.',
    'QUOTA_EXCEEDED': 'Elérted a megengedett számot.',
    'UNAVAILABLE': 'Ez most nem elérhető.',
    'UNKNOWN_ROOM': 'Ez a szoba már nem elérhető.',
    'OWNER_CANNOT_LEAVE': 'A szoba tulajdonosa nem léphet ki a saját szobájából.',
    'CANNOT_MESSAGE': 'Ennek a tagnak most nem írhatsz.',
}
SZOBA_INDOKOK = {
    'QUOTA_EXCEEDED': 'Elérted a korlátot. Saját szobából legfeljebb 5 lehet, és a tagok meg a meghívók száma is véges.',
    'CONFLICT': 'Ilyen nevű szoba már létezik. Adj meg másik nevet.',
    'BAD_REQUEST': 'Érvénytelen név vagy leírás.',
}


def indok(path, payload):
    adat = payload.get('errorData') if isinstance(payload, dict) else None
    kod = adat.get('code') if isinstance(adat, dict) else None
    if not isinstance(kod, str):
        return None
    return (SZOBA_INDOKOK.get(kod) if path.startswith('agora/userRooms:') else None) or INDOKOK.get(kod)


class AgoraAtmeneti(AgoraError):
    """A szerver nem érdemben utasított el, csak épp nem elérhető."""


def call(cfg, token, path, args=None, mutation=False):
    body = json.dumps({'path': path, 'args': args or {}, 'format': 'json'}).encode()
    status, payload = http_json(cfg['convex_url'].rstrip('/') +
        ('/api/mutation' if mutation else '/api/query'), body,
        {'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json'})
    if (status == 429 or status >= 500) and not (isinstance(payload, dict) and payload.get('status') == 'error'):
        raise AgoraAtmeneti('A szerver most nem elérhető. Küldést ne ismételj automatikusan.')
    if status != 200 or not isinstance(payload, dict) or payload.get('status') != 'success':
        # Never render raw server errors, request URLs or tokens.
        ok = indok(path, payload)
        if ok:
            hiba = AgoraError(ok)
            hiba.indok = ok
            raise hiba
        raise AgoraError('A kérés nem sikerült. Lejárt belépés, hiányzó profil vagy hálózati hiba is lehet. Küldést ne ismételj automatikusan.')
    return payload.get('value')


def profile(cfg, token):
    value = call(cfg, token, 'agora/accounts:getMyProfile')
    if value is not None and (not isinstance(value, dict) or not isinstance(value.get('nickname'), str)):
        raise AgoraError('A profil válasza nem értelmezhető.')
    return value


def save_nickname(cfg, token, nickname):
    nickname = nickname.strip()
    if not 2 <= len(nickname) <= 30 or any(ord(char) < 32 or ord(char) == 127 for char in nickname):
        raise AgoraError('A becenév 2–30 karakter legyen, sortörés és vezérlőkarakter nélkül.')
    value = call(cfg, token, 'agora/accounts:saveNickname', {'nickname': nickname}, mutation=True)
    if not isinstance(value, dict) or not isinstance(value.get('nickname'), str):
        raise AgoraError('A becenév mentésének eredménye nem értelmezhető.')
    return value


def history(cfg, token):
    value = call(cfg, token, 'agora/messages:listRecent')
    if not isinstance(value, list) or len(value) > 50:
        raise AgoraError('Az előzmény válasza nem értelmezhető.')
    ids = set()
    for message in value:
        if (not isinstance(message, dict) or
            any(not isinstance(message.get(k), str) for k in ('id', 'nickname', 'body', 'sentAt')) or
            not isinstance(message.get('mine'), bool) or message['id'] in ids):
            raise AgoraError('Az előzmény válasza nem értelmezhető.')
        ids.add(message['id'])
    return value


def send(cfg, token, body):
    if not body.strip() or len(body.strip()) > 2000:
        raise AgoraError('Az üzenet 1–2000 karakter legyen.')
    return call(cfg, token, 'agora/messages:send', {'body': body}, mutation=True)


def _members(value):
    if not isinstance(value, list) or len(value) > 50 or any(
        not isinstance(item, dict) or not isinstance(item.get('profileId'), str)
        or not isinstance(item.get('nickname'), str) for item in value
    ):
        raise AgoraError('A taglista válasza nem értelmezhető.')
    return value


def list_members(cfg, token, cursor=None):
    page = call(cfg, token, 'agora/directory:listMembers', {'cursor': cursor, 'numItems': 50})
    if (not isinstance(page, dict) or not isinstance(page.get('isDone'), bool)
            or not isinstance(page.get('continueCursor'), (str, type(None)))):
        raise AgoraError('A taglista válasza nem értelmezhető.')
    _members(page.get('page'))
    return page


def search_members(cfg, token, term):
    term = term.strip()
    if not term or len(term) > 40:
        raise AgoraError('A keresés legfeljebb 40 karakter lehet.')
    return _members(call(cfg, token, 'agora/directory:searchMembers', {'term': term}))


def member_profile(cfg, token, profile_id):
    return call(cfg, token, 'agora/profile:getMemberProfile', {'profileId': profile_id})


def friend_relation(cfg, token, profile_id):
    value = call(cfg, token, 'agora/friends:getRelation', {'profileId': profile_id})
    if not isinstance(value, dict) or value.get('status') not in ('ok', 'unavailable'):
        raise AgoraError('A kapcsolat állapota nem értelmezhető.')
    return value


def own_profile(cfg, token):
    value = call(cfg, token, 'agora/profile:getOwnProfile')
    if not isinstance(value, dict) or not isinstance(value.get('nickname'), str):
        raise AgoraError('A saját profil válasza nem értelmezhető.')
    return value


def save_own_profile(cfg, token, changes):
    allowed = {'about', 'heightCm', 'build', 'hairColor', 'hairLength', 'hairTexture', 'shareProfile'}
    if not isinstance(changes, dict) or not set(changes).issubset(allowed):
        raise AgoraError('A profilmódosítás nem értelmezhető.')
    return call(cfg, token, 'agora/profile:saveOwnProfile', changes, mutation=True)


def friend_request(cfg, token, profile_id, note):
    note = note.strip()
    if not 1 <= len(note) <= 300:
        raise AgoraError('A személyes üzenet 1–300 karakter legyen.')
    return call(cfg, token, 'agora/friends:sendRequestWithNote',
                {'profileId': profile_id, 'note': note}, mutation=True)


def friend_list(cfg, token, state, cursor=None):
    if state not in ('friend', 'incoming', 'outgoing'):
        raise AgoraError('Ismeretlen ismerőslista.')
    value = call(cfg, token, 'agora/friends:listRelations',
                 {'state': state, 'paginationOpts': {'numItems': 50, 'cursor': cursor}})
    if not isinstance(value, dict) or not isinstance(value.get('page'), list):
        raise AgoraError('Az ismerőslista válasza nem értelmezhető.')
    return value


def respond_friend(cfg, token, profile_id, accept):
    return call(cfg, token, 'agora/friends:respondToRequest',
                {'profileId': profile_id, 'accept': bool(accept)}, mutation=True)


def friend_action(cfg, token, profile_id, action):
    if action not in ('cancelRequest', 'removeFriend', 'blockMember', 'unblockMember'):
        raise AgoraError('Ismeretlen ismerősművelet.')
    return call(cfg, token, 'agora/friends:' + action, {'profileId': profile_id}, mutation=True)


def blocked_members(cfg, token, cursor=None):
    return _dm_page(call(cfg, token, 'agora/friends:listBlocks',
                         {'paginationOpts': {'numItems': 50, 'cursor': cursor}}))


def friend_label(cfg, token, profile_id, preset=None, custom=None):
    allowed = (None, 'friend', 'family', 'buddy', 'pal', 'drinkingBuddy')
    if preset not in allowed or (custom is not None and len(custom.strip()) > 40):
        raise AgoraError('A kapcsolati címke nem megfelelő.')
    return call(cfg, token, 'agora/friends:setLabel',
                {'profileId': profile_id, 'preset': preset, 'custom': custom}, mutation=True)


def dm_open(cfg, token, profile_id):
    value = call(cfg, token, 'agora/dm:openConversation', {'profileId': profile_id}, mutation=True)
    if not isinstance(value, dict) or not isinstance(value.get('threadId'), str):
        raise AgoraError('A beszélgetés válasza nem értelmezhető.')
    return value['threadId']


def dm_list(cfg, token, cursor=None):
    value = call(cfg, token, 'agora/dm:listConversations',
                 {'paginationOpts': {'numItems': 50, 'cursor': cursor}})
    return _dm_page(value)


def dm_history(cfg, token, thread_id, cursor=None):
    value = call(cfg, token, 'agora/dm:listMessages',
                 {'threadId': thread_id, 'paginationOpts': {'numItems': 50, 'cursor': cursor}})
    return _dm_page(value)


def _dm_page(value):
    if (not isinstance(value, dict) or not isinstance(value.get('page'), list)
            or not isinstance(value.get('isDone'), bool)
            or not isinstance(value.get('continueCursor'), (str, type(None)))):
        raise AgoraError('A beszélgetés válasza nem értelmezhető.')
    return value


def dm_info(cfg, token, thread_id):
    return call(cfg, token, 'agora/dm:getConversation', {'threadId': thread_id})


def dm_send(cfg, token, thread_id, body):
    if not body.strip() or len(body.strip()) > 2000:
        raise AgoraError('Az üzenet 1–2000 karakter legyen.')
    return call(cfg, token, 'agora/dm:sendMessage', {'threadId': thread_id, 'body': body}, mutation=True)


def dm_mark_read(cfg, token, thread_id, up_to):
    return call(cfg, token, 'agora/dm:markRead', {'threadId': thread_id, 'upTo': up_to}, mutation=True)


def gesture_send(cfg, token, profile_id, kind):
    if kind not in ('highFive', 'kiss'):
        raise AgoraError('Ismeretlen gesztus.')
    return call(cfg, token, 'agora/gestures:sendGesture',
                {'profileId': profile_id, 'kind': kind}, mutation=True)


def gestures(cfg, token, cursor=None):
    return _dm_page(call(cfg, token, 'agora/gestures:listGestures',
                         {'paginationOpts': {'numItems': 50, 'cursor': cursor}}))


def gesture_action(cfg, token, gesture_id, dismiss=False):
    name = 'dismissGesture' if dismiss else 'markGestureRead'
    return call(cfg, token, 'agora/gestures:' + name, {'gestureId': gesture_id}, mutation=True)


def gestures_mark_all(cfg, token):
    for _ in range(20):          # a szerver adagokban dolgozik, és szól, ha van még
        value = call(cfg, token, 'agora/gestures:markAllGesturesRead', {}, mutation=True)
        if not isinstance(value, dict) or not value.get('more'):
            return


def rooms(cfg, token):
    value = call(cfg, token, 'agora/rooms:listRooms')
    if not isinstance(value, list):
        raise AgoraError('A szobalista válasza nem értelmezhető.')
    return value


def my_rooms(cfg, token):
    value = call(cfg, token, 'agora/userRooms:myRooms')
    if not isinstance(value, list):
        raise AgoraError('A szobalista válasza nem értelmezhető.')
    return value


def public_rooms(cfg, token, cursor=None):
    return _dm_page(call(cfg, token, 'agora/userRooms:listPublicRooms',
                         {'paginationOpts': {'numItems': 50, 'cursor': cursor}}))


def room_history(cfg, token, room_key, cursor=None):
    return _dm_page(call(cfg, token, 'agora/rooms:listMessages',
                         {'roomKey': room_key, 'paginationOpts': {'numItems': 50, 'cursor': cursor}}))


def room_send(cfg, token, room_key, body):
    if not 1 <= len(body.strip()) <= 2000:
        raise AgoraError('Az üzenet 1–2000 karakter legyen.')
    return call(cfg, token, 'agora/rooms:sendMessage', {'roomKey': room_key, 'body': body}, mutation=True)


def create_room(cfg, token, title, description, private):
    title = title.strip()
    if not 2 <= len(title) <= 60 or len(description) > 300:
        raise AgoraError('A szoba neve 2–60, a leírás legfeljebb 300 karakter lehet.')
    return call(cfg, token, 'agora/userRooms:createOwnRoom',
                {'title': title, 'description': description, 'visibility': 'private' if private else 'public'}, mutation=True)


def update_room(cfg, token, room_key, title, description):
    title = title.strip()
    if not 2 <= len(title) <= 60 or len(description) > 300:
        raise AgoraError('A szoba neve 2–60, a leírás legfeljebb 300 karakter lehet.')
    return call(cfg, token, 'agora/userRooms:updateOwnRoom',
                {'roomKey': room_key, 'title': title, 'description': description}, mutation=True)


def room_invites(cfg, token, cursor=None):
    return _dm_page(call(cfg, token, 'agora/userRooms:listMyInvites',
                         {'paginationOpts': {'numItems': 50, 'cursor': cursor}}))


def respond_room_invite(cfg, token, room_key, accept):
    return call(cfg, token, 'agora/userRooms:respondToInvite',
                {'roomKey': room_key, 'accept': bool(accept)}, mutation=True)


def invite_to_room(cfg, token, room_key, profile_id):
    return call(cfg, token, 'agora/userRooms:inviteFriend',
                {'roomKey': room_key, 'profileId': profile_id}, mutation=True)


def room_people(cfg, token, room_key, invitations=False, cursor=None):
    name = 'listRoomInvites' if invitations else 'listMembers'
    return _dm_page(call(cfg, token, 'agora/userRooms:' + name,
                         {'roomKey': room_key, 'paginationOpts': {'numItems': 50, 'cursor': cursor}}))


def room_person_action(cfg, token, room_key, profile_id, cancel_invite=False):
    name = 'cancelInvite' if cancel_invite else 'removeMember'
    return call(cfg, token, 'agora/userRooms:' + name,
                {'roomKey': room_key, 'profileId': profile_id}, mutation=True)


def leave_room(cfg, token, room_key):
    return call(cfg, token, 'agora/userRooms:leaveRoom', {'roomKey': room_key}, mutation=True)


def notification_counts(cfg, token):
    """Independently load bounded, account-specific counts without exposing payloads."""
    paths = {'friends': 'agora/friends:incomingCount',
             'rooms': 'agora/userRooms:myInviteCount',
             'messages': 'agora/dm:unreadCount',
             'gestures': 'agora/gestures:unreadGestureCount'}
    counts = {}
    for name, path in paths.items():
        try:
            value = call(cfg, token, path)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                counts[name] = value
        except Exception:
            # A single unavailable endpoint must not suppress other notifications.
            continue
    return counts


def relations(cfg, token, blocked=False):
    """profileId -> {'allapot', 'nev'} minden ismerősre és függő kérelemre."""
    result = {}
    for state in ('friend', 'incoming', 'outgoing') + (('blocked',) if blocked else ()):
        cursor = None
        for _ in range(4):       # legfeljebb 200 fő állapotonként
            page = (blocked_members(cfg, token, cursor) if state == 'blocked'
                    else friend_list(cfg, token, state, cursor))
            for item in page['page']:
                if isinstance(item.get('profileId'), str) and item.get('nickname'):
                    result[item['profileId']] = {'allapot': state, 'nev': item['nickname']}
            cursor = page.get('continueCursor')
            if page.get('isDone', True) or not cursor:
                break
    return result


def notification_details(cfg, token, before, counts):
    """Names behind the counters. Lists are fetched only when a counter grew (or to seed)."""
    sources = {'friends': lambda: friend_list(cfg, token, 'incoming'),
               'rooms': lambda: room_invites(cfg, token),
               'gestures': lambda: gestures(cfg, token),
               'messages': lambda: dm_list(cfg, token)}
    details = {}
    for name, fetch in sources.items():
        # A new message in an already unread conversation does not change the counter.
        if name != 'messages' and counts.get(name, 0) <= before.get(name, 0):
            continue
        try:
            details[name] = fetch()['page']
        except Exception:
            continue
    return details
