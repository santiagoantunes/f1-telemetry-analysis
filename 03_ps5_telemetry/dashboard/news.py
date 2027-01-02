"""
Fan widgets: F1 news from the web, and your team's card (drivers, championship, next race).

- News: the RSS feeds of Formula 1, Autosport and Motorsport.com, fetched every 30 minutes.
  Team news keeps the headlines that name your team or one of its drivers.
- Team card: championship standings from the Ergast-style API (through FastF1), and the next race
  from FastF1's schedule. Before the first race of a season it shows last season's final table.
- Photos: the news photo that comes with each article (Autosport, Motorsport.com), and the drivers'
  official headshots from the OpenF1 API. The browser loads them straight from those sites: nothing is saved.
"""
import html
import json
import re
import threading
import time
import unicodedata
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

FEEDS = [('Formula 1', 'https://www.formula1.com/en/latest/all.xml'),
         ('Autosport', 'https://www.autosport.com/rss/f1/news/'),
         ('Motorsport.com', 'https://www.motorsport.com/rss/f1/news/')]
HEADSHOTS = 'https://api.openf1.org/v1/drivers?session_key=latest'
MEDIA = '{http://search.yahoo.com/mrss/}'  # <media:content> / <media:thumbnail> photos in some feeds
NEWS_EVERY = 30 * 60           # seconds between fetches
TEAM_EVERY = 6 * 60 * 60

# the team names in the colour picker -> words that name the team in standings and headlines
TEAM_WORDS = {
    'Mercedes': ['mercedes'], 'Ferrari': ['ferrari'], 'McLaren': ['mclaren'], 'Red Bull': ['red bull'],
    'Aston Martin': ['aston martin'], 'Williams': ['williams'], 'Alpine': ['alpine'],
    'Racing Bulls': ['racing bulls', 'rb f1', 'visa cash app'], 'Audi': ['audi', 'sauber'], 'Haas': ['haas'],
    'Cadillac': ['cadillac'],
}
# drivers if the standings can't be reached (2026 line-ups); normally they come from the standings
TEAM_DRIVERS = {
    'Mercedes': ['Russell', 'Antonelli'], 'Ferrari': ['Leclerc', 'Hamilton'], 'McLaren': ['Norris', 'Piastri'],
    'Red Bull': ['Verstappen', 'Hadjar'], 'Aston Martin': ['Alonso', 'Stroll'], 'Williams': ['Albon', 'Sainz'],
    'Alpine': ['Gasly', 'Colapinto'], 'Racing Bulls': ['Lawson', 'Lindblad'], 'Audi': ['Hulkenberg', 'Bortoleto'],
    'Haas': ['Ocon', 'Bearman'], 'Cadillac': ['Perez', 'Bottas'],
}

_lock = threading.Lock()
_news = {'t': 0.0, 'items': [], 'busy': False}
_teams = {}                    # team -> (time, card)
_photos = {'t': 0.0, 'by_code': {}}   # driver code (LEC) -> headshot address
_first = threading.Event()     # set once the first fetch is done (requests that come in meanwhile wait for it)


def plain(text):
    """Lower case, no accents, no HTML: 'Hülkenberg' and 'Hulkenberg' match."""
    text = re.sub(r'<[^>]+>', ' ', html.unescape(text or ''))
    return unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode().lower()


