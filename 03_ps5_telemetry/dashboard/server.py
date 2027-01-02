"""
Live dashboard for F1 25 telemetry.

Live from the PS5:   python3 dashboard/server.py
Replay a recording:  python3 dashboard/server.py --replay laps/session_2026-12-31_00-20-03.csv --from-lap 12
Then open http://localhost:8000 on the Mac (or the iPad/phone link it prints).

Live mode also records the session to laps/, exactly like recorder.py.
"""
import argparse
import functools
import json
import os
import socket
import sys
import threading
import time
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

os.environ.setdefault('MPLBACKEND', 'Agg')           # track_guide imports matplotlib: never open windows
import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)                       # 03_ps5_telemetry
ROOT = os.path.dirname(PROJECT)                       # F1-Telemetry (where .env and cache/ live)
sys.path.insert(0, PROJECT)
sys.path.insert(0, os.path.join(ROOT, '02_track_guide'))
import ps5_analysis as pa                             # noqa: E402
import recorder                                       # noqa: E402
import briefing                                       # noqa: E402  (setup + strategy knowledge)
import apex                                           # noqa: E402  (Apex: questions and answers)
import voice                                          # noqa: E402  (Delta's neural voice, Piper)
import news                                           # noqa: E402  (fan widgets: F1 news, your team)

HTTP_PORT = 8000
SEND_RATE = 30                                        # updates per second sent to the browser


# ---------------------------------------------------------------- reference lap

class Reference:
    """Your best valid lap at this track, from earlier recordings. Used for the live delta and the map."""

    def __init__(self):
        self.track = None
        self.version = 0
        self.info = None          # sent to the browser once
        self.dist = None          # 1 m grid, used for the live delta
        self.time = None
        self.loading = False
        self.lap_df = None        # my best lap (all samples), used to line up a real driver's lap

    def load_for(self, track):
        if track == self.track or self.loading:
            return
        self.loading = True
        threading.Thread(target=self._load, args=(track,), daemon=True).start()

    def refresh(self):
        """Same track, look again: after your first valid lap here, or a new best, mid-session."""
        if self.track is None or self.loading:
            return
        self.loading = True
        threading.Thread(target=self._load, args=(self.track,), daemon=True).start()

    def _load(self, track):
        new_track = track != self.track
        best = None
        for path in pa.list_sessions():
            try:
                if track not in set(pd.read_csv(path, usecols=['track'], nrows=3000)['track']):
                    continue
                df = pa.load_session(path)
                table = pa.lap_table(df)
                valid = table[table['Valid']] if not table.empty else table
                if valid.empty:
                    continue
                row = valid.loc[valid['Time'].idxmin()]
                if best is None or row['Time'] < best[0]:
                    best = (row['Time'], df, int(row['Lap']), os.path.basename(path))
            except Exception as e:                    # old or broken file: skip it
                print(f'  skipped {os.path.basename(path)}: {e}')
        self.track = track
        if best is None:
            print(f'No valid lap at {track} yet: the live delta starts after you set one.')
            self.info, self.dist, self.time = {'track': track, 'available': False}, None, None
        else:
            lap_time, df, n, file = best
            lap = pa.lap_data(df, n)
            grid = np.arange(0, lap['lap_distance'].max(), 1.0)
            col = {c: np.interp(grid, lap['lap_distance'], lap[c])
                   for c in ['lap_time_s', 'speed', 'x', 'z', 'brake', 'throttle']}
            corners = pa.find_corners(col['speed'], grid)
            # sector splits of the reference lap: lap time and distance where S2 and S3 start
            s2, s3 = lap[lap['sector'] == 2].iloc[0], lap[lap['sector'] == 3].iloc[0]
            sectors = [float(s2['lap_time_s']), float(s3['lap_time_s']), float(lap_time)]
            sector_d = [float(s2['lap_distance']), float(s3['lap_distance'])]
            every = slice(None, None, 5)              # one point every 5 m is plenty for drawing
            self.dist, self.time = grid, col['lap_time_s']
            self.lap_df = lap
            self.info = {
                'track': track, 'available': True, 'lap': n, 'file': file,
                'lap_time': round(float(lap_time), 3), 'length': round(float(grid[-1]), 1),
                'outline': np.round(np.column_stack([col['x'][every], -col['z'][every]]), 1).tolist(),
                'dist': grid[every].tolist(),
                'speed': np.round(col['speed'][every], 1).tolist(),
                'throttle': np.round(col['throttle'][every], 2).tolist(),    # for the Inputs and Next corner widgets
                'brake': np.round(col['brake'][every], 2).tolist(),
                'gear': np.rint(np.interp(grid[every], lap['lap_distance'], lap['gear'])).astype(int).tolist(),   # Gear map widget
                'sectors': sectors, 'sector_d': sector_d,
                'corners': [{'n': k + 1, 'label': label, 'd': float(c), 'x': float(np.interp(c, grid, col['x'])),
                             'y': float(-np.interp(c, grid, col['z']))}
                            for k, (c, label) in enumerate(zip(corners, turn_labels(track, corners, lap)))],
            }
            print(f'Reference: lap {n} ({pa.fmt_time(lap_time)}) from {file}')
        self.version += 1
        self.loading = False
        if new_track:
            GHOST.set({'type': 'none'})               # a new track: the old ghost doesn't fit any more
        else:
            GHOST.reload()                            # same track, new reference: line the ghost up on it again

    def delta(self, distance, lap_time):
        """Seconds ahead (-) or behind (+) the reference lap at this point of the track."""
        if self.dist is None or distance < 0:
            return None
        return round(lap_time - float(np.interp(distance, self.dist, self.time)), 3)


