"""Native Windows preview for keyboard-first browsing."""
import ctypes
import html
import http.cookiejar
import json
import os
import math
import re
import logging
import struct
import tempfile
import time
import wave
import sys
import shutil
import subprocess
import threading
import urllib.request
import unicodedata
from uuid import uuid4
from pathlib import Path
from urllib.parse import unquote, urlencode, urlsplit

import wx
import io
import queue
import winsound
import wx.html2 as web


import importlib.util, base64
_start_spec = importlib.util.spec_from_file_location('_super_browser_start', Path(__file__).with_name('superstart') / '__init__.py')
startmod = importlib.util.module_from_spec(_start_spec)
sys.modules[_start_spec.name] = startmod
_start_spec.loader.exec_module(startmod)
_capture_spec = importlib.util.spec_from_file_location('_super_browser_capture', Path(__file__).with_name('capture.py'))
capturemod = importlib.util.module_from_spec(_capture_spec)
_capture_spec.loader.exec_module(capturemod)


START_DOC = 'data:text/html;charset=utf-8;base64,' + base64.b64encode(
    Path(startmod.__file__).with_name('home.html').read_bytes()).decode('ascii')

def web_url(value):
    try:
        parts = urlsplit(value)
        return parts.scheme in ('http', 'https') and bool(parts.hostname)
    except ValueError:
        return False


def address(value, settings=None):
    value = value.strip()
    if not value:
        return None
    if value.lower().rstrip('/') == startmod.HOME: return startmod.HOME
    if web_url(value):
        return value
    if '://' in value or value.lower().startswith(('file:', 'data:', 'javascript:')):
        return None
    host = value.partition('/')[0]
    if not any(char.isspace() for char in value) and ('.' in host or host == 'localhost' or host.startswith('localhost:')):
        target = 'https://' + value
        return target if web_url(target) else None
    return startmod.search(value, settings)


# Rebuild the map when it is opened so it reflects dynamic pages.
MAP_NODES = r"""(() => {
    const imageNode = node => node.localName === 'img' || node.getAttribute('role') === 'img'
        || (node.localName === 'input' && (node.getAttribute('type') || '').toLowerCase() === 'image');
    const imageAlt = node => {
        const referenced = (node.getAttribute('aria-labelledby') || '').split(/\s+/)
            .map(id => document.getElementById(id)?.textContent || '').join(' ').trim();
        const labelled = (node.getAttribute('aria-label') || '').trim();
        const alt = node.getAttribute('alt');
        const svgTitle = node.localName === 'svg'
            ? ([...node.children].find(child => child.localName === 'title')?.textContent || '') : '';
        const text = referenced || labelled || (alt && alt.trim()) || svgTitle;
        return (text || '').trim().replace(/\s+/g, ' ').slice(0, 160);
    };
    const selector = 'h1,h2,h3,h4,h5,h6,a[href],button,input,select,textarea,video,img,[role="button"],[role="heading"],[role="img"]';
    return [...document.querySelectorAll(selector)].flatMap((node, index) => {
        if (!node.getClientRects().length || node.closest('[hidden],[inert],[aria-hidden="true"]') ||
            getComputedStyle(node).visibility !== 'visible') return [];
        const tag = node.localName;
        const role = node.getAttribute('role');
        const isImage = imageNode(node);
        const referenced = (node.getAttribute('aria-labelledby') || '').split(/\s+/)
            .map(id => document.getElementById(id)?.textContent || '').join(' ').trim();
        const text = referenced || node.getAttribute('aria-label') ||
            [...(node.labels || [])].map(label => label.innerText).join(' ') ||
            node.innerText || node.getAttribute('title') || node.getAttribute('placeholder') || '';
        const name = isImage ? (imageAlt(node) || 'Nincs helyettesítő szöveg')
            : text.trim().replace(/\s+/g, ' ').slice(0, 160);
        const kind = isImage ? 'Kép' :
            /^h[1-6]$/.test(tag) || role === 'heading' ? 'Címsor' :
            role === 'button' || tag === 'button' ? 'Gomb' :
            tag === 'a' ? 'Link' : tag === 'video' ? 'Videó' : 'Űrlapmező';
        return [{node, index, name: name || 'Névtelen elem', kind}];
    });
})()"""


def script_json(page, expression):
    ok, raw = page.RunScript('JSON.stringify(' + expression + ')')
    if not ok:
        return None
    return decode_script_json(raw)


def decode_script_json(raw):
    try:
        value = json.loads(raw)
        return json.loads(value) if isinstance(value, str) else value
    except (TypeError, ValueError):
        return None


ARTICLE = r"""(() => {
    const main = document.querySelector('article') || document.querySelector('main,[role=main]');
    if (!main) return [];
    return [...main.querySelectorAll('h1,h2,h3,h4,h5,h6,p,li,blockquote,pre,a[href]')]
        .filter(node => node.getClientRects().length && getComputedStyle(node).visibility === 'visible'
            && !node.closest('nav,aside,footer,[hidden],[inert],[aria-hidden="true"]'))
        .map(node => {
            const tag = node.localName;
            const kind = /^h[1-6]$/.test(tag) ? 'Címsor ' + tag[1] :
                tag === 'a' ? 'Link' : tag === 'li' ? 'Listaelem' : 'Szöveg';
            return {node, kind, text: node.innerText.trim().slice(0, 4000), url: tag === 'a' ? node.href : ''};
        }).filter(row => row.text).slice(0, 250);
})()"""


PAGE_OVERVIEW = r"""(() => {
    const rows = """ + MAP_NODES + r""";
    const main = document.querySelector('article') || document.querySelector('main,[role="main"]');
    const inMain = main ? rows.find(row => row.kind === 'Címsor' && main.contains(row.node)) : null;
    const heading = inMain || rows.find(row => row.kind === 'Címsor');
    return {
        title: (document.title || '').trim().replace(/\s+/g, ' ').slice(0, 160),
        heading: heading ? heading.name : '',
        links: rows.filter(row => row.kind === 'Link').length,
        forms: rows.filter(row => row.kind === 'Űrlapmező').length,
        hasMain: Boolean(main || heading)
    };
})()"""


JUMP_MAIN = r"""(() => {
    const rows = """ + MAP_NODES + r""";
    const main = document.querySelector('article') || document.querySelector('main,[role="main"]');
    const heading = rows.find(row => row.kind === 'Címsor' && (!main || main.contains(row.node)))
        || rows.find(row => row.kind === 'Címsor');
    const target = main || heading?.node;
    if (!target) return false;
    if (target.tabIndex < 0 && !target.hasAttribute('tabindex')) {
        target.setAttribute('tabindex', '-1');
        target.addEventListener('blur', () => {
            if (target.getAttribute('tabindex') === '-1') target.removeAttribute('tabindex');
        }, {once: true});
    }
    target.scrollIntoView({block: 'center'});
    target.focus({preventScroll: true});
    return document.activeElement === target || target.contains(document.activeElement);
})()"""


DOWNLOAD_EXTENSIONS = (
    'pdf', 'zip', '7z', 'rar', 'tar', 'gz', 'bz2',
    'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'odt', 'ods', 'odp', 'rtf', 'csv', 'tsv', 'txt',
    'epub', 'mobi', 'azw', 'azw3',
    'mp3', 'wav', 'ogg', 'flac', 'aac', 'm4a', 'opus', 'mp4', 'mkv', 'webm', 'mov', 'avi',
    'png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'ico', 'bmp', 'tif', 'tiff',
    'exe', 'msi', 'iso', 'apk', 'dmg', 'deb', 'rpm', 'bin',
    'json', 'xml', 'ics', 'srt', 'vtt', 'torrent',
    'woff', 'woff2', 'ttf', 'otf', 'eot',
)


def download_extension(url):
    """File suffix of an http address, without the leading dot."""
    try:
        suffix = Path(unquote(urlsplit(url).path)).suffix.lower().lstrip('.')
    except ValueError:
        return ''
    return suffix if suffix in DOWNLOAD_EXTENSIONS else ''


VIEWABLE_EXTENSIONS = {'pdf', 'txt', 'json', 'xml', 'png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'bmp', 'ico',
                       'mp3', 'wav', 'ogg', 'flac', 'aac', 'm4a', 'opus', 'mp4', 'webm'}
PROGRAM_EXTENSIONS = {'exe', 'msi', 'apk', 'dmg', 'deb', 'rpm', 'bin', 'iso', 'bat', 'cmd', 'com', 'scr', 'ps1',
                      'vbs', 'js', 'jar', 'hta', 'lnk', 'reg', 'msix', 'appx'}


def name_extension(name):
    return Path(str(name or '')).suffix.lower().lstrip('.')


class NotAFile(Exception):
    """The server answered a file link with a web page."""


def cookie_jar(rows):
    """Cookies of one address, sent on only to the sites they belong to."""
    jar = http.cookiejar.CookieJar(http.cookiejar.DefaultCookiePolicy(
        strict_ns_domain=http.cookiejar.DefaultCookiePolicy.DomainStrictNonDomain))
    for row in rows or []:
        domain = row['domain']
        jar.set_cookie(http.cookiejar.Cookie(
            0, row['name'], row['value'], None, False, domain, domain.startswith('.'), domain.startswith('.'),
            row['path'] or '/', True, row['secure'], None, True, None, None, {}))
    return jar


def safe_filename(name):
    """One Windows file name, without a path."""
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', '', str(name or '')).strip().strip('.')
    return (cleaned or 'letoltott-fajl')[:120]


def filename_from_url(url):
    try:
        name = Path(unquote(urlsplit(url).path)).name
    except ValueError:
        name = ''
    return safe_filename(name)


def filename_from_header(value):
    """File name from a Content-Disposition header."""
    header = str(value or '')
    encoded = re.search(r"filename\*=([^']*)''([^;]+)", header, re.IGNORECASE)
    if encoded:
        return safe_filename(unquote(encoded.group(2).strip()))
    plain = re.search(r'filename="([^"]+)"', header, re.IGNORECASE) or re.search(
        r'filename=([^;]+)', header, re.IGNORECASE)
    if plain:
        return safe_filename(unquote(plain.group(1).strip().strip('"')))
    return ''


def unique_file(folder, name):
    """A path in folder that does not replace an existing file."""
    target = Path(folder) / safe_filename(name)
    if not target.exists():
        return target
    stem, suffix = target.stem, target.suffix
    number = 2
    while True:
        candidate = target.with_name(f'{stem} ({number}){suffix}')
        if not candidate.exists():
            return candidate
        number += 1


def download_start_sentence(name, folder):
    return f'Indul a letöltés: {name}. Ide kerül: {folder}.'


def download_done_sentence(name, path):
    return f'Kész a letöltés: {name}. Itt van: {path}.'


def download_fail_sentence(name):
    return f'A letöltés nem sikerült: {name}.'


def homepage_sentence(url):
    """Spoken homepage. An empty address means none is set."""
    if url == startmod.HOME: return 'A kezdőlap a Super Start.'
    if url:
        return f'A kezdőlap: {url}.'
    return 'Nincs kezdőlap.'


def bookmark_sentence(name, folder=''):
    """Spoken bookmark name, with its folder when it has one."""
    folder = bookmark_name(folder)
    if folder:
        return f'Mappa: {folder}. Könyvjelző: {name}.'
    return f'Könyvjelző: {name}.'


def bookmark_list_label(row):
    """List text a screen reader says for one bookmark."""
    folder = bookmark_name(row.get('folder') or '')
    if folder:
        return f'Mappa: {folder}. {row["name"]}'
    return row['name']


def bookmark_name(value):
    """One short bookmark name, without a path or a line break."""
    return re.sub(r'\s+', ' ', str(value or '')).strip()[:160]


def bookmark_from_url(url):
    host = ''
    try:
        host = urlsplit(url).hostname or ''
    except ValueError:
        host = ''
    return host or 'Névtelen könyvjelző'


def normalize_bookmark(row):
    """A named bookmark, or None when the address must not be stored."""
    if isinstance(row, str):
        url, name, folder = row, '', ''
    elif isinstance(row, dict):
        url, name, folder = row.get('url') or '', row.get('name') or '', row.get('folder') or ''
    else:
        return None
    if not remember_url(url):
        return None
    return {'name': bookmark_name(name) or bookmark_from_url(url), 'url': url,
            'folder': bookmark_name(folder)}


def saved_bookmarks(rows):
    if not isinstance(rows, list):
        return []
    saved, seen = [], set()
    for row in rows:
        item = normalize_bookmark(row)
        if item and item['url'] not in seen:
            seen.add(item['url'])
            saved.append(item)
    return saved[:500]


def remember_folder(folders, folder):
    """Folder list with one new name, keeping the first spelling."""
    name = bookmark_name(folder)
    if not name:
        return list(folders or [])
    rows = list(folders or [])
    if name.casefold() in {item.casefold() for item in rows}:
        return rows
    rows.append(name)
    return rows


def parse_imported_bookmarks(text):
    """Bookmarks and folder names from a Netscape HTML export or a JSON file."""
    raw = str(text or '').strip()
    if not raw:
        return [], []
    if raw[0] in '[{':
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        if isinstance(data, dict):
            folders = [item for item in data.get('folders') or [] if isinstance(item, str)]
            rows = data.get('bookmarks') if isinstance(data.get('bookmarks'), list) else []
            return rows, folders
        if isinstance(data, list):
            return data, []
    folders, rows, stack = [], [], []
    for match in re.finditer(r'<(/?)(DL|H3|A)\b([^>]*)>([^<]*)', raw, re.IGNORECASE):
        closing, tag, attrs, inner = match.group(1), match.group(2).upper(), match.group(3), match.group(4)
        if tag == 'H3' and not closing:
            name = bookmark_name(html.unescape(inner))
            if name:
                stack.append(name)
                if name.casefold() not in {item.casefold() for item in folders}:
                    folders.append(name)
        elif tag == 'DL' and closing:
            if stack:
                stack.pop()
        elif tag == 'A' and not closing:
            href = re.search(r'HREF\s*=\s*["\']([^"\']+)', attrs, re.IGNORECASE)
            if not href:
                continue
            url = html.unescape(href.group(1)).strip()
            name = bookmark_name(html.unescape(inner))
            rows.append({'name': name, 'url': url, 'folder': stack[-1] if stack else ''})
    return rows, folders


def merge_imported_bookmarks(bookmarks, folders, text):
    """Add imported bookmarks that are not already stored. Returns rows, folders, added items."""
    rows = saved_bookmarks(bookmarks)
    known = {row['url'] for row in rows}
    folder_rows = list(folders or [])
    incoming, incoming_folders = parse_imported_bookmarks(text)
    for folder in incoming_folders:
        folder_rows = remember_folder(folder_rows, folder)
    added = []
    for row in incoming:
        item = normalize_bookmark(row)
        if not item or item['url'] in known or len(rows) >= 500:
            continue
        rows.append(item)
        known.add(item['url'])
        folder_rows = remember_folder(folder_rows, item['folder'])
        added.append(item)
    return rows, folder_rows, added


def import_sentence(added):
    """Spoken result of a bookmark import."""
    count = len(added)
    if count == 0:
        return 'Nincs új könyvjelző az importban.'
    folders = []
    for row in added:
        folders = remember_folder(folders, row.get('folder') or '')
    if folders:
        return f'Importálva: {count} könyvjelző. Mappa: {", ".join(folders)}.'
    return f'Importálva: {count} könyvjelző.'


def normalize_history(row):
    """One stored visit. A bare address stays an address, without a made-up name."""
    if isinstance(row, str):
        url, name = row, ''
    elif isinstance(row, dict):
        url, name = row.get('url') or '', row.get('name') or ''
    else:
        return None
    if not remember_url(url):
        return None
    name = bookmark_name(name)
    if name in {'Új lap', url}:
        name = ''
    return {'name': name, 'url': url}


def saved_history(rows):
    if not isinstance(rows, list):
        return []
    saved, seen = [], set()
    for row in rows:
        item = normalize_history(row)
        if item and item['url'] not in seen:
            seen.add(item['url'])
            saved.append(item)
    return saved[:200]


def history_label(row):
    """The name of a visit, or its address when it has no name."""
    name = bookmark_name(row.get('name') or '')
    return name or row['url']


def history_sentence(position, total, label):
    """Spoken search hit in the history."""
    return f'{int(position)}. találat, összesen {int(total)}. {label}.'


def history_hits(rows, query):
    needle = bookmark_name(query).casefold()
    saved = saved_history(rows)
    if not needle:
        return saved
    return [row for row in saved if needle in history_label(row).casefold() or needle in row['url'].casefold()]


def remember_visit(history, url, name=''):
    """Put this visit first, keeping its name when the new one is empty."""
    if not remember_url(url):
        return saved_history(history)
    rows = saved_history(history)
    previous = next((row for row in rows if row['url'] == url), None)
    kept = bookmark_name(name)
    if kept in {'Új lap', url}:
        kept = ''
    if previous and not kept:
        kept = previous['name']
    rows = [row for row in rows if row['url'] != url]
    rows.insert(0, {'name': kept, 'url': url})
    return rows[:200]


def rename_visit(history, url, name):
    """Store a page name on an existing visit."""
    rows = saved_history(history)
    kept = bookmark_name(name)
    if not remember_url(url) or not kept or kept in {'Új lap', url}:
        return history if history == rows else rows
    changed = False
    for row in rows:
        if row['url'] == url and row['name'] != kept:
            row['name'] = kept
            changed = True
    if not changed and history == rows:
        return history
    return rows


def print_target(title, url):
    """The page to print: its name when it has one, otherwise its address."""
    address = str(url or '').strip()
    if not address or address.lower().startswith('about:'):
        return None
    name = bookmark_name(title)
    if name in {'', 'Új lap', address}:
        name = ''
    return name, address


def print_sentence(title, url):
    """What the print command speaks before the print dialog."""
    target = print_target(title, url)
    if target is None:
        return 'Nincs nyomtatható oldal.'
    name, address = target
    if name:
        return f'Nyomtatás: {name}. Cím: {address}.'
    return f'Nyomtatás: {address}.'


CERTIFICATE_ESSENCE = (
    ('ERR_CERT_DATE_INVALID', 'Lejárt a tanúsítvány.'),
    ('ERR_CERT_COMMON_NAME_INVALID', 'A gépnév nem egyezik a tanúsítvánnyal.'),
    ('ERR_CERT_AUTHORITY_INVALID', 'A tanúsítvány kibocsátója nem megbízható.'),
    ('ERR_CERT_REVOKED', 'Visszavonták a tanúsítványt.'),
    ('CERTIFICATE_EXPIRED', 'Lejárt a tanúsítvány.'),
    ('COMMON_NAME_IS_INCORRECT', 'A gépnév nem egyezik a tanúsítvánnyal.'),
)


LOAD_FAILURES = {
    'WEBVIEW_NAV_ERR_CONNECTION': 'Nem érem el a kiszolgálót. Ellenőrizd a címet és az internetkapcsolatot.',
    'WEBVIEW_NAV_ERR_AUTH': 'Az oldal belépést kér.',
    'WEBVIEW_NAV_ERR_SECURITY': 'Biztonsági okból nem nyitható meg.',
    'WEBVIEW_NAV_ERR_NOT_FOUND': 'Az oldal nem található.',
    'WEBVIEW_NAV_ERR_REQUEST': 'A kiszolgáló elutasította a kérést.',
}


def failure_sentence(url, category):
    """Say which site failed and why."""
    try:
        host = urlsplit(url).hostname or ''
    except ValueError:
        host = ''
    reason = next((text for name, text in LOAD_FAILURES.items() if getattr(web, name, None) == category), '')
    return ' '.join(part for part in ('Az oldal betöltése nem sikerült.', host + '.' if host else '', reason) if part)


def certificate_essence(detail=''):
    """The short meaning of a certificate failure."""
    text = str(detail or '').upper()
    for marker, sentence in CERTIFICATE_ESSENCE:
        if marker in text:
            return sentence
    return 'A tanúsítvány nem fogadható el.'


def certificate_sentence(url, detail=''):
    """Spoken certificate error: hostname and what is wrong."""
    host = ''
    try:
        host = urlsplit(url or '').hostname or ''
    except ValueError:
        host = ''
    essence = certificate_essence(detail)
    if host:
        return f'Tanúsítványhiba: {host}. {essence}'
    return f'Tanúsítványhiba. {essence}'


def private_sentence():
    """Spoken when a private window opens."""
    return 'Privát ablak.'


def private_block_sentence(kind):
    """Spoken when a private window refuses to store something in the normal profile."""
    return f'Privát ablak. A {kind} nem kerül a rendes profilba.'


def login_host(origin):
    try:
        return urlsplit(origin or '').hostname or ''
    except ValueError:
        return ''


def login_offer_sentence(username, origin):
    """Offer a saved login without saying the password."""
    host = login_host(origin)
    if host:
        return f'Mentett belépés. Felhasználónév: {username}. Gépnév: {host}. Kitöltöd?'
    return f'Mentett belépés. Felhasználónév: {username}. Kitöltöd?'


def login_filled_sentence(username, origin):
    host = login_host(origin)
    if host:
        return f'Kitöltve a belépés. Felhasználónév: {username}. Gépnév: {host}.'
    return f'Kitöltve a belépés. Felhasználónév: {username}.'


def login_save_sentence(username, origin):
    host = login_host(origin)
    if host:
        return f'Elmentsem ezt a belépést? A jelszót a Windows a felhasználói fiókodhoz kötve, titkosítva őrzi. Felhasználónév: {username}. Gépnév: {host}.'
    return f'Elmentsem ezt a belépést? A jelszót a Windows a felhasználói fiókodhoz kötve, titkosítva őrzi. Felhasználónév: {username}.'


def login_saved_sentence(username, origin):
    host = login_host(origin)
    if host:
        return f'Mentve a belépés. Felhasználónév: {username}. Gépnév: {host}.'
    return f'Mentve a belépés. Felhasználónév: {username}.'


def login_kept_sentence(username, origin):
    host = login_host(origin)
    if host:
        return f'A belépés már megvan. Felhasználónév: {username}. Gépnév: {host}.'
    return f'A belépés már megvan. Felhasználónév: {username}.'


def login_list_sentence(position, total, username, origin):
    return (f'{int(position)}. belépés, összesen {int(total)}. '
            f'Felhasználónév: {username}. Gépnév: {login_host(origin)}.')


def login_deleted_sentence(username, origin):
    host = login_host(origin)
    if host:
        return f'Törölve a belépés: {username}. Gépnév: {host}.'
    return f'Törölve a belépés: {username}.'


def saved_logins(rows):
    """Keep saved logins. The password stays stored and is never spoken."""
    if not isinstance(rows, list):
        return []
    kept = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        origin = macro_origin(str(row.get('origin') or ''))
        username = ' '.join(str(row.get('username') or '').split())[:200]
        password = row.get('password')
        if not origin or not username or not isinstance(password, str) or not password:
            continue
        key = (origin, username.casefold())
        if key in seen:
            continue
        seen.add(key)
        kept.append({'origin': origin, 'username': username, 'password': password[:500]})
        if len(kept) >= 100:
            break
    return kept


def login_fill_script(username, password, origin):
    payload = json.dumps({'username': username, 'password': password}, ensure_ascii=False)
    return f"""(() => {{
        if (window !== window.top || location.origin !== {json.dumps(origin)}) return false;
        const wanted = {payload};
        const password = document.querySelector('input[type="password"]');
        if (!password) return false;
        const form = password.closest('form') || document;
        const user = [...form.querySelectorAll('input')].find(node => {{
            const type = (node.getAttribute('type') || 'text').toLowerCase();
            return ['text', 'email', 'tel', 'url'].includes(type);
        }});
        const setValue = (node, value) => {{
            if (!node) return;
            node.value = value;
            node.dispatchEvent(new Event('input', {{bubbles: true}}));
            node.dispatchEvent(new Event('change', {{bubbles: true}}));
        }};
        setValue(user, wanted.username);
        setValue(password, wanted.password);
        return true;
    }})()"""


def answer_buttons(dialog, yes, no):
    """A plain wx dialog closes itself only for OK and Cancel, never for Yes and No."""
    yes.Bind(wx.EVT_BUTTON, lambda event: dialog.EndModal(wx.ID_YES))
    no.Bind(wx.EVT_BUTTON, lambda event: dialog.EndModal(wx.ID_NO))
    dialog.SetEscapeId(wx.ID_NO)


LOGIN_FIELDS = "({password: !!document.querySelector('input[type=\"password\"]')})"


AD_HOSTS = (
    'doubleclick.net',
    'googlesyndication.com',
    'googleadservices.com',
    'googletagservices.com',
    '2mdn.net',
    'adnxs.com',
    'adsrvr.org',
    'amazon-adsystem.com',
    'criteo.com',
    'criteo.net',
    'taboola.com',
    'outbrain.com',
    'moatads.com',
    'scorecardresearch.com',
    'adservice.google.com',
)


def ad_request(url):
    """True when a network request goes to a known advertising host."""
    try:
        host = (urlsplit(url or '').hostname or '').lower().rstrip('.')
    except ValueError:
        return False
    if not host:
        return False
    return any(host == suffix or host.endswith('.' + suffix) for suffix in AD_HOSTS)


def ad_block_patterns():
    patterns = []
    for host in AD_HOSTS:
        patterns.append(f'*://{host}/*')
        patterns.append(f'*://*.{host}/*')
    return patterns


def ad_filter_sentence(blocked):
    """Say that network filtering is on, or how many requests it held back."""
    try:
        count = int(blocked or 0)
    except (TypeError, ValueError):
        count = 0
    if count <= 0:
        return 'A hálózati hirdetésszűrés be van kapcsolva.'
    if count == 1:
        return 'A szűrés 1 kérést tartott vissza.'
    return f'A szűrés {count} kérést tartott vissza.'


def extension_state(enabled):
    return 'Bekapcsolva.' if enabled else 'Kikapcsolva.'


def extension_sentence(position, total, name, enabled):
    """Spoken extension row: its name and whether it is on."""
    return f'{int(position)}. bővítmény, összesen {int(total)}. {name}. {extension_state(enabled)}'


def extension_added_sentence(name):
    return f'Hozzáadva a bővítmény: {name}. Bekapcsolva.'


def extension_toggled_sentence(name, enabled):
    if enabled:
        return f'Bekapcsolva a bővítmény: {name}.'
    return f'Kikapcsolva a bővítmény: {name}.'


def extension_kept_sentence(name, enabled):
    return f'A bővítmény már megvan. {name}. {extension_state(enabled)}'


def saved_extensions(rows):
    """Keep local extensions. Each row is a name, a folder and an on/off flag."""
    if not isinstance(rows, list):
        return []
    kept = []
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = ' '.join(str(row.get('name') or '').split())[:200]
        path = str(row.get('path') or '').strip()
        enabled = row.get('enabled')
        if not name or not path or not isinstance(enabled, bool):
            continue
        key = path.casefold()
        if key in seen:
            continue
        seen.add(key)
        kept.append({'name': name, 'path': path, 'enabled': enabled})
        if len(kept) >= 50:
            break
    return kept


def extension_message(folder, key):
    for locale in ('hu', 'en'):
        messages = Path(folder) / '_locales' / locale / 'messages.json'
        try:
            data = json.loads(messages.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        item = data.get(key)
        if isinstance(item, dict) and isinstance(item.get('message'), str):
            name = ' '.join(item['message'].split())[:200]
            if name:
                return name
    return ''


def extension_from_folder(path):
    """Read one unpacked extension. It needs a manifest with a name."""
    try:
        folder = Path(path).expanduser().resolve()
    except OSError:
        return None
    if not folder.is_dir():
        return None
    try:
        data = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict):
        return None
    raw = data.get('name')
    if not isinstance(raw, str):
        return None
    name = ' '.join(raw.split())[:200]
    if name.startswith('__MSG_') and name.endswith('__') and len(name) > 7:
        name = extension_message(folder, name[6:-2])
    if not name:
        return None
    return {'name': name, 'path': str(folder), 'enabled': True}


def print_fail_sentence(title, url):
    target = print_target(title, url)
    if target is None:
        return 'A nyomtatás nem sikerült.'
    name, address = target
    return f'A nyomtatás nem sikerült: {name or address}.'


