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

import numpy as np
import pandas as pd

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)                       # 03_ps5_telemetry
ROOT = os.path.dirname(PROJECT)                       # F1-Telemetry (where .env and cache/ live)
sys.path.insert(0, PROJECT)
import ps5_analysis as pa                             # noqa: E402
import recorder                                       # noqa: E402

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

    def _load(self, track):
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
                'sectors': sectors, 'sector_d': sector_d,
                'corners': [{'n': k + 1, 'd': float(c), 'x': float(np.interp(c, grid, col['x'])),
                             'y': float(-np.interp(c, grid, col['z']))} for k, c in enumerate(corners)],
            }
            print(f'Reference: lap {n} ({pa.fmt_time(lap_time)}) from {file}')
        self.version += 1
        self.loading = False
        GHOST.set({'type': 'none'})                   # a new track: the old ghost doesn't fit any more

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

    def publish(self, info):
        with self.lock:
            self.info = info
            self.version += 1

    def set(self, params):
        kind = params.get('type', 'none')
        if kind == 'none':
            return self.publish({'type': 'none', 'status': 'idle'})
        if REF.lap_df is None:
            return self.publish({'type': kind, 'status': 'error',
                                 'message': 'Drive one valid lap at this track first: the ghost is placed on your own lap.'})
        self.publish({'type': kind, 'status': 'loading',
                      'message': 'Downloading and lining up the lap…' if kind == 'real' else 'Loading your best lap…'})
        threading.Thread(target=self._load, args=(kind, params), daemon=True).start()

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
            self.publish({'type': kind, 'status': 'ready', 'label': label, 'title': title,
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
            self.sample = s
            self.version += 1
        if s['track'] != 'unknown':
            self.ref.load_for(s['track'])

    def snapshot(self):
        with self.lock:
            if self.sample is None:
                return self.version, None
            payload = dict(self.sample)
            payload['delta'] = self.ref.delta(payload['lap_distance'], payload['lap_time_s'])
            payload['session_best'] = self.session_best
            payload['ref_version'] = self.ref.version
            payload['ghost_version'] = GHOST.version
            return self.version, payload


REF = Reference()
GHOST = Ghost()
LIVE = Live(REF)
RECORDER = None


# ---------------------------------------------------------------- data sources

def udp_source(record_path):
    """Live from the game. Same decoding as recorder.py, and it records at the same time."""
    global RECORDER
    rec = RECORDER = recorder.Recorder(record_path, on_sample=LIVE.update)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(('', recorder.PORT))
    sock.settimeout(1.0)
    print(f'Listening for the game on UDP port {recorder.PORT}. Recording to {record_path}')
    try:
        while True:
            try:
                data, _ = sock.recvfrom(2048)
            except socket.timeout:
                continue
            rec.handle(data)
    finally:
        rec.close()


def replay_source(path, speed, from_lap=1):
    """Play a recording back at real speed, as if you were driving. Loops forever."""
    df = pa.clean(pd.read_csv(path))
    df = df[df['lap'] >= from_lap]
    print(f'Replaying {os.path.basename(path)} ({len(df)} samples) at {speed}x speed')
    while True:
        prev_t, prev_lap, last_lap_s, prev_time = None, None, None, 0.0
        for row in df.to_dict('records'):
            s = {k: (v.item() if hasattr(v, 'item') else v) for k, v in row.items()}
            if prev_lap is not None and s['lap'] > prev_lap:
                last_lap_s = prev_time                                # time shown when the lap ended
            prev_lap, prev_time = s['lap'], s['lap_time_s']
            s['last_lap_s'] = last_lap_s
            s['rev_pct'] = int(np.clip((s['rpm'] - 10500) / 2500 * 100, 0, 100))   # not recorded: estimate
            if prev_t is not None:
                time.sleep(min(max(s['session_time'] - prev_t, 0), 0.1) / speed)
            prev_t = s['session_time']
            LIVE.update(s)


# ---------------------------------------------------------------- web server

class Handler(SimpleHTTPRequestHandler):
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
        if self.path.startswith('/api/drivers'):
            q = {k: v[0] for k, v in parse_qs(urlparse(self.path).query).items()}
            try:
                event = q.get('event') or TRACK_EVENTS.get(REF.track or '', REF.track)
                if not event:
                    raise ValueError('Track not known yet')
                return self.send_json({'ok': True, 'drivers': drivers_for(int(q.get('year', 2026)), event, q.get('session', 'Q'))})
            except Exception as e:
                return self.send_json({'ok': False, 'message': str(e) or type(e).__name__})
        return super().do_GET()                                       # files from static/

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
        except (BrokenPipeError, ConnectionResetError):
            pass

    def log_message(self, *args):                                     # keep the terminal quiet
        pass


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

    if args.replay:
        source = threading.Thread(target=replay_source, args=(args.replay, args.speed, args.from_lap), daemon=True)
    else:
        os.makedirs(pa.LAPS_FOLDER, exist_ok=True)
        path = os.path.join(pa.LAPS_FOLDER, datetime.now().strftime('session_%Y-%m-%d_%H-%M-%S.csv'))
        source = threading.Thread(target=udp_source, args=(path,), daemon=True)
    source.start()

    server = ThreadingHTTPServer(('', args.port),
                                 functools.partial(Handler, directory=os.path.join(HERE, 'static')))
    server.daemon_threads = True
    print(f'\nDashboard:  http://localhost:{args.port}')
    ip = lan_ip()
    if ip:
        print(f'iPad/phone: http://{ip}:{args.port}  (same Wi-Fi)')
    print('Press Ctrl+C to stop.\n')
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        if RECORDER:
            RECORDER.close()
            print(f'\nSaved {RECORDER.rows} samples to {RECORDER.path}')
        print('Stopped.')


if __name__ == '__main__':
    main()