# ---------------------------------------------------------------- ghost

# game track name -> FastF1 event name
TRACK_EVENTS = {
    'Melbourne': 'Australian Grand Prix', 'Shanghai': 'Chinese Grand Prix', 'Bahrain': 'Bahrain Grand Prix',
    'Barcelona': 'Barcelona', 'Monaco': 'Monaco Grand Prix', 'Montreal': 'Canadian Grand Prix',
    'Silverstone': 'British Grand Prix', 'Hungaroring': 'Hungarian Grand Prix', 'Spa': 'Belgian Grand Prix',
    'Monza': 'Italian Grand Prix', 'Singapore': 'Singapore Grand Prix', 'Suzuka': 'Japanese Grand Prix',
    'Abu Dhabi': 'Abu Dhabi Grand Prix', 'Austin': 'United States Grand Prix', 'Interlagos': 'São Paulo Grand Prix',
    'Austria': 'Austrian Grand Prix', 'Mexico': 'Mexico City Grand Prix', 'Baku': 'Azerbaijan Grand Prix',
    'Zandvoort': 'Dutch Grand Prix', 'Imola': 'Emilia Romagna Grand Prix', 'Jeddah': 'Saudi Arabian Grand Prix',
    'Miami': 'Miami Grand Prix', 'Las Vegas': 'Las Vegas Grand Prix', 'Qatar': 'Qatar Grand Prix',
}

_TURNS = {}    # track -> pa.official_turns(...) result, or None if FastF1 couldn't get it


def official_turns(track):
    """Official turns from FastF1 (newest season that has this track), downloaded once per track."""
    if track not in _TURNS:
        _TURNS[track] = None
        event = TRACK_EVENTS.get(track)
        for year in (2026, 2025, 2024):            # Imola, for example, isn't on the 2026 calendar
            if not event:
                break
            try:
                _TURNS[track] = pa.official_turns(year, event)
                break
            except Exception:
                continue
    return _TURNS[track]


def turn_labels(track, distances, my_lap):
    """
    Name each detected corner after the official turn it sits on ('T4'); 'C1', 'C2'… if FastF1 isn't available.
    The turns are lined up on your lap at the apexes (not just scaled by lap length, which was up to ~40 m off).
    """
    turns = official_turns(track)
    if turns is None:
        return [f'C{k + 1}' for k in range(len(distances))]
    numbers, at = pa.turns_on_lap(turns, my_lap)
    return [f'T{int(numbers[np.abs(at - d).argmin()])}' for d in distances]


class Ghost:
    """
    A lap to race against: my best lap, or a real driver's lap from FastF1.
    Everything is sampled on the reference lap's 5 m grid, so the browser can place
    the ghost on the map and compare corner by corner.
    """

    def __init__(self):
        self.info = {'type': 'none', 'status': 'idle'}
        self.version = 0
        self.lock = threading.Lock()
        self.params = {'type': 'none'}    # what was picked, so it can be lined up again on a new reference

    def publish(self, info):
        with self.lock:
            self.info = info
            self.version += 1

    def set(self, params):
        self.params = dict(params)
        kind = params.get('type', 'none')
        if kind == 'none':
            return self.publish({'type': 'none', 'status': 'idle'})
        if REF.lap_df is None:
            return self.publish({'type': kind, 'status': 'error',
                                 'message': 'Drive one valid lap at this track first: the ghost is placed on your own lap.'})
        self.publish({'type': kind, 'status': 'loading',
                      'message': 'Downloading and lining up the lap…' if kind == 'real' else 'Loading your best lap…'})
        threading.Thread(target=self._load, args=(kind, params), daemon=True).start()

    def reload(self):
        if self.params.get('type', 'none') != 'none':
            self.set(self.params)

    def _load(self, kind, params):
        try:
            grid = np.array(REF.info['dist'])
            if kind == 'best':
                lap, label = REF.lap_df, 'Best'
                d = lap['lap_distance']
                title = f"Your best lap · lap {REF.info['lap']} · {pa.fmt_time(REF.info['lap_time'])}"
            else:
                year = int(params.get('year', 2026))
                driver = params.get('driver', 'ANT').strip().upper()
                session_type = params.get('session', 'Q')
                event = params.get('event') or TRACK_EVENTS.get(REF.track, REF.track)
                lap, real_time = pa.real_lap(year, event, driver, session_type)
                d = pa.align_distance(REF.lap_df, lap)          # their distance moved onto the game track
                label = driver
                title = f'{driver} · {year} {event.replace(" Grand Prix", "")} {session_type} · {pa.fmt_time(real_time)}'
            data = {c: np.round(np.interp(grid, d, lap[c]), 3).tolist()
                    for c in ['lap_time_s', 'speed', 'brake', 'throttle', 'gear']}
            lap_time = float(real_time) if kind == 'real' else float(REF.info['lap_time'])
            self.publish({'type': kind, 'status': 'ready', 'label': label, 'title': title, 'lap_time': lap_time,
                          'dist': grid.tolist(), **data})
            print(f'Ghost ready: {title}')
        except Exception as e:                                   # no login, no internet, no such driver...
            msg = str(e) or type(e).__name__
            if 'NoneType' in msg:
                msg = f"No lap found for {params.get('driver', '').upper()} in that session. Check the driver code and season."
            elif 'ModuleNotFound' in type(e).__name__:
                msg = 'FastF1 is not installed in this Python. Run the server with the .venv Python.'
            print(f'Ghost failed: {msg}')
            self.publish({'type': kind, 'status': 'error', 'message': msg})