# Runs in the page. A screen reader that already consumed the key never reaches this listener.
QUICK_NAV = r"""(() => {
    // Some audio players never insert their Audio object into the document.
    if (typeof WeakRef==='function' && !window.__sbPlayingNodes) {
        const refs=new Set(), proto=HTMLMediaElement.prototype, play=proto.play;
        window.__sbPlayingNodes=()=>Array.from(refs,r=>r.deref()).filter(n=>n&&!n.paused&&!n.ended);
        proto.play=function(...args){
            const result=Reflect.apply(play,this,args);
            if(!this.isConnected){
                for(const r of refs)if(!r.deref()||r.deref()===this||r.deref().ended)refs.delete(r);
                if(refs.size>=32)refs.delete(refs.values().next().value);
                refs.add(new WeakRef(this));
            }
            return result
        }
    }
    if (window.__superBrowserQuickNav) return;
    window.__superBrowserQuickNav = true;
    window.__superBrowserFileTypes = """ + json.dumps('|'.join(DOWNLOAD_EXTENSIONS)) + r""";
    const keys = {h: 'Címsor', k: 'Link', f: 'Űrlapmező', d: 'Tájékozódási pont', g: 'Kép', t: 'Cella'};
    const imageNode = node => node.localName === 'img' || node.getAttribute('role') === 'img'
        || (node.localName === 'input' && (node.getAttribute('type') || '').toLowerCase() === 'image');
    const imageAlt = node => {
        const referenced = (node.getAttribute('aria-labelledby') || '').split(/\s+/)
            .map(id => document.getElementById(id)?.textContent || '').join(' ').trim();
        const labelled = (node.getAttribute('aria-label') || '').trim();
        const alt = node.getAttribute('alt');
        const svgTitle = node.localName === 'svg'
            ? ([...node.children].find(child => child.localName === 'title')?.textContent || '') : '';
        const text = referenced || labelled || (alt && alt.trim()) || svgTitle;
        return (text || '').trim().replace(/\s+/g, ' ').slice(0, 160);
    };
    const visible = node => node.getClientRects().length && !node.closest('[hidden],[inert],[aria-hidden="true"]')
        && getComputedStyle(node).visibility === 'visible';
    const explicitName = node => {
        const referenced = (node.getAttribute('aria-labelledby') || '').split(/\s+/)
            .map(id => document.getElementById(id)?.textContent || '').join(' ').trim();
        return (referenced || node.getAttribute('aria-label') ||
            [...(node.labels || [])].map(label => label.innerText).join(' ') ||
            node.innerText || node.getAttribute('title') || node.getAttribute('placeholder') || '')
            .trim().replace(/\s+/g, ' ').slice(0, 160);
    };
    const landmarkName = node => {
        const label = (node.getAttribute('aria-labelledby') || '').split(/\s+/)
            .map(id => document.getElementById(id)?.textContent || '').join(' ').trim()
            || node.getAttribute('aria-label') || '';
        const clean = label.trim().replace(/\s+/g, ' ');
        if (clean) return clean.slice(0, 160);
        const role = node.getAttribute('role') || node.localName;
        return ({main: 'Fő tartalom', article: 'Cikk', nav: 'Navigáció', navigation: 'Navigáció',
            header: 'Fejléc', banner: 'Fejléc', footer: 'Lábléc', contentinfo: 'Lábléc',
            aside: 'Kiegészítő', complementary: 'Kiegészítő', form: 'Űrlap', search: 'Keresés',
            region: 'Tájékozódási pont'})[role] || 'Tájékozódási pont';
    };
    const cellText = node => {
        const referenced = (node.getAttribute('aria-labelledby') || '').split(/\s+/)
            .map(id => document.getElementById(id)?.textContent || '').join(' ').trim();
        return (referenced || node.getAttribute('aria-label') || node.innerText || '')
            .trim().replace(/\s+/g, ' ').slice(0, 160);
    };
    const formSelector = 'input,select,textarea,[role="combobox"],[role="listbox"]';
    const listFor = kind => {
        if (kind === 'Cella') {
            const tables = [...document.querySelectorAll('table')].filter(visible);
            const rows = [];
            tables.forEach((table, tableIndex) => {
                let rowNumber = 0;
                [...table.rows].forEach(row => {
                    if (row.closest('table') !== table) return;
                    const cells = [...row.cells];
                    if (!cells.some(cell => visible(cell))) return;
                    rowNumber += 1;
                    let column = 1;
                    cells.forEach(cell => {
                        const span = cell.colSpan || 1;
                        if (visible(cell)) {
                            const text = cellText(cell);
                            rows.push({node: cell, name: text || 'Nincs tartalom', text,
                                table: tableIndex + 1, row: rowNumber, col: column, span});
                        }
                        column += span;
                    });
                });
            });
            return rows.map(row => ({...row, tables: tables.length}));
        }
        if (kind === 'Kép') {
            const selector = 'img,input[type="image"],[role="img"]';
            return [...document.querySelectorAll(selector)].filter(visible).map(node => {
                const alt = imageAlt(node);
                return {node, name: alt || 'Nincs helyettesítő szöveg', alt};
            });
        }
        if (kind === 'Tájékozódási pont') {
            const selector = 'main,article,nav,header,footer,aside,form,search,[role="main"],[role="navigation"],[role="banner"],[role="contentinfo"],[role="complementary"],[role="search"],[role="region"],[role="form"],[role="article"]';
            const seen = new Set();
            return [...document.querySelectorAll(selector)].filter(node => {
                if (seen.has(node) || !visible(node)) return false;
                seen.add(node);
                return true;
            }).map(node => ({node, name: landmarkName(node)}));
        }
        const selector = kind === 'Címsor' ? 'h1,h2,h3,h4,h5,h6,[role="heading"]'
            : kind === 'Link' ? 'a[href]' : formSelector;
        return [...document.querySelectorAll(selector)].filter(visible).map(node => {
            const tag = node.localName;
            const role = node.getAttribute('role');
            const mapped = /^h[1-6]$/.test(tag) || role === 'heading' ? 'Címsor'
                : tag === 'a' ? 'Link' : 'Űrlapmező';
            return mapped === kind ? {node, name: explicitName(node) || 'Névtelen elem'} : null;
        }).filter(Boolean);
    };
    const focusNode = node => {
        if (node.tabIndex < 0 && !node.hasAttribute('tabindex')) {
            node.setAttribute('tabindex', '-1');
            node.addEventListener('blur', () => {
                if (node.getAttribute('tabindex') === '-1') node.removeAttribute('tabindex');
            }, {once: true});
        }
        node.scrollIntoView({block: 'center'});
        node.focus({preventScroll: true});
    };
    window.__superBrowserSelectFind = (query, index, focus) => {
        const needle = String(query || '').trim();
        const lower = needle.toLowerCase();
        if (!lower || !document.body) return {total: 0};
        const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
        const matches = [];
        let node;
        while ((node = walker.nextNode())) {
            const parent = node.parentElement;
            if (!parent || parent.closest('script,style,noscript,[hidden],[inert],[aria-hidden="true"]')) continue;
            if (!parent.getClientRects().length || getComputedStyle(parent).visibility !== 'visible') continue;
            const folded = node.nodeValue.toLowerCase();
            let from = 0;
            while (from < folded.length) {
                const at = folded.indexOf(lower, from);
                if (at < 0) break;
                matches.push({node, at});
                from = at + lower.length;
            }
        }
        if (index < 0 || index >= matches.length) return {total: matches.length};
        const match = matches[index];
        const range = document.createRange();
        range.setStart(match.node, match.at);
        range.setEnd(match.node, match.at + needle.length);
        const selection = getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        const host = match.node.parentElement;
        if (host) host.scrollIntoView({block: 'center'});
        if (focus && host) {
            if (host.tabIndex < 0 && !host.hasAttribute('tabindex')) host.setAttribute('tabindex', '-1');
            host.focus({preventScroll: true});
            selection.removeAllRanges();
            selection.addRange(range);
        }
        return {total: matches.length, position: index + 1};
    };
    const report = payload => {
        const text = JSON.stringify(payload);
        if (window.superBrowser && window.superBrowser.postMessage) window.superBrowser.postMessage(text);
        else if (window.chrome && window.chrome.webview) window.chrome.webview.postMessage(text);
    };
    if (window === window.top) {
        let automatic = false, consumed = false, timer;
        const area = node => {
            const r = node.getBoundingClientRect();
            const style = getComputedStyle(node);
            if (style.visibility !== 'visible' || style.opacity === '0') return 0;
            return Math.max(0, Math.min(innerWidth,r.right)-Math.max(0,r.left)) *
                   Math.max(0, Math.min(innerHeight,r.bottom)-Math.max(0,r.top));
        };
        const current = () => {
            const list = [...document.querySelectorAll('video,audio')].filter(n =>
                !n.paused && !n.ended && !n.error && (n.localName === 'audio' || area(n)>0));
            return list.sort((a,b) => area(b)-area(a))[0];
        };
        const silent = n => n.muted || n.volume === 0;
        function restore(manual) {
            const n = current();
            if (!n) {
                if (manual) report({audioResult:'missing'});
                return;
            }
            consumed = true;
            const before = silent(n);
            if (!manual && (!before || n.localName !== 'video' || !n.muted || !n.volume)) return;
            try {
                if (!n.volume) n.volume = 0.3;
                n.muted = false;
            } catch (_) {
                if (manual) report({audioResult:'failed'});
                return;
            }
            setTimeout(() => {
                if (!manual && n.paused && n.isConnected && !n.muted && !document.hidden) {
                    // A browser may pause autoplay when audio is enabled.
                    n.muted = true;
                    return;
                }
                if (manual) report({audioResult: !n.isConnected || n.paused || n.error ||
                    silent(n) ? 'failed' : before ? 'enabled' : 'already'});
            },350);
        }
        const schedule = () => {
            if (!automatic || consumed || document.hidden) return;
            clearTimeout(timer);
            timer = setTimeout(() => {
                if (automatic && !consumed && !document.hidden && document.hasFocus()) restore(false);
            },750);
        };
        for (const type of ['pointerdown','keydown','touchstart'])
            window.addEventListener(type, e => { if (e.isTrusted) consumed = true; }, true);
        document.addEventListener('playing', schedule, true);
        window.__sbAudio = command => {
            if (command === 'manual') return restore(true);
            automatic = command === true;
            if (automatic) schedule();
        };
    }
    // TikTok LIVE can be entered without a document reload.
    if (window === window.top && ['www.tiktok.com','tiktok.com'].includes(location.hostname)) {
        const live = () => /^\/(?:@[^/]+\/)?live(?:\/|$)/i.test(location.pathname);
        const editing = el => el instanceof Element && (el.isContentEditable ||
            el.closest('textarea,input:not([type]),input[type="text"],input[type="search"],[role="textbox"],[role="searchbox"]'));
        const guard = e => {
            if (!live() || e.ctrlKey || e.altKey || e.metaKey || e.isComposing ||
                !['m','M'].includes(e.key) || !e.composedPath().some(editing)) return;
            // Keep native text insertion and input events, including uppercase M.
            e.stopImmediatePropagation();
        };
        for (const type of ['keydown','keypress','keyup'])
            window.addEventListener(type, guard, true);
        document.addEventListener('volumechange', e => {
            if (!live() || !(e.target instanceof HTMLMediaElement)) return;
            report({liveAudio: e.target.muted ? 'muted' : e.target.volume === 0 ? 'zero' : 'enabled',
                    editing: !!editing(document.activeElement)});
        }, true);
    }
    const referencedText = ids => (ids || '').split(/\s+/).map(id => document.getElementById(id)?.textContent || '')
        .join(' ').trim().replace(/\s+/g, ' ').slice(0, 240);
    const fieldFacts = node => {
        const tag = node.localName;
        const fieldType = tag === 'textarea' ? 'textarea'
            : tag === 'select' ? (node.multiple ? 'select-multiple' : 'select-one')
            : node.getAttribute('role') === 'combobox' ? 'select-one'
            : node.getAttribute('role') === 'listbox' ? 'listbox'
            : (node.getAttribute('type') || 'text').toLowerCase();
        const required = node.required === true || node.getAttribute('aria-required') === 'true';
        let error = referencedText(node.getAttribute('aria-errormessage'));
        if (!error && node.getAttribute('aria-invalid') === 'true')
            error = referencedText(node.getAttribute('aria-describedby'));
        try {
            if (!error && node.matches(':user-invalid') && node.validationMessage) error = node.validationMessage;
        } catch (error) {}
        const selected = tag === 'select' ? Array.from(node.selectedOptions, item => item.label).join(', ')
            : node.matches('[role="combobox"],[role="listbox"]')
                ? (node.querySelector('[role="option"][aria-selected="true"]')?.textContent || '') : '';
        const expanded = node.getAttribute('aria-expanded');
        return {fieldType, required, error, selected: selected.trim().slice(0,200), expanded};
    };
    const payloadFor = (kind, position, total, row) => {
        const payload = {kind, position, total, name: row.name};
        if (kind === 'Űrlapmező') Object.assign(payload, fieldFacts(row.node));
        if (kind === 'Kép') payload.alt = row.alt || '';
        if (kind === 'Cella') Object.assign(payload, {
            text: row.text || '', table: row.table, tables: row.tables, row: row.row, col: row.col
        });
        return payload;
    };
    const rememberPlace = node => {
        if (!(node instanceof Element) || node === document.body || node === document.documentElement) return;
        document.querySelectorAll('[data-super-browser-place]').forEach(item => item.removeAttribute('data-super-browser-place'));
        node.setAttribute('data-super-browser-place', '1');
        const imageName = imageNode(node) ? (imageAlt(node) || 'Nincs helyettesítő szöveg') : '';
        window.__superBrowserPlace = {name: imageName || explicitName(node) || ''};
    };
    window.__superBrowserRestorePlace = () => {
        const node = document.querySelector('[data-super-browser-place="1"]');
        if (!node || !node.isConnected) return window.__superBrowserPlace ? {missing: true} : null;
        window.__superBrowserRestoring = true;
        focusNode(node);
        const landed = document.activeElement === node || node.contains(document.activeElement);
        if (!landed) {
            window.__superBrowserRestoring = false;
            return {missing: true};
        }
        for (const kind of ['Űrlapmező', 'Link', 'Címsor', 'Kép', 'Cella']) {
            const rows = listFor(kind);
            const index = rows.findIndex(row => row.node === node);
            if (index >= 0) return payloadFor(kind, index + 1, rows.length, rows[index]);
        }
        const marks = listFor('Tájékozódási pont');
        const mark = marks.findIndex(row => row.node === node);
        if (mark >= 0) return payloadFor('Tájékozódási pont', mark + 1, marks.length, marks[mark]);
        return {name: window.__superBrowserPlace?.name || explicitName(node) || ''};
    };
    const landOn = (kind, rows, index) => {
        const row = rows[index];
        if (kind === 'Űrlapmező' || kind === 'Kép' || kind === 'Cella') window.__superBrowserSkipFocus = row.node;
        focusNode(row.node);
        report(payloadFor(kind, index + 1, rows.length, row));
        window.__superBrowserSkipFocus = null;
    };
    const moveCell = direction => {
        const rows = listFor('Cella');
        if (!rows.length) {
            report({kind: 'Cella', edge: 'empty'});
            return;
        }
        const active = document.activeElement;
        const index = rows.findIndex(row => row.node === active || row.node.contains(active));
        if (index < 0) {
            landOn('Cella', rows, direction === 'left' || direction === 'up' ? rows.length - 1 : 0);
            return;
        }
        const current = rows[index];
        const covers = (row, column) => row.table === current.table && row.col <= column && column < row.col + (row.span || 1);
        let next = -1;
        if (direction === 'right')
            next = rows.findIndex(row => row.table === current.table && row.row === current.row && row.col > current.col);
        else if (direction === 'left') {
            for (let at = rows.length - 1; at >= 0; at -= 1) {
                const row = rows[at];
                if (row.table === current.table && row.row === current.row && row.col < current.col) {
                    next = at;
                    break;
                }
            }
        } else if (direction === 'down')
            next = rows.findIndex(row => row.table === current.table && row.row > current.row && covers(row, current.col));
        else if (direction === 'up') {
            for (let at = rows.length - 1; at >= 0; at -= 1) {
                const row = rows[at];
                if (row.table === current.table && row.row < current.row && covers(row, current.col)) {
                    next = at;
                    break;
                }
            }
        }
        if (next < 0) report({kind: 'Cella', edge: direction});
        else landOn('Cella', rows, next);
    };
    document.addEventListener('keydown', event => {
        const target = event.target;
        if (target instanceof Element && target.closest(
                formSelector + ',[role="option"],[contenteditable]:not([contenteditable="false"]),[role="textbox"]'))
            return;
        if (event.ctrlKey && event.altKey && !event.metaKey && !event.shiftKey && !event.repeat && !event.isComposing) {
            const direction = {ArrowRight: 'right', ArrowLeft: 'left', ArrowDown: 'down', ArrowUp: 'up'}[event.key];
            if (direction) {
                event.preventDefault();
                event.stopPropagation();
                moveCell(direction);
                return;
            }
        }
        if (event.altKey || event.ctrlKey || event.metaKey || event.repeat || event.isComposing) return;
        const kind = keys[event.key && event.key.toLowerCase()];
        if (!kind || window.__superBrowserLettersOff) return;
        const rows = listFor(kind);
        if (!rows.length) {
            event.preventDefault();
            event.stopPropagation();
            report({kind, edge: 'empty'});
            return;
        }
        const active = document.activeElement;
        const index = rows.findIndex(row => row.node === active || row.node.contains(active));
        let next = index;
        if (index < 0) next = event.shiftKey ? rows.length - 1 : 0;
        else if (event.shiftKey) {
            if (index === 0) {
                event.preventDefault();
                event.stopPropagation();
                report({kind, edge: 'previous'});
                return;
            }
            next = index - 1;
        } else if (index === rows.length - 1) {
            event.preventDefault();
            event.stopPropagation();
            report({kind, edge: 'next'});
            return;
        } else next = index + 1;
        event.preventDefault();
        event.stopPropagation();
        landOn(kind, rows, next);
    }, true);
    document.addEventListener('focusin', event => {
        const node = event.target;
        if (!(node instanceof Element)) return;
        if (window.__superBrowserRestoring) {
            window.__superBrowserRestoring = false;
            return;
        }
        rememberPlace(node);
        if (node.matches('td,th') && visible(node)) {
            if (window.__superBrowserSkipFocus === node) return;
            const rows = listFor('Cella');
            const index = rows.findIndex(row => row.node === node);
            if (index < 0) return;
            report(payloadFor('Cella', index + 1, rows.length, rows[index]));
            return;
        }
        if (imageNode(node) && visible(node)) {
            if (window.__superBrowserSkipFocus === node) return;
            const rows = listFor('Kép');
            const index = rows.findIndex(row => row.node === node);
            if (index < 0) return;
            report(payloadFor('Kép', index + 1, rows.length, rows[index]));
            return;
        }
        if (!node.matches(formSelector) || !visible(node)) return;
        if (window.__superBrowserSkipFocus === node) return;
        const rows = listFor('Űrlapmező');
        const index = rows.findIndex(row => row.node === node);
        if (index < 0) return;
        report(payloadFor('Űrlapmező', index + 1, rows.length, rows[index]));
    });
    const filePattern = new RegExp('\\.(?:' + window.__superBrowserFileTypes + ')$', 'i');
    document.addEventListener('click', event => {
        if (event.defaultPrevented || event.button !== 0 || event.altKey || event.ctrlKey
            || event.metaKey || event.shiftKey) return;
        const link = event.target instanceof Element ? event.target.closest('a[href]') : null;
        if (!link) return;
        let pathname = '';
        try {
            pathname = decodeURIComponent(new URL(link.href, document.baseURI).pathname);
        } catch (error) {
            return;
        }
        // Blob and data links exist only inside the page. Edge saves them itself.
        if (!/^https?:$/i.test(link.protocol)) return;
        const named = link.getAttribute('download');
        if (named === null && !filePattern.test(pathname)) return;
        event.preventDefault();
        event.stopPropagation();
        report({download: link.href, name: named || ''});
    }, true);
    document.addEventListener('submit', event => {
        const form = event.target;
        if (window !== window.top || location.protocol !== 'https:' || !(form instanceof HTMLFormElement)) return;
        const password = [...form.querySelectorAll('input[type="password"]')].find(node => node.value);
        if (!password) return;
        const user = [...form.querySelectorAll('input')].find(node => {
            const type = (node.getAttribute('type') || 'text').toLowerCase();
            return ['text', 'email', 'tel', 'url'].includes(type) && node.value;
        });
        if (!user) return;
        report({loginSave: {origin:location.origin,username: user.value.slice(0, 200), password: password.value.slice(0, 500)}});
    }, true);
})()"""


def count_phrase(count, singular, plural, empty):
    if count == 0:
        return empty
    if count == 1:
        return singular
    return f'{count} {plural}'


def overview_sentence(facts):
    """One spoken sentence from the page map and the main landmark."""
    if not isinstance(facts, dict):
        return 'Az oldal betöltődött.'
    title = str(facts.get('title') or '').strip() or 'Névtelen oldal'
    heading = str(facts.get('heading') or '').strip()
    heading_part = f'A fő címsor: {heading}.' if heading else 'Nincs fő címsor.'
    try:
        links = max(0, int(facts.get('links') or 0))
        forms = max(0, int(facts.get('forms') or 0))
    except (TypeError, ValueError):
        links = forms = 0
    link_part = count_phrase(links, '1 link', 'link', 'nincs link')
    form_part = count_phrase(forms, '1 űrlapmező', 'űrlapmező', 'nincs űrlapmező')
    return f'{title}. {heading_part} {link_part}, {form_part}.'


QUICK_NAV_WORDS = {
    'Címsor': 'címsor',
    'Link': 'link',
    'Űrlapmező': 'űrlapmező',
    'Tájékozódási pont': 'tájékozódási pont',
    'Kép': 'kép',
    'Cella': 'cella',
}


FIELD_TYPES = {
    'text': 'szöveg',
    'search': 'keresés',
    'email': 'e-mail',
    'password': 'jelszó',
    'tel': 'telefonszám',
    'url': 'webcím',
    'number': 'szám',
    'date': 'dátum',
    'time': 'idő',
    'datetime-local': 'dátum és idő',
    'month': 'hónap',
    'week': 'hét',
    'checkbox': 'jelölőnégyzet',
    'radio': 'választógomb',
    'file': 'fájl',
    'range': 'csúszka',
    'color': 'szín',
    'textarea': 'több soros szöveg',
    'select-one': 'legördülő lista',
    'select-multiple': 'többválasztós lista',
    'submit': 'elküldő gomb',
    'button': 'gomb',
    'reset': 'törlő gomb',
}


def from_suffix(number):
    """Hungarian -ból or -ből for a spoken whole number."""
    number = abs(int(number))
    if number == 0:
        return 'ból'
    if number % 10:
        return 'ból' if number % 10 in (3, 6, 8) else 'ből'
    if number % 100:
        return 'ból' if number % 100 in (20, 30, 60, 80) else 'ből'
    if number % 1000:
        return 'ból'
    return 'ből' if number % 1000000 else 'ból'


def find_sentence(position, total):
    """Spoken place of the current search match."""
    return f'{int(position)} a {int(total)}-{from_suffix(total)}.'


def place_sentence(data):
    """Spoken return to the stored reading place."""
    if isinstance(data, dict) and data.get('kind') and data.get('position') and data.get('total'):
        spoken = quick_nav_sentence(data)
        if spoken:
            return 'Olvasási hely. ' + spoken
    name = str((data or {}).get('name') or '').strip()
    if name:
        return 'Olvasási hely. ' + name
    return 'Olvasási hely visszaállt.'


def parse_quick_nav_message(raw):
    text = str(raw or '').strip()
    start, end = text.find('{'), text.rfind('}')
    if start < 0 or end < start:
        return None
    try:
        data = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def quick_nav_sentence(message):
    """Spoken position for one heading, link, form field, landmark, image or cell."""
    if not isinstance(message, dict):
        return None
    kind = QUICK_NAV_WORDS.get(str(message.get('kind') or ''))
    if not kind:
        return None
    edge = message.get('edge')
    if edge == 'empty':
        return f'Nincs {kind} az oldalon.'
    if edge == 'next':
        return f'Nincs következő {kind}.'
    if edge == 'previous':
        return f'Nincs előző {kind}.'
    if message.get('kind') == 'Cella' and edge in ('right', 'left', 'down', 'up'):
        return {'right': 'Nincs cella jobbra.', 'left': 'Nincs cella balra.',
                'down': 'Nincs cella lefelé.', 'up': 'Nincs cella felfelé.'}[edge]
    try:
        position = int(message.get('position'))
        total = int(message.get('total'))
    except (TypeError, ValueError):
        return None
    if position < 1 or total < 1 or position > total:
        return None
    name = str(message.get('name') or '').strip() or 'Névtelen elem'
    sentence = f'{position}. {kind}, összesen {total}. {name}'
    if message.get('kind') == 'Űrlapmező' and 'fieldType' in message:
        label = str(message.get('name') or '').strip() or 'Névtelen mező'
        required = ' Kötelező.' if message.get('required') is True else ''
        error = str(message.get('error') or '').strip().rstrip('.')
        error_part = f' Hiba: {error}.' if error else ''
        field_type = FIELD_TYPES.get(str(message.get('fieldType') or '').lower(), 'mező')
        sentence = (f'{position}. {kind}, összesen {total}. Címke: {label}. '
                    f'Típus: {field_type}.{required}{error_part}')
        selected = str(message.get('selected') or '')[:200].strip()
        if selected:
            sentence += f' Kijelölve: {selected}.'
        if message.get('expanded') in ('true', 'false'):
            sentence += ' Kinyitva.' if message['expanded'] == 'true' else ' Összecsukva.'
    if message.get('kind') == 'Kép':
        alt = str(message.get('alt') or '').strip()
        alt_part = f'Helyettesítő szöveg: {alt}.' if alt else 'Nincs helyettesítő szöveg.'
        sentence = f'{position}. {kind}, összesen {total}. {alt_part}'
    if message.get('kind') == 'Cella':
        text = str(message.get('text') or '').strip()
        content = f'Tartalom: {text}.' if text else 'Nincs tartalom.'
        try:
            table = int(message.get('table'))
            row_number = int(message.get('row'))
            column = int(message.get('col'))
        except (TypeError, ValueError):
            return sentence
        sentence = (f'{position}. {kind}, összesen {total}. '
                    f'{table}. táblázat, {row_number}. sor, {column}. oszlop. {content}')
    return sentence


def speak_overview(text):
    """Speak with the running screen reader; use SAPI only when none is running."""
    if _speak_nvda(text) or _speak_jaws(text):
        return True
    if reader_running():
        return False
    return _speak_sapi(text)


def reader_running():
    """True while NVDA or JAWS is running."""
    library = _nvda_library()
    if library is not None and library.nvdaController_testIfRunning() == 0:
        return True
    return bool(ctypes.windll.user32.FindWindowW('JFWUI2', None))


_nvda_client = None


def _nvda_library():
    """NVDA has no client library of its own; the SuperDL Core ships it."""
    global _nvda_client
    if _nvda_client is not None:
        return _nvda_client or None
    roots = []
    package = sys.modules.get('superdl')
    for folder in list(getattr(package, '__path__', None) or []):
        roots.append(Path(folder) / 'tolk')
    if getattr(sys, '_MEIPASS', None):
        roots.append(Path(sys._MEIPASS) / 'superdl' / 'tolk')
    roots.append(Path(os.environ.get('LOCALAPPDATA', '')) / 'Programs/SuperDL/_internal/superdl/tolk')
    name = f'nvdaControllerClient{struct.calcsize("P") * 8}.dll'
    for root in roots:
        try:
            if not (root / name).is_file():
                continue
            library = ctypes.WinDLL(str(root / name))
            library.nvdaController_testIfRunning.restype = ctypes.c_ulong
            library.nvdaController_speakText.argtypes = [ctypes.c_wchar_p]
            library.nvdaController_speakText.restype = ctypes.c_ulong
            _nvda_client = library
            return library
        except (OSError, AttributeError):
            continue
    _nvda_client = False
    return None


def _speak_nvda(text):
    library = _nvda_library()
    return (library is not None and library.nvdaController_testIfRunning() == 0
            and library.nvdaController_speakText(str(text)) == 0)


def _speak_jaws(text):
    if not ctypes.windll.user32.FindWindowW('JFWUI2', None):
        return False
    try:
        import win32com.client
        jaws = win32com.client.Dispatch('FreedomSci.JawsApi')
        jaws.SayString(text, False)
        return True
    except Exception:
        return False


_sapi_voice = None


def _speak_sapi(text):
    global _sapi_voice
    try:
        if _sapi_voice is None:
            import win32com.client
            _sapi_voice = win32com.client.Dispatch('SAPI.SpVoice')
        # The voice stays referenced: releasing it would cut asynchronous speech.
        _sapi_voice.Speak(text, 1)
        return True
    except Exception:
        _sapi_voice = None
        return False


def relevant_sections(rows, question=''):
    """Rank actual source paragraphs without sending page content anywhere."""
    stop = {'mit', 'hol', 'hogyan', 'mennyi', 'milyen', 'írnak', 'oldal', 'about',
            'what', 'where', 'when', 'which', 'does', 'the', 'how'}
    def words(value):
        return {word for word in re.findall(r'[^\W_]+', value.casefold())
                if (len(word) >= 3 and word not in stop) or word.isdecimal()}

    source = [(index, row) for index, row in enumerate(rows)
              if row['kind'] in ('Szöveg', 'Listaelem')]
    if not question:
        return [index for index, row in source[:5]]
    terms = words(question)
    ranked = [(len(terms & words(row['text'])), index) for index, row in source]
    return [index for score, index in sorted(ranked, key=lambda pair: (-pair[0], pair[1]))[:8] if score]


def open_read_engine():
    modules = Path.home() / '.superdl' / 'modules' / 'konyvek'
    if not (modules / 'konyvek_mod' / 'readengine.py').is_file():
        raise RuntimeError('A felolvasáshoz telepítsd a SuperDL Könyvek modult.')
    if str(modules) not in sys.path: sys.path.append(str(modules))
    from konyvek_mod.magyar_catalog import ensure
    from konyvek_mod.readengine import ReadEngine
    from konyvek_mod.magyar_engine import HungarianEngine
    ensure()
    voices = HungarianEngine().voices()
    if not voices:
        raise RuntimeError('A SuperDL Könyvek menüjében telepítsd a teljes Super TTS hangcsomagot.')
    voice = next((v for v in voices if 'anna' in v.id.casefold()), voices[0])
    return ReadEngine, voice.id


PLAYER_SCAN = r"""(() => {
 const rows=[], seen=new Set();
 function visit(root){
   if(!root || seen.has(root) || seen.size>80)return;
   seen.add(root);
   const extra=root.defaultView?.__sbPlayingNodes?.()||[];
   for(const n of new Set([...root.querySelectorAll('audio,video'),...extra])){
     const src=n.currentSrc||n.src||n.querySelector('source[src]')?.src||'';
     if(!src && !n.srcObject)continue;
     rows.push({src,playing:!n.paused&&!n.ended,audible:!n.muted&&n.volume>0,
       protected:!!n.mediaKeys,live:n.duration===Infinity,kind:n.localName,
       title:(n.getAttribute('aria-label')||n.title||n.ownerDocument.title||'Média').slice(0,100)});
   }
   for(const frame of root.querySelectorAll('iframe,frame')){
     try{visit(frame.contentDocument)}catch{}
   }
   for(const n of root.querySelectorAll('*'))if(n.shadowRoot)visit(n.shadowRoot);
 }
 visit(document);
 return rows.sort((a,b)=>Number(b.playing)-Number(a.playing)||Number(b.audible)-Number(a.audible)).slice(0,40);
})()"""


def patria_episode(page, page_url):
    if urlsplit(page_url).hostname != "patria24.stvr.sk":
        return ""
    result = script_json(page, r"""(() => {
        const frames = Array.from(document.querySelectorAll('article iframe'))
            .filter(f => /^https:\/\/open\.spotify\.com\/embed\/episode\/[a-zA-Z0-9]+(?:[?#]|$)/.test(f.src));
        if (frames.length !== 1) return [];
        return [frames[0].title.replace(/^Spotify Embed:\s*/i, '').trim()];
    })()""")
    return result[0] if result else ""


def patria_enclosure(xml, title):
    import xml.etree.ElementTree as ET
    def key(value):
        return " ".join(unicodedata.normalize("NFC", value).casefold().split())
    items = [i for i in ET.fromstring(xml).findall("./channel/item")
             if title and key(i.findtext("title") or "") == key(title)]
    if len(items) != 1:
        raise ValueError("A Pátria adását nem sikerült egyértelműen azonosítani a podcastlistában.")
    entry = items[0].find("enclosure")
    if entry is None or entry.get("type") != "audio/mpeg":
        raise ValueError("Ehhez az adáshoz nincs közzétett MP3.")
    link = entry.get("url", "")
    if not link.startswith("https://anchor.fm/s/186e581c/podcast/play/"):
        raise ValueError("Az adás forrása megváltozott.")
    return link, int(entry.get("length") or 0)


def save_patria_episode(title, folder, cli, cancelled):
    with urllib.request.urlopen("https://anchor.fm/s/186e581c/podcast/rss", timeout=20) as feed:
        link, size = patria_enclosure(feed.read(16 * 1024 * 1024), title)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        path = Path(tmp) / "episode.mp3"
        with urllib.request.urlopen(link, timeout=30) as response, path.open("xb") as out:
            while chunk := response.read(128 * 1024):
                if cancelled():
                    raise InterruptedError()
                out.write(chunk)
        if size and path.stat().st_size != size:
            raise ValueError("A Pátria hangfájlja hiányosan érkezett meg.")
        return finish_player_file(path, folder, title, True, cli)


def player_rows(page):
    try:
        data=script_json(page,PLAYER_SCAN)
        if not isinstance(data,list): return []
        rows=[]
        for row in data:
            if not isinstance(row,dict) or not isinstance(row.get('src'),str): continue
            if any(row['src']==item['src'] for item in rows): continue
            rows.append(row)
        return rows
    except (RuntimeError,ValueError):
        return []


PLAYER_FETCH = r"""(() => {
 const id=__ID__, src=__SRC__, signal=AbortSignal.timeout(600000);
 const send=payload=>window.superBrowser.postMessage(JSON.stringify({playerTransfer:id,...payload}));
 let reader,chunk,mediaType='',offset=0,seq=0;
 const stop=()=>{delete window[id];reader?.cancel().catch(()=>{})};
 window[id]=async ack=>{
   if(ack===-1){stop();return}
   if(ack!==seq)return;
   try{
     if(!reader){
       const r=await fetch(src,{signal,credentials:'same-origin'});
       if(!r.ok||r.status===206){send({error:String(r.status)});stop();return}
       const mime=(r.headers.get('Content-Type')||'').split(';')[0].trim().toLowerCase();
       if(/html|json|mpegurl|dash\+xml/.test(mime)){send({error:'page'});stop();return}
       mediaType=mime;reader=r.body.getReader();
     }
     if(!chunk||offset>=chunk.length){
       const part=await reader.read();
       if(part.done){send({seq,done:true,mime:mediaType});delete window[id];return}
       chunk=part.value;offset=0
     }
     let end=Math.min(chunk.length,offset+196608),text='';
     for(;offset<end;){
       const next=Math.min(end,offset+8192);
       text+=String.fromCharCode(...chunk.subarray(offset,next));offset=next
     }
     send({seq:seq++,bytes:btoa(text)})
   }catch{send({error:'fetch'});stop()}
 };
 window[id](0);
})()"""


MEDIA_FORMATS = 'mp3,aac,asf,wav,w64,flac,ogg,matroska,webm,mov,mp4,m4a,3gp,3g2,mj2,mpegts,mpeg,flv,avi,aiff,ape,ac3,eac3,amr,au,wavpack,mpc,mpc8,tta,caf,dsf,opus,loas'


def media_tool(name,cli=None):
    """ffmpeg or ffprobe from any kind of SuperDL installation."""
    folders=[Path(sys._MEIPASS)] if getattr(sys,'_MEIPASS',None) else []
    if cli: folders.append(Path(cli).parent/'_internal')
    folders.append(Path.home()/'.superdl'/'bin')
    for folder in folders:
        if (folder/name).is_file(): return folder/name
    found=shutil.which(name)
    if found: return Path(found)
    if core_downloader():
        from superdl import ffmpeg
        folder=ffmpeg.ensure_ffmpeg()
        if folder and (Path(folder)/name).is_file(): return Path(folder)/name
    raise ValueError('Hiányzik a médiafájl feldolgozásához szükséges FFmpeg.')


def core_downloader():
    """The downloader of the running SuperDL. Every installation has it, unlike SuperDL-cli.exe."""
    if 'superdl' not in sys.modules: return None
    try:
        from superdl.manager import DownloadManager
        return DownloadManager
    except Exception:
        DIAG.exception('SuperDL downloader import failed')
        return None


def core_download(manager_class,url,folder,audio,cancelled):
    """Run one download outside the user's own queue. Returns (message, success)."""
    from superdl.media import is_media_url
    # persist=False: this must never touch the saved queue of the main window.
    manager=manager_class(str(folder),parallel=1,audio_only=audio,persist=False)
    job=None
    offline=0
    try:
        kind='media' if is_media_url(url) or not download_extension(url) else 'file'
        job=manager.add(url,kind=kind)
        while True:
            state=job.progress.status
            if state in ('kész','hiba','leállítva'): break
            if cancelled():
                manager.stop(job)
                return 'A letöltés megszakadt.',False
            offline=offline+1 if state==manager_class.HALOZATRA_VAR else 0
            if offline>240:
                manager.stop(job)
                return 'Nincs internetkapcsolat. Próbáld újra később.',False
            time.sleep(0.25)
        if state=='hiba': time.sleep(0.5)  # the manager translates the reason right after the state
        DIAG.info('core download finished state=%s kind=%s',state,kind)
        if state=='kész':
            name=Path(str(job.progress.filename or '')).name
            return ('Elkészült: '+name if name and not web_url(str(job.progress.filename)) else 'A letöltés elkészült.'),True
        return (str(job.progress.error or '').strip() or 'A SuperDL nem tudta letölteni ezt a címet.')[:400],False
    finally:
        manager.close()
        manager.pool.shutdown(wait=False)