def fetch_feed(source, url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0 (F1 telemetry dashboard)'})
    with urllib.request.urlopen(req, timeout=10) as r:
        root = ET.fromstring(r.read())
    items = []
    for it in root.iter('item'):
        title, link = (it.findtext('title') or '').strip(), (it.findtext('link') or '').strip()
        if not title or not link.startswith(('https://', 'http://')):
            continue
        when = None
        try:
            when = parsedate_to_datetime(it.findtext('pubDate')).astimezone(timezone.utc).isoformat()
        except (TypeError, ValueError):
            pass                                   # formula1.com has no dates: its order is newest first
        photo = None                                # the article's photo, when the feed has one
        for tag, attr in (('enclosure', 'url'), (MEDIA + 'content', 'url'), (MEDIA + 'thumbnail', 'url')):
            el = it.find(tag)
            if el is not None and (el.get(attr) or '').startswith('https://') and 'image' in (el.get('type') or 'image'):
                photo = el.get(attr)
                break
        items.append({'title': html.unescape(title), 'link': link.split('?utm_')[0], 'source': source, 'time': when, 'image': photo,
                      '_text': plain(title + ' ' + (it.findtext('description') or ''))})
    return items


def _refresh_news():
    lists = []
    for source, url in FEEDS:
        try:
            lists.append(fetch_feed(source, url))
        except Exception as e:                     # one site down shouldn't empty the widget
            print(f'News: {source} unavailable ({type(e).__name__})')
    # take turns between the sites (each feed is already newest first), skipping repeats
    merged, seen = [], set()
    for k in range(max((len(x) for x in lists), default=0)):
        for x in lists:
            if k < len(x) and x[k]['link'] not in seen:
                seen.add(x[k]['link'])
                merged.append(x[k])
    with _lock:
        if merged:
            _news['items'] = merged
        _news['t'], _news['busy'] = time.time(), False
    _first.set()


def news(team=None, limit=30):
    """Newest headlines; with a team, only the ones about it. Refreshes in the background when old."""
    with _lock:
        stale = time.time() - _news['t'] > NEWS_EVERY
        first = not _news['items'] and _news['t'] == 0
        start = stale and not _news['busy']
        if start:
            _news['busy'] = True
    if start and first:
        _refresh_news()                            # the very first time: wait for it
    elif start:
        threading.Thread(target=_refresh_news, daemon=True).start()
    else:
        _first.wait(40)                            # another request is doing the first fetch: wait for it
    with _lock:
        items, fetched = list(_news['items']), _news['t']
    if team in TEAM_WORDS:
        words = TEAM_WORDS[team] + [plain(n) for n in team_drivers(team)]
        pattern = re.compile(r'\b(' + '|'.join(re.escape(w) for w in words) + r')\b')
        items = [it for it in items if pattern.search(it['_text'])]
    return {'items': [{k: v for k, v in it.items() if k != '_text'} for it in items[:limit]],
            'fetched': datetime.fromtimestamp(fetched, timezone.utc).isoformat() if fetched else None}


def team_drivers(team):
    """Surnames of the team's drivers: from the team card when it's loaded, else the 2026 line-up."""
    cached = _teams.get(team)
    if cached and cached[1].get('drivers'):
        return [d['family'] for d in cached[1]['drivers']]
    return TEAM_DRIVERS.get(team, [])


def _is_team(team, constructor_name):
    name = plain(constructor_name)
    return any(w in name for w in TEAM_WORDS[team])


def _standings():
    """(season, constructor table, driver table): this season's, or last season's before the first race."""
    from fastf1.ergast import Ergast
    ergast = Ergast()
    year = datetime.now().year
    for season in (year, year - 1):
        try:
            teams = ergast.get_constructor_standings(season=season, round='last')
        except Exception:
            if season == year:
                continue                           # no races yet this season can also come back as an error
            raise
        if teams.content and not teams.content[0].empty:
            drivers = ergast.get_driver_standings(season=season, round='last')
            return season, teams.content[0], drivers.content[0] if drivers.content else None
    return None, None, None


def _next_race():
    import fastf1
    now = datetime.now(timezone.utc)
    for year in (now.year, now.year + 1):
        sched = fastf1.get_event_schedule(year, include_testing=False)
        for _, ev in sched.iterrows():
            when = ev.get('Session5DateUtc')
            if when is not None and when == when and when.tz_localize(timezone.utc) > now:
                return {'name': ev['EventName'], 'country': ev['Country'], 'date': when.tz_localize(timezone.utc).isoformat()}
    return None


def headshots():
    """Driver code -> official headshot address, from OpenF1's newest session (checked once a day)."""
    if time.time() - _photos['t'] < 24 * 3600:
        return _photos['by_code']
    try:
        req = urllib.request.Request(HEADSHOTS, headers={'User-Agent': 'Mozilla/5.0 (F1 telemetry dashboard)'})
        with urllib.request.urlopen(req, timeout=10) as r:
            rows = json.loads(r.read())
        found = {d['name_acronym']: d['headshot_url'] for d in rows
                 if d.get('name_acronym') and str(d.get('headshot_url') or '').startswith('https://')}
        if found:
            _photos['by_code'] = found
    except Exception as e:
        print(f'Headshots unavailable ({type(e).__name__})')
    _photos['t'] = time.time()                     # try again tomorrow either way
    return _photos['by_code']


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):                # missing (NaN) or not a number
        return None


def team_card(team):
    if team not in TEAM_WORDS:
        return {'error': 'Pick your team with the colour button at the top right.'}
    cached = _teams.get(team)
    if cached and time.time() - cached[0] < TEAM_EVERY:
        return cached[1]
    card = {'team': team}
    try:
        season, teams, drivers = _standings()
        if season is not None:
            row = next((r for _, r in teams.iterrows() if _is_team(team, r['constructorName'])), None)
            card['season'] = season
            card['final'] = season < datetime.now().year
            if row is not None:
                card.update(position=int(row['position']), points=float(row['points']), wins=int(row['wins']))
            if drivers is not None:
                card['drivers'] = [{'name': f"{d['givenName']} {d['familyName']}", 'family': d['familyName'],
                                    'code': d.get('driverCode') or d['familyName'][:3].upper(),
                                    'number': _int(d.get('driverNumber')),
                                    'position': int(d['position']), 'points': float(d['points']), 'wins': int(d['wins'])}
                                   for _, d in drivers.iterrows()
                                   if any(_is_team(team, c) for c in d['constructorNames'])]
    except Exception as e:
        print(f'Team card: standings unavailable ({type(e).__name__}: {e})')
    photos = headshots()
    for d in card.get('drivers', []):
        d['photo'] = photos.get(d['code'])          # missing: the widget shows the car number instead
    try:
        card['next_race'] = _next_race()
    except Exception as e:
        print(f'Team card: schedule unavailable ({type(e).__name__}: {e})')
    if 'position' in card or card.get('next_race'):
        _teams[team] = (time.time(), card)         # only keep it when something came back
    return card