_drivers_cache = {}


def drivers_for(year, event, session_type):
    """Who drove in that session, with team names and official team colours (from FastF1)."""
    key = (year, event, session_type)
    if key not in _drivers_cache:
        import fastf1
        session = fastf1.get_session(year, event, session_type)
        session.load(laps=False, telemetry=False, weather=False, messages=False)
        out = []
        for _, row in session.results.iterrows():
            code = row.get('Abbreviation')
            if not isinstance(code, str) or not code:
                continue
            color = row.get('TeamColor')
            color = f'#{color}' if isinstance(color, str) and color and not color.startswith('#') else '#8a8a92'
            out.append({'code': code, 'name': row.get('FullName') or code,
                        'team': row.get('TeamName') or 'Other', 'color': color})
        if not out:
            raise ValueError('No drivers found for that session')
        _drivers_cache[key] = out
    return _drivers_cache[key]


# ---------------------------------------------------------------- briefing (before you drive)

def json_safe(obj):
    """NaN is not valid JSON, and numpy numbers aren't either: turn them into plain Python."""
    if isinstance(obj, dict):
        return {str(k): json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [json_safe(v) for v in obj]
    if hasattr(obj, 'item'):
        obj = obj.item()
    if isinstance(obj, float) and not np.isfinite(obj):
        return None
    return obj


def recording_track(path):
    t = pd.read_csv(path, usecols=['track'], nrows=3000)['track']
    t = t[t != 'unknown'].mode()
    return t.iloc[0] if len(t) else None


def track_list():
    """Tracks you've driven (with how many sessions), then every other track the game has."""
    counts = {}
    for path in pa.list_sessions():
        try:
            t = recording_track(path)
        except Exception:
            continue
        if t:
            counts[t] = counts.get(t, 0) + 1
    driven = [{'track': t, 'sessions': n} for t, n in sorted(counts.items())]
    others = [{'track': t, 'sessions': 0} for t in sorted(TRACK_EVENTS) if t not in counts]
    return driven + others


def outline_of(x, y, states=None, step=5):
    """Points for drawing a track (every few samples is enough)."""
    idx = np.arange(0, len(x), step)
    out = {'outline': np.round(np.column_stack([np.asarray(x)[idx], np.asarray(y)[idx]]), 1).tolist()}
    if states is not None:
        out['states'] = [states[i] for i in idx]
    return out


def driving_states(throttle, brake):
    return ['brake' if b else 'full' if t >= 95 else 'lift' for t, b in zip(throttle, brake)]


_brief_cache = {}


def build_briefing(track, year, driver, session_type):
    key = (track, year, driver, session_type)
    if key in _brief_cache:
        return _brief_cache[key]
    import track_guide
    event = TRACK_EVENTS.get(track, track)
    out = {'track': track, 'event': event}

    # ---- my history at this track
    history, best = [], None
    for path in pa.list_sessions():
        try:
            if recording_track(path) != track:
                continue
            df = pa.load_session(path)
            table = pa.lap_table(df)
        except Exception:
            continue
        if table.empty:
            continue
        valid = table[table['Valid']]
        name = os.path.basename(path).replace('session_', '').replace('.csv', '')
        history.append({'date': name[:10], 'laps': len(table), 'valid': len(valid),
                        'best': valid['Time'].min() if len(valid) else None, 'fastest': table['Time'].min()})
        if len(valid) and (best is None or valid['Time'].min() < best[0]):
            best = (valid['Time'].min(), df, int(valid.loc[valid['Time'].idxmin(), 'Lap']))
    out['history'] = history

    if best:
        lap_time, df, n = best
        tel = pa.game_telemetry(df, n)
        try:
            numbers, fractions = pa.real_corners(year, event)
            circuit, out['official'] = pa.game_circuit(tel, numbers, fractions), True
        except Exception:
            circuit, out['official'] = pa.game_circuit(tel), False
        table, _ = track_guide.build_corner_table(tel, circuit)
        out.update(has_mine=True, best={'lap': n, 'time': lap_time},
                   character=list(track_guide.track_character(tel, table).items()),
                   corners=table.to_dict('records'),
                   corner_pts=[{'n': int(c.Number), 'x': c.X, 'y': c.Y} for c in circuit.corners.itertuples()],
                   **outline_of(tel['X'], tel['Y'], driving_states(tel['Throttle'], tel['Brake'])))

        # what to practise: the corners with the most time to find, named like the official corners
        cons = pa.consistency_table(df)
        cd = circuit.corners['Distance'].to_numpy()
        items = []
        for row in cons.sort_values('Time to find (s)', ascending=False).head(3).itertuples():
            name = f"T{int(circuit.corners['Number'].iloc[np.argmin(np.abs(cd - row[2]))])}" if out['official'] else row.Corner
            tips = []
            spread = row._4                                            # 'Brake spread (± m)'
            if spread == spread and spread >= 20:
                tips.append(f'Your braking point moves by ±{spread:.0f} m from lap to lap. Pick a fixed marker and brake there every time.')
            if row._6 >= 10:                                           # 'Min speed spread (±)'
                tips.append(f'Your minimum speed changes by ±{row._6:.0f} km/h. Aim for the same line and the same apex every lap.')
            if not tips:
                tips.append('Consistent, but slower than your best here. Carry a little more speed to the apex.')
            items.append({'corner': name, 'time': row._9, 'tips': tips})
        out['practice'] = items
        # slides / spins in your laps here: the setup advice adds rear stability if there are any
        out['slides'] = []
        for note in briefing.personal_notes(df, pa):
            if note['kind'] != 'slides':
                continue
            name = f"T{int(circuit.corners['Number'].iloc[np.argmin(np.abs(cd - note['d']))])}" if out['official'] else note['corner']
            note.update(corner=name, text=f"{note['count']} of your laps had a big slide or spin at {name}. "
                                           'The setup adds rear stability; on track, be patient with the throttle on the exit.')
            out['slides'].append(note)

        # me vs a real driver, corner by corner
        try:
            c = pa.compare_to_real(df, year, event, driver, lap=n, session_type=session_type)
            rt = pa.real_corner_table(c)
            cols = list(rt.columns)
            pick = lambda prefix, who: next(k for k in cols if k.startswith(prefix) and who in k)
            # split each corner's time into driving and car (metres where both are flat out), like the coach does
            step = np.diff(c['gap'], prepend=c['gap'][0])
            flat = (c['throttle_me'] >= 0.95) & (c['throttle_real'] >= 0.95)
            at, grid = c['corner_at'], c['grid']
            edges = np.r_[0, (at[:-1] + at[1:]) / 2, grid[-1]]
            zones = [(grid >= edges[k]) & (grid < edges[k + 1]) for k in range(len(at))]
            real_rows = [{'corner': r['Corner'],
                          'drive': round(float(step[zones[k] & ~flat].sum()), 3), 'car': round(float(step[zones[k] & flat].sum()), 3),
                          'brake_me': r[pick('Brake', 'Me')], 'brake_real': r[pick('Brake', driver)],
                          'min_me': r[pick('Min speed', 'Me')], 'min_real': r[pick('Min speed', driver)],
                          'gear_me': r[pick('Gear', 'Me')], 'gear_real': r[pick('Gear', driver)],
                          'lost': r['Time lost (s)']} for k, (_, r) in enumerate(rt.iterrows())]
            out['real'] = {'driver': driver, 'lap_time': c['real_time'], 'rows': real_rows,
                           'split': list(pa.time_loss_split(c).items()),
                           'title': f'{driver} · {year} {event.replace(" Grand Prix", "")} {session_type}'}
        except Exception as e:
            out['real'] = {'error': str(e) or type(e).__name__}
    else:
        # never driven here: the real driver's lap is the guide (project 02)
        out['has_mine'] = False
        try:
            import fastf1
            session = fastf1.get_session(year, event, session_type)
            session.load(weather=False, messages=False)
            lap = session.laps.pick_drivers(driver).pick_fastest()
            tel = lap.get_telemetry().add_distance()
            ci = session.get_circuit_info()
            table, _ = track_guide.build_corner_table(tel, ci)
            angle = ci.rotation / 180 * np.pi
            xy = track_guide.rotate(np.column_stack([tel['X'], tel['Y']]), angle)
            cxy = track_guide.rotate(ci.corners[['X', 'Y']].to_numpy(), angle)
            out.update(character=list(track_guide.track_character(tel, table).items()),
                       corners=table.to_dict('records'), official=True,
                       corner_pts=[{'n': int(num), 'x': p[0], 'y': p[1]} for num, p in zip(ci.corners['Number'], cxy)],
                       **outline_of(xy[:, 0], xy[:, 1], driving_states(tel['Throttle'], tel['Brake']), step=2),
                       real={'driver': driver, 'lap_time': lap['LapTime'].total_seconds(), 'rows': [],
                             'title': f'{driver} · {year} {event.replace(" Grand Prix", "")} {session_type}'})
        except Exception as e:
            out['error'] = f'No laps of yours here yet, and the real lap could not be loaded: {e}'
    out = json_safe(out)
    if 'error' not in out:
        _brief_cache[key] = out
    return out


# ---------------------------------------------------------------- live state

class Live:
    def __init__(self, ref):
        self.ref = ref
        self.lock = threading.Lock()
        self.sample = None
        self.version = 0
        self.session_best = None

    def update(self, s):
        with self.lock:
            prev = self.sample
            if prev and s['lap'] > prev['lap']:                  # a lap was just finished
                if prev['lap_invalid'] == 0 and s.get('last_lap_s'):
                    if self.session_best is None or s['last_lap_s'] < self.session_best:
                        self.session_best = s['last_lap_s']
                    info = self.ref.info or {}
                    if not info.get('available') or s['last_lap_s'] < info['lap_time'] - 0.0005:
                        # first valid lap at this track, or a new best: use it as the reference
                        # (3 s later, once the recording has saved the lap to disk)
                        threading.Timer(3.0, self.ref.refresh).start()
            self.sample = s
            self.version += 1
        if s['track'] != 'unknown':
            self.ref.load_for(s['track'])

    def reset(self):
        """Forget the last sample and session best (a replay stopped)."""
        with self.lock:
            self.sample, self.session_best = None, None
            self.version += 1

    def snapshot(self):
        with self.lock:
            if self.sample is None:
                return self.version, None
            payload = dict(self.sample)
            payload['delta'] = self.ref.delta(payload['lap_distance'], payload['lap_time_s'])
            payload['session_best'] = self.session_best
            payload['ref_version'] = self.ref.version
            payload['ghost_version'] = GHOST.version
            payload['replay'] = REPLAY          # lets the page say Replay instead of Live
            payload['mode'] = MODE
            return self.version, payload


REF = Reference()
GHOST = Ghost()
LIVE = Live(REF)
RECORDER = None


# ---------------------------------------------------------------- Session tab

SESSION_FILE = None        # the recording being made (live) or played back (replay)
REPLAY = False             # True while a replay is playing
LIVE_FILE = None           # where live data from the game is recorded
REPLAY_STOP = threading.Event()   # set = the current replay stops
# Live = show and record the game. Replay = play recordings; the game is ignored and nothing is recorded.
# Remembered across restarts, so playing for fun in Replay mode never starts a recording.
MODE_FILE = os.path.join(HERE, 'mode.txt')
BOOT = str(time.time())    # changes every time the server (re)starts: the page reloads itself to match
LAST_PACKET = None
STREAMS = 0                # pages connected right now         # the newest packet from the game: when, from which address, its UDP format (for the setup check)
SESSION_CACHE = {}         # (path, last change) -> result, so opening the tab again is instant


def session_list():
    """Every recording, newest first, with its track. The one in use right now is marked."""
    out = []
    for path in pa.list_sessions():
        try:
            track = recording_track(path)
        except Exception:
            continue                                  # empty or broken file
        name = os.path.basename(path)
        out.append({'file': name, 'track': track or 'unknown',
                    'current': SESSION_FILE is not None and os.path.abspath(path) == os.path.abspath(SESSION_FILE)})
    return out


def build_session(path):
    """Lap table, summary and where the time is, for one recording (same functions as the notebook)."""
    key = (path, os.path.getmtime(path))
    if key in SESSION_CACHE:
        return SESSION_CACHE[key]
    df = pa.load_session(path)
    table = pa.lap_table(df)
    if table.empty:
        return {'error': 'No complete laps in this recording yet. Finish a lap and press Refresh.'}
    valid = table[table['Valid']]
    out = {'file': os.path.basename(path), 'track': recording_track(path),
           'laps': table.to_dict('records'), 'valid': int(len(valid)), 'total': int(len(table))}
    if not valid.empty:
        best = valid.loc[valid['Time'].idxmin()]
        out['best'] = {'lap': int(best['Lap']), 'time': float(best['Time'])}
        out['best_sectors'] = [float(valid[s].min()) for s in ('S1', 'S2', 'S3')]
        out['theoretical'] = float(sum(out['best_sectors']))   # your best S1 + best S2 + best S3
        out['average'] = float(valid['Time'].mean())
        out['spread'] = float(valid['Time'].std()) if len(valid) > 1 else None
    if len(valid) > 1:                                          # consistency needs at least 2 clean laps
        cons = pa.consistency_table(df, laps=[int(n) for n in valid['Lap']])
        cons['Corner'] = turn_labels(out['track'], cons['At (m)'].to_numpy(), pa.lap_data(df, out['best']['lap']))
        out['corners'] = cons.sort_values('Time to find (s)', ascending=False).head(5).to_dict('records')
    result = json_safe(out)
    SESSION_CACHE.clear()                                       # keep only the newest result
    SESSION_CACHE[key] = result
    return result


# ---------------------------------------------------------------- data sources

def new_recording_path():
    return os.path.join(pa.LAPS_FOLDER, datetime.now().strftime('session_%Y-%m-%d_%H-%M-%S.csv'))


def read_mode():
    try:
        with open(MODE_FILE) as f:
            return 'replay' if f.read().strip() == 'replay' else 'live'
    except OSError:
        return 'live'


MODE = read_mode()


def set_mode(mode):
    """Switch between Live and Replay. Either way the screen starts clean."""
    global MODE
    MODE = mode
    try:
        with open(MODE_FILE, 'w') as f:
            f.write(mode)
    except OSError:
        pass
    stop_replay()                     # a replay that was playing stops, and the last sample is forgotten


def udp_source():
    """
    Live from the game. Same decoding as recorder.py, and it records at the same time (only in Live mode).
    The server can run for days, so every new game session (a new session ID in the packets) gets its own file.
    """
    global RECORDER, LIVE_FILE, SESSION_FILE, LAST_PACKET
    rec = None
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.bind(('', recorder.PORT))
    except OSError:
        print(f'Port {recorder.PORT} is busy (is recorder.py running?): live data is off, replays still work.')
        return
    sock.settimeout(1.0)
    print(f'Listening for the game on UDP port {recorder.PORT}. Recordings go to {pa.LAPS_FOLDER}')
    session_uid = None
    try:
        while True:
            try:
                data, addr = sock.recvfrom(2048)
            except socket.timeout:
                continue
            if len(data) >= 2:
                LAST_PACKET = {'t': time.time(), 'from': addr[0], 'format': int.from_bytes(data[:2], 'little')}
            if MODE != 'live':                                    # Replay mode: the game is ignored, nothing is recorded
                if rec:
                    rec.close()
                    rec = RECORDER = None
                continue
            if len(data) < recorder.HEADER.size:
                continue
            uid = recorder.HEADER.unpack_from(data)[6]            # the game's session ID
            new_session = uid and session_uid and uid != session_uid
            if rec is None or new_session:                        # back in Live mode, or a new session in the game: a new file
                if rec:
                    rec.close()
                LIVE_FILE = SESSION_FILE = new_recording_path()
                rec = RECORDER = recorder.Recorder(LIVE_FILE, on_sample=live_sample)
                print(f'Recording to {os.path.basename(LIVE_FILE)} (starts with the first data)')
            if uid:
                session_uid = uid
            rec.handle(data)
    finally:
        if rec:
            rec.close()


def live_sample(s):
    """A sample from the game (only while in Live mode)."""
    if MODE == 'live':
        LIVE.update(s)


def start_replay(path, speed=1.0, from_lap=1):
    """Play a recording on the dashboard (stops the one that's playing)."""
    global REPLAY, SESSION_FILE, REPLAY_STOP
    if MODE != 'replay':
        set_mode('replay')            # a replay puts the dashboard in Replay mode: the game can't interrupt it
    REPLAY_STOP.set()
    REPLAY_STOP = threading.Event()
    REPLAY, SESSION_FILE = True, path
    threading.Thread(target=replay_source, args=(path, speed, from_lap, REPLAY_STOP), daemon=True).start()


def stop_replay():
    global REPLAY, SESSION_FILE
    REPLAY_STOP.set()
    REPLAY, SESSION_FILE = False, LIVE_FILE
    LIVE.reset()


def replay_source(path, speed, from_lap=1, stop=None):
    """Play a recording back at real speed, as if you were driving. Loops until stopped."""
    stop = stop or threading.Event()
    df = pa.clean(pd.read_csv(path))
    df = df[df['lap'] >= from_lap]
    print(f'Replaying {os.path.basename(path)} from lap {from_lap} ({len(df)} samples) at {speed}x speed')
    while not stop.is_set():
        prev_t, prev_lap, last_lap_s, prev_time = None, None, None, 0.0
        for row in df.to_dict('records'):
            if stop.is_set():
                return
            s = {k: (v.item() if hasattr(v, 'item') else v) for k, v in row.items()}
            s = {k: (None if isinstance(v, float) and v != v else v) for k, v in s.items()}   # empty cell (NaN) -> null, NaN isn't valid JSON
            if prev_lap is not None and s['lap'] > prev_lap:
                last_lap_s = prev_time                                # time shown when the lap ended
            prev_lap, prev_time = s['lap'], s['lap_time_s']
            s['last_lap_s'] = last_lap_s
            s['rev_pct'] = int(np.clip((s['rpm'] - 10500) / 2500 * 100, 0, 100))   # not recorded: estimate
            if prev_t is not None and stop.wait(min(max(s['session_time'] - prev_t, 0), 0.1) / speed):
                return                                                # stopped while waiting
            prev_t = s['session_time']
            LIVE.update(s)


# ---------------------------------------------------------------- web server

class Handler(SimpleHTTPRequestHandler):
    def end_headers(self):
        # make the browser re-check files every load, so a changed style.css or app.js shows up without a hard refresh
        if self.path != '/stream':                                    # the stream sets its own
            self.send_header('Cache-Control', 'no-cache')
        super().end_headers()

    def do_GET(self):
        if self.path == '/stream':
            return self.stream()
        if self.path.startswith('/api/reference'):
            return self.send_json(REF.info or {'available': False})
        if self.path.startswith('/api/ghost/set'):
            params = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            GHOST.set(params)
            return self.send_json(GHOST.info)
        if self.path.startswith('/api/ghost'):
            return self.send_json(GHOST.info)
        if self.path.startswith('/api/tracks'):
            return self.send_json({'tracks': track_list(), 'current': REF.track})
        if self.path.startswith('/api/briefing'):
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            try:
                track = q.get('track', REF.track or 'Miami')
                out = dict(build_briefing(track, int(q.get('year', 2026)), q.get('driver', 'ANT').upper(), q.get('session', 'Q')))
                if 'error' not in out:                            # setup and strategy depend on the race length picked
                    character = dict(out.get('character') or [])
                    out.update(setup=briefing.setup(character, out.get('slides', [])),
                               strategy=briefing.strategy(track, q.get('length', '25')),
                               ers=briefing.ERS_TIPS, sources=briefing.SOURCES)
                return self.send_json(json_safe(out))
            except Exception as e:
                return self.send_json({'error': str(e) or type(e).__name__})
        if self.path.startswith('/api/replay/start'):                    # play a recording on the dashboard
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            path = next((p for p in pa.list_sessions() if os.path.basename(p) == q.get('file')), None)   # only files in laps/
            if path is None:
                return self.send_json({'ok': False, 'error': 'Recording not found.'})
            start_replay(path, float(q.get('speed', 1)), int(q.get('from_lap', 1)))
            return self.send_json({'ok': True})
        if self.path.startswith('/api/mode'):                             # ?set=live or ?set=replay
            want = parse_qs(urlparse(self.path).query).get('set', [''])[0]
            if want in ('live', 'replay') and want != MODE:
                set_mode(want)
            game = None
            if LAST_PACKET:                                           # is the PS5 sending? (the setup check on the Live tab)
                game = {'seconds_ago': round(time.time() - LAST_PACKET['t'], 1), 'from': LAST_PACKET['from'],
                        'format': LAST_PACKET['format']}
            return self.send_json({'mode': MODE, 'replay': REPLAY, 'ip': lan_ip(), 'port': recorder.PORT, 'game': game, 'boot': BOOT})
        if self.path.startswith('/api/news'):                             # ?team=Ferrari for one team's headlines
            team = parse_qs(urlparse(self.path).query).get('team', [None])[0]
            return self.send_json(news.news(team))
        if self.path.startswith('/api/team'):
            return self.send_json(news.team_card(parse_qs(urlparse(self.path).query).get('name', [''])[0]))
        if self.path.startswith('/api/replay/stop'):
            stop_replay()
            return self.send_json({'ok': True})
        if self.path.startswith('/api/voice'):
            return self.send_json(voice.info())
        if self.path.startswith('/api/sessions'):
            return self.send_json({'sessions': session_list()})
        if self.path.startswith('/api/session'):
            name = parse_qs(urlparse(self.path).query).get('file', [''])[0]
            path = next((p for p in pa.list_sessions() if os.path.basename(p) == name), None)   # only files in laps/
            if path is None:
                return self.send_json({'error': 'Recording not found.'})
            try:
                return self.send_json(build_session(path))
            except Exception as e:
                return self.send_json({'error': str(e) or type(e).__name__})
        if self.path.startswith('/api/drivers'):
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            try:
                track = q.get('track') or REF.track or ''
                event = q.get('event') or TRACK_EVENTS.get(track, track)
                if not event:
                    raise ValueError('Track not known yet')
                return self.send_json({'ok': True, 'drivers': drivers_for(int(q.get('year', 2026)), event, q.get('session', 'Q'))})
            except Exception as e:
                return self.send_json({'ok': False, 'message': str(e) or type(e).__name__})
        return super().do_GET()                                       # files from static/

    def do_POST(self):
        if self.path == '/api/log':                                       # an error in the page, into this log so it can be fixed
            text = self.rfile.read(min(int(self.headers.get('Content-Length', 0)), 4000)).decode('utf-8', 'replace')
            print(f'Page error: {text}', flush=True)
            return self.send_json({'ok': True})
        if self.path == '/api/say':                                       # Delta's line as audio (Piper)
            try:
                text = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))) or b'{}').get('text', '')
                audio = voice.wav(str(text)[:300])
            except Exception as e:
                return self.send_json({'error': str(e) or type(e).__name__})   # the page falls back to the Mac voice
            self.send_response(200)
            self.send_header('Content-Type', 'audio/wav')
            self.send_header('Content-Length', str(len(audio)))
            self.end_headers()
            return self.wfile.write(audio)
        if self.path != '/api/apex':
            return self.send_error(404)
        try:
            body = json.loads(self.rfile.read(int(self.headers.get('Content-Length', 0))) or b'{}')
            question = str(body.get('question', '')).strip()[:500]
            if not question:
                return self.send_json({'answer': 'Ask me something.'})
            _, live = LIVE.snapshot()
            sess = None
            if SESSION_FILE and os.path.exists(SESSION_FILE):
                try:
                    sess = build_session(SESSION_FILE)
                except Exception:
                    pass                                              # no complete lap yet: answer without it
            out = apex.ask(question, live=apex.live_summary(live, GHOST.info),
                           session=apex.session_summary(sess, pa.fmt_time), history=body.get('history') or [])
            return self.send_json(out)
        except Exception as e:
            return self.send_json({'answer': f'Something went wrong: {e}', 'used': []})

    def send_json(self, obj):
        body = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def stream(self):
        """Server-Sent Events: one long response, a new 'data:' line every time something changes."""
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Cache-Control', 'no-cache')
        self.end_headers()
        global STREAMS
        STREAMS += 1
        print(f'Page connected from {self.client_address[0]} ({STREAMS} open)', flush=True)
        last, last_send = -1, 0.0
        try:
            while True:
                version, payload = LIVE.snapshot()
                now = time.time()
                if payload is not None and version != last:
                    self.wfile.write(f'data: {json.dumps(payload)}\n\n'.encode())
                    self.wfile.flush()
                    last, last_send = version, now
                elif now - last_send > 2:
                    self.wfile.write(b': ping\n\n')                   # keeps the connection open
                    self.wfile.flush()
                    last_send = now
                time.sleep(1 / SEND_RATE)
        except OSError:                                               # the page closed or went away
            pass
        finally:
            STREAMS -= 1
            print(f'Page disconnected ({STREAMS} open)', flush=True)

    def log_message(self, fmt, *args):                                # quiet, except the page's API calls (to find problems)
        full = getattr(self, 'path', '') or ''
        path = full.split('?')[0]
        if path == '/':                                               # which browser opened the page
            ua = self.headers.get('User-Agent', '') if getattr(self, 'headers', None) else ''
            browser = 'Safari' if 'Safari' in ua and 'Chrome' not in ua else 'Chrome' if 'Chrome' in ua else ua[:40]
            print(f'Page opened in {browser} from {self.client_address[0]}', flush=True)
        if path.startswith('/api/') and path not in ('/api/mode', '/api/say', '/api/log'):
            print(f'{self.client_address[0]} {getattr(self, "command", "")} {full[:80]} -> {args[1] if len(args) > 1 else ""}', flush=True)


