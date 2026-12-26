import json, time, threading, urllib.request, re
from pathlib import Path
from urllib.parse import urlsplit, quote_plus, urljoin
from uuid import uuid4
from concurrent.futures import ThreadPoolExecutor
from . import namedays, weather

HOME = 'super://home'
FILE = Path.home()/'.superdl'/'super-start.json'
CACHE = FILE.with_name('super-start-cache.json')
ENGINES = [
 ['Google','g','https://www.google.com/search?q={q}'],
 ['Bing','b','https://www.bing.com/search?q={q}'],
 ['DuckDuckGo','ddg','https://duckduckgo.com/?q={q}'],
 ['Brave Search','br','https://search.brave.com/search?q={q}'],
 ['YouTube','yt','https://www.youtube.com/results?search_query={q}'],
 ['Wikipédia','wiki','https://hu.wikipedia.org/w/index.php?search={q}']]
FEEDS = [['24.hu','https://24.hu/feed/'],['Index','https://index.hu/24ora/rss/'],
         *[[f'Index • {label}',f'https://index.hu/{slug}/rss/'] for slug,label in
          [('belfold','Belföld'),('kulfold','Külföld'),('tech','Technológia'),('kultur','Kultúra'),('sport','Sport')]],['MVGYOSZ • vakügy','https://www.mvgyosz.hu/feed/']]
SECTIONS = dict(day='Névnaptár és időjárás',fav='Kedvencek',news='Hírek',media='Rádiók és podcastok',notes='Jegyzet és emlékeztetők',tools='Gyorsműveletek')
def defaults():
    return dict(name='',city='',engine='g',custom=[],feeds=[],fav=[],media=[],note='',tasks=[],
                order=list(SECTIONS),hidden=[],collapsed=[])
def valid(url):
    try:
        p=urlsplit(url)
        return bool(p.hostname and p.scheme in ('http','https') and p.username is None and
                    not re.search(r'[\s\\\x00-\x1f]',url) and p.port != 0)
    except ValueError:
        return False

def clean(raw):
    d=defaults()
    for key,v in d.items():
        x=raw.get(key,v)
        if type(x)!=type(v) or len(x)>(12000 if key=='note' else 120):
            raise ValueError(key)
        d[key]=x
    if sorted(d['order'])!=sorted(SECTIONS) or any(x not in SECTIONS for x in d['hidden']+d['collapsed']):
        raise ValueError('Szakaszok')
    keys={r[1] for r in ENGINES}
    for key,n in [('custom',3),('feeds',2),('fav',3),('media',3),('tasks',2)]:
        for row in d[key]:
            if not isinstance(row,list) or len(row)!=n or not all(isinstance(s,str) and len(s)<=2048 for s in row) or not row[0].strip():
                raise ValueError('Hiányos sor')
            if key=='tasks':
                if not re.fullmatch(r'\d{4}-\d\d-\d\d',row[1]): raise ValueError('Dátum')
            elif key=='custom':
                name,k,url=row
                if k in keys or not re.fullmatch('[a-z0-9_-]+',k) or not valid(url) or url.count('{q}')!=1 or '{q}' in urlsplit(url).netloc:
                    raise ValueError('Egyedi rövidítés és {q} helyőrzős webcím szükséges.')
                keys.add(k)
            elif not valid(row[1]) or (key=='feeds' and not row[1].startswith('https://')):
                raise ValueError('Érvénytelen webcím. A hírforráshoz HTTPS szükséges.')
    if d['engine'] not in keys or len(d['feeds'])>16: raise ValueError('Kereső vagy hírcsatornák száma')
    return d

def read(path):
    try:
        obj=json.loads(path.read_text('utf-8-sig'))
        return obj if isinstance(obj,dict) else {}
    except (ValueError,OSError): return {}

def config():
    try: return clean(read(FILE))
    except (ValueError,TypeError): return defaults()

def save(path,data):
    temp=path.with_name(uuid4().hex+'.tmp')
    try:
        temp.write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
        temp.replace(path)
    finally: temp.unlink(missing_ok=True)

def search(q,d=None):
    d=d or config()
    engines={k:url for _,k,url in ENGINES+d['custom']}
    words=q.strip().split(None,1)
    if not words: return None
    if len(words)==2 and words[0].lower() in engines:
        key,q=words[0].lower(),words[1]
    else: key=d['engine']
    return engines[key].replace('{q}',quote_plus(q.strip()))

def feed(url):
    from defusedxml.ElementTree import fromstring
    req=urllib.request.Request(url)
    with urllib.request.urlopen(req,timeout=8) as r:
        root=fromstring(r.read(3000000))
    rows=[]
    for item in root.iter():
        if item.tag.split('}')[-1] not in ('entry','item'): continue
        title=item.findtext('{*}title','').strip()
        for link in item.findall('{*}link'):
            target=(link.get('href') or link.text or '').strip()
            if not target or link.get('rel','alternate')!='alternate': continue
            target=urljoin(url,target)
            if title and valid(target):
                rows.append([title[:260],target])
                break
        if len(rows)>=6: break
    if not rows: raise ValueError('Üres csatorna')
    return rows

lock=threading.Lock()
def refresh(d,callback,force=False):
    jobs=[u for _,u in d['feeds']] if 'news' not in d['hidden'] else []
    if d['city'] and 'day' not in d['hidden']: jobs.append('city:'+d['city'])
    if not jobs: return
    def run():
        with lock:
            cache=read(CACHE)
            def fetch(key):
                if not force and time.time()-cache.get(key,{}).get('time',0)<1800: return
                try:
                    value=weather.current(key[5:]).sentence() if key.startswith('city:') else feed(key)
                    cache[key]=dict(time=time.time(),value=value)
                except Exception:
                    cache.setdefault(key,{})['failed']=True
            with ThreadPoolExecutor(5) as pool: list(pool.map(fetch,set(jobs)))
            try: save(CACHE,{k:cache[k] for k in jobs})
            except OSError: pass
        callback(cache)
    threading.Thread(target=run,daemon=True).start()

def encode(data):
    return json.dumps(data,ensure_ascii=True).replace('<',r'\u003c')

def render(d,token,focus,private):
    data=dict(cfg=d,token=token,focus=focus,private=private,days=namedays.NAMEDAYS,
              engines=ENGINES,feeds=FEEDS,sections=SECTIONS,cache={} if private else read(CACHE))
    return encode(data)