def probe_player_file(path,cli):
    size=path.stat().st_size
    DIAG.info('F9 media received bytes=%d',size)
    if not size: raise ValueError('A lejátszó üres választ adott.')
    with path.open('rb') as f: header=f.read(512).lstrip().lower()
    if header.startswith((b'<',b'{',b'[',b'#extm3u')):
        raise ValueError('A lejátszó médiafájl helyett szöveget vagy lejátszási listát adott vissza.')
    probe=media_tool('ffprobe.exe',cli)
    result=subprocess.run([str(probe),'-v','error','-protocol_whitelist','file',
        '-format_whitelist',MEDIA_FORMATS,'-probesize','8388608','-analyzeduration','10000000',
        '-show_entries','format=format_name:stream=codec_type,codec_name:stream_disposition=attached_pic',
        '-of','json',str(path)],stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=60,
        creationflags=subprocess.CREATE_NO_WINDOW)
    data=json.loads(result.stdout or b'{}')
    fmt=data.get('format',{}).get('format_name','').split(',')[0]
    streams=data.get('streams',[])
    audio=next((x.get('codec_name') for x in streams if x.get('codec_type')=='audio'),None)
    video=any(x.get('codec_type')=='video' and not x.get('disposition',{}).get('attached_pic') for x in streams)
    DIAG.info('F9 probe rc=%d format=%s audio=%s video=%s',result.returncode,fmt or 'unknown',audio,video)
    if result.returncode or not (audio or video):
        raise ValueError('A lejátszót megtaláltam, de a kapott adatban nem azonosítható lejátszható hang vagy videó.')
    ext={'mov':'.mp4' if video else '.m4a','asf':'.wmv' if video else '.wma',
         'matroska':'.mkv' if video else '.mka','mpegts':'.ts','wavpack':'.wv',
         'loas':'.latm'}.get(fmt,'.'+fmt)
    if fmt not in MEDIA_FORMATS.split(','): raise ValueError('Ismeretlen médiaformátum.')
    return ext,audio


def finish_player_file(path,folder,title,audio,cli):
    ext,codec=probe_player_file(path,cli)
    if audio and not codec: raise ValueError('A videóban nincs elérhető hangsáv.')
    if audio and ext!='.mp3':
        ff=media_tool('ffmpeg.exe',cli)
        converted=path.with_suffix('.mp3')
        try:
            rc=subprocess.run([str(ff),'-nostdin','-v','error','-n','-protocol_whitelist','file','-format_whitelist',MEDIA_FORMATS,
                               '-i',str(path),'-map','0:a:0','-vn','-map_metadata','-1','-c:a','libmp3lame',
                               '-q:a','2',str(converted)],creationflags=subprocess.CREATE_NO_WINDOW,
                               stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=1800).returncode
            DIAG.info('F9 MP3 conversion rc=%d',rc)
            if rc or not converted.stat().st_size: raise ValueError('Az MP3 átalakítás nem sikerült.')
            converted.replace(path)
        finally: converted.unlink(missing_ok=True)
        ext='.mp3'
    name=safe_filename(title)[:94].strip(' .') or 'Média'
    if name.lower().endswith(ext): name=name[:-len(ext)]
    if (os.path.isreserved(name) if hasattr(os.path,'isreserved') else Path(name).is_reserved()): name='Média '+name
    dest=unique_file(folder,name+ext)
    path.rename(dest)
    return dest





def media_choices(page, url):
    rows = [('Az aktuális oldal', url)]
    sources = script_json(page, r"""Array.from(document.querySelectorAll('video,audio'))
        .slice(0,30).map(node => [node.getAttribute('aria-label') || node.title ||
        (node.localName === 'video' ? 'Videó' : 'Hanganyag'), node.currentSrc || node.src])""")
    seen = {url}
    for label, src in sources or []:
        if web_url(src) and src not in seen:
            rows.append((label, src))
            seen.add(src)
    return rows


def tiktok_video(url):
    if not web_url(url):
        return None
    parts = urlsplit(url)
    if parts.hostname not in ('www.tiktok.com', 'tiktok.com'):
        return None
    match = re.fullmatch(r'/@([A-Za-z0-9._]+)/video/([0-9]+)/?', parts.path)
    if match is None:
        return None
    author, video_id = match.groups()
    return f'https://www.tiktok.com/@{author}/video/{video_id}', author


TIKTOK_RESOLVE = r"""(() => {
    const area=v=>{
        const r=v.getBoundingClientRect();
        return Math.max(0,Math.min(innerWidth,r.right)-Math.max(0,r.left))*
               Math.max(0,Math.min(innerHeight,r.bottom)-Math.max(0,r.top));
    };
    const videos=[...document.querySelectorAll('video')];
    const playing=v=>!v.paused&&!v.ended;
    const rank=v=>playing(v)?(!v.muted&&v.volume>0?3:2):1;
    const sorted=videos.filter(v=>playing(v)||area(v)>0)
        .sort((a,b)=>rank(b)-rank(a)||area(b)-area(a));
    const active=sorted[0];
    if(!active)return {count:videos.length};
    if(sorted[1] && rank(active)===rank(sorted[1]) && area(active)===area(sorted[1]))
        return {count:videos.length,ambiguous:true};
    const direct=/^\/@[\w.]+\/video\/\d+\/?$/;
    let url=direct.test(location.pathname)?location.href:'', author='', id='', card=null;
    for(let n=active;n&&n!==document.body;n=n.parentElement){
        if(n.querySelectorAll('video').length>1)break;
        const links=[...n.querySelectorAll('a[href]')].filter(a=>['www.tiktok.com','tiktok.com'].includes(a.hostname));
        if(n.matches('a[href]')&&['www.tiktok.com','tiktok.com'].includes(n.hostname))links.push(n);
        const paths=new Set(links.filter(a=>direct.test(a.pathname)).map(a=>a.pathname.replace(/\/$/,'')));
        if(!url&&paths.size===1)url='https://www.tiktok.com'+[...paths][0];
        const users=new Set(links.filter(a=>/^\/@[\w.]+\/?$/.test(a.pathname)).map(a=>a.pathname.split('/')[1].slice(1)));
        if(!author&&users.size===1)author=[...users][0];
        for(const attr of ['data-player-item-id','data-video-id','data-item-id','data-aweme-id','data-id','id']){
            const value=n.getAttribute(attr)||'';
            const match=value.match(/^(?:(?:.*?[-_])?)(\d{17,20})$/);
            if(!id&&match)id=match[1]
        }
        card=n;
        if(n.matches('article,[data-e2e="recommend-list-item-container"]'))break;
    }
    // The feed keeps the author and the text beside the player, outside the video card.
    const column=active.closest('[data-e2e="anchoring-player-column"]');
    if(!author&&column){
        const names=new Set([...column.querySelectorAll('a[href^="/@"]')].map(a=>a.pathname)
            .filter(p=>/^\/@[\w.]+\/?$/.test(p)).map(p=>p.split('/')[1].slice(1)));
        if(names.size===1)author=[...names][0];
    }
    // TikTok finds the video by its number; the name in the address is only decoration.
    if(!url&&id)url='https://www.tiktok.com/@'+(author||'_')+'/video/'+id;
    const texts='[data-e2e="video-desc"],[data-e2e="browse-video-desc"]';
    const description=((card?.querySelector(texts)||column?.querySelector(texts))?.textContent||
        active.getAttribute('aria-label')||document.title).trim().slice(0,500);
    const result={count:videos.length,url,author,description,kind:'video',src:active.currentSrc||active.src||'',
        protected:!!active.mediaKeys,live:active.duration===Infinity,title:description||'TikTok'};
    if(!__PIN__)return result;
    window.__superBrowserTikTokCleanup?.();
    const editable = target => target instanceof Element &&
        target.closest('input,textarea,select,[contenteditable]:not([contenteditable="false"]),[role="textbox"],[role="combobox"],[role="listbox"],[role="option"],[role="dialog"],[aria-modal="true"]');
    const stop = event => {
        if (editable(event.target) || event.altKey || event.ctrlKey || event.metaKey || event.shiftKey) return;
        if (event.type === 'wheel' || ['ArrowUp','ArrowDown','PageUp','PageDown','Home','End'].includes(event.key)) {
            event.preventDefault();
            event.stopImmediatePropagation();
        }
    };
    const otherVideo = event => {
        if (active.isConnected && event.target instanceof HTMLVideoElement && event.target !== active)
            event.target.pause();
    };
    window.addEventListener('keydown', stop, true);
    window.addEventListener('wheel', stop, {capture: true, passive: false});
    window.addEventListener('play', otherVideo, true);
    window.__superBrowserTikTokCleanup = () => {
        window.removeEventListener('keydown', stop, true);
        window.removeEventListener('wheel', stop, true);
        window.removeEventListener('play', otherVideo, true);
        delete window.__superBrowserTikTokCleanup;
    };
    return result;
})()"""
TIKTOK_PIN=TIKTOK_RESOLVE.replace('__PIN__','true')
TIKTOK_DOWNLOAD=TIKTOK_RESOLVE.replace('__PIN__','false')


def resolve_tiktok(page,pin=False):
    try:
        data=script_json(page,TIKTOK_PIN if pin else TIKTOK_DOWNLOAD)
    except (RuntimeError, ValueError):
        data=None
    if not isinstance(data,dict): data={}
    identity=tiktok_video(data.get('url') or '')
    src=data.get('src') or ''
    DIAG.info('TikTok pin=%s players=%s link=%s source=%s ambiguous=%s',pin,
              data.get('count',0),bool(identity),'blob' if src.startswith('blob:') else 'direct' if web_url(src) else 'none',bool(data.get('ambiguous')))
    if 'url' not in data: return None
    if identity:
        data['url'],data['author']=identity
        if data['author']=='_': data['author']=''
    else: data['url']=''
    return data


def download_result(code, output):
    if code == 0:
        return 'A SuperDL sikeres letöltést jelzett.', False
    detail = output.decode('utf-8', 'replace').lower()
    for markers, message, transient in (
        (('ez a link egy weboldalra mutat',), 'A letöltő weboldalcímet kapott. Nem találtam közvetlenül menthető médiaforrást.', False),
        (('http error 429', 'too many requests'), 'A webhely túl sok kérést kapott. Próbáld később.', False),
        (('http error 403', 'http error 401', 'login required', 'sign in to'), 'A webhely megtagadta a hozzáférést.', False),
        (('http error 404', 'video unavailable'), 'A média nem érhető el ezen a címen.', False),
        (('getaddrinfo', 'failed to resolve'), 'A kiszolgáló nevét nem sikerült feloldani.', True),
        (('timed out', 'timeout'), 'A kapcsolat időtúllépés miatt megszakadt.', True),
        (('connection reset', 'connection aborted', 'http error 502', 'http error 503', 'http error 504'), 'Átmeneti kapcsolati hiba történt.', True),
        (('ffmpeg not found', 'ffprobe and ffmpeg not found'), 'A média átalakításához hiányzik az FFmpeg.', False),
    ):
        if any(marker in detail for marker in markers):
            return message, transient and code == 2
    return {
        2: 'Hálózati vagy elérési hiba történt.',
        3: 'A fájl nem írható. Ellenőrizd a célmappát és a szabad helyet.',
        4: 'A letöltő nem támogatja ezt a címet.',
        5: 'Csak a letöltések egy része sikerült.',
    }.get(code, 'A SuperDL nem tudta letölteni ezt a címet.'), False


def download_args(executable, folder, url, audio=False):
    return [str(executable), '--plain', '-o', str(folder),
            *(['--audio', '--audio-format', 'mp3'] if audio else []), '--', url]


DIAG = logging.getLogger('super_browser.navigation')


BROWSING_STATE = Path(os.environ.get('SUPERBROWSER_STATE')
                       or (Path.home() / '.superdl' / 'super-browser-state.json'))


SOUND_SETTING = Path.home() / '.superdl' / 'super-browser-load-sounds.json'


def make_cues():
    sounds = {}
    for name, notes, samples, volume in (
        ('start', (440,), 1900, 3200),
        ('done', (550, 690), 1700, 3200),
        ('download-start', (480, 690), 2200, 5400),
        ('download-done', (740, 930, 1170), 2300, 5400),
        ('download-error', (580, 360, 240), 2400, 5400),
    ):
        data = bytearray()
        for frequency in notes:
            for i in range(samples):
                envelope = min(i / 120, (samples - 1 - i) / 180, 1)
                sample = int(volume * envelope * math.sin(2 * math.pi * frequency * i / 16000))
                data.extend(struct.pack('<h', sample))
        buffer = io.BytesIO()
        with wave.open(buffer, 'wb') as audio:
            audio.setparams((1, 2, 16000, 0, 'NONE', 'not compressed'))
            audio.writeframes(data)
        sounds[name] = buffer.getvalue()
    return sounds

# One audio worker per process so adjacent cues cannot interrupt each other.
_cue_queue = queue.Queue()
_cue_worker = None


def _play_pending():
    sounds = make_cues()
    while True:
        name, owner = _cue_queue.get()
        try:
            winsound.PlaySound(sounds[name], winsound.SND_MEMORY | winsound.SND_NODEFAULT)
            DIAG.info('cue played: %s', name)
        except (OSError, RuntimeError):
            DIAG.exception('cue failed: %s', name)
            wx.CallAfter(_report_audio_error, owner)
        finally:
            _cue_queue.task_done()


def _report_audio_error(owner):
    if owner and not owner.closing:
        owner.SetStatusText('Nem sikerült lejátszani a hangjelzést. Ellenőrizd a hangkimenetet.')



QUIET_STYLE = """
(() => {
    const id = 'super-browser-quiet-style';
    if (document.getElementById(id)) return;
    const style = document.createElement('style');
    style.id = id;
    style.textContent = 'ins.adsbygoogle,iframe[src*="doubleclick.net/"],'
        + 'iframe[src*="googlesyndication.com/"],iframe[src*="adservice.google."]'
        + '{display:none!important}';
    (document.head || document.documentElement).append(style);
    const removeAutoplay = root => {
        if (root.matches?.('video[autoplay],audio[autoplay]')) root.removeAttribute('autoplay');
        root.querySelectorAll?.('video[autoplay],audio[autoplay]')
            .forEach(node => node.removeAttribute('autoplay'));
    };
    removeAutoplay(document);
    const observer = new MutationObserver(records => records.forEach(record => {
        if (record.type === 'attributes') removeAutoplay(record.target);
        else record.addedNodes.forEach(removeAutoplay);
    }));
    observer.observe(document.documentElement, {
        subtree: true, childList: true, attributes: true, attributeFilter: ['autoplay']
    });
})();
"""

MEDIA_STATUS = """Array.from(document.querySelectorAll('video,audio')).slice(0,20).map(node => ({
    kind: node.localName, muted: node.muted || node.volume === 0,
    paused: node.paused, ready: node.readyState, error: node.error?.code || 0
}))"""


SECRET_WORDS = {'auth', 'authorize', 'callback', 'oauth', 'oauth2', 'oidc',
                'login', 'signin', 'sso', 'token', 'reset', 'password'}
SECRET_PARAMETERS = SECRET_WORDS | {
    'otp', 'passwd', 'pwd', 'pass', 'secret', 'session', 'sessionid', 'sid', 'phpsessid',
    'jsessionid', 'ticket', 'sig', 'signature', 'hmac', 'jwt', 'apikey', 'credential', 'nonce',
    'accesstoken', 'idtoken', 'refreshtoken', 'authtoken', 'samlrequest', 'samlresponse', 'magic', 'invite'}


def secret_parameter(name):
    """True when a query parameter usually carries a sign-in secret."""
    words = re.findall(r'[a-z0-9]+', re.sub(r'([a-z])([A-Z])', r'\1 \2', str(name)).casefold())
    return ''.join(words) in SECRET_PARAMETERS | {'key', 'code'} or any(word in SECRET_PARAMETERS for word in words)


def remember_url(url):
    """An address may be stored unless it carries a sign-in or a secret."""
    if not web_url(url) or len(url) > 4000:
        return False
    parsed = urlsplit(url)
    if parsed.username is not None or parsed.password is not None:
        return False
    route, _, fragment_query = parsed.fragment.partition('?')
    if not fragment_query and '=' in route:
        route, fragment_query = '', route
    segments = re.findall(r'[a-z0-9]+', unquote(parsed.path + '/' + route).casefold())
    if any(segment in SECRET_WORDS for segment in segments):
        return False
    return not any(secret_parameter(unquote(part.partition('=')[0]))
                   for part in re.split('[&;]', parsed.query + '&' + fragment_query) if part)


MACRO_CONTROLS = r"""(() => {
    const visible = node => node.getClientRects().length && getComputedStyle(node).visibility === 'visible'
        && !node.closest('[hidden],[inert],[aria-hidden="true"]');
    const clean = text => (text || '').replace(/\s+/g,' ').trim().slice(0,200);
    const field = node => node.matches('textarea,select,input:not([type="button"]):not([type="submit"]):not([type="reset"]):not([type="image"]),[role="textbox"],[role="searchbox"],[role="combobox"]');
    const label = node => {
        const ids = (node.getAttribute('aria-labelledby') || '').trim().split(/\s+/);
        const named = ids.map(id => id && node.getRootNode().getElementById?.(id)?.textContent || '').join(' ').trim();
        const inner = node.querySelector('img[alt]:not([alt=""]),[aria-label],svg title');
        return clean(named) || clean(node.getAttribute('aria-label'))
            || clean([...(node.labels || [])].map(item => item.innerText).join(' '))
            || (field(node) ? '' : clean(node.innerText) || clean(node.value))
            || clean(node.getAttribute('title')) || clean(node.getAttribute('placeholder')) || clean(node.getAttribute('alt'))
            || clean(inner && (inner.getAttribute('alt') || inner.getAttribute('aria-label') || inner.textContent))
            || (field(node) ? clean(node.getAttribute('name')) : '');
    };
    const role = node => node.getAttribute('role') || (node.matches('a') ? 'link' : node.matches('summary') ? 'button'
        : node.matches('input[type="checkbox"]') ? 'checkbox' : node.matches('input[type="radio"]') ? 'radio'
        : node.matches('select') ? 'combobox' : field(node) ? 'textbox' : 'button');
    const usable = node => visible(node) && !node.matches(':disabled,[aria-disabled="true"],[type="hidden"]')
        && !node.parentElement?.closest('[contenteditable="true"]');
    const selector = 'button,a[href],summary,input,select,textarea,[role="button"],[role="menuitem"],[role="link"],'
        + '[role="tab"],[role="checkbox"],[role="radio"],[role="switch"],[role="option"],[role="textbox"],[role="searchbox"],[role="combobox"]';
    const nodes = [], seen = new Set();
    const visit = root => {
        if (!root || seen.has(root) || seen.size > 200) return;
        seen.add(root);
        for (const node of root.querySelectorAll('*')) {
            if (node.matches(selector)) nodes.push(node);
            if (node.shadowRoot) visit(node.shadowRoot);
            if (node.matches('iframe,frame') && visible(node)) { try { visit(node.contentDocument); } catch {} }
        }
    };
    visit(document);
    const rows = nodes.filter(usable).map(node => ({node, name: label(node), role: role(node)}))
        .filter(row => row.name).slice(0,500);
    window[__TOKEN__] = {rows, label, role, usable, field};
    return rows.map(({name, role}) => ({name, role}));
})()"""


CONTROL_ROLES = {'button': 'gomb', 'link': 'hivatkozás', 'menuitem': 'menüpont', 'tab': 'lapfül',
                 'checkbox': 'jelölőnégyzet', 'radio': 'választógomb', 'switch': 'kapcsoló', 'option': 'listaelem',
                 'textbox': 'szövegmező', 'searchbox': 'keresőmező', 'combobox': 'legördülő lista'}


def control_label(row):
    return f"{row['name']} ({CONTROL_ROLES.get(row['role'], 'vezérlő')})"


def find_macro_controls(rows, query):
    """Best matches first: whole words, then word beginnings, then any part."""
    def tokens(value):
        normalized = unicodedata.normalize('NFKD', value.casefold())
        return re.findall(r'[^\W_]+', ''.join(c for c in normalized if not unicodedata.combining(c)))
    requested = tokens(query)
    matches = []
    for index, row in enumerate(rows):
        name = tokens(row['name'])
        joined = ' '.join(name)
        score = 0
        for word in requested:
            if word in name: score += 4
            elif any(part.startswith(word) for part in name): score += 3
            elif len(word) >= 3 and word in joined: score += 2
            # an inflected query such as "belépést" still finds "belépés"
            elif len(word) >= 5 and any(len(part) >= 4 and word.startswith(part) for part in name): score += 1
        if score:
            matches.append((score, name == requested, -len(name), index))
    return [index for _, _, _, index in sorted(matches, key=lambda x: (-x[0], -x[1], -x[2], x[3]))[:40]]


def macro_origin(url):
    if not web_url(url):
        return ''
    parsed = urlsplit(url)
    if parsed.username is not None or parsed.password is not None:
        return ''
    return f'{parsed.scheme}://{parsed.netloc.lower()}'


SAVED_URL_LIMITS = {'bookmarks': 500, 'history': 200, 'session': 30}


def safe_browsing_urls(data):
    result = {}
    for key, limit in SAVED_URL_LIMITS.items():
        rows = data.get(key, [])
        if key == 'bookmarks':
            result[key] = saved_bookmarks(rows)[:limit]
            continue
        if key == 'history':
            result[key] = saved_history(rows)[:limit]
            continue
        result[key] = ([row for row in rows if isinstance(row, str) and remember_url(row)][:limit]
                       if isinstance(rows, list) else [])
    return result


def protect_logins(rows):
    if not rows: return []
    try:
        import win32crypt
        result=[]
        for row in rows:
            secret=win32crypt.CryptProtectData(row['password'].encode('utf8'),'Super Browser',None,None,None,1)
            result.append(dict(origin=row['origin'],username=row['username'],
                               dpapi=base64.b64encode(secret).decode('ascii')))
        return result
    except Exception as exc:
        raise OSError('A Windows nem tudta védeni a jelszót.') from exc


def unlock_logins(rows):
    result=[]
    locked=[]
    for row in rows if isinstance(rows,list) else []:
        if not isinstance(row,dict): continue
        if 'dpapi' not in row:
            result.append(row)
            continue
        try:
            import win32crypt
            raw=base64.b64decode(row['dpapi'],validate=True)
            result.append(dict(row,password=win32crypt.CryptUnprotectData(raw,None,None,None,1)[1].decode('utf8')))
        except Exception:
            locked.append({k:row.get(k) for k in ('origin','username','dpapi')})
    return saved_logins(result),locked


def write_browsing_state(data):
    BROWSING_STATE.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8',
                                     dir=BROWSING_STATE.parent, delete=False) as file:
        temp = Path(file.name)
        try:
            payload = {**data, **safe_browsing_urls(data)}
            payload['logins'] = protect_logins(saved_logins(data.get('logins'))) + payload.pop('_locked',[])
            payload['extensions'] = saved_extensions(data.get('extensions'))
            json.dump(payload, file, ensure_ascii=False)
            file.close()
            temp.replace(BROWSING_STATE)
        finally:
            temp.unlink(missing_ok=True)


def load_browsing_state(private=False):
    try:
        data = {} if private else json.loads(BROWSING_STATE.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict):
        data = {}
    result = {'restore': data.get('restore') is True,
              'auto_media_audio': data.get('auto_media_audio') is True,
              'download_sounds': data.get('download_sounds') is not False}
    safe_urls = safe_browsing_urls(data)
    result.update(safe_urls)
    logins,locked=unlock_logins(data.get('logins'))
    legacy=any(isinstance(r,dict) and 'password' in r for r in data['logins']) if isinstance(data.get('logins'),list) else False
    if legacy or any(key in data and data[key] != rows for key, rows in safe_urls.items()):
        try:
            write_browsing_state(dict(data,logins=logins,_locked=locked))
        except OSError:
            DIAG.warning('Could not remove restricted URLs from saved browser state')
    folders = []
    for item in data['bookmark_folders'] if isinstance(data.get('bookmark_folders'),list) else []:
        if isinstance(item, str):
            folders = remember_folder(folders, item)
    for row in result.get('bookmarks') or []:
        folders = remember_folder(folders, row.get('folder') or '')
    result['bookmark_folders'] = folders
    homepage = data.get('homepage')
    if isinstance(homepage, str) and (remember_url(homepage) or homepage in (startmod.HOME,'about:blank')):
        result['homepage'] = homepage
    preferences = data.get('download_defaults')
    if (isinstance(preferences, dict) and isinstance(preferences.get('folder'), str)
            and preferences['folder'] and isinstance(preferences.get('audio'), bool)):
        result['download_defaults'] = preferences
    macros = data.get('site_macros', {})
    result['site_macros'] = macros if isinstance(macros, dict) else {}
    result['logins'] = logins
    if locked: result['_locked']=locked
    result['extensions'] = saved_extensions(data.get('extensions'))
    for key in ('quiet_hosts', 'letters_off'):
        rows = data.get(key)
        result[key] = [row for row in rows if isinstance(row, str) and row][-200:] if isinstance(rows, list) else []
    return result


OPEN_WINDOWS = []


def private_root():
    return Path(tempfile.gettempdir()) / 'SuperBrowserPrivat'


class PrivateProfile:
    """A separate WebView folder, shared by private windows and removed after the last one."""

    def __init__(self):
        root = private_root()
        root.mkdir(parents=True, exist_ok=True)
        self.folder = root / ('SuperBrowserPrivate-' + uuid4().hex)
        self.folder.mkdir()
        # Windows refuses to delete an open file, so the lock marks a profile in use.
        self.lock = (self.folder / 'hasznalatban.lock').open('w')
        self.windows = 0

    def release(self):
        self.windows -= 1
        if self.windows > 0 or self.lock.closed:
            return
        self.lock.close()
        # Edge needs a moment to let go of its files.
        threading.Thread(target=remove_private_profile, args=(self.folder, 60)).start()


def remove_private_profile(folder, seconds=2):
    folder = Path(folder)
    if not re.fullmatch(r'SuperBrowserPrivate-[0-9a-f]{32}', folder.name) or folder.parent != private_root():
        return False
    deadline = time.monotonic() + seconds
    while True:
        try:
            (folder / 'hasznalatban.lock').unlink(missing_ok=True)
        except OSError:
            return False
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(0.5)


def remove_stale_profiles():
    """Clean up after a crash. A profile in use keeps its lock and stays."""
    try:
        folders = list(private_root().iterdir())
    except OSError:
        return
    for folder in folders:
        remove_private_profile(folder)


class GUID(ctypes.Structure):
    _fields_ = [
        ('Data1', ctypes.c_uint32),
        ('Data2', ctypes.c_uint16),
        ('Data3', ctypes.c_uint16),
        ('Data4', ctypes.c_ubyte * 8),
    ]


_OLE32 = ctypes.WinDLL('ole32')
_OLE32.CLSIDFromString.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(GUID)]
_OLE32.CLSIDFromString.restype = ctypes.c_long
_OLE32.CoTaskMemFree.argtypes = [ctypes.c_void_p]
HRESULT = ctypes.c_long
E_NOINTERFACE = ctypes.c_long(0x80004002).value
PERMISSION_LABELS = {1: 'mikrofon', 2: 'kamera', 3: 'hely'}
PERMISSION_ALLOW = 1
PERMISSION_DENY = 2
_COM_HANDLERS = []


def _guid(text):
    value = GUID()
    if _OLE32.CLSIDFromString(text, ctypes.byref(value)) != 0:
        raise ValueError(text)
    return value


IID_UNKNOWN = _guid('{00000000-0000-0000-C000-000000000046}')
IID_WEBVIEW = _guid('{76ECEACB-0462-4D94-AC83-423A6793775E}')
IID_WEBVIEW2 = _guid('{9E8F0CF8-E670-4B5E-B2BC-73E061E3184C}')
IID_PERMISSION_HANDLER = _guid('{15E1C6A3-C72A-4DF3-91D7-D097FBEC6BFD}')
IID_DEVTOOLS_DONE = _guid('{5C4889F0-5EF6-4C5A-952C-D8F1B92D0574}')
IID_DEVTOOLS_EVENT = _guid('{E2FDA4BE-5456-406C-A261-3D452138362C}')
IID_COOKIE_HANDLER = _guid('{5A4F5069-5C15-47C3-8646-F4DE1C116670}')


def _guid_bytes(pointer):
    return ctypes.string_at(pointer, ctypes.sizeof(GUID))


def _com_call(pointer, index, restype, argtypes, args):
    table = ctypes.cast(pointer, ctypes.POINTER(ctypes.c_void_p))[0]
    slot = ctypes.cast(table, ctypes.POINTER(ctypes.c_void_p))[index]
    function = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(slot)
    return function(pointer, *args)


def _release(pointer):
    if pointer:
        _com_call(pointer, 2, ctypes.c_ulong, [], [])


def _addref(pointer):
    if pointer:
        _com_call(pointer, 1, ctypes.c_ulong, [], [])


def _query(pointer, iid):
    found = ctypes.c_void_p()
    code = _com_call(pointer, 0, HRESULT, [ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)],
                     [ctypes.byref(iid), ctypes.byref(found)])
    if code != 0 or not found.value:
        return None
    return found.value


def _native_pointer(page):
    try:
        raw = page.GetNativeBackend()
    except Exception:
        return 0
    if not raw:
        return 0
    try:
        return int(raw)
    except (TypeError, ValueError):
        return 0


def _task_string(pointer):
    if not pointer:
        return ''
    text = ctypes.wstring_at(pointer)
    _OLE32.CoTaskMemFree(pointer)
    return text


IID_SETTINGS2 = _guid('{EE9A0F68-F46C-4E32-AC23-EF8CAC224D2A}')


def browser_agent(page):
    """User agent from the engine settings. A page script here could wait on itself."""
    native = _native_pointer(page)
    core = _query(native, IID_WEBVIEW) if native else None
    if not core:
        return ''
    settings, text = ctypes.c_void_p(), ctypes.c_void_p()
    extended = None
    try:
        if _com_call(core, 3, HRESULT, [ctypes.POINTER(ctypes.c_void_p)], [ctypes.byref(settings)]) != 0:
            return ''
        extended = _query(settings.value, IID_SETTINGS2)
        if not extended or _com_call(extended, 21, HRESULT, [ctypes.POINTER(ctypes.c_void_p)],
                                     [ctypes.byref(text)]) != 0:
            return ''
        return _task_string(text.value)
    finally:
        _release(extended)
        _release(settings.value)
        _release(core)


def _read_cookie(pointer, secret=False):
    def text_at(index):
        slot = ctypes.c_void_p()
        if _com_call(pointer, index, HRESULT, [ctypes.POINTER(ctypes.c_void_p)], [ctypes.byref(slot)]) != 0:
            return ''
        return _task_string(slot.value)

    row = {'name': text_at(3), 'domain': text_at(6), 'path': text_at(7)}
    if secret:
        flag = ctypes.c_int()
        code = _com_call(pointer, 14, HRESULT, [ctypes.POINTER(ctypes.c_int)], [ctypes.byref(flag)])
        # An unreadable flag counts as secure, so the cookie never leaves over plain http.
        row.update(value=text_at(4), secure=code != 0 or bool(flag.value))
    return row


def _read_cookie_list(pointer, secret=False):
    count = ctypes.c_uint()
    if not pointer or _com_call(pointer, 3, HRESULT, [ctypes.POINTER(ctypes.c_uint)], [ctypes.byref(count)]) != 0:
        return []
    rows = []
    for index in range(count.value):
        cookie = ctypes.c_void_p()
        if _com_call(pointer, 4, HRESULT, [ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)],
                     [index, ctypes.byref(cookie)]) != 0 or not cookie.value:
            continue
        try:
            row = _read_cookie(cookie.value, secret)
        finally:
            _release(cookie.value)
        if row['name']:
            rows.append(row)
    return rows