def watch_code():
    """
    Restart by itself when a Python file changes (after an update), so the page never talks to old code.
    The page's files (static/) don't need it: they're read fresh on every load.
    """
    files = [os.path.join(HERE, f) for f in ('server.py', 'voice.py', 'apex.py', 'briefing.py', 'news.py')] + \
            [os.path.join(PROJECT, f) for f in ('recorder.py', 'ps5_analysis.py')]
    stamp = lambda: [os.path.getmtime(f) if os.path.exists(f) else 0 for f in files]
    before = stamp()
    while True:
        time.sleep(2)
        if stamp() == before:
            continue
        time.sleep(1)                                                 # let the copy finish
        print('Code changed: restarting the dashboard...', flush=True)
        voice.stop()                                                  # Piper would keep its port otherwise
        if RECORDER:
            RECORDER.close()
        os.execv(sys.executable, [sys.executable] + sys.orig_argv[1:])   # same command, fresh code


def lan_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('10.255.255.255', 1))                              # no data is actually sent
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return None


def main():
    parser = argparse.ArgumentParser(description='F1 25 live telemetry dashboard')
    parser.add_argument('--replay', help='play back a recording instead of listening to the game')
    parser.add_argument('--speed', type=float, default=1.0, help='replay speed (2 = twice as fast)')
    parser.add_argument('--from-lap', type=int, default=1, help='start the replay at this lap')
    parser.add_argument('--port', type=int, default=HTTP_PORT)
    args = parser.parse_args()

    # FastF1 (for real-driver ghosts): F1 login from .env, and the cache shared with the notebooks
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(ROOT, '.env'))
    except ImportError:
        pass
    try:
        import fastf1
        cache = os.environ.get('F1_CACHE', os.path.join(ROOT, 'cache'))
        os.makedirs(cache, exist_ok=True)
        fastf1.Cache.enable_cache(cache)
        fastf1.set_log_level('WARNING')
    except ImportError:
        print('FastF1 not installed: real-driver ghosts are off (your best lap still works).')

    # always listen for the game (recorded in Live mode); replays start from the Session tab, or with --replay
    os.makedirs(pa.LAPS_FOLDER, exist_ok=True)
    threading.Thread(target=udp_source, daemon=True).start()
    print(f'Mode: {MODE.capitalize()} (switch it at the top of the dashboard)')
    threading.Thread(target=watch_code, daemon=True).start()
    if args.replay:
        start_replay(args.replay, args.speed, args.from_lap)

    server = ThreadingHTTPServer(('', args.port),
                                 functools.partial(Handler, directory=os.path.join(HERE, 'static')))
    server.daemon_threads = True
    print(voice.start())
    print(f'\nDashboard:  http://localhost:{args.port}')
    ip = lan_ip()
    if ip:
        print(f'iPad/phone: http://{ip}:{args.port}  (same Wi-Fi)')
    print('Press Ctrl+C to stop.\n')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        voice.stop()                                              # Piper stops with the dashboard
        if RECORDER:
            RECORDER.close()
            if RECORDER.rows:                                     # nothing to say if the game never sent data
                print(f'\nSaved {RECORDER.rows} samples to {RECORDER.path}')
        print('Stopped.')


if __name__ == '__main__':
    main()