def _make_handler(iid, invoke_type, invoke):
    expected = _guid_bytes(ctypes.byref(iid))
    unknown = _guid_bytes(ctypes.byref(IID_UNKNOWN))

    def query(this, riid, out):
        try:
            identity = _guid_bytes(riid)
            if identity not in {expected, unknown}:
                ctypes.cast(out, ctypes.POINTER(ctypes.c_void_p))[0] = 0
                return E_NOINTERFACE
            ctypes.cast(out, ctypes.POINTER(ctypes.c_void_p))[0] = this
            _addref(this)
            return 0
        except Exception:
            return E_NOINTERFACE

    def add(this):
        return 1

    def release(this):
        return 1

    def call(this, *args):
        try:
            invoke(*args)
        except Exception:
            DIAG.info('webview callback failed')
        return 0

    query_fn = ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p)(query)
    add_fn = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(add)
    release_fn = ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(release)
    invoke_fn = invoke_type(call)

    class Table(ctypes.Structure):
        _fields_ = [('query', ctypes.c_void_p), ('add', ctypes.c_void_p),
                    ('release', ctypes.c_void_p), ('invoke', ctypes.c_void_p)]

    class Object(ctypes.Structure):
        _fields_ = [('table', ctypes.POINTER(Table))]

    table = Table(ctypes.cast(query_fn, ctypes.c_void_p).value,
                  ctypes.cast(add_fn, ctypes.c_void_p).value,
                  ctypes.cast(release_fn, ctypes.c_void_p).value,
                  ctypes.cast(invoke_fn, ctypes.c_void_p).value)
    obj = Object(ctypes.pointer(table))
    _COM_HANDLERS.append((query_fn, add_fn, release_fn, invoke_fn, table, obj))
    return ctypes.addressof(obj)


def permission_request_sentence(url, label):
    host = ''
    try:
        host = urlsplit(url or '').hostname or ''
    except ValueError:
        host = ''
    if host:
        return f'Engedélykérés: {host}. {label}. Elfogadod?'
    return f'Engedélykérés. {label}. Elfogadod?'


def permission_result_sentence(url, label, allowed):
    host = ''
    try:
        host = urlsplit(url or '').hostname or ''
    except ValueError:
        host = ''
    decision = 'Engedélyezve' if allowed else 'Elutasítva'
    if host:
        return f'{decision}: {host}. {label}.'
    return f'{decision}. {label}.'


def cookie_host(domain):
    return str(domain or '').lstrip('.')


def cookie_sentence(position, total, name, domain):
    return f'{int(position)}. süti, összesen {int(total)}. {name}. Gépnév: {cookie_host(domain)}.'


def cookie_deleted_sentence(name, domain):
    return f'Törölve a süti: {name}. Gépnév: {domain}.'


def cookies_cleared_sentence(count, host):
    if host:
        return f'Törölve: {int(count)} süti. Gépnév: {host}.'
    return f'Törölve: {int(count)} süti.'


class Browser(wx.Frame):
    def __init__(self, parent=None, start_url=None, private=False, shared_state=None, private_profile=None):
        title = 'Super Browser – privát' if private else 'Super Browser – próba'
        super().__init__(parent, title=title, size=(1100, 750))
        self.private = bool(private)
        self.private_profile = (private_profile or PrivateProfile()) if self.private else None
        if self.private_profile:
            self.private_profile.windows += 1
        else:
            threading.Thread(target=remove_stale_profiles, daemon=True).start()
        self.panel = wx.Panel(self)
        self.bar = wx.TextCtrl(self.panel, style=wx.TE_PROCESS_ENTER)
        self.bar.SetName('Webcím vagy keresés')
        self.tabs = wx.Simplebook(self.panel)
        self.status = self.CreateStatusBar()
        layout = wx.BoxSizer(wx.VERTICAL)
        address_row = wx.BoxSizer(wx.HORIZONTAL)
        address_row.Add(self.bar, 1, wx.EXPAND | wx.ALL, 5)
        self.tiktok_button = wx.Button(self.panel, label='TikTok-videó műveletei')
        self.tiktok_button.MoveAfterInTabOrder(self.bar)
        self.tiktok_button.Bind(wx.EVT_BUTTON, lambda event: self.tiktok_panel())
        address_row.Add(self.tiktok_button, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
        macros = wx.Button(self.panel, label='Műveletsorok')
        macros.MoveAfterInTabOrder(self.tiktok_button)
        macros.Bind(wx.EVT_BUTTON, lambda event: self.show_macros())
        address_row.Add(macros, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
        self.menu_button = wx.Button(self.panel, label='Menü')
        self.menu_button.SetName('Super Browser menü')
        self.menu_button.MoveAfterInTabOrder(self.bar)
        self.menu_button.Bind(wx.EVT_BUTTON, lambda event: self.open_command_menu())
        address_row.Insert(1, self.menu_button, 0, wx.ALIGN_CENTER_VERTICAL | wx.RIGHT, 5)
        layout.Add(address_row, 0, wx.EXPAND)
        layout.Add(self.tabs, 1, wx.EXPAND)
        self.panel.SetSizer(layout)
        try:
            self.load_sounds = json.loads(SOUND_SETTING.read_text(encoding='utf-8')) is True
        except (OSError, ValueError):
            self.load_sounds = True
        self.browsing = load_browsing_state(self.private) if shared_state is None else shared_state
        self.closed_tabs = []
        self.player_transfers = {}
        self.media_jobs = {}
        self.file_jobs = {}
        self.download_history = []
        self.last_download_folder = None
        self.find_query = ''
        self.find_index = -1
        self.closing = False
        self.capture = capturemod.Capture(self,script_json,unique_file,safe_filename,media_tool)
        self.start_config = startmod.defaults() if self.private else startmod.config()
        shortcuts = tuple((wx.MOD_ALT, ord(str(i)), f'Alt+{i}', lambda i=i: self.start_favorite(i)) for i in range(1,10)) + (
            (wx.MOD_ALT, 0x24, 'Alt+Home', self.super_start),
            (wx.MOD_CONTROL, ord('K'), 'Ctrl+K', lambda: self.super_start('search')),
            (wx.MOD_CONTROL | wx.MOD_SHIFT, ord('R'), 'Ctrl+Shift+R', self.read_page),
            (wx.MOD_CONTROL, ord('W'), 'Ctrl+W', self.close_tab),
            (wx.MOD_CONTROL, ord('Q'), 'Ctrl+Q', self.Close),
            (wx.MOD_CONTROL, ord('L'), 'Ctrl+L', self.focus_address),
            (wx.MOD_CONTROL, ord('T'), 'Ctrl+T', self.new_tab),
            (wx.MOD_CONTROL, ord('N'), 'Ctrl+N', self.open_new_window),
            (wx.MOD_CONTROL | wx.MOD_SHIFT, ord('N'), 'Ctrl+Shift+N', self.open_private_window),
            (wx.MOD_CONTROL | wx.MOD_SHIFT, ord('H'), 'Ctrl+Shift+H', self.speak_homepage),
            (wx.MOD_CONTROL, ord('F'), 'Ctrl+F', self.find_on_page),
            (wx.MOD_CONTROL, 0x09, 'Ctrl+Tab', self.select_next_tab),
            (wx.MOD_CONTROL | wx.MOD_SHIFT, 0x09, 'Ctrl+Shift+Tab', self.select_previous_tab),
            (wx.MOD_CONTROL | wx.MOD_SHIFT, ord('L'), 'Ctrl+Shift+L', self.choose_tab),
            (wx.MOD_CONTROL | wx.MOD_SHIFT, ord('T'), 'Ctrl+Shift+T', self.reopen_tab),
            (wx.MOD_CONTROL | wx.MOD_SHIFT, ord('U'), 'Ctrl+Shift+U', self.restore_media_audio),
            (wx.MOD_CONTROL | wx.MOD_SHIFT, ord('M'), 'Ctrl+Shift+M', self.page_map),
            (wx.MOD_CONTROL | wx.MOD_SHIFT, ord('K'), 'Ctrl+Shift+K', self.jump_main),
            (wx.MOD_CONTROL | wx.MOD_SHIFT, ord('J'), 'Ctrl+Shift+J', self.restore_place),
            (wx.MOD_CONTROL, ord('D'), 'Ctrl+D', self.add_bookmark),
            (wx.MOD_CONTROL, ord('S'), 'Ctrl+S', self.download_file),
            (wx.MOD_CONTROL, ord('P'), 'Ctrl+P', self.print_page),
            (wx.MOD_CONTROL, ord('J'), 'Ctrl+J', self.show_downloads),
            (0, 0x70, 'F1', self.show_help),
            (0, 0x74, 'F5', self.reload_page),
            (0, 0x75, 'F6', self.switch_focus),
            (0, 0x77, 'F8', self.tiktok_panel),
            (0, 0x78, 'F9', self.download_media),
            (wx.MOD_SHIFT, 0x78, 'Shift+F9', lambda: self.download_media(mode='original')),
            (wx.MOD_CONTROL, 0x78, 'Ctrl+F9', lambda: self.download_media(mode='mp3')),
            (wx.MOD_CONTROL | wx.MOD_SHIFT, 0x78, 'Ctrl+Shift+F9', lambda: self.download_media(mode='choose')),
            (0, 0x79, 'F10', self.open_command_menu),
            (wx.MOD_CONTROL, 0x7A, 'Ctrl+F11', self.capture.photo),
            (wx.MOD_CONTROL | wx.MOD_SHIFT, 0x7A, 'Ctrl+Shift+F11', self.capture.mark),
            (wx.MOD_CONTROL, 0x7B, 'Ctrl+F12', self.capture.toggle),
            (wx.MOD_CONTROL | wx.MOD_SHIFT, 0x7B, 'Ctrl+Shift+F12', self.capture.status),
        )
        self.hotkey_ids = [wx.NewIdRef() for _ in shortcuts]
        self.browser_hotkeys = dict(zip(map(int, self.hotkey_ids), shortcuts))
        self.active_hotkeys = set()
        self.add_commands()
        for key_id in self.browser_hotkeys:
            self.Bind(wx.EVT_HOTKEY, self.on_browser_hotkey, id=key_id)
        self.command_menu_open = False
        self.Bind(wx.EVT_ACTIVATE, self.on_activate)
        self.Bind(wx.EVT_CLOSE, self.on_close)
        self.bar.Bind(wx.EVT_TEXT_ENTER, self.open_address)
        start = start_url if web_url(start_url or '') else None
        restore = bool(shared_state is None and not self.private and self.browsing.get('restore') and self.browsing.get('session'))
        self.new_tab(home=not restore and not start)
        wx.CallAfter(self.focus_address)
        if start:
            wx.CallAfter(self.load, start)
        elif restore:
            wx.CallAfter(self.restore_session)
        if self.private:
            wx.CallAfter(self.announce_private)

    @property
    def page(self):
        return self.tabs.GetCurrentPage()

    @property
    def current_url(self):
        return self.page.current_url

    @property
    def quiet_hosts(self):
        return self.browsing['quiet_hosts']

    def say(self, sentence):
        """Show a message and speak it. A status bar alone is silent for a blind user."""
        self.SetStatusText(sentence)
        speak_overview(sentence)

    def homepage(self):
        url = self.browsing.get('homepage',startmod.HOME)
        return url if url==startmod.HOME or remember_url(url) else ''

    def speak_homepage(self):
        sentence = homepage_sentence(self.homepage())
        self.SetStatusText(sentence)
        speak_overview(sentence)

    def set_homepage(self, url):
        """Save, replace or clear the homepage, then say what it is."""
        if url and url != startmod.HOME and not remember_url(url):
            self.SetStatusText('Ez a cím nem lehet kezdőlap.')
            speak_overview('Ez a cím nem lehet kezdőlap.')
            return False
        if url:
            self.browsing['homepage'] = url
        else:
            self.browsing['homepage']='about:blank'
        self.save_browsing_state()
        self.speak_homepage()
        return True

    def use_current_as_homepage(self):
        if self.current_url != startmod.HOME and not remember_url(self.current_url):
            self.SetStatusText('Előbb nyiss meg egy elmenthető weboldalt.')
            speak_overview('Előbb nyiss meg egy elmenthető weboldalt.')
            return
        self.set_homepage(self.current_url)

    def ask_homepage(self):
        current = self.homepage() or self.current_url or ''
        with wx.TextEntryDialog(self, 'A kezdőlap webcíme. Üresen törlöd.', 'Kezdőlap', current) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            value = dialog.GetValue().strip()
            if not value:
                self.set_homepage('')
                return
            target = address(value)
            if target and (target == startmod.HOME or remember_url(target)):
                self.set_homepage(target)
            else:
                self.SetStatusText('Ez a cím nem lehet kezdőlap.')
                speak_overview('Ez a cím nem lehet kezdőlap.')

    def open_homepage(self):
        url = self.homepage()
        if not url:
            return False
        if url != startmod.HOME: self.speak_homepage()
        self.load(url)
        return True

    def new_tab(self, target=None, *, home=True):
        if self.closing:
            return
        page = self.create_view()
        self.attach_tab(page)
        if target:
            self.load(target)
        elif home:
            self.open_homepage()

    def create_view(self):
        if not self.private_profile:
            return web.WebView.New(self.tabs, backend=web.WebViewBackendEdge)
        # Edge reads the profile folder once, while the view is being created.
        name = 'WEBVIEW2_USER_DATA_FOLDER'
        previous = os.environ.get(name)
        os.environ[name] = str(self.private_profile.folder)
        try:
            return web.WebView.New(self.tabs, backend=web.WebViewBackendEdge)
        finally:
            if previous is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = previous

    def open_new_window(self):
        self.show_window(Browser(private=self.private, shared_state=self.browsing,
                                 private_profile=self.private_profile))

    def show_window(self, frame):
        OPEN_WINDOWS.append(frame)
        frame.Bind(wx.EVT_CLOSE, lambda event, owner=frame: self._forget_window(owner, event))
        frame.Show()

    def announce_private(self):
        sentence = private_sentence()
        self.SetStatusText(sentence)
        speak_overview(sentence)

    def block_private_profile(self, kind):
        sentence = private_block_sentence(kind)
        self.SetStatusText(sentence)
        speak_overview(sentence)

    def open_private_window(self):
        """Open a private window that does not write into the regular profile."""
        if self.private:
            self.open_new_window()
            return
        try:
            self.show_window(Browser(private=True))
        except OSError as exc:
            wx.MessageBox(f'A privát ablak nem nyitható meg. {exc}', 'Privát ablak', parent=self)

    @staticmethod
    def _forget_window(owner, event):
        if owner in OPEN_WINDOWS:
            OPEN_WINDOWS.remove(owner)
        event.Skip()

    def attach_tab(self, page, opener=None):
        page.opener = opener
        page.tiktok_pin = None
        page.SetName('Weboldal')
        page.current_url = ''
        page.focus_url = None
        page.tab_title = 'Új lap'
        page.draft_address = ''
        page.load_status = ''
        page.sound_target = None
        page.sound_loaded = False
        page.sound_navigated = False
        page.certificate_url = ''
        page.certificate_detail = ''
        page.leave_url = ''
        page.AddScriptMessageHandler('superBrowser')
        page.AddUserScript(QUICK_NAV)
        page.Bind(web.EVT_WEBVIEW_SCRIPT_MESSAGE_RECEIVED,
                  lambda evt, owner=page: self.on_quick_nav(evt, owner))
        for event, handler in (
            (web.EVT_WEBVIEW_NAVIGATING, self.navigating),
            (web.EVT_WEBVIEW_NAVIGATED, self.navigated),
            (web.EVT_WEBVIEW_LOADED, self.loaded),
            (web.EVT_WEBVIEW_ERROR, self.failed),
            (web.EVT_WEBVIEW_NEWWINDOW, self.new_window),
            (web.EVT_WEBVIEW_TITLE_CHANGED, self.title_changed),
            (web.EVT_WEBVIEW_SCRIPT_RESULT, self.overview_result),
        ):
            page.Bind(event, lambda evt, run=handler, owner=page: run(evt, owner))
        # Core builds with wxWidgets 3.2 lack these optional WebView events.
        for name, handler in (
            ('wxEVT_WEBVIEW_CREATED', self.webview_created),
            ('wxEVT_WEBVIEW_NEWWINDOW_FEATURES', self.popup_ready),
            ('wxEVT_WEBVIEW_WINDOW_CLOSE_REQUESTED', self.popup_close),
        ):
            event_type = getattr(web, name, None)
            if event_type is not None:
                page.Bind(wx.PyEventBinder(event_type),
                          lambda evt, run=handler, owner=page: run(evt, owner))
        wx.CallAfter(self.install_permission_handler, page)
        wx.CallAfter(self.install_ad_filter, page)
        self.tabs.AddPage(page, 'Új lap')
        self.select_tab(self.tabs.GetPageCount() - 1)

    def open_command_menu(self):
        if self.closing or self.command_menu_open or not self.IsActive():
            return
        previous = wx.Window.FindFocus()
        cancel = ctypes.windll.user32.SendMessageW
        cancel.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
        cancel.restype = ctypes.c_ssize_t
        cancel(self.GetHandle(), 0x001F, 0, 0)  # WM_CANCELMODE
        bar = self.GetMenuBar()
        groups = [(bar.GetMenuLabelText(i), [
            item for item in bar.GetMenu(i).GetMenuItems()
            if item.IsEnabled() and not item.IsSeparator() and item.GetId() != self.menu_opener_id
        ]) for i in range(bar.GetMenuCount())]
        self.command_menu_open = True
        selected = None
        index = 0
        with wx.Dialog(self, title='Super Browser menüsor') as dialog:
            layout = wx.BoxSizer(wx.VERTICAL)
            horizontal = wx.BoxSizer(wx.HORIZONTAL)
            tabs = []
            for name, _ in groups:
                button = wx.Button(dialog, label=name)
                tabs.append(button)
                horizontal.Add(button, 0, wx.ALL, 2)
            layout.Add(horizontal, 0, wx.ALL, 6)
            items = wx.ListBox(dialog, size=(550, 280))
            layout.Add(items, 1, wx.EXPAND | wx.ALL, 8)
            items.Hide()
            layout.Add(wx.Button(dialog, wx.ID_CANCEL, 'Bezárás'), 0, wx.ALIGN_RIGHT | wx.ALL, 8)
            dialog.SetSizerAndFit(layout)

            def open_group(number):
                nonlocal index
                index = number
                name, entries = groups[index]
                items.SetName(f'{name} menü')
                items.Set([item.GetItemLabelText() +
                           ((' (be)' if item.IsChecked() else ' (ki)') if item.IsCheckable() else '')
                           for item in entries])
                items.Show()
                dialog.Fit()
                if entries:
                    items.SetSelection(0)
                items.SetFocus()

            def choose(event=None):
                nonlocal selected
                row = items.GetSelection()
                if row != wx.NOT_FOUND:
                    selected = groups[index][1][row]
                    dialog.EndModal(wx.ID_OK)

            def keys(event):
                nonlocal index
                code = event.GetKeyCode()
                focus = wx.Window.FindFocus()
                if code == wx.WXK_ESCAPE:
                    dialog.EndModal(wx.ID_CANCEL)
                elif code in (wx.WXK_LEFT, wx.WXK_RIGHT) and (focus in tabs or focus is items):
                    current = tabs.index(focus) if focus in tabs else index
                    index = (current + (1 if code == wx.WXK_RIGHT else -1)) % len(tabs)
                    if focus is items:
                        open_group(index)
                    else:
                        tabs[index].SetFocus()
                elif focus in tabs and code in (wx.WXK_DOWN, wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
                    open_group(tabs.index(focus))
                elif focus is items and code in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER):
                    choose()
                else:
                    event.Skip()

            for number, button in enumerate(tabs):
                button.Bind(wx.EVT_BUTTON, lambda event, n=number: open_group(n))
            items.Bind(wx.EVT_LISTBOX_DCLICK, choose)
            dialog.Bind(wx.EVT_CHAR_HOOK, keys)
            tabs[0].SetFocus()
            dialog.ShowModal()
        self.command_menu_open = False
        if previous and not self.closing:
            previous.SetFocus()
        if selected is not None and not self.closing:
            event = wx.CommandEvent(wx.EVT_MENU.typeId, selected.GetId())
            if selected.IsCheckable():
                selected.Check(not selected.IsChecked())
                event.SetInt(int(selected.IsChecked()))
            wx.CallAfter(self.ProcessWindowEvent, event)

    def select_tab(self, index, *, save_address=True):
        if self.capture.movie and self.tabs.GetPage(index) is not self.capture.movie.page:
            self.capture.movie.stop('Lapváltás miatt leállt.')
        if save_address and self.page is not None:
            self.page.draft_address = self.bar.GetValue()
        self.tabs.ChangeSelection(index)
        self.bar.ChangeValue(self.page.draft_address)
        self.update_tab_status()
        if self.current_url and self.page.draft_address == self.current_url:
            page = self.page
            page.SetFocus()
            wx.CallAfter(self.restore_place, page, True, True)
        else:
            self.focus_address()

    def select_next_tab(self):
        self.cycle_tab(1)

    def select_previous_tab(self):
        self.cycle_tab(-1)

    def cycle_tab(self, offset):
        count = self.tabs.GetPageCount()
        index = (self.tabs.GetSelection() + offset) % count
        self.select_tab(index)
        speak_overview(f'{index + 1}. lap, összesen {count}. {self.page.tab_title}')

    def close_tab(self):
        if self.capture.movie:
            self.capture.movie.stop('A rögzített lap bezárult.')
        if self.page.opener is None and remember_url(self.current_url):
            self.closed_tabs.append(self.current_url)
            del self.closed_tabs[:-30]
        DIAG.info("tab close; open tabs=%d", self.tabs.GetPageCount())
        index = self.tabs.GetSelection()
        if self.tabs.GetPageCount() == 1:
            self.new_tab()
        self._drop_ad_core(self.tabs.GetPage(index))
        self.tabs.DeletePage(index)
        self.select_tab(min(index, self.tabs.GetPageCount() - 1), save_address=False)

    def choose_tab(self):
        labels = [self.tabs.GetPage(i).tab_title for i in range(self.tabs.GetPageCount())]
        previous = wx.Window.FindFocus()
        with wx.SingleChoiceDialog(self, 'Válassz lapot a nyílbillentyűkkel.',
                                   'Megnyitott lapok', labels) as dialog:
            dialog.SetSelection(self.tabs.GetSelection())
            if dialog.ShowModal() == wx.ID_OK:
                self.select_tab(dialog.GetSelection())
                return
        if previous is not None:
            previous.SetFocus()

    def update_tab_status(self):
        self.sync_quiet_menu()
        suffix = ' – Super Browser – privát' if self.private else ' – Super Browser – próba'
        self.SetTitle(self.page.tab_title + suffix)
        self.SetStatusText('{}. lap, összesen {}. {}'.format(
            self.tabs.GetSelection() + 1, self.tabs.GetPageCount(), self.page.load_status))

    def title_changed(self, event, page):
        page.tab_title = event.GetString().strip() or page.current_url or 'Új lap'
        if not self.private and page.opener is None and remember_url(page.current_url or ''):
            updated = rename_visit(self.browsing.get('history'), page.current_url, page.tab_title)
            if updated != self.browsing.get('history'):
                self.browsing['history'] = updated
                self.save_browsing_state()
        if page is self.page:
            self.update_tab_status()
        event.Skip()

    def on_activate(self, event):
        if event.GetActive():
            for key_id, (modifiers, key, label, _) in self.browser_hotkeys.items():
                if key_id not in self.active_hotkeys:
                    if self.RegisterHotKey(key_id, modifiers, key):
                        self.active_hotkeys.add(key_id)
                    else:
                        DIAG.info('hotkey registration unavailable: %s', label)
        else:
            self.release_browser_hotkeys()
        event.Skip()

    def release_browser_hotkeys(self):
        for key_id in self.active_hotkeys:
            self.UnregisterHotKey(key_id)
        self.active_hotkeys.clear()

    def on_browser_hotkey(self, event):
        command = self.browser_hotkeys.get(event.GetId())
        if self.IsActive() and command:
            DIAG.info('hotkey pressed: %s', command[2])
            command[3]()

    def on_close(self, event):
        self.closing=True
        if self.capture.movie:
            self.capture.movie.stop()
        for _,_,stop in list(self.player_transfers.values()): stop('closed')
        DIAG.info('browser window close')
        self.browsing['session'] = [
            page.current_url for page in (self.tabs.GetPage(i) for i in range(self.tabs.GetPageCount()))
            if page.opener is None and remember_url(page.current_url)
        ][:30] if self.browsing['restore'] else []
        self.save_browsing_state()
        self.closing = True
        self.release_browser_hotkeys()
        for index in range(self.tabs.GetPageCount()):
            self._drop_ad_core(self.tabs.GetPage(index))
        if self.private_profile:
            profile, self.private_profile = self.private_profile, None
            wx.CallAfter(profile.release)
        event.Skip()

    def add_commands(self):
        bar = wx.MenuBar()
        groups = (
            ('&Fájl', (
                ('Új lap\tCtrl+T', self.new_tab),
                ('Új ablak\tCtrl+N', self.open_new_window),
                ('Privát ablak\tCtrl+Shift+N', self.open_private_window),
                ('Lap bezárása\tCtrl+W', self.close_tab),
                ('Böngésző bezárása\tCtrl+Q', self.Close),
                ('Fájl letöltése\tCtrl+S', self.download_file),
                ('Oldal nyomtatása\tCtrl+P', self.print_page),
                ('Bezárt lap visszanyitása\tCtrl+Shift+T', self.reopen_tab),
            )),
            ('&Szerkesztés', (
                ('Oldal keresése\tCtrl+F', self.find_on_page),
                ('Következő találat', lambda: self.step_find(1)),
                ('Előző találat', lambda: self.step_find(-1)),
                ('Oldal címének másolása\tCtrl+Shift+C', self.copy_url),
            )),
            ('&Nézet', (
                ('Super Start\tAlt+Home', self.super_start),
                ('Keresés a Super Starton\tCtrl+K', lambda: self.super_start('search')),
                ('Super Start személyre szabása és keresők…', lambda: self.super_start('settings')),
                ('Menüsor megnyitása\tF10', self.open_command_menu),
                ('Címsor\tCtrl+L', self.focus_address),
                ('Váltás a címsor és a weboldal között\tF6', self.switch_focus),
                ('Ugrás a fő tartalomra\tCtrl+Shift+K', self.jump_main),
                ('Vissza az olvasási helyre\tCtrl+Shift+J', self.restore_place),
                ('Újratöltés\tF5', self.reload_page),
                ('Oldalbetöltés leállítása', self.stop_loading),
                ('Nagyítás növelése', lambda: self.change_zoom(10)),
                ('Nagyítás csökkentése', lambda: self.change_zoom(-10)),
                ('Nagyítás visszaállítása (100%)', self.change_zoom),
            )),
            ('&Előzmények', (
                ('Előzmények…', self.show_history),
                ('Előzmények törlése…', self.clear_history),
                ('Vissza\tAlt+Left', self.go_back),
                ('Előre\tAlt+Right', lambda: self.history(self.page.CanGoForward, self.page.GoForward)),
            )),
            ('&Könyvjelzők', (
                ('Könyvjelző hozzáadása\tCtrl+D', self.add_bookmark),
                ('Új mappa…', self.add_bookmark_folder),
                ('Könyvjelzők importálása…', self.import_bookmarks),
                ('Könyvjelzők…', lambda: self.open_saved('bookmarks', 'Könyvjelzők')),
            )),
            ('&Lapok', (
                ('Következő lap\tCtrl+Tab', self.select_next_tab),
                ('Előző lap\tCtrl+Shift+Tab', self.select_previous_tab),
                ('Megnyitott lapok\tCtrl+Shift+L', self.choose_tab),
            )),
            ('&Eszközök', (
                ('Weboldal mentése képként…\tCtrl+F11', self.capture.photo),
                ('Weboldal videófelvételének indítása vagy leállítása\tCtrl+F12', self.capture.toggle),
                ('Itt akadtam el – megjegyzés a videón…\tCtrl+Shift+F11', self.capture.mark),
                ('Felvétel állapota és legutóbbi mentés\tCtrl+Shift+F12', self.capture.status),
                ('Képek és videók mappájának megnyitása', self.capture.open_folder),
                ('Letöltések…\tCtrl+J', self.show_downloads),
                ('Sütik…', self.show_cookies),
                ('Belépések…', self.show_logins),
                ('Hirdetésszűrés', self.speak_ad_filter),
                ('Oldaltérkép\tCtrl+Shift+M', self.page_map),
                ('Oldal kivonata és keresés…', self.article_sources),
                ('Tiszta olvasónézet\tCtrl+Shift+R', self.read_page),
                ('Segíts az oldalon…', self.assist_on_page),
                ('Műveletsorok…', self.show_macros),
                ('TikTok: maradj ennél a videónál…\tF8', self.tiktok_panel),
                ('TikTok: előző videó', lambda: self.step_tiktok_video(False)),
                ('TikTok: következő videó', lambda: self.step_tiktok_video(True)),
                ('TikTok: videórögzítés kikapcsolása', self.clear_tiktok_pin),
                ('Médiahang visszakapcsolása\tCtrl+Shift+U', self.restore_media_audio),
                ('Média állapota és megszólaltatása…', self.media_status),
                ('Média letöltése a SuperDL-lel\tF9', self.download_media),
                ('Eredeti videó vagy médiafájl letöltése csak most\tShift+F9', lambda: self.download_media(mode='original')),
                ('Letöltés MP3-ként csak most\tCtrl+F9', lambda: self.download_media(mode='mp3')),
                ('Formátum és mappa választása csak most…\tCtrl+Shift+F9', lambda: self.download_media(mode='choose')),
            )),
        )
        for name, commands in groups:
            menu = wx.Menu()
            for label, action in commands:
                item = menu.Append(wx.ID_ANY, label)
                if action == self.open_command_menu:
                    self.menu_opener_id = item.GetId()
                self.Bind(wx.EVT_MENU, lambda event, run=action: run(), item)
            bar.Append(menu, name)
        settings = wx.Menu()
        item = settings.AppendCheckItem(wx.ID_ANY, '&Betöltési hangjelzések')
        item.Check(self.load_sounds)
        self.Bind(wx.EVT_MENU, self.toggle_load_sounds, item)
        auto_audio = settings.AppendCheckItem(wx.ID_ANY, 'Videók automatikus megszólaltatása')
        auto_audio.Check(self.browsing['auto_media_audio'])
        self.Bind(wx.EVT_MENU, self.toggle_auto_audio, auto_audio)
        download_sounds = settings.AppendCheckItem(wx.ID_ANY, 'Letöltési &hangjelzések')
        download_sounds.Check(self.browsing['download_sounds'])
        self.Bind(wx.EVT_MENU, self.toggle_download_sounds, download_sounds)
        trial = settings.Append(wx.ID_ANY, 'Hangpróba – mind az öt jelzés')
        self.Bind(wx.EVT_MENU, self.test_cues, trial)
        self.quiet_item = settings.AppendCheckItem(wx.ID_ANY, '&Csendes mód ezen a webhelyen')
        self.Bind(wx.EVT_MENU, self.toggle_quiet_site, self.quiet_item)
        self.letters_item = settings.AppendCheckItem(wx.ID_ANY, 'B&etűs gyorsugrás ezen a webhelyen')
        self.Bind(wx.EVT_MENU, self.toggle_letters, self.letters_item)
        restore = settings.AppendCheckItem(wx.ID_ANY, 'Lapok visszaállítása a következő indításkor')
        restore.Check(self.browsing['restore'])
        self.Bind(wx.EVT_MENU, self.toggle_restore, restore)
        personalize = settings.Append(wx.ID_ANY, 'Super Start és keresőmotorok…')
        self.Bind(wx.EVT_MENU, lambda event: self.super_start('settings'), personalize)
        set_start = settings.Append(wx.ID_ANY, 'Super Start legyen a kezdőlap')
        self.Bind(wx.EVT_MENU, lambda event: self.set_homepage(startmod.HOME), set_start)
        choose_home = settings.Append(wx.ID_ANY, 'Kezdőlap megadása…')
        self.Bind(wx.EVT_MENU, lambda event: self.ask_homepage(), choose_home)
        current_home = settings.Append(wx.ID_ANY, 'Ez az oldal legyen a kezdőlap')
        self.Bind(wx.EVT_MENU, lambda event: self.use_current_as_homepage(), current_home)
        clear_home = settings.Append(wx.ID_ANY, 'Kezdőlap törlése')
        self.Bind(wx.EVT_MENU, lambda event: self.set_homepage(''), clear_home)
        say_home = settings.Append(wx.ID_ANY, 'Kezdőlap bemondása\tCtrl+Shift+H')
        self.Bind(wx.EVT_MENU, lambda event: self.speak_homepage(), say_home)
        change_downloads = settings.Append(wx.ID_ANY, 'Mentett letöltési beállítás törlése')
        self.Bind(wx.EVT_MENU, self.reset_download_defaults, change_downloads)
        bar.Append(settings, '&Beállítások')
        help_menu = wx.Menu()
        item = help_menu.Append(wx.ID_ANY, 'Super Browser használata\tF1')
        self.Bind(wx.EVT_MENU, lambda event: self.show_help(), item)
        privacy = help_menu.Append(wx.ID_ANY, '&Adatvédelem és biztonság…')
        self.Bind(wx.EVT_MENU, lambda event: self.show_privacy(), privacy)
        bar.Append(help_menu, '&Súgó')
        self.SetMenuBar(bar)

    def toggle_load_sounds(self, event):
        self.load_sounds = event.IsChecked()
        if self.private: return
        try:
            SOUND_SETTING.parent.mkdir(parents=True, exist_ok=True)
            SOUND_SETTING.write_text(json.dumps(self.load_sounds), encoding='utf-8')
        except OSError:
            self.say('A hangbeállítás most érvényes, de nem sikerült elmenteni.')

    def play_load_cue(self, name):
        if self.load_sounds:
            self.play_cue(name)

    def toggle_download_sounds(self, event):
        self.browsing['download_sounds'] = event.IsChecked()
        self.save_browsing_state()

    def play_download_cue(self, name):
        if self.browsing['download_sounds']:
            self.play_cue(name)

    def play_cue(self, name):
        global _cue_worker
        if name in ('start', 'done') and _cue_queue.qsize() >= 2:
            return
        if _cue_worker is None or not _cue_worker.is_alive():
            _cue_worker = threading.Thread(target=_play_pending, daemon=True)
            _cue_worker.start()
        _cue_queue.put((name, self))

    def test_cues(self, event):
        for name in ('start', 'done', 'download-start', 'download-done', 'download-error'):
            self.play_cue(name)

    def finish_load_cue(self, page, url):
        if page.sound_target != url or not (page.sound_loaded and page.sound_navigated):
            return
        page.sound_target = None
        if page is self.page and self.IsActive():
            self.play_load_cue('done')

    def save_browsing_state(self):
        if self.private:
            return
        try:
            write_browsing_state(self.browsing)
            return True
        except OSError:
            self.say('A böngészési adatok mentése nem sikerült.')

    def restore_session(self):
        if self.closing or self.current_url or self.bar.GetValue():
            return
        urls = self.browsing['session']
        self.load(urls[0])
        for url in urls[1:]:
            self.new_tab(url)
        self.select_tab(0)

    def toggle_restore(self, event):
        self.browsing['restore'] = event.IsChecked()
        if not self.browsing['restore']:
            self.browsing['session'] = []
        self.save_browsing_state()

    def reopen_tab(self):
        if self.closed_tabs:
            self.new_tab(self.closed_tabs.pop())
        else:
            wx.MessageBox('Ebben a munkamenetben még nincs bezárt lap.', 'Bezárt lapok', parent=self)

    def proposed_bookmark_name(self):
        title = bookmark_name(getattr(self.page, 'tab_title', ''))
        if title and title not in {'Új lap', self.current_url}:
            return title
        return bookmark_from_url(self.current_url)

    def store_bookmark(self, name, url, folder=''):
        if self.private:
            self.block_private_profile('könyvjelző')
            return
        folder = bookmark_name(folder)
        rows = [row for row in saved_bookmarks(self.browsing.get('bookmarks')) if row['url'] != url]
        rows.insert(0, {'name': name, 'url': url, 'folder': folder})
        self.browsing['bookmarks'] = rows[:500]
        self.browsing['bookmark_folders'] = remember_folder(self.browsing.get('bookmark_folders'), folder)
        self.save_browsing_state()
        sentence = bookmark_sentence(name, folder)
        self.SetStatusText(sentence)
        speak_overview(sentence)

    def add_bookmark_folder(self):
        if self.private:
            self.block_private_profile('mappa')
            return
        with wx.TextEntryDialog(self, 'Az új mappa neve.', 'Könyvjelzőmappa', '') as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            name = bookmark_name(dialog.GetValue())
        self.create_bookmark_folder(name)

    def create_bookmark_folder(self, name):
        if self.private:
            self.block_private_profile('mappa')
            return False
        name = bookmark_name(name)
        if not name:
            self.SetStatusText('Adj meg egy mappanevet.')
            speak_overview('Adj meg egy mappanevet.')
            return False
        folders = self.browsing.get('bookmark_folders') or []
        if name.casefold() in {item.casefold() for item in folders}:
            sentence = f'A mappa már megvan: {name}.'
            self.SetStatusText(sentence)
            speak_overview(sentence)
            return False
        self.browsing['bookmark_folders'] = remember_folder(folders, name)
        self.save_browsing_state()
        sentence = f'Mappa: {name}.'
        self.SetStatusText(sentence)
        speak_overview(sentence)
        return True

    def add_bookmark(self):
        if self.private:
            self.block_private_profile('könyvjelző')
            return
        url = self.current_url
        if not remember_url(url) or self.page.opener is not None:
            self.say('Ez a cím belépési vagy titkos adatot tartalmazhat, ezért nem menthető könyvjelzőként.')
            return
        with wx.TextEntryDialog(self, 'A könyvjelző neve.', 'Könyvjelző', self.proposed_bookmark_name()) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            name = bookmark_name(dialog.GetValue())
        if not name:
            self.SetStatusText('Adj meg egy nevet a könyvjelzőnek.')
            speak_overview('Adj meg egy nevet a könyvjelzőnek.')
            return
        folder = ''
        with wx.TextEntryDialog(self, 'Mappa neve. Üresen a könyvjelző mappa nélkül marad.',
                                'Könyvjelzőmappa', '') as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                folder = bookmark_name(dialog.GetValue())
        self.store_bookmark(name, url, folder)

    def import_bookmarks(self):
        if self.private:
            self.block_private_profile('import')
            return
        wildcard = 'Könyvjelzők (*.html;*.htm;*.json)|*.html;*.htm;*.json|Minden fájl (*.*)|*.*'
        with wx.FileDialog(self, 'Könyvjelzők importálása', wildcard=wildcard,
                           style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            self.import_bookmark_file(dialog.GetPath())

    def import_bookmark_file(self, path):
        try:
            text = Path(path).read_text(encoding='utf-8-sig')
        except OSError:
            self.SetStatusText('A könyvjelzőfájl nem olvasható.')
            speak_overview('A könyvjelzőfájl nem olvasható.')
            return
        self.import_bookmark_text(text)

    def import_bookmark_text(self, text):
        rows, folders, added = merge_imported_bookmarks(
            self.browsing.get('bookmarks'), self.browsing.get('bookmark_folders'), text)
        self.browsing['bookmarks'] = rows
        self.browsing['bookmark_folders'] = folders
        self.save_browsing_state()
        sentence = import_sentence(added)
        self.SetStatusText(sentence)
        speak_overview(sentence)

    def open_saved(self, key, title):
        if key == 'history':
            self.show_history()
            return
        rows = self.browsing[key]
        if not rows:
            wx.MessageBox('A lista üres.', title, parent=self)
            return
        if key == 'bookmarks':
            labels = [bookmark_list_label(row) for row in rows]
            with wx.SingleChoiceDialog(self, 'Válassz könyvjelzőt a neve alapján.', title, labels) as dialog:
                if dialog.ShowModal() == wx.ID_OK:
                    chosen = rows[dialog.GetSelection()]
                    sentence = bookmark_sentence(chosen['name'], chosen.get('folder') or '')
                    self.SetStatusText(sentence)
                    speak_overview(sentence)
                    self.new_tab(chosen['url'])
            return
        with wx.SingleChoiceDialog(self, 'Válassz oldalt.', title, rows) as dialog:
            if dialog.ShowModal() == wx.ID_OK:
                self.new_tab(rows[dialog.GetSelection()])

    def show_history(self):
        rows = saved_history(self.browsing.get('history'))
        if not rows:
            wx.MessageBox('A lista üres.', 'Előzmények', parent=self)
            return
        with wx.Dialog(self, title='Előzmények', size=(640, 480),
                       style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER) as dialog:
            layout = wx.BoxSizer(wx.VERTICAL)
            layout.Add(wx.StaticText(dialog, label='&Keresés az előzményekben:'), 0, wx.ALL, 8)
            query = wx.TextCtrl(dialog)
            query.SetName('Keresés az előzményekben')
            layout.Add(query, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
            count = wx.StaticText(dialog)
            layout.Add(count, 0, wx.ALL, 8)
            items = wx.ListBox(dialog)
            items.SetName('Előzmények találatai')
            layout.Add(items, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
            buttons = dialog.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL)
            open_button = dialog.FindWindowById(wx.ID_OK)
            open_button.SetLabel('&Megnyitás')
            layout.Add(buttons, 0, wx.EXPAND | wx.ALL, 8)
            visible = []

            def announce(index):
                if not visible or index < 0 or index >= len(visible):
                    sentence = 'Nincs találat.'
                else:
                    sentence = history_sentence(index + 1, len(visible), history_label(visible[index]))
                count.SetLabel(sentence)
                self.SetStatusText(sentence)
                speak_overview(sentence)

            def refill(event=None):
                visible[:] = history_hits(rows, query.GetValue())
                items.Set([history_label(row) for row in visible])
                open_button.Enable(bool(visible))
                if visible:
                    items.SetSelection(0)
                    announce(0)
                else:
                    announce(-1)

            def chosen(event):
                selection = items.GetSelection()
                if selection != wx.NOT_FOUND:
                    announce(selection)

            def accept(event):
                if items.GetSelection() != wx.NOT_FOUND:
                    dialog.EndModal(wx.ID_OK)

            query.Bind(wx.EVT_TEXT, refill)
            items.Bind(wx.EVT_LISTBOX, chosen)
            items.Bind(wx.EVT_LISTBOX_DCLICK, accept)
            dialog.SetSizer(layout)
            refill()
            query.SetFocus()
            if dialog.ShowModal() == wx.ID_OK and items.GetSelection() != wx.NOT_FOUND:
                row = visible[items.GetSelection()]
                sentence = history_sentence(items.GetSelection() + 1, len(visible), history_label(row))
                self.SetStatusText(sentence)
                speak_overview(sentence)
                self.new_tab(row['url'])

    def clear_history(self):
        if wx.MessageBox('Törlöd a Super Browser helyi előzménylistáját?', 'Előzmények',
                         wx.YES_NO | wx.NO_DEFAULT, self) == wx.YES:
            self.browsing['history'].clear()
            self.save_browsing_state()

    def _select_find(self, query, index, focus):
        if script_json(self.page, 'typeof window.__superBrowserSelectFind === "function"') is not True:
            self.page.RunScript(QUICK_NAV)
        return script_json(
            self.page,
            'window.__superBrowserSelectFind(%s, %d, %s)' % (json.dumps(query), int(index), 'true' if focus else 'false'),
        )

    def step_find(self, delta, query=None, focus=True, announce=True):
        if not self.current_url:
            return 'Előbb nyiss meg egy weboldalt.'
        text = (self.find_query if query is None else query).strip()
        if not text:
            sentence = 'Nincs keresés.'
        else:
            if text != self.find_query:
                self.find_query = text
                self.find_index = -1
            probe = self._select_find(text, -1, False)
            total = int(probe.get('total') or 0) if isinstance(probe, dict) else 0
            if total <= 0:
                self.find_index = -1
                sentence = 'Nincs találat.'
            else:
                target = 0 if self.find_index < 0 and delta > 0 else self.find_index + delta
                if self.find_index < 0 and delta < 0:
                    sentence = 'Nincs előző találat.'
                elif target < 0:
                    sentence = 'Nincs előző találat.'
                elif target >= total:
                    sentence = 'Nincs további találat.'
                else:
                    chosen = self._select_find(text, target, focus)
                    if not isinstance(chosen, dict) or chosen.get('position') != target + 1:
                        sentence = 'Nincs találat.'
                    else:
                        self.find_index = target
                        sentence = find_sentence(target + 1, total)
        if announce:
            self.SetStatusText(sentence)
            speak_overview(sentence)
        return sentence

    def find_on_page(self):
        if not self.current_url:
            self.say('Előbb nyiss meg egy weboldalt.')
            return
        with wx.Dialog(self, title='Keresés az oldalon') as dialog:
            layout = wx.BoxSizer(wx.VERTICAL)
            layout.Add(wx.StaticText(dialog, label='&Keresett szöveg:'), 0, wx.ALL, 8)
            query = wx.TextCtrl(dialog, value=self.find_query, style=wx.TE_PROCESS_ENTER)
            query.SetName('Keresett szöveg')
            layout.Add(query, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
            result = wx.TextCtrl(dialog, style=wx.TE_READONLY)
            result.SetName('Találat')
            layout.Add(result, 0, wx.EXPAND | wx.ALL, 8)
            buttons = wx.BoxSizer(wx.HORIZONTAL)
            nxt = wx.Button(dialog, label='&Következő')
            prev = wx.Button(dialog, label='&Előző')
            close = wx.Button(dialog, wx.ID_CANCEL, '&Bezárás')
            for button in (nxt, prev, close):
                buttons.Add(button, 0, wx.ALL, 5)
            layout.Add(buttons, 0, wx.ALL, 3)
            dialog.SetSizer(layout)
            dialog.Fit()

            def show(sentence):
                result.ChangeValue(sentence)
                result.SetInsertionPoint(0)

            def go(delta):
                show(self.step_find(delta, query.GetValue(), focus=False))

            query.Bind(wx.EVT_TEXT_ENTER, lambda event: go(1))
            nxt.Bind(wx.EVT_BUTTON, lambda event: go(1))
            prev.Bind(wx.EVT_BUTTON, lambda event: go(-1))
            nxt.SetDefault()
            query.SetFocus()
            dialog.ShowModal()

    def sync_quiet_menu(self):
        host = urlsplit(self.current_url).hostname
        self.quiet_item.Enable(bool(host))
        self.quiet_item.Check(host in self.quiet_hosts)
        self.letters_item.Enable(bool(host))
        self.letters_item.Check(host not in self.browsing['letters_off'])

    def toggle_letters(self, event):
        """Give H, K, F, D, G and T back to a site with shortcuts of its own."""
        host = urlsplit(self.current_url).hostname
        if not host:
            return
        rows = self.browsing['letters_off']
        if event.IsChecked() and host in rows:
            rows.remove(host)
        elif not event.IsChecked() and host not in rows:
            rows.append(host)
            del rows[:-200]
        self.save_browsing_state()
        self.configure_letters(self.page)
        self.say('Betűs gyorsugrás bekapcsolva ezen a webhelyen.' if event.IsChecked()
                 else 'Betűs gyorsugrás kikapcsolva. A betűk a webhelyé.')

    def configure_letters(self, page):
        host = urlsplit(page.current_url or '').hostname
        page.RunScriptAsync('window.__superBrowserLettersOff=' + json.dumps(host in self.browsing['letters_off']))

    def toggle_quiet_site(self, event):
        host = urlsplit(self.current_url).hostname
        if not host:
            return
        if event.IsChecked():
            if host not in self.quiet_hosts:
                self.quiet_hosts.append(host)
                del self.quiet_hosts[:-200]
        elif host in self.quiet_hosts:
            self.quiet_hosts.remove(host)
        self.save_browsing_state()
        if self.current_url == startmod.HOME:
            if self.page.start_data!=self.start_settings(): self.super_start()
            else: self.refresh_start(self.page,True)
            return
        self.page.Reload()

    def toggle_auto_audio(self, event):
        self.browsing['auto_media_audio'] = event.IsChecked()
        self.save_browsing_state()
        for i in range(self.tabs.GetPageCount()):
            self.configure_audio(self.tabs.GetPage(i))

    def configure_audio(self, page):
        enabled = json.dumps(self.browsing['auto_media_audio'] and page is self.page)
        page.RunScriptAsync('window.__sbAudio?.(' + enabled + ')')

    def restore_media_audio(self):
        page = self.page
        if not page or not web_url(page.GetCurrentURL()):
            self.audio_feedback('missing')
            return
        self.audio_request = page, uuid4().hex
        page.RunScriptAsync("window.__sbAudio?.('manual')")
        wx.CallLater(2000, self.audio_timeout, *self.audio_request)

    def audio_timeout(self, page, token):
        if not self.closing and getattr(self, 'audio_request', None) == (page, token):
            self.audio_request = None
            if page is self.page:
                self.audio_feedback('failed')

    def audio_feedback(self, result):
        sentence = {'missing': 'Nem található aktív lejátszó.',
                    'already': 'A lejátszó hangja már engedélyezve van.',
                    'enabled': 'Médiahang bekapcsolva.'}.get(result,
                    'A hang visszakapcsolása nem igazolható. Próbáld az oldal lejátszógombját.')
        self.SetStatusText(sentence)
        speak_overview(sentence)

    def media_status(self):
        page = self.page
        previous = wx.Window.FindFocus()
        token = json.dumps('superBrowserMedia_' + uuid4().hex)
        rows = script_json(page, """(() => {
            window[""" + token + """] = {nodes: [...document.querySelectorAll('video,audio')].slice(0,20)};
            return """ + MEDIA_STATUS + """;
        })()""") or []
        if not rows:
            page.RunScriptAsync('delete window[' + token + ']')
            wx.MessageBox('Ezen a lapon nem találtam közvetlenül elérhető lejátszót.',
                          'Média állapota', parent=self)
            return
        labels = []
        for i, row in enumerate(rows, 1):
            kind = 'Videó' if row['kind'] == 'video' else 'Hang'
            state = 'szünetel' if row['paused'] else 'lejátszás alatt'
            sound = 'némítva' if row['muted'] else 'hang engedélyezve'
            labels.append(f'{i}. {kind}: {state}, {sound}'
                          + (f', médiahiba {row["error"]}' if row['error'] else ''))
        with wx.SingleChoiceDialog(
                self, 'Az OK feloldja a némítást és megpróbálja elindítani a kiválasztott lejátszót.',
                'Média állapota', labels) as dialog:
            dialog.SetSelection(0)
            accepted = dialog.ShowModal() == wx.ID_OK
            index = dialog.GetSelection()
        if previous:
            previous.SetFocus()
        if not accepted or index == wx.NOT_FOUND:
            page.RunScriptAsync('delete window[' + token + ']')
            return
        page.RunScriptAsync("""(() => {
            const state = window[""" + token + """];
            if (!state) return;
            const node = state.nodes[""" + str(index) + """];
            if (!node?.isConnected) { state.result = 'changed'; return; }
            node.muted = false;
            if (node.volume === 0) node.volume = 0.5;
            node.play().then(() => {
                state.result = node.paused ? 'paused' : node.muted || node.volume === 0 ? 'muted' : 'playing';
            }).catch(error => {
                state.result = error.name === 'NotAllowedError' ? 'gesture' : 'failed';
            });
        })()""")
        wx.CallLater(200, self.check_media_result, page, token, 25)

    def check_media_result(self, page, token, remaining):
        if self.closing or not page:
            return
        result = script_json(page, '[window[' + token + ']?.result ?? null]')
        state = result[0] if result else None
        if state is None and remaining:
            wx.CallLater(200, self.check_media_result, page, token, remaining - 1)
            return
        page.RunScriptAsync('delete window[' + token + ']')
        messages = {
            'playing': 'A lejátszó elindult, a hang engedélyezve van.',
            'muted': 'A lejátszó elindult, de továbbra is néma.',
            'gesture': 'A weboldal saját Lejátszás gombját kell megnyomni.',
            'failed': 'A weboldal lejátszója hibát jelzett.',
            'paused': 'A lejátszó szünetel.',
            'changed': 'A kiválasztott lejátszó időközben eltűnt.',
        }
        message = messages.get(state, 'A lejátszás indításának eredménye nem igazolható.')
        DIAG.info('media playback action outcome=%s', state)
        if page is self.page and self.IsActive():
            self.SetStatusText(message)
            wx.MessageBox(message, 'Média állapota', parent=self)

    def focus_address(self):
        if self.closing or not self:
            return
        self.bar.SetFocus()
        self.bar.SelectAll()

    def switch_focus(self):
        if self.bar.HasFocus() and self.current_url:
            page = self.page
            page.SetFocus()
            wx.CallAfter(self.restore_place, page, True, True)
        else:
            self.focus_address()

    def restore_place(self, page=None, announce=True, quiet_if_missing=False):
        if self.closing:
            return False
        try:
            current = self.page
        except RuntimeError:
            return False
        if page is not None and page is not current:
            return False
        # Ctrl+W on the last tab creates a new WebView asynchronously.
        # Its start page has no previous reading position to restore.
        if quiet_if_missing and (self.current_url == startmod.HOME or
                                 not current.GetCurrentURL() or current.IsBusy()):
            return False
        if not self.current_url:
            if announce and not quiet_if_missing:
                self.say('Előbb nyiss meg egy weboldalt.')
            return False
        try:
            ready = script_json(self.page, 'window.__superBrowserRestorePlace instanceof Function') is True
            if not ready:
                self.page.RunScript(QUICK_NAV)
            self.page.SetFocus()
            data = script_json(self.page, 'window.__superBrowserRestorePlace()')
        except RuntimeError:
            return False
        if not isinstance(data, dict) or data.get('missing'):
            if quiet_if_missing and not (isinstance(data, dict) and data.get('missing')):
                return False
            sentence = ('Az olvasási hely már nincs az oldalon.' if isinstance(data, dict)
                        else 'Nincs megjegyzett olvasási hely.')
            if announce:
                self.SetStatusText(sentence)
                speak_overview(sentence)
            return False
        sentence = place_sentence(data)
        if announce:
            self.SetStatusText(sentence)
            speak_overview(sentence)
        return True

    def open_address(self, event):
        target = address(self.bar.GetValue(),self.start_settings())
        if target:
            self.load(target)
        else:
            self.say('Adj meg egy webcímet vagy keresőkifejezést.')

    def start_settings(self):
        if not self.private: self.start_config=startmod.config()
        return self.start_config

    def start_favorite(self,i):
        rows=self.start_settings()['fav']
        if len(rows)>=i: self.load(rows[i-1][1])
        else: self.say('Ehhez a számhoz még nincs kedvenc.')

    def super_start(self,focus=''):
        page=self.page
        if page.current_url==startmod.HOME and focus and getattr(page,'start_ready',False) and page.start_data==self.start_settings():
            page.SetFocus()
            page.RunScriptAsync("document.getElementById('q').focus()" if focus=='search' else "document.getElementById('personal').click()")
            return
        self.clear_tiktok_pin(announce=False)
        page.start_token=uuid4().hex
        page.start_ready=False
        page.start_focus=focus
        page.start_data=self.start_settings()
        page.focus_url=page.overview_token=None
        page.current_url=page.draft_address=startmod.HOME
        page.tab_title='Super Start'
        page.load_status='Super Start'
        self.bar.ChangeValue(startmod.HOME)
        self.update_tab_status()
        page.LoadURL(START_DOC)
        wx.CallLater(700,self.initialize_start,page,page.start_token)

    def refresh_start(self,page,force=False):
        if force and (self.private or not ((page.start_data['feeds'] and 'news' not in page.start_data['hidden']) or (page.start_data['city'] and 'day' not in page.start_data['hidden']))):
            page.RunScriptAsync("window.info?.('Nincs frissíthető hír vagy időjárás.')")
            return
        if self.private: return
        token=page.start_token
        def done(cache):
            if not self.closing and page and page.current_url==startmod.HOME and page.start_token==token:
                page.RunScriptAsync('if(location.href==='+json.dumps(START_DOC)+')window.updateStart?.('+json.dumps(token)+','+startmod.encode(cache)+','+json.dumps(force)+')')
        startmod.refresh(page.start_data,lambda cache:wx.CallAfter(done,cache),force)

    def start_message(self,page,msg):
        if not (page.current_url==startmod.HOME and msg.get('start')==getattr(page,'start_token',None)
                and page.GetCurrentURL() in ('',START_DOC)): return
        action=msg.get('action')
        arg=msg.get('arg')
        def status(t):
            self.SetStatusText(t)
            page.RunScriptAsync('info('+json.dumps(t)+')')
        if action=='ready':
            page.start_ready=True
            if page.start_focus and self.page is page:
                page.SetFocus()
                if page.start_focus=='search': page.RunScriptAsync("document.getElementById('q')?.focus()")
                page.start_focus=''
            self.refresh_start(page)
        elif action in ('save','refresh'):
            try:
                new=startmod.clean(arg)
                if not self.private:
                    current=startmod.config()
                    if current!=page.start_data:
                        status('Másik lapon változtak a beállítások. Nyisd meg újra a Super Startot.')
                        return
                    startmod.save(startmod.FILE,new)
                self.start_config=page.start_data=new
                status('Mentve.' if not self.private else 'Csak ebben a privát ablakban érvényes.')
                if action=='refresh': self.refresh_start(page)
            except (ValueError,TypeError,OSError,AttributeError) as e:
                status('Sikertelen mentés. '+str(e))
        elif action=='say' and isinstance(arg,str):
            wx.CallAfter(speak_overview,arg[:260])
        elif action=='paste':
            obj=wx.TextDataObject()
            if wx.TheClipboard.Open():
                try:
                    if wx.TheClipboard.GetData(obj):
                        page.RunScriptAsync('if(location.href==='+json.dumps(START_DOC)+')window.pasteStart('+startmod.encode(obj.GetText()[:2000])+')')
                finally: wx.TheClipboard.Close()
        elif action=='search':
            target=startmod.search(arg[0],dict(page.start_data,engine=arg[1]))
            if target: wx.CallAfter(self.load,target)
        elif action in ('import','export') and not self.private:
            wx.CallAfter(self.transfer_start,action)
        else:
            actions={'home':lambda:self.set_homepage(startmod.HOME),'history':self.show_history,
                     'downloads':self.show_downloads,'help':self.show_help,
                     'bookmarks':lambda:self.open_saved('bookmarks','Könyvjelzők')}
            if action in actions: wx.CallAfter(actions[action])

    def transfer_start(self,action):
        export=action=='export'
        style=wx.FD_SAVE|wx.FD_OVERWRITE_PROMPT if export else wx.FD_OPEN|wx.FD_FILE_MUST_EXIST
        with wx.FileDialog(self,'Super Start',defaultFile='Super Start.json',wildcard='JSON (*.json)|*.json',style=style) as dlg:
            if dlg.ShowModal()!=wx.ID_OK: return
            try:
                path=Path(dlg.GetPath())
                if export:
                    startmod.save(path,self.start_settings())
                else:
                    raw=json.loads(path.read_text('utf-8-sig'))
                    if not isinstance(raw,dict) or not set(startmod.defaults())<=set(raw): raise ValueError()
                    new=startmod.clean(raw)
                    if wx.MessageBox('Lecseréled a Super Start beállításait és jegyzeteit a fájl tartalmára? Csak megbízható fájlt használj.','Importálás',wx.YES_NO|wx.NO_DEFAULT,self)==wx.YES:
                        startmod.save(startmod.FILE,new)
                        self.super_start()
            except (ValueError,OSError,TypeError):
                wx.MessageBox('A fájl nem olvasható, hibás vagy nem írható.','Super Start',parent=self)

    def load(self, target):
        if target==startmod.HOME:
            self.super_start()
            return
        self.clear_tiktok_pin(announce=False)
        page = self.page
        page.failure_spoken = ('', 0)
        page.focus_url = target
        page.load_status = 'Betöltés…'
        self.update_tab_status()
        self.load_filtered(page, target, time.monotonic() + 1.5)

    def load_filtered(self, page, target, deadline):
        """Give a new tab a moment to install the ad filter, then load in any case."""
        if self.closing or not page or page.focus_url != target:
            return
        if not getattr(page, 'ad_filter_ready', False) and time.monotonic() < deadline:
            self.install_ad_filter(page)
            wx.CallLater(40, self.load_filtered, page, target, deadline)
            return
        page.LoadURL(target)

    def show_privacy(self):
        self.show_browser_text('Adatvédelem és biztonság', 'Adatvédelmi tájékoztató',
                               lambda: """Super Browser – Adatvédelem és biztonság
Próbaverzió, 2026. december 26.

Mit kap a SuperDL csapata?

A Super Browser nem küld nekünk automatikusan böngészési előzményeket, kereséseket, jelszavakat vagy használati statisztikákat. Névtelen statisztikákat sem gyűjtünk a modulon keresztül. Ez a tájékoztató a Super Browser saját működésére vonatkozik.

Kihez jutnak el az adatok böngészéskor?

A megnyitott webhely és az általa betöltött szolgáltatások hálózati kéréseket kapnak. A webhely láthatja az IP-címedet és az ott elküldött adatokat. Ez a saját weboldalainkra is érvényes, ha felkeresed őket. A keresést a kiválasztott kereső kapja. A Super Start a kiválasztott hírforrásokat és megadott település esetén az Open-Meteo szolgáltatást kérdezi le. A jegyzetek és a beállítások helyi fájlban tárolódnak. Az F9 először a lejátszó fájlját kéri le. A támogatott médiaoldalakat a gépeden futó SuperDL-letöltő is kezelheti.

A Microsoft Edge WebView2 böngészőmotorra és a weboldalakra saját adatkezelési feltételeik vonatkozhatnak.

Mi marad a számítógépeden?

A helyi profilban sütik és bejelentkezési adatok maradhatnak. A böngésző helyben tárolhat előzményeket, könyvjelzőket, lapcímeket, műveletsorokat és beállításokat. Az előzmények és a könyvjelzők a teljes webcímet tárolják, a keresőszavakkal együtt. A belépési adatot sejtető címeket kihagyják. A diagnosztikai napló webhelyneveket, gyorsbillentyűket és lejátszási vagy letöltési állapotokat tartalmazhat. A naplót megosztás előtt nézd át.

A mentett jelszavakat a Windows DPAPI védi. A felhasználónevek és webhelynevek olvashatók maradnak. A saját Windows-fiókodban futó alkalmazások hozzáférhetnek a mentett jelszavakhoz.

Mit tehetsz?

Az Eszközök menüben a Sütik és a Belépések alatt ellenőrizheted és törölheted a mentett adatokat. A sütik törlése kijelentkeztethet. A Ctrl+Shift+N külön, ideiglenes profilt nyit. Ezt a böngésző az utolsó privát ablak bezárása után törli. A privát ablak sem rejt el a webhelyek elől, és a letöltött fájlok a gépeden maradnak.

Mielőtt engedélyezed a mikrofont, a kamerát vagy a helyadatokat, ellenőrizd, melyik webhely kéri őket. Tanúsítványhiba esetén lépj vissza az Alt és a balra nyíl billentyűvel.""")

    def show_help(self):
        guide = """Első lépések
Nyomd meg a Ctrl+L billentyűket, írd be a webcímet, majd nyomj Entert. Az F6-tal válthatsz az oldal és a címsor között.
Az F10 megnyitja a menüsort. A jobbra és balra nyíllal válassz menüt, a lefelé nyíllal nyisd ki. Az Escape bezárja.
A Súgó menü Adatvédelem és biztonság pontjában olvashatsz a helyi adatokról és a külső szolgáltatásokról.
A mentett jelszavakat a Windows az aktuális felhasználói fiókhoz kötve védi.

Címsor és oldalak
Ctrl+L: webcím vagy keresés. Enter: megnyitás. F6: váltás a címsor és a weboldal között.
Alt+Home: Super Start. Ctrl+K: keresés. Alt+1–9: kedvencek sorrendben.
A címsorba webcímet vagy keresést írhatsz. Például yt zene vagy wiki Budapest.
F6: váltás a címsor és a kezdőlap között. Ctrl+K után három Tab a szakaszválasztó. Nyilakkal válassz, majd Tab és Enter az ugráshoz. A Személyre szabás gombnál választhatsz híreket és keresőket.
Alt+balra vagy Alt+jobbra: vissza vagy előre. F5: újratöltés.
A Nézet menüben leállíthatod a betöltést és állíthatod a nagyítást.
Betöltés után az állapotsor mond egy rövid mondatot: az oldal címe, a fő címsor, a linkek és az űrlapmezők száma.
Ctrl+Shift+K: ugrás a fő tartalomra. Ez a cikk, a main jelölés vagy az első címsor.
Ctrl+Shift+J: vissza az olvasási helyre. Lapváltáskor és a címsorról visszatéréskor ez újratöltés nélkül ugyanoda áll.
H, K, F, D, G és T: következő címsor, link, űrlapmező, tájékozódási pont, kép és cella. Shift közben az előző.
A képnél a böngésző bemondja a helyettesítő szöveget. Ha nincs, ezt mondja: nincs helyettesítő szöveg.
Táblában a T a következő cella, a Shift+T az előző. Ctrl+Alt+nyilak: cella jobbra, balra, lefelé és felfelé.
A cella mondat a sorszámot, a táblázatot, a sort, az oszlopot és a tartalmat mondja. Üres cellánál: nincs tartalom.
A böngésző kimondja a sorszámot. Ezek a billentyűk csak akkor a böngészőé, ha a képernyőolvasó nem vette el őket.
Szövegmezőben a betű gépelés marad. Onnan a következő mező a Tab.
Űrlapmezőnél a böngésző bemondja a címkét és a mező típusát. Azt, hogy kötelező vagy hibás, csak akkor, ha tényleg az.
Ha egy webhely maga használja ezeket a betűket, például a YouTube, a Beállítások menü Betűs gyorsugrás ezen a webhelyen pontjával átadhatod neki.

Lapok
Ctrl+T: új lap. Ctrl+N: új ablak. Ctrl+Tab vagy Ctrl+Shift+Tab: következő vagy előző lap.
Ha van kezdőlap, az új lap és az új ablak ezt nyitja, és a böngésző bemondja a címét.
A Beállítások menüben adhatod meg, a mostani oldalt teheted kezdőlappá, vagy törölheted.
Ctrl+Shift+H: mi a kezdőlap. Ha nincs, ezt mondja: nincs kezdőlap.
Ctrl+Shift+L: megnyitott lapok listája. Ctrl+W: lap bezárása.
Ctrl+Shift+T: bezárt lap visszanyitása. Ctrl+Q: kilépés.

Olvasás és keresés
Ctrl+F: keresés az oldalon. Enter vagy Következő: a következő találat, például „3 a 12-ből”. Előző: az előző találat.
Ctrl+Shift+M: kereshető Oldaltérkép.
Ctrl+Shift+U: az Eszközök menü Médiahang visszakapcsolása parancsa. A legnagyobb látható, játszó videót vagy aktív hangot kezeli. Nulla hangerőnél 30 százalékra állítja a lejátszót.
A Beállítások menüben a Videók automatikus megszólaltatása alapból ki van kapcsolva. Bekapcsolva új oldalon az első aktív videónál egyszer próbálkozik, ha még nem kattintottál vagy gépeltél az oldalon. Beágyazott külső lejátszók elérhetetlenek lehetnek.
Ctrl+Shift+R: olvasónézet. A felolvasáshoz a telepített Super TTS hangcsomag használható.
Ctrl+D: könyvjelző. A lap nevét kínálja, ezt a nevet menti, majd a mappa nevét kérdezi. Üresen mappa nélkül marad.
A könyvjelzőlista a mappa nevét és a könyvjelző nevét mondja.
A Könyvjelzők menüben új mappa hozható létre, és HTML vagy JSON fájlból importálható.
Az Előzmények kereshető. A találat a lap nevét mondja, ha van neve, különben a címet. Például: „2. találat, összesen 5. Próbaoldal.”
Ctrl+P: az oldal nyomtatása. A böngésző bemondja, mit nyomtat. Ha van neve: „Nyomtatás: Próbaoldal. Cím: https://pelda.hu/.” Ha nincs neve, a címet mondja.
Ctrl+Shift+N: privát ablak. A böngésző bemondja, hogy privát. Az előzmény, a könyvjelző és a süti nem kerül a rendes profilba.
Tanúsítványhiba esetén a böngésző bemondja a gépnevet és a hiba lényegét. Alt+balra visszalép. Például: „Tanúsítványhiba: pelda.hu. A tanúsítvány nem fogadható el.”
Az Eszközök menü Sütik pontja felolvassa az oldal sütijeit, a nevüket és a gépnevüket. Egy süti vagy az oldal összes sütije törölhető.
Hely, mikrofon vagy kamera kérésekor a böngésző bemondja a gépnevet és az engedélyt. Igen: elfogadás. Nem: elutasítás.
Az Eszközök menü Belépések pontja a mentett belépéseket mondja: felhasználónév és gépnév. A jelszó értékét nem mondja ki.
Ha az oldalon jelszómező van, a böngésző felajánlja a mentett belépést, és kérésre kitölti.
Űrlap elküldésekor megkérdezi, menti-e a belépést. Privát ablakban a belépés nem kerül a rendes profilba.
A hálózati hirdetésszűrés a hirdetőkiszolgálók kéréseit tartja vissza. Az állapotát az Eszközök menü Hirdetésszűrés pontja mondja el. Ha egyet sem tartott vissza, ezt mondja: „A hálózati hirdetésszűrés be van kapcsolva.” Ha tartott vissza, a számot mondja, például: „A szűrés 2 kérést tartott vissza.”

TikTok és letöltés
Nyiss meg egy videót. F8, vagy Ctrl+L, Tab, Enter: TikTok-videó műveletei.
A panelen az elérhető videóadatokat találod. Az F9 és változatai itt is működnek. A linkmásolás csak azonosított webcímnél érhető el.
A Bezárás után a rögzítés megmarad. A feloldáshoz válaszd a Rögzítés kikapcsolása gombot.
F9: az aktív lap lejátszott hangjának vagy videójának mentése. Több lejátszó esetén válassz a nyilakkal és Enterrel. A közvetlen mentés végéig hagyd nyitva a lejátszó oldalát. A rögzített TikTok-videó elsőbbséget élvez.
Shift+F9: eredeti videó vagy médiafájl. Ctrl+F9: MP3. Ctrl+Shift+F9: formátum és célmappa választása.
Ezek csak az aktuális letöltésre érvényesek. Az F9 továbbra is a mentett beállításokat használja.
A letöltő indulását két hang, a sikert három emelkedő, a hibát három ereszkedő hang jelzi. A Beállítások menü Hangpróba pontja először a két oldalbetöltési, majd a három letöltési jelzést játssza le, kikapcsolt jelzéseknél is. A Beállítások menüben a Letöltési hangjelzések kikapcsolhatók.
Ctrl+S: fájlletöltés. A kijelölt hivatkozás töltődik le, különben az oldal címe.
Fájlhivatkozásnál a böngésző megkérdezi, megnyitod vagy letöltöd-e. A PDF, a kép és a szövegfájl a böngészőben is megnyitható.
Ha a webhely fájl helyett weboldalt küld, például belépést kér, a böngésző nem menti el, hanem felajánlja a megnyitását.
A böngésző bemondja, mi indul, melyik mappába kerül, és mikor kész a fájl.
Ctrl+J: futó és befejezett letöltések. Innen a legutóbbi célmappa is megnyitható.
A mappaválasztásnál mentheted a mappát és a formátumot, így az F9 legközelebb kérdés nélkül indít.
A Beállítások menüben törölheted a mentett letöltési beállítást.
A futó állapot a letöltőfolyamatot jelzi. A letöltés sikerét vagy hibáját a folyamat kilépésekor jelzi a böngésző.

Képernyőkép és videó
Ctrl+F11: a weboldal aktuálisan látható része vagy a teljes betöltött weboldal PNG, JPG vagy JPEG formátumban, a webhely saját mappájában, az oldal címével.
Ctrl+Shift+F11: a felvétel szünetel, amíg leírod a hibát. Ctrl+Enter: hozzáadás. Escape: mégse. Szöveg nélkül is jelölhetsz.
A számozott hibapontok a videóba és a mellette azonos néven mentett TXT-jegyzőkönyvbe kerülnek.
Ctrl+F12: néma MP4 indítása jóváhagyással, újra megnyomva leállítás. A lapon látszó adatok is rákerülnek.
A videón sárga keret jelöli a webes fókuszt, piros kör a kattintást, felirat a navigációs billentyűket.
A képernyőolvasó virtuális kurzora nem mindig mozgatja a webes fókuszt. Lapváltás vagy másik webhely megnyitása leállítja a videót.
Ctrl+Shift+F12: eltelt idő vagy a legutóbbi mentés helye. Az Eszközök menüből megnyitható a Dokumentumok Super Browser mappája.

Műveletsorok
Az Eszközök menü Segíts az oldalon pontjával megkereshetsz egy gombot, hivatkozást vagy mezőt. Elég a nevének egy része. Ha nincs találat, vagy üresen hagyod a keresőt, az oldal összes elemét listában kapod.
A Műveletsorok gombbal helyi, webhelyhez kötött műveletsort indíthatsz.

Menük és beállítások
F10: a Super Browser menüsora. Másik út: F6 a címsorra, Tab a Menü gombra, Enter.
Balra és jobbra: menüváltás.
Lefelé nyíl: az aktuális menü lenyitása. Escape: bezárás.
A Beállítások menüben kapcsolhatók a betöltési hangok, a csendes mód és a lapok visszaállítása."""
        self.show_browser_text('Super Browser súgó', 'Használati útmutató', lambda: guide)

    def download_summary(self):
        rows = [f'{len(self.media_jobs) + len(self.file_jobs)} futó letöltés.']
        rows.extend(f'Fut: {label}' for label in self.media_jobs.values())
        rows.extend(f'Fut: {label}' for label in self.file_jobs.values())
        if self.download_history:
            rows.append('Befejezett letöltések')
            rows.extend(reversed(self.download_history))
        return '\n'.join(rows)

    def show_downloads(self):
        self.show_browser_text('Letöltések', 'Letöltések állapota', self.download_summary, refresh=True,
                               open_folder=self.last_download_folder)

    def show_browser_text(self, title, label, content, refresh=False, open_folder=None):
        previous = wx.Window.FindFocus()
        with wx.Dialog(self, title=title, size=(720, 510)) as dialog:
            layout = wx.BoxSizer(wx.VERTICAL)
            field = wx.TextCtrl(dialog, value=content(), style=wx.TE_READONLY | wx.TE_MULTILINE)
            field.SetName(label)
            layout.Add(field, 1, wx.EXPAND | wx.ALL, 10)
            buttons = wx.BoxSizer(wx.HORIZONTAL)
            if refresh:
                update = wx.Button(dialog, label='Frissítés')
                update.Bind(wx.EVT_BUTTON, lambda event: (field.ChangeValue(content()), field.SetFocus()))
                buttons.Add(update, 0, wx.RIGHT, 8)
            if open_folder:
                folder = wx.Button(dialog, label='Legutóbbi célmappa megnyitása')
                folder.Bind(wx.EVT_BUTTON, lambda event: wx.LaunchDefaultApplication(open_folder))
                buttons.Add(folder, 0, wx.RIGHT, 8)
            buttons.Add(wx.Button(dialog, wx.ID_CANCEL, 'Bezárás'))
            layout.Add(buttons, 0, wx.ALL | wx.ALIGN_RIGHT, 10)
            dialog.SetSizer(layout)
            field.SetInsertionPoint(0)
            field.SetFocus()
            dialog.ShowModal()
        if previous:
            previous.SetFocus()

    def stop_loading(self):
        page = self.page
        if not page.IsBusy():
            self.say('Jelenleg nincs folyamatban oldalbetöltés.')
            return
        page.focus_url = None
        page.sound_target = None
        page.Stop()
        page.stopped = True
        page.overview_token = None
        page.load_status = 'Az oldal betöltését leállítottad.'
        self.update_tab_status()
        speak_overview(page.load_status)

    def reload_page(self):
        self.page.failure_spoken = ('', 0)
        self.page.Reload()

    def change_zoom(self, step=None):
        page = self.page
        if step is None:
            percent = 100
        else:
            current = round(page.GetZoomFactor() * 100)
            percent = max(50, min(300, current + step))
        page.SetZoomFactor(percent / 100)
        actual = round(page.GetZoomFactor() * 100)
        self.say(f'Oldal nagyítása: {actual}%.')

    def history(self, available, action):
        if available():
            self.clear_tiktok_pin(announce=False)
            action()

    def go_back(self):
        """Leave a certificate error, or step back in the page history."""
        page = self.page
        certificate = getattr(page, 'certificate_url', '') or ''
        previous = getattr(page, 'leave_url', '') or ''
        if certificate and web_url(previous) and previous not in {page.current_url, certificate}:
            page.certificate_url = ''
            page.certificate_detail = ''
            page.overview_token = None
            self.clear_tiktok_pin(announce=False)
            sentence = 'Visszalépés a tanúsítványhibáról.'
            self.SetStatusText(sentence)
            speak_overview(sentence)
            self.load(previous)
            return
        if page.CanGoBack():
            self.clear_tiktok_pin(announce=False)
            if certificate:
                page.certificate_url = ''
                page.certificate_detail = ''
                sentence = 'Visszalépés a tanúsítványhibáról.'
                self.SetStatusText(sentence)
                speak_overview(sentence)
            page.GoBack()
            return
        if certificate:
            sentence = 'Nincs hova visszalépni.'
            self.SetStatusText(sentence)
            speak_overview(sentence)

    def navigating(self, event, page):
        target = event.GetURL()
        if getattr(event, 'IsTargetMainFrame', lambda: True)():
            if target == START_DOC:
                if page.current_url!=startmod.HOME:
                    page.start_focus=''
                    page.start_data=self.start_settings()
                    page.start_token=uuid4().hex
                    page.current_url=page.draft_address=startmod.HOME
                page.start_ready=False
                event.Skip()
                return
            if target != 'about:blank' and not web_url(target):
                event.Veto()
                return
            pinned = page.tiktok_pin
            other_video = tiktok_video(target)
            if pinned and pinned['url'] and other_video and other_video[0] != pinned['url']:
                event.Veto()
                return
            if pinned and (not other_video or not pinned['url']):
                page.tiktok_pin = None
            page.stopped = False
            page.failure_token = None
            if self.is_file(page, target):
                event.Veto()
                page.focus_url = page.sound_target = None
                if page is self.page:
                    wx.CallAfter(self.offer_file, page, target, '')
                return
            if web_url(target):
                self.install_ad_filter(page)
                page.blocked_ads = 0
                current = page.current_url or ''
                if web_url(current) and target != current and current != getattr(page, 'certificate_url', ''):
                    page.leave_url = current
                if getattr(page, 'certificate_url', '') and target != page.certificate_url:
                    page.certificate_url = ''
                    page.certificate_detail = ''
                DIAG.info("navigate host=%s", urlsplit(target).hostname)
                if page.sound_target is None and page is self.page and self.IsActive():
                    self.play_load_cue('start')
                page.sound_target = target
                page.sound_loaded = page.sound_navigated = False
                if page.focus_url is not None:
                    page.focus_url = target
        event.Skip()

    def is_file(self, page, url):
        """True for a file link the user has not chosen to open in the browser."""
        return bool(web_url(url) and download_extension(url) and getattr(page, 'open_file_url', '') != url)

    def record_navigation(self, event, page):
        url = event.GetURL()
        if url != page.GetCurrentURL() or not web_url(url):
            return None
        if page.draft_address == page.current_url or page.focus_url is not None:
            page.draft_address = url
        page.current_url = url
        if page is self.page and (not self.bar.HasFocus() or page.focus_url is not None):
            self.bar.ChangeValue(url)
        return page

    def navigated(self, event, page):
        if self.is_file(page, event.GetURL()):
            event.Skip()
            return
        if self.record_navigation(event, page) is not None and page.sound_target == event.GetURL():
            page.sound_navigated = True
            self.finish_load_cue(page, event.GetURL())
        event.Skip()

    def initialize_start(self,page,token,attempt=0):
        if (self.closing or not page or page.current_url!=startmod.HOME or
            page.start_token!=token or page.start_ready): return
        if attempt>=7:
            DIAG.warning('Super Start initialization timeout')
            if page is self.page:
                self.announce_download('A kezdőlap betöltése nem sikerült. Alt+Home az újrapróbáláshoz.')
            return
        if not page.IsBusy() and page.GetCurrentURL() in ('',START_DOC):
            payload=startmod.render(page.start_data,token,page.start_focus,self.private)
            page.RunScriptAsync('if(location.href==='+json.dumps(START_DOC)+' && window.initStart) window.initStart('+payload+')')
        wx.CallLater(min(1200,120*(attempt+1)),self.initialize_start,page,token,attempt+1)

    def loaded(self, event, page):
        if self.closing or not page:
            event.Skip()
            return
        if event.GetURL() in ('',START_DOC) and page.current_url==startmod.HOME:
            page.focus_url=page.overview_token=None
            page.tab_title=page.load_status='Super Start'
            if page is self.page:
                if not self.bar.HasFocus() or not self.bar.GetValue():
                    self.bar.ChangeValue(startmod.HOME)
                self.update_tab_status()
            wx.CallAfter(self.initialize_start,page,page.start_token)
            event.Skip()
            return
        if self.is_file(page, event.GetURL()):
            event.Skip()
            return
        page = self.record_navigation(event, page)
        if page is not None:
            self.install_permission_handler(page)
            self.install_ad_filter(page)
            url = event.GetURL()
            if getattr(page, 'certificate_url', '') == url:
                page.load_status = certificate_sentence(url, getattr(page, 'certificate_detail', ''))
                page.overview_token = None
                if page is self.page:
                    self.update_tab_status()
                    speak_overview(page.load_status)
                event.Skip()
                return
            if page.sound_target == event.GetURL():
                page.sound_loaded = True
                self.finish_load_cue(page, event.GetURL())
            focus_requested = page.focus_url == url
            if focus_requested:
                page.focus_url = None
            if not self.private and page.opener is None and remember_url(url):
                self.browsing['history'] = remember_visit(self.browsing.get('history'), url, page.tab_title)
                page.recorded_history_url = url
                self.save_browsing_state()
            host = urlsplit(url).hostname
            if host in self.quiet_hosts:
                page.RunScriptAsync(QUIET_STYLE)
            DIAG.info('load event host=%s', host)
            # The script already skips duplicate installation. Running it
            # synchronously here pumps window events inside the load callback.
            page.RunScriptAsync(QUICK_NAV)
            self.configure_audio(page)
            self.configure_letters(page)
            page.load_status = 'Az oldal betöltődött.'
            token = uuid4().hex
            page.overview_token = token
            wx.CallLater(400, self.finish_overview, page, url, token)
            if page is self.page:
                self.update_tab_status()
                self._loaded_focus(page, focus_requested)
        event.Skip()

    def finish_overview(self, page, url, token):
        if self.closing or not page or getattr(page, 'overview_token', None) != token or self.is_file(page, url):
            return
        if getattr(page, 'certificate_url', '') == url:
            return
        if page.GetCurrentURL() != url:
            return
        page.RunScriptAsync(
            'JSON.stringify({overviewToken: ' + json.dumps(token)
            + ', overview: ' + PAGE_OVERVIEW + '})'
        )

    def overview_result(self, event, page):
        event.Skip()
        if self.closing or not getattr(page, 'overview_token', None):
            return
        result = decode_script_json(event.GetString())
        if not isinstance(result, dict) or result.get('overviewToken') != page.overview_token:
            return
        url = page.GetCurrentURL()
        if page.current_url != url:
            return
        page.load_status = overview_sentence(result.get('overview'))
        if page is self.page:
            self.update_tab_status()
            speak_overview(page.load_status)
            wx.CallLater(200, self.offer_saved_login, page, url)

    def jump_main(self):
        if not self.current_url:
            self.say('Előbb nyiss meg egy weboldalt.')
            return
        self.page.SetFocus()
        try:
            landed = script_json(self.page, JUMP_MAIN) is True
        except Exception:
            landed = False
        if not landed:
            self.say('Ezen az oldalon nincs ugorható fő tartalom.')

    def on_quick_nav(self, event, page):
        if self.closing: return
        message = parse_quick_nav_message(event.GetString())
        if message and 'playerTransfer' in message:
            transfer=self.player_transfers.get(str(message['playerTransfer']))
            if transfer and transfer[0] is page: transfer[1](message)
            return
        if message and message.get('start'):
            if page is self.page or message.get('action')=='ready': self.start_message(page,message)
            return
        if page is not self.page: return
        if message and isinstance(message.get('audioResult'), str):
            request = getattr(self, 'audio_request', None)
            if request and request[0] is page:
                self.audio_request = None
                self.audio_feedback(message['audioResult'])
            event.Skip()
            return
        if (message and message.get('liveAudio') in ('muted', 'zero', 'enabled')
                and urlsplit(page.GetCurrentURL()).hostname in ('www.tiktok.com', 'tiktok.com')):
            DIAG.info('live audio=%s editing=%s', message['liveAudio'], message.get('editing') is True)
            event.Skip()
            return
        if isinstance(message, dict) and isinstance(message.get('loginSave'), dict):
            incoming = message['loginSave']
            origin=macro_origin(page.GetCurrentURL())
            if not self.private and origin.startswith('https://') and origin==incoming.get('origin'):
                wx.CallAfter(self.ask_save_login, str(incoming.get('username') or ''),
                             str(incoming.get('password') or ''),origin)
            event.Skip()
            return
        if isinstance(message, dict) and message.get('download'):
            wx.CallAfter(self.offer_file, page, str(message.get('download') or ''), str(message.get('name') or ''))
            event.Skip()
            return
        sentence = quick_nav_sentence(message)
        if sentence:
            self.SetStatusText(sentence)
            speak_overview(sentence)
        event.Skip()

    def _loaded_focus(self, page, focus_requested):
        if focus_requested and self.bar.HasFocus():
            page.SetFocus()

    def announce_certificate(self, page, url):
        page.certificate_url = url
        page.focus_url = None
        page.sound_target = None
        page.overview_token = None
        if getattr(page, 'recorded_history_url', '') == url and not self.private:
            history = self.browsing.get('history') or []
            if history and isinstance(history[0], dict) and history[0].get('url') == url:
                self.browsing['history'] = history[1:]
                self.save_browsing_state()
        sentence = certificate_sentence(url, getattr(page, 'certificate_detail', ''))
        page.load_status = sentence
        if page is self.page:
            self.update_tab_status()
            speak_overview(sentence)
        wx.CallLater(600, self.refine_certificate, page, url)

    def refine_certificate(self, page, url):
        if self.closing or getattr(page, 'certificate_url', '') != url:
            return
        try:
            info = script_json(page, "({text: (document.body && document.body.innerText || '').slice(0, 2000)})")
        except Exception:
            info = None
        detail = info.get('text') if isinstance(info, dict) else ''
        essence = certificate_essence(detail)
        if essence == certificate_essence(''):
            return
        page.certificate_detail = detail
        sentence = certificate_sentence(url, detail)
        page.load_status = sentence
        if page is self.page:
            self.update_tab_status()
            speak_overview(sentence)

    def webview_created(self, event, page):
        self.install_permission_handler(page)
        self.install_ad_filter(page)
        event.Skip()

    def install_permission_handler(self, page):
        if getattr(page, 'permission_handler', None):
            return
        native = _native_pointer(page)
        if not native:
            return
        core = _query(native, IID_WEBVIEW)
        if not core:
            return
        try:
            handler = _make_handler(
                IID_PERMISSION_HANDLER,
                ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p),
                lambda _sender, args: self.on_permission(args),
            )
            token = ctypes.c_longlong()
            code = _com_call(core, 23, HRESULT, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_longlong)],
                             [handler, ctypes.byref(token)])
        finally:
            _release(core)
        if code == 0:
            page.permission_handler = handler

    def install_ad_filter(self, page):
        if getattr(page, 'ad_filter', None):
            return
        native = _native_pointer(page)
        if not native:
            return
        core = _query(native, IID_WEBVIEW2)
        if not core:
            return
        page.ad_core = core
        page.ad_filter = True
        page.blocked_ads = int(getattr(page, 'blocked_ads', 0) or 0)
        patterns = json.dumps({'urls': ad_block_patterns()}, ensure_ascii=False)
        self._devtools(page, 'Network.enable', '{}',
                       lambda code, payload: self._block_ad_urls(page, patterns) if code == 0
                       else self._watch_blocked(page, code))

    def _drop_ad_core(self, page):
        core, page.ad_core = getattr(page, 'ad_core', None), None
        _release(core)

    def _devtools(self, page, method, params, done):
        if not page or not getattr(page, 'ad_core', None):
            return
        if not hasattr(self, '_devtools_handlers'):
            self._devtools_handlers = []
        handler = _make_handler(
            IID_DEVTOOLS_DONE,
            ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, HRESULT, ctypes.c_wchar_p),
            lambda code, payload: done(int(code), payload or ''),
        )
        self._devtools_handlers.append(handler)
        _com_call(page.ad_core, 36, HRESULT, [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_void_p],
                  [method, params, handler])

    def _block_ad_urls(self, page, patterns):
        if int(getattr(page, 'ad_filter_ready', 0) or 0):
            return
        self._devtools(page, 'Network.setBlockedURLs', patterns, lambda code, payload: self._watch_blocked(page, code))

    def _watch_blocked(self, page, code):
        if self.closing or not page or not getattr(page, 'ad_core', None):
            return
        if code != 0:
            self._drop_ad_core(page)
            page.ad_filter = False
            wx.CallAfter(self.announce_ad_failure, page)
            return
        page.ad_filter_ready = True
        receiver = ctypes.c_void_p()
        if _com_call(page.ad_core, 42, HRESULT, [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p)],
                     ['Network.loadingFailed', ctypes.byref(receiver)]) != 0 or not receiver.value:
            return
        handler = _make_handler(
            IID_DEVTOOLS_EVENT,
            ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p),
            lambda _sender, args, owner=page: self.on_blocked_request(owner, args),
        )
        self._devtools_handlers.append(handler)
        token = ctypes.c_longlong()
        _com_call(receiver.value, 3, HRESULT, [ctypes.c_void_p, ctypes.POINTER(ctypes.c_longlong)],
                  [handler, ctypes.byref(token)])
        _release(receiver.value)

    def on_blocked_request(self, page, args):
        if not args:
            return
        raw = ctypes.c_void_p()
        if _com_call(args, 3, HRESULT, [ctypes.POINTER(ctypes.c_void_p)], [ctypes.byref(raw)]) != 0:
            return
        text = _task_string(raw.value)
        if '"blockedReason"' not in text:
            return
        page.blocked_ads = int(getattr(page, 'blocked_ads', 0) or 0) + 1

    def announce_ad_failure(self, page):
        if self.closing or not page or page is not self.page:
            return
        sentence = 'A hálózati hirdetésszűrés nem indult el.'
        self.SetStatusText(sentence)
        speak_overview(sentence)

    def speak_ad_filter(self):
        if getattr(self.page, 'ad_filter_ready', False):
            sentence = ad_filter_sentence(getattr(self.page, 'blocked_ads', 0))
        else:
            sentence = 'Ezen a lapon a hirdetésszűrés még nem működik.'
        self.SetStatusText(sentence)
        speak_overview(sentence)

    def on_permission(self, args):
        if not args:
            return
        kind = ctypes.c_int()
        uri = ctypes.c_void_p()
        if _com_call(args, 4, HRESULT, [ctypes.POINTER(ctypes.c_int)], [ctypes.byref(kind)]) != 0:
            return
        _com_call(args, 3, HRESULT, [ctypes.POINTER(ctypes.c_void_p)], [ctypes.byref(uri)])
        url = _task_string(uri.value)
        label = PERMISSION_LABELS.get(kind.value)
        if label is None:
            _com_call(args, 7, HRESULT, [ctypes.c_int], [PERMISSION_DENY])
            return
        deferral = ctypes.c_void_p()
        if _com_call(args, 8, HRESULT, [ctypes.POINTER(ctypes.c_void_p)], [ctypes.byref(deferral)]) != 0:
            _com_call(args, 7, HRESULT, [ctypes.c_int], [PERMISSION_DENY])
            return
        _addref(args)
        wx.CallAfter(self.ask_permission, args, deferral.value, url, label)

    def ask_permission(self, args, deferral, url, label):
        sentence = permission_request_sentence(url, label)
        allowed = False
        try:
            if not self.closing:
                self.SetStatusText(sentence)
                if not reader_running():
                    speak_overview(sentence)
                dialog = wx.Dialog(self, title='Engedély', style=wx.DEFAULT_DIALOG_STYLE)
                layout = wx.BoxSizer(wx.VERTICAL)
                layout.Add(wx.StaticText(dialog, label=sentence), 0, wx.ALL, 12)
                buttons = wx.BoxSizer(wx.HORIZONTAL)
                yes = wx.Button(dialog, wx.ID_YES, '&Igen')
                no = wx.Button(dialog, wx.ID_NO, '&Nem')
                answer_buttons(dialog, yes, no)
                buttons.Add(yes, 0, wx.RIGHT, 8)
                buttons.Add(no, 0)
                layout.Add(buttons, 0, wx.ALIGN_RIGHT | wx.ALL, 12)
                dialog.SetSizerAndFit(layout)
                dialog.SetDefaultItem(no)
                no.SetFocus()
                allowed = dialog.ShowModal() == wx.ID_YES
                dialog.Destroy()
            _com_call(args, 7, HRESULT, [ctypes.c_int], [PERMISSION_ALLOW if allowed else PERMISSION_DENY])
            result = permission_result_sentence(url, label, allowed)
            self.SetStatusText(result)
            speak_overview(result)
        finally:
            if deferral:
                _com_call(deferral, 3, HRESULT, [], [])
                _release(deferral)
            _release(args)

    def confirm_sentence(self, sentence, title):
        self.SetStatusText(sentence)
        if not reader_running():
            speak_overview(sentence)
        dialog = wx.Dialog(self, title=title, style=wx.DEFAULT_DIALOG_STYLE)
        layout = wx.BoxSizer(wx.VERTICAL)
        layout.Add(wx.StaticText(dialog, label=sentence), 0, wx.ALL, 12)
        buttons = wx.BoxSizer(wx.HORIZONTAL)
        yes = wx.Button(dialog, wx.ID_YES, '&Igen')
        no = wx.Button(dialog, wx.ID_NO, '&Nem')
        answer_buttons(dialog, yes, no)
        buttons.Add(yes, 0, wx.RIGHT, 8)
        buttons.Add(no, 0)
        layout.Add(buttons, 0, wx.ALIGN_RIGHT | wx.ALL, 12)
        dialog.SetSizerAndFit(layout)
        dialog.SetDefaultItem(no)
        no.SetFocus()
        try:
            return dialog.ShowModal() == wx.ID_YES
        finally:
            try:
                dialog.Destroy()
            except RuntimeError:
                pass

    def offer_saved_login(self, page, url):
        if self.closing or not page or page is not self.page or page.GetCurrentURL() != url:
            return
        if getattr(page, 'certificate_url', '') == url:
            return
        origin = macro_origin(url)
        rows = [row for row in saved_logins(self.browsing.get('logins')) if row['origin'] == origin]
        if not origin or not rows:
            return
        try:
            found = script_json(page, LOGIN_FIELDS)
        except Exception:
            return
        if not isinstance(found, dict) or found.get('password') is not True:
            return
        if len(rows) == 1:
            row = rows[0]
            if self.confirm_sentence(login_offer_sentence(row['username'], origin), 'Mentett belépés'):
                self.fill_login(page, row)
            else:
                self.SetStatusText('A mentett belépés nincs kitöltve.')
                speak_overview('A mentett belépés nincs kitöltve.')
            return
        self.present_logins(rows, fill_origin=origin)

    def fill_login(self, page, row):
        try:
            filled = (not self.private and page is self.page and macro_origin(page.GetCurrentURL()) == row['origin']
                      and script_json(page, login_fill_script(row['username'], row['password'],row['origin'])) is True)
        except Exception:
            filled = False
        if filled:
            sentence = login_filled_sentence(row['username'], row['origin'])
        else:
            sentence = 'A belépést nem tudtam kitölteni.'
        self.SetStatusText(sentence)
        speak_overview(sentence)
        return filled

    def ask_save_login(self, username, password, expected_origin):
        if self.closing or expected_origin!=macro_origin(self.current_url): return
        if self.private:
            self.block_private_profile('belépés')
            return
        origin = macro_origin(self.current_url)
        username = ' '.join(str(username or '').split())[:200]
        if not origin or not username or not isinstance(password, str) or not password:
            return
        password = password[:500]
        existing = next((row for row in saved_logins(self.browsing.get('logins'))
                         if row['origin'] == origin and row['username'].casefold() == username.casefold()), None)
        if existing and existing['password'] == password:
            sentence = login_kept_sentence(username, origin)
            self.SetStatusText(sentence)
            speak_overview(sentence)
            return
        if not self.confirm_sentence(login_save_sentence(username, origin), 'Belépés mentése'):
            self.SetStatusText('A belépés nincs mentve.')
            speak_overview('A belépés nincs mentve.')
            return
        self.remember_login(origin, username, password)

    def remember_login(self, origin, username, password):
        if self.private:
            self.block_private_profile('belépés')
            return False
        origin = macro_origin(origin)
        username = ' '.join(str(username or '').split())[:200]
        if not origin or not username or not isinstance(password, str) or not password:
            return False
        rows = [row for row in saved_logins(self.browsing.get('logins'))
                if not (row['origin'] == origin and row['username'].casefold() == username.casefold())]
        rows.insert(0, {'origin': origin, 'username': username, 'password': password[:500]})
        previous=self.browsing.get('logins',[])
        self.browsing['logins'] = rows[:100]
        if not self.save_browsing_state():
            self.browsing['logins']=previous
            self.announce_download('A belépést nem sikerült biztonságosan elmenteni.')
            return False
        sentence = login_saved_sentence(username, origin)
        self.SetStatusText(sentence)
        speak_overview(sentence)
        return True

    def add_extension(self, folder):
        if self.private:
            self.block_private_profile('bővítmény')
            return None
        incoming = extension_from_folder(folder)
        if incoming is None:
            sentence = 'Ez a mappa nem bővítmény.'
            self.SetStatusText(sentence)
            speak_overview(sentence)
            return None
        rows = saved_extensions(self.browsing.get('extensions'))
        existing = next((row for row in rows if row['path'].casefold() == incoming['path'].casefold()), None)
        if existing:
            sentence = extension_kept_sentence(existing['name'], existing['enabled'])
            self.SetStatusText(sentence)
            speak_overview(sentence)
            return existing
        rows.insert(0, incoming)
        self.browsing['extensions'] = rows[:50]
        self.save_browsing_state()
        sentence = extension_added_sentence(incoming['name'])
        self.SetStatusText(sentence)
        speak_overview(sentence)
        return incoming

    def show_extensions(self):
        self.present_extensions(saved_extensions(self.browsing.get('extensions')))

    def present_extensions(self, rows):
        dialog = wx.Dialog(self, title='Bővítmények', size=(640, 480),
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        try:
            layout = wx.BoxSizer(wx.VERTICAL)
            count = wx.StaticText(dialog)
            layout.Add(count, 0, wx.ALL, 8)
            items = wx.ListBox(dialog)
            items.SetName('Bővítmények listája')
            layout.Add(items, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
            buttons = wx.BoxSizer(wx.HORIZONTAL)
            add = wx.Button(dialog, label='&Felvétel')
            toggle = wx.Button(dialog, label='&Kapcsolás')
            close = wx.Button(dialog, wx.ID_CANCEL, '&Bezárás')
            buttons.Add(add, 0, wx.RIGHT, 8)
            buttons.Add(toggle, 0, wx.RIGHT, 8)
            buttons.Add(close, 0)
            layout.Add(buttons, 0, wx.ALL, 8)
            visible = list(rows)

            def announce(index):
                if not visible or index < 0 or index >= len(visible):
                    sentence = 'Nincs bővítmény.'
                else:
                    row = visible[index]
                    sentence = extension_sentence(index + 1, len(visible), row['name'], row['enabled'])
                count.SetLabel(sentence)
                self.SetStatusText(sentence)
                speak_overview(sentence)

            def refill(index=0):
                items.Set([f"{row['name']}. {extension_state(row['enabled'])}" for row in visible])
                toggle.Enable(bool(visible))
                if visible:
                    items.SetSelection(min(index, len(visible) - 1))
                    announce(items.GetSelection())
                else:
                    announce(-1)

            def add_selected(event):
                if self.private:
                    self.block_private_profile('bővítmény')
                    return
                picker = wx.DirDialog(dialog, 'Bővítmény mappája',
                                      style=wx.DD_DEFAULT_STYLE | wx.DD_DIR_MUST_EXIST)
                try:
                    if picker.ShowModal() != wx.ID_OK:
                        return
                    chosen = picker.GetPath()
                finally:
                    picker.Destroy()
                added = self.add_extension(chosen)
                if added is None:
                    return
                visible[:] = saved_extensions(self.browsing.get('extensions'))
                index = next((i for i, row in enumerate(visible)
                              if row['path'].casefold() == added['path'].casefold()), 0)
                refill(index)

            def toggle_selected(event):
                if self.private:
                    self.block_private_profile('bővítmény')
                    return
                selection = items.GetSelection()
                if selection == wx.NOT_FOUND or not visible:
                    return
                row = visible[selection]
                row['enabled'] = not row['enabled']
                self.browsing['extensions'] = saved_extensions(visible)
                self.save_browsing_state()
                sentence = extension_toggled_sentence(row['name'], row['enabled'])
                self.SetStatusText(sentence)
                speak_overview(sentence)
                refill(selection)

            add.Bind(wx.EVT_BUTTON, add_selected)
            toggle.Bind(wx.EVT_BUTTON, toggle_selected)
            items.Bind(wx.EVT_LISTBOX, lambda event: announce(items.GetSelection()))
            dialog.SetSizer(layout)
            refill()
            dialog.ShowModal()
        finally:
            try:
                dialog.Destroy()
            except RuntimeError:
                pass

    def show_logins(self):
        rows = saved_logins(self.browsing.get('logins'))
        if not rows:
            self.SetStatusText('Nincs mentett belépés.')
            speak_overview('Nincs mentett belépés.')
            return
        self.present_logins(rows, fill_origin=macro_origin(self.current_url))

    def present_logins(self, rows, fill_origin=''):
        dialog = wx.Dialog(self, title='Belépések', size=(640, 480),
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        try:
            layout = wx.BoxSizer(wx.VERTICAL)
            count = wx.StaticText(dialog)
            layout.Add(count, 0, wx.ALL, 8)
            items = wx.ListBox(dialog)
            items.SetName('Belépések listája')
            layout.Add(items, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
            buttons = wx.BoxSizer(wx.HORIZONTAL)
            fill = wx.Button(dialog, label='&Kitöltés')
            delete = wx.Button(dialog, label='&Törlés')
            close = wx.Button(dialog, wx.ID_CANCEL, '&Bezárás')
            buttons.Add(fill, 0, wx.RIGHT, 8)
            buttons.Add(delete, 0, wx.RIGHT, 8)
            buttons.Add(close, 0)
            layout.Add(buttons, 0, wx.ALL, 8)
            visible = list(rows)

            def announce(index):
                if not visible or index < 0 or index >= len(visible):
                    sentence = 'Nincs mentett belépés.'
                else:
                    row = visible[index]
                    sentence = login_list_sentence(index + 1, len(visible), row['username'], row['origin'])
                count.SetLabel(sentence)
                self.SetStatusText(sentence)
                speak_overview(sentence)

            def refill(index=0):
                items.Set([f"Felhasználónév: {row['username']}. Gépnév: {login_host(row['origin'])}."
                           for row in visible])
                fill.Enable(bool(visible))
                delete.Enable(bool(visible))
                if visible:
                    items.SetSelection(min(index, len(visible) - 1))
                    announce(items.GetSelection())
                else:
                    announce(-1)

            def fill_selected(event):
                selection = items.GetSelection()
                if selection == wx.NOT_FOUND or not visible:
                    return
                row = visible[selection]
                if row['origin'] != fill_origin:
                    sentence = 'Ez a belépés másik gépnévhez tartozik.'
                    self.SetStatusText(sentence)
                    speak_overview(sentence)
                    return
                try:
                    found = script_json(self.page, LOGIN_FIELDS)
                except Exception:
                    found = None
                if not isinstance(found, dict) or found.get('password') is not True:
                    sentence = 'Ezen az oldalon nincs jelszómező.'
                    self.SetStatusText(sentence)
                    speak_overview(sentence)
                    return
                if self.fill_login(self.page, row):
                    dialog.EndModal(wx.ID_OK)

            def remove_selected(event):
                if self.private:
                    self.block_private_profile('belépés')
                    return
                selection = items.GetSelection()
                if selection == wx.NOT_FOUND or not visible:
                    return
                row = visible.pop(selection)
                self.browsing['logins'] = [
                    item for item in saved_logins(self.browsing.get('logins'))
                    if not (item['origin'] == row['origin']
                            and item['username'].casefold() == row['username'].casefold())]
                self.save_browsing_state()
                sentence = login_deleted_sentence(row['username'], row['origin'])
                self.SetStatusText(sentence)
                speak_overview(sentence)
                refill(selection)

            fill.Bind(wx.EVT_BUTTON, fill_selected)
            delete.Bind(wx.EVT_BUTTON, remove_selected)
            items.Bind(wx.EVT_LISTBOX, lambda event: announce(items.GetSelection()))
            dialog.SetSizer(layout)
            refill()
            dialog.ShowModal()
        finally:
            try:
                dialog.Destroy()
            except RuntimeError:
                pass

    def page_cookies(self, page, url, done):
        """Read the cookies the browser would send to this address, then call done once."""
        native = _native_pointer(page)
        core = _query(native, IID_WEBVIEW2) if native else None
        manager = ctypes.c_void_p()
        if core:
            try:
                if _com_call(core, 66, HRESULT, [ctypes.POINTER(ctypes.c_void_p)], [ctypes.byref(manager)]) != 0:
                    manager = ctypes.c_void_p()
            finally:
                _release(core)
        if not manager.value:
            done([])
            return

        def ready(code, cookies):
            try:
                rows = _read_cookie_list(cookies, True) if code == 0 else []
            except Exception:
                rows = []
            wx.CallAfter(_release, manager.value)
            wx.CallAfter(done, rows)

        handler = _make_handler(
            IID_COOKIE_HANDLER, ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, HRESULT, ctypes.c_void_p), ready)
        if _com_call(manager.value, 5, HRESULT, [ctypes.c_wchar_p, ctypes.c_void_p], [url, handler]) != 0:
            _release(manager.value)
            done([])

    def show_cookies(self):
        if not self.current_url:
            self.SetStatusText('Előbb nyiss meg egy weboldalt.')
            speak_overview('Előbb nyiss meg egy weboldalt.')
            return
        native = _native_pointer(self.page)
        core = _query(native, IID_WEBVIEW2) if native else None
        manager = ctypes.c_void_p()
        if core:
            try:
                if _com_call(core, 66, HRESULT, [ctypes.POINTER(ctypes.c_void_p)],
                             [ctypes.byref(manager)]) != 0:
                    manager = ctypes.c_void_p()
            finally:
                _release(core)
        if not manager.value:
            self.SetStatusText('A sütiket nem tudtam kiolvasni.')
            speak_overview('A sütiket nem tudtam kiolvasni.')
            return
        url = self.current_url
        handler = _make_handler(
            IID_COOKIE_HANDLER,
            ctypes.WINFUNCTYPE(HRESULT, ctypes.c_void_p, HRESULT, ctypes.c_void_p),
            lambda code, cookies: self._cookies_ready(manager.value, url, code, cookies),
        )
        self._cookie_handler = handler
        if _com_call(manager.value, 5, HRESULT, [ctypes.c_wchar_p, ctypes.c_void_p], [url, handler]) != 0:
            _release(manager.value)
            self.SetStatusText('A sütiket nem tudtam kiolvasni.')
            speak_overview('A sütiket nem tudtam kiolvasni.')

    def _cookies_ready(self, manager, url, code, cookies):
        rows = _read_cookie_list(cookies) if code == 0 else None
        wx.CallAfter(self.present_cookies, manager, url, rows)

    def present_cookies(self, manager, url, rows):
        try:
            host = urlsplit(url).hostname or ''
        except ValueError:
            host = ''
        if rows is None:
            _release(manager)
            self.SetStatusText('A sütiket nem tudtam kiolvasni.')
            speak_overview('A sütiket nem tudtam kiolvasni.')
            return
        if not rows:
            _release(manager)
            sentence = f'Nincs süti. Gépnév: {host}.' if host else 'Nincs süti.'
            self.SetStatusText(sentence)
            speak_overview(sentence)
            return
        dialog = wx.Dialog(self, title='Sütik', size=(640, 480),
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER)
        try:
            layout = wx.BoxSizer(wx.VERTICAL)
            count = wx.StaticText(dialog)
            layout.Add(count, 0, wx.ALL, 8)
            items = wx.ListBox(dialog)
            items.SetName('Sütik listája')
            layout.Add(items, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
            buttons = wx.BoxSizer(wx.HORIZONTAL)
            delete_one = wx.Button(dialog, label='&Törlés')
            delete_all = wx.Button(dialog, label='Összes &törlése')
            close = wx.Button(dialog, wx.ID_CANCEL, '&Bezárás')
            buttons.Add(delete_one, 0, wx.RIGHT, 8)
            buttons.Add(delete_all, 0, wx.RIGHT, 8)
            buttons.Add(close, 0)
            layout.Add(buttons, 0, wx.ALL, 8)
            visible = list(rows)

            def announce(index):
                if not visible or index < 0 or index >= len(visible):
                    sentence = f'Nincs süti. Gépnév: {host}.' if host else 'Nincs süti.'
                else:
                    row = visible[index]
                    sentence = cookie_sentence(index + 1, len(visible), row['name'], row['domain'])
                count.SetLabel(sentence)
                self.SetStatusText(sentence)
                speak_overview(sentence)

            def refill(index=0):
                items.Set([f"{row['name']}. Gépnév: {cookie_host(row['domain'])}" for row in visible])
                delete_one.Enable(bool(visible))
                delete_all.Enable(bool(visible))
                if visible:
                    items.SetSelection(min(index, len(visible) - 1))
                    announce(items.GetSelection())
                else:
                    announce(-1)

            def remove_selected(event):
                selection = items.GetSelection()
                if selection == wx.NOT_FOUND or not visible:
                    return
                row = visible.pop(selection)
                if _com_call(manager, 9, HRESULT, [ctypes.c_wchar_p, ctypes.c_wchar_p, ctypes.c_wchar_p],
                             [row['name'], row['domain'], row['path']]) != 0:
                    visible.insert(selection, row)
                    sentence = f'A süti törlése nem sikerült: {row["name"]}.'
                else:
                    sentence = cookie_deleted_sentence(row['name'], cookie_host(row['domain']))
                self.SetStatusText(sentence)
                speak_overview(sentence)
                refill(selection)

            def remove_all(event):
                total = len(visible)
                if _com_call(manager, 10, HRESULT, [], []) != 0:
                    sentence = 'A sütik törlése nem sikerült.'
                    self.SetStatusText(sentence)
                    speak_overview(sentence)
                    return
                visible.clear()
                sentence = cookies_cleared_sentence(total, host)
                self.SetStatusText(sentence)
                speak_overview(sentence)
                refill()

            delete_one.Bind(wx.EVT_BUTTON, remove_selected)
            delete_all.Bind(wx.EVT_BUTTON, remove_all)
            items.Bind(wx.EVT_LISTBOX, lambda event: announce(items.GetSelection()))
            dialog.SetSizer(layout)
            refill()
            dialog.ShowModal()
        finally:
            try:
                dialog.Destroy()
            except RuntimeError:
                pass
            _release(manager)

    def failed(self, event, page):
        if self.is_file(page, event.GetURL()):
            event.Skip()
            return
        if int(event.GetInt()) == int(web.WEBVIEW_NAV_ERR_CERTIFICATE):
            self.announce_certificate(page, event.GetURL())
            event.Skip()
            return
        cancelled = int(event.GetInt()) == int(web.WEBVIEW_NAV_ERR_USER_CANCELLED)
        if cancelled and getattr(page, 'open_file_url', '') == event.GetURL():
            event.Skip()
            return
        if event.GetURL() in (page.focus_url, page.GetCurrentURL()):
            page.focus_url = None
            page.sound_target = None
            page.overview_token = None
            category = int(event.GetInt())
            DIAG.info('navigation error category=%s', category)
            if not self.private and getattr(page, 'recorded_history_url', '') == event.GetURL():
                history = self.browsing.get('history') or []
                if history and history[0].get('url') == event.GetURL():
                    self.browsing['history'] = history[1:]
                    self.save_browsing_state()
                page.recorded_history_url = ''
            if getattr(page, 'stopped', False) or category == int(web.WEBVIEW_NAV_ERR_USER_CANCELLED):
                event.Skip()
                return
            # Edge first reports an unknown failure, retries, then names the reason.
            page.failure_token = token = uuid4().hex
            page.load_status = failure_sentence(event.GetURL(), category)
            unknown = category == int(web.WEBVIEW_NAV_ERR_OTHER)
            wx.CallLater(4000 if unknown else 300, self.announce_failure, page, token)
        event.Skip()

    def announce_failure(self, page, token):
        if self.closing or not page or getattr(page, 'failure_token', None) != token:
            return
        if page is self.page:
            self.update_tab_status()
            # Edge retries on its own; the same failure is spoken once.
            url, moment = getattr(page, 'failure_spoken', ('', 0))
            if url == page.current_url and time.monotonic() - moment < 10:
                return
            page.failure_spoken = (page.current_url, time.monotonic())
            speak_overview(page.load_status)

    def new_window(self, event, page):
        target = event.GetURL()
        blank = target in ('', 'about:blank')
        native_popup = hasattr(web, 'wxEVT_WEBVIEW_NEWWINDOW_FEATURES')
        if self.closing or page is not self.page or (not blank and not web_url(target)):
            event.Veto()
            return
        if blank and not native_popup:
            event.Veto()
            wx.CallAfter(self.open_new_window)
            return
        DIAG.info("popup requested host=%s", urlsplit(target).hostname)
        if not native_popup:
            event.Veto()
            wx.CallAfter(self.new_tab, target)
            return
        event.Skip()

    def popup_ready(self, event, opener):
        features = event.GetTargetWindowFeatures()
        child = features.GetChildWebView() if features else None
        if child is not None and child.Create(self.tabs, wx.ID_ANY, 'about:blank'):
            self.attach_tab(child, opener)
            DIAG.info('native popup attached to opener tab')

    def popup_close(self, event, child):
        if child.opener is not None:
            wx.CallLater(150, self.close_popup_tab, child)

    def close_popup_tab(self, child):
        if self.closing:
            return
        pages = [self.tabs.GetPage(i) for i in range(self.tabs.GetPageCount())]
        if child not in pages or len(pages) == 1:
            return
        opener = child.opener if child is self.page and child.opener in pages else None
        self._drop_ad_core(child)
        self.tabs.DeletePage(pages.index(child))
        if opener is not None:
            self.select_tab(self.tabs.FindPage(opener), save_address=False)
            host = urlsplit(opener.current_url).hostname
            DIAG.info('native popup closed; returned to opener host=%s', host)
            wx.CallAfter(self.announce_popup_return, opener)
        else:
            self.update_tab_status()
            DIAG.info('native background popup closed')

    def announce_popup_return(self, opener):
        if self.closing or opener is not self.page:
            return
        title = opener.tab_title
        sentence = f'A felugró lap bezárult. Eredeti lap: {title}.'
        self.SetStatusText(sentence)
        speak_overview(sentence)

    def page_map(self):
        if not self.current_url:
            return
        page = self.page
        origin = page.GetCurrentURL()
        token = json.dumps("superBrowserMap_" + uuid4().hex)
        rows = script_json(
            page,
            '(() => { const rows = ' + MAP_NODES + '.slice(0, 1000); window[' + token +
            '] = rows; return rows.map(({index, name, kind}) => ({index, name, kind})); })()',
        )
        if not rows:
            page.RunScript('delete window[' + token + ']')
            wx.MessageBox('Az oldalon nem találtam megjeleníthető elemet.', 'Oldaltérkép', parent=self)
            return
        previous = wx.Window.FindFocus()
        with wx.Dialog(self, title='Oldaltérkép', size=(720, 520),
                       style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER) as dialog:
            layout = wx.BoxSizer(wx.VERTICAL)
            layout.Add(wx.StaticText(dialog, label='&Keresés az elemek között:'), 0, wx.ALL, 8)
            query = wx.TextCtrl(dialog)
            query.SetName('Keresés az oldalelemek között')
            layout.Add(query, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
            layout.Add(wx.StaticText(dialog, label='&Elemtípus:'), 0, wx.ALL, 8)
            types = ['Minden elem', 'Címsor', 'Link', 'Gomb', 'Űrlapmező', 'Videó', 'Kép']
            category = wx.Choice(dialog, choices=types)
            category.SetName('Elemtípus')
            category.SetSelection(0)
            layout.Add(category, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
            count = wx.StaticText(dialog)
            layout.Add(count, 0, wx.ALL, 8)
            items = wx.ListBox(dialog)
            items.SetName('Oldalelemek')
            layout.Add(items, 1, wx.EXPAND | wx.LEFT | wx.RIGHT, 8)
            buttons = dialog.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL)
            jump = dialog.FindWindowById(wx.ID_OK)
            jump.SetLabel('&Ugrás az elemre')
            jump.SetDefault()
            layout.Add(buttons, 0, wx.EXPAND | wx.ALL, 8)
            visible = []
            def filter_items(event=None):
                needle = query.GetValue().strip().casefold()
                kind = category.GetStringSelection()
                visible[:] = [row for row in rows if (kind == types[0] or row['kind'] == kind)
                              and needle in row['name'].casefold()]
                items.Set([row['kind'] + ': ' + row['name'] for row in visible])
                count.SetLabel(f'{len(visible)} találat' if visible else 'Nincs találat.')
                jump.Enable(bool(visible))
                if visible:
                    items.SetSelection(0)

            def accept(event):
                if items.GetSelection() != wx.NOT_FOUND:
                    dialog.EndModal(wx.ID_OK)

            query.Bind(wx.EVT_TEXT, filter_items)
            category.Bind(wx.EVT_CHOICE, filter_items)
            items.Bind(wx.EVT_LISTBOX_DCLICK, accept)
            items.Bind(wx.EVT_CHAR_HOOK, lambda event: accept(event)
                       if event.GetKeyCode() in (wx.WXK_RETURN, wx.WXK_NUMPAD_ENTER) else event.Skip())
            dialog.SetSizer(layout)
            filter_items()
            items.SetFocus()
            accepted = dialog.ShowModal() == wx.ID_OK
            index = items.GetSelection()
        valid = page is self.page and origin == page.GetCurrentURL()
        try:
            if accepted and index != wx.NOT_FOUND:
                if valid and self.jump_to(visible[index], token):
                    return
                wx.MessageBox('Az elem időközben megváltozott, vagy nem fókuszálható. Nyisd meg újra az oldaltérképet.',
                              'Oldaltérkép', parent=self)
            if previous is not None:
                previous.SetFocus()
        finally:
            if page:
                page.RunScript('delete window[' + token + ']')

    def jump_to(self, row, token):
        self.page.SetFocus()
        return script_json(self.page, """(() => {
            const wanted = """ + json.dumps(row) + """;
            const saved = window[""" + token + """]?.find(item => item.index === wanted.index);
            const match = """ + MAP_NODES + """.find(item =>
                item.node === saved?.node && item.name === wanted.name && item.kind === wanted.kind);
            if (!match) return false;
            const node = match.node;
            if (node.tabIndex < 0 && !node.hasAttribute('tabindex')) {
                node.setAttribute('tabindex', '-1');
                node.addEventListener('blur', () => {
                    if (node.getAttribute('tabindex') === '-1') node.removeAttribute('tabindex');
                }, {once: true});
            }
            node.scrollIntoView({block: 'center'});
            node.focus({preventScroll: true});
            return document.activeElement === node;
        })()""") is True

    def article_sources(self):
        if not self.current_url:
            return
        page = self.page
        origin = page.GetCurrentURL()
        previous = wx.Window.FindFocus()
        token = json.dumps('superBrowserArticle_' + uuid4().hex)
        rows = script_json(page, '(() => { const rows = ' + ARTICLE +
                           '; window[' + token + '] = rows; return rows.map(({kind, text}) => ({kind, text})); })()')
        selection = None
        try:
            if not rows:
                wx.MessageBox('Nem találtam elkülöníthető cikket ezen az oldalon.',
                              'Oldal kivonata', parent=self)
                return
            with wx.Dialog(self, title='Oldal kivonata és keresés', size=(820, 600),
                           style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER) as dialog:
                layout = wx.BoxSizer(wx.VERTICAL)
                layout.Add(wx.StaticText(dialog, label='Kulcsszavak vagy kérdés (üresen: a cikk eleje):'),
                           0, wx.ALL, 8)
                query = wx.TextCtrl(dialog, style=wx.TE_PROCESS_ENTER)
                query.SetName('Kulcsszavak vagy kérdés')
                layout.Add(query, 0, wx.EXPAND | wx.ALL, 8)
                items = wx.ListBox(dialog)
                items.SetName('Eredeti szövegrészletek')
                layout.Add(items, 1, wx.EXPAND | wx.ALL, 8)
                detail = wx.TextCtrl(dialog, style=wx.TE_MULTILINE | wx.TE_READONLY)
                detail.SetName('A kijelölt forrásrészlet')
                layout.Add(detail, 1, wx.EXPAND | wx.ALL, 8)
                buttons = dialog.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL)
                jump = dialog.FindWindowById(wx.ID_OK)
                jump.SetLabel('Ugrás a forráshoz')
                layout.Add(buttons, 0, wx.EXPAND | wx.ALL, 8)
                indices = []

                def show_selection(event=None):
                    index = items.GetSelection()
                    detail.ChangeValue(rows[indices[index]]['text'] if index != wx.NOT_FOUND else
                                       'Nem találtam egyező szövegrészletet.')
                    detail.SetInsertionPoint(0)

                def search(event=None):
                    indices[:] = relevant_sections(rows, query.GetValue().strip())
                    items.Set([rows[index]['text'][:130] for index in indices])
                    jump.Enable(bool(indices))
                    if indices:
                        items.SetSelection(0)
                    show_selection()

                query.Bind(wx.EVT_TEXT, search)
                query.Bind(wx.EVT_TEXT_ENTER, lambda event: items.SetFocus() if indices else detail.SetFocus())
                items.Bind(wx.EVT_LISTBOX, show_selection)
                dialog.SetSizer(layout)
                search()
                query.SetFocus()
                if dialog.ShowModal() == wx.ID_OK and items.GetSelection() != wx.NOT_FOUND:
                    selection = indices[items.GetSelection()]
            if selection is not None and page is self.page and page.GetCurrentURL() == origin:
                page.SetFocus()
                found = script_json(page, """(() => {
                    const saved = window[""" + token + """]?.""" + '[' + str(selection) + ']' + """;
                    if (!saved) return false;
                    const entry = """ + ARTICLE + """.find(row => row.node === saved.node && row.text === saved.text);
                    if (!entry) return false;
                    const node = entry.node;
                    if (!node.hasAttribute('tabindex')) {
                        node.setAttribute('tabindex', '-1');
                        node.addEventListener('blur', () => node.removeAttribute('tabindex'), {once:true});
                    }
                    node.scrollIntoView({block:'center'});
                    node.focus({preventScroll:true});
                    return document.activeElement === node;
                })()""")
                if found is True:
                    return
            if selection is not None:
                wx.MessageBox('A forrásrészlet időközben megváltozott.', 'Oldal kivonata', parent=self)
        finally:
            if page:
                page.RunScript('delete window[' + token + ']')
            if selection is None and previous:
                previous.SetFocus()

    def read_page(self):
        if not self.current_url:
            wx.MessageBox('Előbb nyiss meg egy cikket vagy weboldalt.', 'Olvasónézet', parent=self)
            return
        rows = script_json(self.page, ARTICLE + ".map(({kind,text,url}) => ({kind,text,url}))")
        if not rows:
            wx.MessageBox('Ezen az oldalon nem találtam elkülöníthető cikket.', 'Olvasónézet', parent=self)
            return
        previous = wx.Window.FindFocus()
        target = None
        with wx.Dialog(self, title='Tiszta olvasónézet', size=(820, 650),
                       style=wx.DEFAULT_DIALOG_STYLE | wx.RESIZE_BORDER) as dialog:
            layout = wx.BoxSizer(wx.VERTICAL)
            blocks = wx.ListBox(dialog, choices=[row['kind'] + ': ' + row['text'][:110] for row in rows])
            blocks.SetName('Címsorok, szövegrészek és linkek')
            layout.Add(blocks, 2, wx.EXPAND | wx.ALL, 8)
            reader = wx.TextCtrl(dialog, style=wx.TE_MULTILINE | wx.TE_READONLY)
            reader.SetName('A kijelölt rész szövege')
            layout.Add(reader, 2, wx.EXPAND | wx.ALL, 8)
            status = wx.TextCtrl(dialog, style=wx.TE_READONLY)
            status.SetName('Felolvasás állapota')
            layout.Add(status, 0, wx.EXPAND | wx.ALL, 8)
            buttons = wx.BoxSizer(wx.HORIZONTAL)
            speak = wx.Button(dialog, label='&Felolvasás innen')
            stop = wx.Button(dialog, label='Felolvasás &leállítása')
            link = wx.Button(dialog, label='Link &megnyitása')
            close = wx.Button(dialog, wx.ID_CANCEL, '&Bezárás')
            for button in (speak, stop, link, close):
                buttons.Add(button, 0, wx.ALL, 5)
            layout.Add(buttons, 0, wx.ALL, 3)
            engine = None
            alive = True

            def refresh(event=None):
                row = rows[blocks.GetSelection()]
                reader.ChangeValue(row['text'])
                reader.SetInsertionPoint(0)
                link.Enable(web_url(row['url']))

            def update(data):
                if alive:
                    if data.get('error'):
                        status.ChangeValue(str(data['error']))
                    elif data.get('done'):
                        status.ChangeValue('A felolvasás véget ért.')

            def start(event):
                nonlocal engine
                try:
                    factory, voice = open_read_engine()
                    if engine is None:
                        engine = factory(on_state=lambda data: wx.CallAfter(update, data))
                    else:
                        engine.stop()
                    text = '\n\n'.join(row['text'] for row in rows[blocks.GetSelection():] if row['kind'] != 'Link')
                    engine.load(text or reader.GetValue())
                    engine.start(engine_key='magyar_helyi', voice_id=voice)
                    status.ChangeValue('A Super TTS felolvasása elindult.')
                except Exception as error:
                    status.ChangeValue(str(error))
                    status.SetFocus()

            def stop_reading(event):
                if engine is not None:
                    engine.stop()
                    status.ChangeValue('A felolvasás leállt.')

            def follow(event):
                nonlocal target
                url = rows[blocks.GetSelection()]['url']
                if web_url(url):
                    target = url
                    dialog.EndModal(wx.ID_OK)

            blocks.Bind(wx.EVT_LISTBOX, refresh)
            speak.Bind(wx.EVT_BUTTON, start)
            stop.Bind(wx.EVT_BUTTON, stop_reading)
            link.Bind(wx.EVT_BUTTON, follow)
            dialog.SetSizer(layout)
            blocks.SetSelection(0)
            refresh()
            blocks.SetFocus()
            try:
                dialog.ShowModal()
            finally:
                alive = False
                if engine is not None:
                    engine.cleanup()
        if target:
            self.focus_address()
            self.load(target)
        elif previous is not None:
            previous.SetFocus()

    def clear_tiktok_pin(self, announce=True):
        page = self.page
        if page.tiktok_pin:
            page.tiktok_pin = None
            page.RunScript('window.__superBrowserTikTokCleanup?.()')
            if announce:
                self.SetStatusText('A TikTok videórögzítése ki van kapcsolva.')

    def step_tiktok_video(self, forward):
        page = self.page
        if urlsplit(page.GetCurrentURL()).hostname not in ('www.tiktok.com', 'tiktok.com'):
            self.say('Előbb nyisd meg a TikTokot.')
            return
        direction = 'next' if forward else 'previous'
        selector = '[data-e2e="arrow-down"],button[aria-label="Next video"],button[aria-label="Következő videó"]' if forward else '[data-e2e="arrow-up"],button[aria-label="Previous video"],button[aria-label="Előző videó"]'
        candidates = f'[...document.querySelectorAll({json.dumps(selector)})].filter(n => n.getClientRects().length && !n.disabled)'
        found = script_json(page, f'{candidates}.length === 1')
        if not found:
            wx.MessageBox('A TikTok videóváltó gombja itt nem azonosítható. A váltáshoz kikapcsolhatod a videórögzítést.',
                          'TikTok', parent=self)
            return
        self.clear_tiktok_pin(announce=False)
        page.RunScriptAsync(f'{candidates}[0]?.click()')
        DIAG.info('TikTok video step requested: %s', direction)

    def tiktok_panel(self):
        page = self.page
        if urlsplit(page.GetCurrentURL()).hostname not in ('www.tiktok.com', 'tiktok.com'):
            wx.MessageBox('Előbb nyiss meg egy TikTok-videót.', 'TikTok', parent=self)
            return
        pin = page.tiktok_pin
        if not pin:
            pin=resolve_tiktok(page,True)
            if not pin:
                self.announce_download('Nincs egyértelműen kiválasztható videó. Indítsd el a kívánt videót, majd nyomj F8-at.')
                return
            page.tiktok_pin=pin
        previous = wx.Window.FindFocus()
        with wx.Dialog(self, title='TikTok – rögzített videó', size=(620, 340)) as dialog:
            layout = wx.BoxSizer(wx.VERTICAL)
            label = wx.StaticText(dialog, label='Közzétevő és leírás')
            layout.Add(label, 0, wx.ALL, 8)
            author='@'+pin['author'] if pin.get('author') else 'ismeretlen'
            note='' if pin['url'] else 'Nincs megosztható link. A lejátszó közvetlen mentése próbálható. '
            details = wx.TextCtrl(dialog, value=f"{note}Közzétevő: {author}\n{pin['description']}",
                                  style=wx.TE_READONLY | wx.TE_MULTILINE)
            details.SetName('Közzétevő és leírás')
            layout.Add(details, 1, wx.EXPAND | wx.ALL, 8)
            actions = wx.WrapSizer(wx.HORIZONTAL)
            for label, code in (
                ('Link másolása', 1), ('Letöltés a SuperDL-lel…', 2),
                ('Eredeti videó – Shift+F9', 6), ('MP3 – Ctrl+F9', 7),
                ('Formátum és mappa – Ctrl+Shift+F9', 8),
                ('Előző videó', 3), ('Következő videó', 4),
                ('Rögzítés kikapcsolása', 5), ('Bezárás', wx.ID_CANCEL),
            ):
                if code==1 and not pin['url']: continue
                button = wx.Button(dialog, wx.ID_CANCEL if code == wx.ID_CANCEL else wx.ID_ANY, label)
                button.Bind(wx.EVT_BUTTON, lambda event, result=code: dialog.EndModal(result))
                actions.Add(button, 0, wx.ALL, 4)
            layout.Add(actions, 0, wx.EXPAND | wx.ALL, 4)
            accelerators=[]
            for mods,action_id in ((0,2),(wx.ACCEL_SHIFT,6),(wx.ACCEL_CTRL,7),(wx.ACCEL_CTRL|wx.ACCEL_SHIFT,8)):
                command=wx.NewIdRef()
                dialog.Bind(wx.EVT_MENU,lambda e,result=action_id:dialog.EndModal(result),id=command)
                accelerators.append((mods,wx.WXK_F9,command))
            dialog.SetAcceleratorTable(wx.AcceleratorTable(accelerators))
            dialog.SetSizer(layout)
            details.SetFocus()
            action = dialog.ShowModal()
        if previous:
            previous.SetFocus()
        if action == 1:
            self.copy_url(pin['url'])
        elif action in (2,6,7,8):
            self.download_media(mode={2:'default',6:'original',7:'mp3',8:'choose'}[action])
        elif action in (3, 4):
            self.step_tiktok_video(action == 4)
        elif action == 5:
            self.clear_tiktok_pin()

    def site_macros(self, origin):
        return self.browsing['site_macros'].setdefault(origin, {})

    def assist_on_page(self):
        page = self.page
        origin = macro_origin(page.GetCurrentURL())
        if not origin:
            wx.MessageBox('Előbb nyiss meg egy weboldalt.', 'Segíts az oldalon', parent=self)
            return
        steps = []
        while macro_origin(page.GetCurrentURL()) == origin and len(steps) < 10:
            with wx.TextEntryDialog(self, 'Írd be a keresett gomb, hivatkozás vagy mező nevét, akár csak egy részét. '
                                    'Üresen hagyva az oldal összes elemét felsorolom.', 'Segíts az oldalon') as dialog:
                if dialog.ShowModal() != wx.ID_OK:
                    break
                query = dialog.GetValue()
            step = self.activate_macro_control(page, query=query)
            if step is None:
                break
            steps.append(step)
            if macro_origin(page.GetCurrentURL()) != origin or wx.MessageBox(
                    'Szeretnél még egy lépést hozzáadni?', 'Műveletsor',
                    wx.YES_NO | wx.NO_DEFAULT, parent=self) != wx.YES:
                break
        if steps and wx.MessageBox('Elmented az elvégzett lépéseket műveletsorként?',
                                   'Műveletsor mentése', wx.YES_NO | wx.NO_DEFAULT,
                                   parent=self) == wx.YES:
            with wx.TextEntryDialog(self, 'A műveletsor neve', 'Műveletsor mentése') as dialog:
                if dialog.ShowModal() == wx.ID_OK:
                    name = dialog.GetValue().strip()[:100]
                    macros = self.site_macros(origin)
                    if name and (name not in macros or wx.MessageBox(
                            'Már van ilyen nevű műveletsor. Felülírod?', 'Műveletsor',
                            wx.YES_NO | wx.NO_DEFAULT, parent=self) == wx.YES):
                        macros[name] = steps
                        self.save_browsing_state()

    def activate_macro_control(self, page, *, query='', expected=None):
        token = json.dumps('superBrowserMacro_' + uuid4().hex)
        start_url = page.GetCurrentURL()
        rows = script_json(page, MACRO_CONTROLS.replace('__TOKEN__', token))
        rows = rows if isinstance(rows, list) else []
        try:
            if expected is None:
                if not rows:
                    wx.MessageBox('Ezen az oldalon nem találtam megnevezett gombot, hivatkozást vagy mezőt. '
                                  'Ha az oldal még töltődik, várj egy kicsit, és próbáld újra.',
                                  'Segíts az oldalon', parent=self)
                    return None
                indexes = find_macro_controls(rows, query)
                heading = f'{len(indexes)} találat. Válassz a nyilakkal, majd nyomj Entert.'
                if not indexes:
                    indexes = list(range(len(rows)))
                    heading = ((f'Nincs ilyen nevű elem: {query.strip()}. ' if query.strip() else '')
                               + f'Az oldal összes eleme, {len(rows)} darab. Válassz a nyilakkal, majd nyomj Entert.')
                with wx.SingleChoiceDialog(self, heading, 'Segíts az oldalon',
                                           [control_label(rows[i]) for i in indexes]) as dialog:
                    if dialog.ShowModal() != wx.ID_OK:
                        return None
                    index = indexes[dialog.GetSelection()]
            else:
                indexes = [i for i, row in enumerate(rows) if row == expected]
                if len(indexes) != 1:
                    wx.MessageBox('A mentett vezérlő hiányzik vagy több ilyen nevű találat van.',
                                  'A műveletsor megállt', parent=self)
                    return None
                index = indexes[0]
            step = rows[index]
            if re.search(r'\b(fizetés|fizetek|fizetés véglegesítése|pay|place order|confirm booking|foglalás véglegesítése|megrendelés|utalás|törlés|delete)\b', step['name'], re.IGNORECASE):
                wx.MessageBox('Ezt a műveletet közvetlenül a weboldalon hagyd jóvá.',
                              'Kézi jóváhagyás szükséges', parent=self)
                return None
            if wx.MessageBox(f"Aktiválod ezt: {step['name']}?", 'Művelet jóváhagyása',
                             wx.YES_NO | wx.NO_DEFAULT, parent=self) != wx.YES:
                return None
            if page is not self.page or page.GetCurrentURL() != start_url:
                wx.MessageBox('Az oldal megváltozott. Indítsd újra a keresést.',
                              'Művelet megszakítva', parent=self)
                return None
            clicked = script_json(page, f"""(() => {{
                const state = window[{token}];
                const row = state?.rows[{index}];
                if (!row?.node.isConnected || !state.usable(row.node) ||
                    state.label(row.node) !== row.name || state.role(row.node) !== row.role) return false;
                if (state.field(row.node) && !row.node.matches('[type="checkbox"],[type="radio"]')) row.node.focus();
                else row.node.click();
                return true;
            }})()""")
            if not clicked:
                wx.MessageBox('Az aktiválás nem igazolható. Ellenőrizd az oldalt.',
                              'Művelet megszakítva', parent=self)
                return None
        finally:
            page.RunScript(f'delete window[{token}]')
        if page.GetCurrentURL() != start_url:
            evidence = 'Az oldal címe megváltozott.'
        else:
            evidence = 'A kattintást elküldtem. A művelet eredménye külön ellenőrzést igényel.'
        if wx.MessageBox(f'{evidence} A kívánt lépés megtörtént?',
                         'Eredmény ellenőrzése', wx.YES_NO | wx.NO_DEFAULT, parent=self) != wx.YES:
            return None
        return step

    def show_macros(self):
        page = self.page
        origin = macro_origin(page.GetCurrentURL())
        macros = self.site_macros(origin) if origin else {}
        if not macros:
            wx.MessageBox('Ehhez a webhelyhez még nincs mentett műveletsor. Az Eszközök menüben válaszd a Segíts az oldalon parancsot.',
                          'Műveletsorok', parent=self)
            return
        names = sorted(macros, key=str.casefold)
        with wx.SingleChoiceDialog(self, 'Válassz műveletsort.',
                                   'Műveletsorok', names) as dialog:
            if dialog.ShowModal() != wx.ID_OK:
                return
            name = names[dialog.GetSelection()]
        with wx.SingleChoiceDialog(self, name, 'Műveletsor kezelése',
                                   ['Indítás', 'Átnevezés', 'Törlés']) as dialog:
            dialog.SetSelection(0)
            if dialog.ShowModal() != wx.ID_OK:
                return
            action = dialog.GetSelection()
        if action == 1:
            with wx.TextEntryDialog(self, 'Új név', 'Műveletsor átnevezése', name) as dialog:
                if dialog.ShowModal() == wx.ID_OK:
                    new_name = dialog.GetValue().strip()[:100]
                    if new_name and new_name not in macros:
                        macros[new_name] = macros.pop(name)
                        self.save_browsing_state()
                    elif new_name != name:
                        wx.MessageBox('Adj meg egy egyedi nevet.', 'Műveletsor átnevezése', parent=self)
            return
        if action == 2:
            if wx.MessageBox(f'Törlöd ezt a mentett műveletsort: {name}?',
                             'Műveletsor törlése', wx.YES_NO | wx.NO_DEFAULT, parent=self) == wx.YES:
                del macros[name]
                self.save_browsing_state()
            return
        for step in macros[name]:
            if macro_origin(page.GetCurrentURL()) != origin:
                wx.MessageBox('A műveletsor másik webhelyre ért, ezért megállt.',
                              'Műveletsorok', parent=self)
                return
            if self.activate_macro_control(page, expected=step) is None:
                return
        self.say('A műveletsor befejeződött.')

    def reset_download_defaults(self, event):
        self.browsing.pop('download_defaults', None)
        self.say('A következő letöltésnél ismét megadhatod a mappát és a formátumot.')
        self.save_browsing_state()

    def choose_download_folder(self, *, once=False, initial=None):
        with wx.Dialog(self, title='Letöltési mappa') as dialog:
            layout = wx.BoxSizer(wx.VERTICAL)
            layout.Add(wx.StaticText(dialog, label='Hová mentse a SuperDL a fájlt?'), 0, wx.ALL, 10)
            picker = wx.DirPickerCtrl(dialog, path=initial or self.last_download_folder or '',
                                      style=wx.DIRP_USE_TEXTCTRL | wx.DIRP_DIR_MUST_EXIST)
            picker.SetName('Letöltési mappa')
            picker.GetTextCtrl().SetName('Letöltési mappa')
            layout.Add(picker, 0, wx.EXPAND | wx.LEFT | wx.RIGHT, 10)
            remember = wx.CheckBox(dialog, label='Jegyezze meg. Legközelebb kérdés nélkül töltsön le.')
            if once:
                remember.Hide()
                layout.Add(wx.StaticText(dialog, label='Csak erre a letöltésre érvényes.'), 0, wx.ALL, 10)
            else:
                layout.Add(remember, 0, wx.ALL, 10)
            layout.Add(dialog.CreateStdDialogButtonSizer(wx.OK | wx.CANCEL), 0, wx.EXPAND | wx.ALL, 10)
            dialog.SetSizerAndFit(layout)
            picker.GetTextCtrl().SetFocus()

            def validate(event):
                folder = picker.GetPath().strip()
                if folder and Path(folder).is_absolute() and Path(folder).is_dir():
                    event.Skip()
                else:
                    wx.MessageBox('Válassz egy létező mappát.', 'Letöltési mappa', parent=dialog)

            dialog.Bind(wx.EVT_BUTTON, validate, id=wx.ID_OK)
            if dialog.ShowModal() == wx.ID_OK:
                return picker.GetPath().strip(), remember.GetValue()
        return None

    def file_folder(self):
        folder = Path(getattr(self, 'file_download_folder', None) or (Path.home() / 'Downloads'))
        folder.mkdir(parents=True, exist_ok=True)
        return folder.resolve()

    def announce_download(self, sentence):
        if self.closing:
            return
        self.SetStatusText(sentence)
        speak_overview(sentence)

    def print_page(self):
        """Print the open page and say its name, or its address when it has no name."""
        if self.closing:
            return
        page = self.page
        title = getattr(page, 'tab_title', '') or ''
        url = page.current_url or ''
        sentence = print_sentence(title, url)
        self.SetStatusText(sentence)
        speak_overview(sentence)
        if print_target(title, url) is None:
            return
        try:
            page.Print()
        except (AttributeError, NotImplementedError, RuntimeError):
            failed = print_fail_sentence(title, url)
            self.SetStatusText(failed)
            speak_overview(failed)

    def download_file(self):
        """Download the focused link, or the open page when no link is focused."""
        if not self.current_url:
            self.announce_download('Előbb nyiss meg egy weboldalt.')
            return
        info = script_json(self.page, """(() => {
            const node = document.activeElement;
            const link = node instanceof Element ? node.closest('a[href]') : null;
            if (link) return {url: link.href, name: link.getAttribute('download') || ''};
            return {url: location.href, name: ''};
        })()""")
        if not isinstance(info, dict):
            self.announce_download('A fájl címét nem tudtam kiolvasni.')
            return
        self.start_file_download(info.get('url') or '', info.get('name') or '')

    def offer_file(self, page, url, suggested=''):
        """Ask before a page starts a download. Pages can send this request on their own."""
        if self.closing or not page or page is not self.page or getattr(self, 'file_question_open', False):
            return
        if not web_url(url):
            self.announce_download('Ez a cím nem tölthető le.')
            return
        self.file_question_open = True
        try:
            choice = self.ask_file(url, suggested)
        finally:
            self.file_question_open = False
        if self.closing or not page or page is not self.page:
            return
        if choice == 'open':
            self.open_file(page, url)
        elif choice == 'save':
            self.start_file_download(url, suggested)
        else:
            page.SetFocus()

    def open_file(self, page, url):
        page.open_file_url = url
        page.focus_url = url
        page.load_status = 'Betöltés…'
        page.SetFocus()
        # The refused navigation must finish first, or Edge drops the new one with it.
        wx.CallLater(250, self.load_filtered, page, url, time.monotonic() + 1.5)

    def ask_file(self, url, suggested=''):
        name = safe_filename(suggested) if str(suggested or '').strip() else filename_from_url(url)
        extensions = {name_extension(name), name_extension(urlsplit(url).path)}
        program = bool(extensions & PROGRAM_EXTENSIONS)
        viewable = not program and bool(extensions & VIEWABLE_EXTENSIONS)
        sentence = f'Fájl: {name}. Webhely: {urlsplit(url).hostname}.'
        if program:
            sentence += ' Ez program is lehet. Csak akkor töltsd le, ha megbízol a webhelyben.'
        self.SetStatusText(sentence)
        if not reader_running():
            speak_overview(sentence)
        with wx.Dialog(self, title='Fájl megnyitása vagy letöltése') as dialog:
            layout = wx.BoxSizer(wx.VERTICAL)
            layout.Add(wx.StaticText(dialog, label=sentence), 0, wx.ALL, 12)
            buttons = wx.BoxSizer(wx.HORIZONTAL)
            view = None
            if viewable:
                view = wx.Button(dialog, wx.ID_OPEN, '&Megnyitás')
                buttons.Add(view, 0, wx.RIGHT, 8)
                view.Bind(wx.EVT_BUTTON, lambda event: dialog.EndModal(wx.ID_OPEN))
            save = wx.Button(dialog, wx.ID_SAVE, '&Letöltés')
            save.Bind(wx.EVT_BUTTON, lambda event: dialog.EndModal(wx.ID_SAVE))
            buttons.Add(save, 0, wx.RIGHT, 8)
            cancel = wx.Button(dialog, wx.ID_CANCEL, 'Mé&gse')
            buttons.Add(cancel, 0)
            layout.Add(buttons, 0, wx.ALIGN_RIGHT | wx.ALL, 12)
            dialog.SetSizerAndFit(layout)
            default = cancel if program else view or save
            dialog.SetDefaultItem(default)
            default.SetFocus()
            return {wx.ID_OPEN: 'open', wx.ID_SAVE: 'save'}.get(dialog.ShowModal())

    def start_file_download(self, url, suggested=''):
        """Save an ordinary file. This is separate from the SuperDL media handoff."""
        if not web_url(url):
            self.announce_download('Ez a cím nem tölthető le.')
            return
        try:
            folder = self.file_folder()
        except OSError:
            self.announce_download('A letöltési mappa nem használható.')
            return
        key = (url, str(folder).casefold())
        if key in self.file_jobs:
            self.announce_download('Ez a fájl már töltődik.')
            return
        fallback = safe_filename(suggested) if str(suggested or '').strip() else filename_from_url(url)
        self.file_jobs[key] = f'Fájl – {fallback} – {folder}'
        expected = bool({name_extension(fallback), download_extension(url)} & set(DOWNLOAD_EXTENSIONS))
        page = self.page
        headers = {'User-Agent': 'SuperBrowser'}
        origin = macro_origin(page.current_url or '')
        if origin and not (origin.startswith('https:') and url.startswith('http:')):
            headers['Referer'] = origin + '/'
        agent = browser_agent(page)
        if agent and agent.isascii() and agent.isprintable():
            headers['User-Agent'] = agent

        def work(cookies):
            path = None
            name = fallback
            try:
                request = urllib.request.Request(url, headers=headers)
                opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cookie_jar(cookies)))
                with opener.open(request, timeout=120) as response:
                    kind = response.headers.get_content_type()
                    if expected and kind in ('text/html', 'application/xhtml+xml'):
                        raise NotAFile()
                    name = filename_from_header(response.headers.get('Content-Disposition')) or fallback
                    path = unique_file(folder, name)
                    name = path.name
                    wx.CallAfter(self.announce_download, download_start_sentence(name, folder))
                    length = response.headers.get('Content-Length')
                    received = 0
                    with path.open('wb') as handle:
                        while True:
                            chunk = response.read(64 * 1024)
                            if not chunk:
                                break
                            handle.write(chunk)
                            received += len(chunk)
                    if length and length.isdecimal() and received != int(length):
                        raise OSError('incomplete download')
                wx.CallAfter(self.finish_file_download, key, name, path, '')
            except NotAFile:
                wx.CallAfter(self.file_was_page, key, name, page, url)
            except Exception as error:
                if path is not None:
                    try:
                        path.unlink()
                    except OSError:
                        pass
                DIAG.info('file download failed: %s', error.__class__.__name__)
                wx.CallAfter(self.finish_file_download, key, name, None, download_fail_sentence(name))

        self.page_cookies(page, url, lambda cookies: threading.Thread(
            target=work, args=(cookies,), daemon=True).start())

    def file_was_page(self, key, name, page, url):
        if self.closing:
            return
        sentence = f'Nem mentettem el: {name}. A webhely fájl helyett weboldalt küldött. Lehet, hogy be kell lépni.'
        self.finish_file_download(key, name, None, sentence)
        if page and page is self.page and self.confirm_sentence('Megnyissam a kapott weboldalt?', 'Weboldal érkezett'):
            self.open_file(page, url)

    def finish_file_download(self, key, name, path, failure):
        if self.closing:
            return
        label = self.file_jobs.pop(key, f'Fájl – {name}')
        if failure:
            self.download_history.append(f'{label}. {failure}')
            sentence = failure
        else:
            sentence = download_done_sentence(name, path)
            self.download_history.append(f'{label}. {sentence}')
            self.last_download_folder = str(path.parent)
        del self.download_history[:-20]
        self.announce_download(sentence)

    def player_transfer(self,page,row,folder,audio,cli,finish,fallback):
        token='sbMedia_'+uuid4().hex
        path=Path(folder)/(token+'.part')
        try: stream=path.open('xb')
        except OSError:
            finish('Nem tudok fájlt létrehozni a célmappában.',False)
            return
        transfers=self.player_transfers
        seq=0
        last=time.monotonic()
        def discard():
            try:
                stream.close()
                path.unlink(missing_ok=True)
            except OSError: DIAG.warning('media temporary file cleanup failed')
        def end(error=None):
            if not transfers.pop(token,None): return
            try: stream.close()
            except OSError: error='write'
            if error:
                discard()
                if page and not self.closing:
                    page.RunScriptAsync(f'window["{token}"]?.(-1)')
                DIAG.info('player transfer failure=%s',error if error in ('401','403','404','page','fetch','write','timeout','closed') else 'other')
                if self.closing: return
                if error=='fetch' and (row['src'].startswith('blob:') or urlsplit(row['src']).netloc!=urlsplit(origin).netloc):
                    fallback()
                    return
                finish({'401':'A média eléréséhez bejelentkezés szükséges.',
                        '403':'A webhely megtagadta a média letöltését.',
                        '404':'A média már nem elérhető.',
                        'page':'A lejátszó címe weboldalt vagy lejátszási listát adott vissza.',
                        'write':'A média mentése nem sikerült. Ellenőrizd a szabad helyet.',
                        'closed':'A letöltés megszakadt, mert a lejátszó lapja bezárult vagy megváltozott.',
                        'limit':'A fájl meghaladja a közvetlen mentés 4 GB-os határát.',
                        'timeout':'A lejátszó nem válaszolt időben.'}.get(error,'A lejátszó forrása nem kérhető le közvetlenül.'),False)
                return
            def convert():
                try:
                    dest=finish_player_file(path,folder,str(row.get('title') or 'Média'),audio,cli)
                    wx.CallAfter(finish,'Elkészült: '+dest.name,True)
                except ValueError as exc:
                    DIAG.warning('F9 media rejected: %s',str(exc)[:155])
                    wx.CallAfter(finish,str(exc),False)
                except (OSError,subprocess.SubprocessError) as exc:
                    DIAG.warning('F9 media processing error=%s',type(exc).__name__)
                    wx.CallAfter(finish,'A mentés vagy az átalakítás sikertelen.',False)
                finally: discard()
            threading.Thread(target=convert,daemon=True).start()
        def receive(msg):
            nonlocal seq,last
            if 'error' in msg: return end(str(msg['error']))
            if msg.get('seq')!=seq: return end('sequence')
            if msg.get('done') is True:
                mime=str(msg.get('mime',''))
                DIAG.info('F9 response mime=%s',mime if re.fullmatch('[a-z0-9.+-]{1,16}/[a-z0-9.+-]{1,48}',mime) else 'unknown')
                return end()
            try:
                if not isinstance(msg.get('bytes'),str) or len(msg['bytes'])>262144: return end('sequence')
                stream.write(base64.b64decode(msg['bytes'],validate=True))
                if stream.tell()>4*1024**3: return end('limit')
            except (OSError,ValueError,TypeError,KeyError): return end('write')
            seq+=1
            last=time.monotonic()
            page.RunScriptAsync(f'window["{token}"]?.({seq})')
        origin=page.GetCurrentURL()
        def watch():
            if token not in transfers: return
            if self.closing or not page or page.GetCurrentURL()!=origin: return end('closed')
            if time.monotonic()-last>45: return end('timeout')
            wx.CallLater(2000,watch)
        transfers[token]=(page,receive,end)
        watch()
        if token in transfers:
            page.RunScriptAsync(PLAYER_FETCH.replace('__ID__',json.dumps(token)).replace('__SRC__',json.dumps(row['src'])))



    def download_media(self, url=None, *, mode='default', retry_scan=True):
        page=self.page
        rows=[]
        source=None
        page_url=self.current_url
        title = 'Letöltés a SuperDL-lel'
        if not web_url(url or self.current_url):
            wx.MessageBox('Előbb nyisd meg a média weboldalát.', title, parent=self)
            return
        is_tiktok=urlsplit(page_url).hostname in ('www.tiktok.com','tiktok.com')
        if url is None and is_tiktok:
            pin=page.tiktok_pin
            if pin and pin.get('url'):
                url=pin['url']
            elif not pin and tiktok_video(page_url):
                url=tiktok_video(page_url)[0]
            else:
                result=resolve_tiktok(page)
                if pin and (not result or pin.get('src')!=result.get('src')):
                    self.announce_download('A rögzített videó megváltozott. Oldd fel a rögzítést az F8 menüjében.')
                    return
                if result and result['url']:
                    url=result['url']
                elif result and (web_url(result['src']) or result['src'].startswith('blob:')):
                    if result['protected'] or result['live']:
                        self.announce_download('Védett videó vagy élő adás nem menthető.')
                        return
                    source=result
                    url=result['src']
                elif retry_scan:
                    def retry_tiktok():
                        if not self.closing and page and page is self.page and self.current_url==page_url:
                            self.download_media(mode=mode,retry_scan=False)
                    wx.CallLater(350,retry_tiktok)
                    return
                else:
                    self.announce_download('A TikTok nem adott egyértelmű videócímet vagy menthető forrást.')
                    return
        if url is None and not tiktok_video(page_url):
            rows=player_rows(page)
            if not rows and retry_scan:
                def rescan():
                    if not self.closing and page and page is self.page and self.current_url==page_url:
                        self.download_media(mode=mode,retry_scan=False)
                wx.CallLater(220,rescan)
                return
            active=[r for r in rows if r.get('playing')]
            audible=[r for r in active if r.get('audible')]
            candidates=audible or active
            if not candidates and len(rows)==1 and rows[0]['src'].startswith(('http://','https://')):
                candidates=rows
            DIAG.info('F9 players=%d active=%d audible=%d',len(rows),len(active),len(audible))
            if len(candidates)>1:
                labels=[f"{i}. {'Hang' if r.get('kind')=='audio' else 'Videó'} – {r.get('title','')}" for i,r in enumerate(candidates,1)]
                with wx.SingleChoiceDialog(self,'Melyik lejátszót szeretnéd letölteni?',title,labels) as dlg:
                    dlg.SetSelection(0)
                    if dlg.ShowModal()!=wx.ID_OK: return
                    candidates=[candidates[dlg.GetSelection()]]
            if candidates:
                r=candidates[0]
                src=r['src']
                if r.get('protected') or (r.get('live') and not src.startswith('blob:')):
                    self.announce_download('Védett médiát nem lehet menteni.' if r.get('protected') else 'Ez élő adás. Az F9 véges médiafájlokat ment.')
                    return
                if ((web_url(src) or src.startswith('blob:')) and
                    not urlsplit(src).path.lower().endswith(('.m3u8','.mpd'))):
                    source=r
                    url=src
        episode = patria_episode(page, page_url) if url is None and not is_tiktok and not rows else ""
        if episode:
            url = page_url
            DIAG.info("F9 embedded podcast: Patria")
        if len(self.media_jobs) >= 3:
            wx.MessageBox('Három letöltés már fut. Várd meg, amíg az egyik befejeződik.', title, parent=self)
            return
        cli = Path.home() / 'AppData' / 'Local' / 'Programs' / 'SuperDL' / 'SuperDL-cli.exe'
        engine = core_downloader()
        if not engine and not cli.is_file() and not source and not episode:
            wx.MessageBox('A SuperDL letöltője nem érhető el. Nyisd meg a böngészőt a SuperDL Eszközök menüjéből.', title, parent=self)
            return
        defaults = self.browsing.get('download_defaults')
        saved = bool(defaults and Path(defaults['folder']).is_dir())
        automatic = saved and mode != 'choose'
        if mode == 'default' and not saved:
            if url is None:
                choices = media_choices(self.page, self.current_url)
                with wx.SingleChoiceDialog(self, 'Válaszd ki, melyik címet adod át a letöltőnek.',
                                           title, [f'{label}: {url}' for label, url in choices]) as dialog:
                    dialog.SetSelection(0)
                    if dialog.ShowModal() != wx.ID_OK:
                        return
                    url = choices[dialog.GetSelection()][1]
        else:
            url = url or self.current_url
            video = tiktok_video(url)
            if video:
                url = video[0]
        if episode:
            audio = True
        elif mode in ('mp3', 'original'):
            audio = mode == 'mp3'
        elif automatic:
            audio = defaults['audio']
        else:
            with wx.SingleChoiceDialog(self, 'Válaszd ki a letöltés formáját.', title,
                                       ['Videó vagy eredeti fájl', 'Csak hang (MP3)']) as dialog:
                dialog.SetSelection(int(bool(saved and defaults['audio'])))
                if dialog.ShowModal() != wx.ID_OK:
                    return
                audio = dialog.GetSelection() == 1
        if automatic:
            folder = defaults['folder']
        else:
            selection = self.choose_download_folder(once=bool(episode) or mode != 'default',
                                                    initial=defaults['folder'] if saved else None)
            if selection is None:
                return
            folder, remember = selection
            if remember and not episode and mode == 'default':
                self.browsing['download_defaults'] = {'folder': folder, 'audio': audio}
                self.save_browsing_state()
        self.last_download_folder = folder
        job = (url, str(Path(folder).resolve()).casefold(), audio)
        if job in self.media_jobs:
            wx.MessageBox('Ez a letöltés már fut ebbe a mappába.', title, parent=self)
            return
        if source and (page is not self.page or page.GetCurrentURL()!=page_url):
            self.announce_download('A lejátszó lapja megváltozott. Nyomd meg újra az F9-et.')
            return
        args = download_args(cli, folder, page_url if source else url, audio)
        label = f"{'MP3' if audio else 'Videó vagy eredeti fájl'} – {urlsplit(page_url if source else url).hostname} – {folder}"
        self.media_jobs[job] = label
        self.SetStatusText('A letöltő indítása…')
        DIAG.info('download requested: active=%d host=%s', len(self.media_jobs), urlsplit(page_url if source else url).hostname)

        def work_in_core():
            if not source:
                wx.CallAfter(started)
            try:
                message, succeeded = core_download(engine, page_url if source else url, folder, audio,
                                                   lambda: self.closing)
            except Exception as error:
                DIAG.exception('core download failed')
                message, succeeded = f'A letöltés nem sikerült: {error}'[:400], False
            wx.CallAfter(finish, message, succeeded)

        def work():
            for attempt in (1, 2):
                try:
                    process = subprocess.Popen(args, stdin=subprocess.DEVNULL,
                                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                               creationflags=subprocess.CREATE_NO_WINDOW)
                except OSError as error:
                    DIAG.warning('download process failed to start: errno=%s', error.errno)
                    wx.CallAfter(finish, f'A SuperDL letöltője nem indult el: {error}', False)
                    return
                if attempt == 1 and not source:
                    wx.CallAfter(started)
                # Retain only the tail in memory. Never log URLs or raw CLI output.
                tail = b''
                with process.stdout as output:
                    while chunk := output.read(16384):
                        tail = (tail + chunk)[-65536:]
                code = process.wait()
                reason, retry = download_result(code, tail)
                DIAG.info('download process exited: code=%d attempt=%d reason=%s', code, attempt, reason)
                if attempt == 1 and retry and not self.closing:
                    wx.CallAfter(retrying)
                    time.sleep(3)
                    if self.closing:
                        return
                    continue
                message = reason if not code else f'{reason} Hibakód: {code}.'
                wx.CallAfter(finish, message, code == 0)
                return

        def retrying():
            if not self.closing:
                self.SetStatusText('Kapcsolati hiba. A letöltést újrapróbálom.')

        def started():
            if self.closing:
                return
            self.SetStatusText(f'Elindult a letöltő. Futó letöltések: {len(self.media_jobs)}.')
            self.play_download_cue('download-start')

        def finish(message, succeeded):
            if self.closing:
                return
            DIAG.info('F9 media finished success=%s',succeeded)
            self.media_jobs.pop(job, None)
            self.download_history.append(f'{label}. {message}')
            del self.download_history[:-20]
            self.SetStatusText(f'{message} Futó letöltések: {len(self.media_jobs)}.')
            if succeeded:
                self.play_download_cue('download-done')
                if source and automatic: speak_overview(message)
            else:
                self.play_download_cue('download-error')
                if automatic:
                    speak_overview(message)
            if not automatic:
                wx.MessageBox(f'{message}\nCélmappa: {folder}', title, parent=self)

        def run_cli():
            if is_tiktok and source:
                finish('A TikTok nem ad közvetlenül menthető fájlt. Nyisd meg a videó saját oldalát.',False)
                return
            threading.Thread(target=work_in_core if engine else work, daemon=True).start()
        def podcast_worker():
            try:
                dest = save_patria_episode(episode, folder, cli, lambda: self.closing)
            except Exception as exc:
                DIAG.warning("Patria podcast: %s", type(exc).__name__)
                msg = str(exc) if type(exc) is ValueError else "A Pátria hangfájlját nem sikerült letölteni."
                wx.CallAfter(finish, msg, False)
            else:
                wx.CallAfter(finish, f"A Pátria adása elmentve: {dest}", True)

        if episode:
            started()
            self.announce_download("Pátria Rádió. A beágyazott műsor keresése a nyilvános podcastok között.")
            threading.Thread(target=podcast_worker, daemon=True).start()
        elif source:
            started()
            self.announce_download(('MP3' if audio else 'Eredeti média') + ' mentése elindult. A lapot hagyd nyitva.')
            DIAG.info('F9 player transfer type=%s', 'blob' if url.startswith('blob:') else 'direct')
            self.player_transfer(page,source,folder,audio,cli,finish,run_cli)
        else:
            run_cli()

    def copy_url(self, url=None):
        url = url or self.current_url
        if url and wx.TheClipboard.Open():
            try:
                if wx.TheClipboard.SetData(wx.TextDataObject(url)):
                    self.say('Az oldal címe a vágólapra került.')
            finally:
                wx.TheClipboard.Close()


def main():
    args = sys.argv[1:]
    if '--diagnose' in args:
        logging.basicConfig(filename=Path(__file__).with_name('super-browser-navigation.log'),
                            encoding='utf-8', level=logging.INFO,
                            format='%(asctime)s %(message)s')
        DIAG.info('browser started')
    app = wx.App(False)
    # Keep the existing standalone wx profile even if the script is renamed.
    app.SetAppName('window')
    if not web.WebView.IsBackendAvailable(web.WebViewBackendEdge):
        wx.MessageBox('A Microsoft Edge WebView2 futtatókörnyezet szükséges.', 'Super Browser')
        return
    target = next((arg for arg in args if web_url(arg)), None)
    frame = Browser(start_url=target)
    frame.Show()
    app.MainLoop()


if __name__ == '__main__':
    main()
