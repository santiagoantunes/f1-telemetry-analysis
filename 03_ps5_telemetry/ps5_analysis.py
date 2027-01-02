"""
Tools for analyzing F1 25 telemetry recorded with recorder.py.
"""
import glob
import os

import numpy as np
import pandas as pd

LAPS_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'laps')


def list_sessions():
    """All recordings, newest first."""
    return sorted(glob.glob(os.path.join(LAPS_FOLDER, '*.csv')), reverse=True)


def load_session(path=None):
    """Load a recording (newest by default) and clean it."""
    path = path or list_sessions()[0]
    raw = pd.read_csv(path)
    if 'frame' not in raw.columns:
        raise ValueError('This recording is from the old recorder (no frame column). Record a new session.')
    df = clean(raw)
    track = raw['track'][raw['track'] != 'unknown'].mode()
    track = track.iloc[0] if len(track) else 'unknown'
    print(f'{os.path.basename(path)}: {track}, {len(raw)} samples, '
          f'{len(raw) - len(df)} removed (pauses and flashbacks)')
    return df


def clean(df):
    """
    Remove samples that never "really happened":
    - Flashbacks: the game's frame counter jumps back. Everything recorded after the
      point you rewound to was erased, so we keep a sample only if no later sample
      has the same or an earlier frame.
    - Pauses: the game repeats the same frame, so duplicates are removed by the same rule.
    """
    frames = df['frame'].to_numpy()
    later_min = np.minimum.accumulate(frames[::-1])[::-1]      # smallest frame from here to the end
    next_min = np.append(later_min[1:], np.inf)                 # smallest frame AFTER this sample
    return df[frames < next_min].reset_index(drop=True)


def complete_laps(df):
    """
    Laps we can trust:
    - start at the line (not the out lap from the garage, which starts at a negative distance)
    - were finished (the next lap exists)
    - have no holes (if Wi-Fi drops packets, the distance jumps forward)
    """
    laps = []
    for n, lap in df.groupby('lap'):
        dist = lap['lap_distance']
        starts_at_line = -50 < dist.min() < 50
        finished = (df['lap'] > n).any()
        no_holes = dist.diff().max() < 100
        if starts_at_line and finished and no_holes:
            laps.append(n)
    return laps


def lap_table(df):
    """One row per complete lap: lap and sector times, speeds, valid or not."""
    rows = []
    for n in complete_laps(df):
        lap = df[df['lap'] == n]
        lap_time = lap['lap_time_s'].iloc[-1]
        s1 = lap.loc[lap['sector'] == 2, 'lap_time_s'].min()        # clock when sector 2 starts
        s2 = lap.loc[lap['sector'] == 3, 'lap_time_s'].min() - s1
        rows.append({'Lap': n, 'Time': lap_time, 'S1': s1, 'S2': s2, 'S3': lap_time - s1 - s2,
                     'Top speed': lap['speed'].max(), 'Min speed': lap['speed'].min(),
                     'Valid': lap['lap_invalid'].max() == 0,
                     'Invalid at (m)': lap.loc[lap['lap_invalid'] == 1, 'lap_distance'].min()})
    table = pd.DataFrame(rows)
    if table.empty:
        print('No complete laps in this recording yet.')
        return table
    table['Gap to best'] = table['Time'] - table.loc[table['Valid'], 'Time'].min()
    return table


def fmt_time(seconds):
    """88.123 -> '1:28.123'"""
    if pd.isna(seconds):
        return ''
    return f'{int(seconds // 60)}:{seconds % 60:06.3f}'


def show_lap_table(df):
    table = lap_table(df)
    if table.empty:
        return table
    best = table.loc[table['Valid'], 'Time'].min()
    styled = table.style.format({'Time': fmt_time, 'S1': '{:.3f}', 'S2': '{:.3f}', 'S3': '{:.3f}',
                                 'Gap to best': '{:+.3f}', 'Invalid at (m)': lambda v: '' if pd.isna(v) else f'{v:.0f}'}).apply(
        lambda r: ['background-color: #6a1b9a; color: white' if r['Time'] == best else '' for _ in r], axis=1)
    return styled


def best_lap(df, valid_only=True):
    """Lap number of the fastest (valid) complete lap."""
    table = lap_table(df)
    if valid_only:
        table = table[table['Valid']]
    return int(table.loc[table['Time'].idxmin(), 'Lap'])


# ---------------------------------------------------------------- lap comparison

COLOR_A, COLOR_B = '#9b59b6', '#e67e22'


def lap_data(df, n):
    """One lap, keeping only samples where the distance moves forward."""
    lap = df[df['lap'] == n]
    d = lap['lap_distance'].to_numpy()
    previous_max = np.maximum.accumulate(np.r_[-np.inf, d[:-1]])
    return lap[d > previous_max]


def on_grid(lap, grid, column):
    """Resample a column onto a common distance grid (1 sample per metre)."""
    return np.interp(grid, lap['lap_distance'], lap[column])


def find_corners(speed, grid, window=150, min_drop=25):
    """
    Corners = slowest point within +/-150 m, with at least 25 km/h lost before it.
    Works on any track, so we don't need an official corner list.
    """
    corners = []
    for i in range(len(speed)):
        lo, hi = max(0, i - window), min(len(speed), i + window)
        if speed[i] == speed[lo:hi].min() and speed[lo:i + 1].max() - speed[i] >= min_drop:
            if not corners or grid[i] - corners[-1] > window:
                corners.append(grid[i])
    return np.array(corners)


def compare(df, a, b):
    """Both laps on one 1-metre grid, plus the time gap (b - a) at every metre."""
    la, lb = lap_data(df, a), lap_data(df, b)
    grid = np.arange(0, min(la['lap_distance'].max(), lb['lap_distance'].max()), 1.0)
    data = {'grid': grid}
    for col in ['speed', 'throttle', 'brake', 'gear', 'lap_time_s']:
        data[f'{col}_a'] = on_grid(la, grid, col)
        data[f'{col}_b'] = on_grid(lb, grid, col)
    data['gap'] = data['lap_time_s_b'] - data['lap_time_s_a']      # negative = lap b ahead
    data['gap'] -= data['gap'][0]                                     # both start at 0 at the line
    data['corners'] = find_corners(data['speed_a'], grid)
    return data


def corner_table(df, a, b):
    """Per corner: braking point, minimum speed and time gained or lost (lap b vs lap a)."""
    c = compare(df, a, b)
    grid, corners = c['grid'], c['corners']
    edges = np.r_[0, (corners[:-1] + corners[1:]) / 2, grid[-1]]    # zone = halfway to neighbours
    rows = []
    for k, apex in enumerate(corners):
        zone = (grid >= edges[k]) & (grid < edges[k + 1])
        before = zone & (grid <= apex)

        def brake_point(brake):
            braking = grid[before & (brake > 0.1)]
            return braking.min() if len(braking) else np.nan

        i0, i1 = np.where(zone)[0][[0, -1]]
        rows.append({'Corner': k + 1, 'At (m)': int(apex),
                     f'Brake at {a}': brake_point(c['brake_a']), f'Brake at {b}': brake_point(c['brake_b']),
                     f'Min speed {a}': c['speed_a'][zone].min(), f'Min speed {b}': c['speed_b'][zone].min(),
                     f'Time {b} vs {a} (s)': round(c['gap'][i1] - c['gap'][i0], 3)})
    return pd.DataFrame(rows)


def plot_comparison(df, a, b, save=None):
    import matplotlib.pyplot as plt
    c = compare(df, a, b)
    grid = c['grid']
    fig, axes = plt.subplots(4, 1, figsize=(14, 11), sharex=True,
                             gridspec_kw={'height_ratios': [3, 1.5, 1.5, 1]})
    ax = axes[0]
    ax.plot(grid, c['speed_a'], color=COLOR_A, lw=1.4, label=f'Lap {a}')
    ax.plot(grid, c['speed_b'], color=COLOR_B, lw=1.4, label=f'Lap {b}')
    for k, x in enumerate(c['corners']):
        for axx in axes:
            axx.axvline(x, color='grey', ls=':', lw=0.7)
        ax.text(x, ax.get_ylim()[0] if False else c['speed_a'].min() - 25, f'C{k + 1}',
                ha='center', fontsize=8, color='grey')
    ax.set_ylabel('Speed (km/h)')
    ax.legend(loc='lower right')
    ax.set_title(f'Lap {a} vs lap {b}')

    ax = axes[1]
    ax.plot(grid, c['gap'], color='black', lw=1.2)
    ax.axhline(0, color='grey', lw=0.8)
    ax.fill_between(grid, c['gap'], 0, where=c['gap'] < 0, color=COLOR_B, alpha=0.3)
    ax.fill_between(grid, c['gap'], 0, where=c['gap'] > 0, color=COLOR_A, alpha=0.3)
    ax.set_ylabel(f'Gap (s)\n< 0: lap {b} ahead')

    ax = axes[2]
    ax.plot(grid, c['throttle_a'] * 100, color=COLOR_A, lw=1)
    ax.plot(grid, c['throttle_b'] * 100, color=COLOR_B, lw=1)
    ax.plot(grid, -c['brake_a'] * 100, color=COLOR_A, lw=1, ls='--')
    ax.plot(grid, -c['brake_b'] * 100, color=COLOR_B, lw=1, ls='--')
    ax.set_ylabel('Throttle (+)\nBrake (-) %')

    ax = axes[3]
    ax.plot(grid, c['gear_a'], color=COLOR_A, lw=1, drawstyle='steps-post')
    ax.plot(grid, c['gear_b'], color=COLOR_B, lw=1, drawstyle='steps-post')
    ax.set_ylabel('Gear')
    ax.set_xlabel('Distance (m)')
    for axx in axes:
        axx.grid(alpha=0.25)
    plt.tight_layout()
    if save:
        os.makedirs(os.path.dirname(save) or '.', exist_ok=True)
        fig.savefig(save, dpi=150, bbox_inches='tight')
    plt.show()


# ---------------------------------------------------------------- consistency

def all_laps_on_grid(df, laps=None, columns=('speed', 'brake', 'lap_time_s', 'x', 'z')):
    """Every complete lap resampled to the same 1-metre grid: {column: 2D array [lap, metre]}."""
    laps = laps or complete_laps(df)
    data = {n: lap_data(df, n) for n in laps}
    end = min(lap['lap_distance'].max() for lap in data.values())
    grid = np.arange(0, end, 1.0)
    out = {'grid': grid, 'laps': laps}
    for col in columns:
        out[col] = np.array([on_grid(data[n], grid, col) for n in laps])
    return out


def consistency_table(df, laps=None):
    """
    Per corner, across all complete laps:
    - braking point: average and spread (standard deviation)
    - minimum speed: average and spread
    - time: your best through that corner, your average, and the difference (= time you can find)
    """
    g = all_laps_on_grid(df, laps)
    grid = g['grid']
    best = best_lap(df)
    best_speed = g['speed'][g['laps'].index(best)]
    corners = find_corners(best_speed, grid)
    edges = np.r_[0, (corners[:-1] + corners[1:]) / 2, grid[-1]]
    rows = []
    for k, apex in enumerate(corners):
        zone = (grid >= edges[k]) & (grid < edges[k + 1])
        i0, i1 = np.where(zone)[0][[0, -1]]
        before = zone & (grid <= apex)
        brake_points = []
        for brake in g['brake']:
            hit = grid[before & (brake > 0.1)]
            brake_points.append(hit.min() if len(hit) else np.nan)
        brake_points = np.array(brake_points)
        min_speeds = g['speed'][:, zone].min(axis=1)
        times = g['lap_time_s'][:, i1] - g['lap_time_s'][:, i0]
        rows.append({'Corner': f'C{k + 1}', 'At (m)': int(apex),
                     'Brake point (m)': np.nanmean(brake_points) if np.isfinite(brake_points).any() else np.nan,
                     'Brake spread (± m)': np.nanstd(brake_points) if np.isfinite(brake_points).sum() > 1 else np.nan,
                     'Min speed (km/h)': min_speeds.mean(), 'Min speed spread (±)': min_speeds.std(),
                     'Best time (s)': times.min(), 'Average time (s)': times.mean(),
                     'Time to find (s)': times.mean() - times.min()})
    table = pd.DataFrame(rows)
    return table.round({'Brake point (m)': 0, 'Brake spread (± m)': 0, 'Min speed (km/h)': 0,
                        'Min speed spread (±)': 1, 'Best time (s)': 3, 'Average time (s)': 3,
                        'Time to find (s)': 3})


def plot_consistency(df, laps=None, save=None):
    """Left: track map colored by how much your speed changes lap to lap. Right: speed band."""
    import matplotlib.pyplot as plt
    from matplotlib.collections import LineCollection
    g = all_laps_on_grid(df, laps)
    grid, speed = g['grid'], g['speed']
    spread = speed.std(axis=0)
    best = g['laps'].index(best_lap(df))
    x, z = g['x'][best], g['z'][best]
    corners = find_corners(speed[best], grid)

    fig = plt.figure(figsize=(16, 7))
    ax = fig.add_subplot(1, 2, 1)
    points = np.column_stack([x, -z])
    segments = np.stack([points[:-1], points[1:]], axis=1)
    lc = LineCollection(segments, cmap='RdYlGn_r', linewidth=5)
    lc.set_array(spread[:-1])
    lc.set_clim(0, np.percentile(spread, 98))
    ax.add_collection(lc)
    for k, c in enumerate(corners):
        i = int(c)
        ax.annotate(f'C{k + 1}', (x[i], -z[i]), xytext=(8, 8), textcoords='offset points',
                    fontsize=10, fontweight='bold')
    ax.autoscale()
    ax.set_aspect('equal')
    ax.axis('off')
    fig.colorbar(lc, ax=ax, shrink=0.7, label='Speed spread lap to lap (± km/h)')
    ax.set_title(f'Consistency over {len(g["laps"])} laps (red = changes most)')

    ax = fig.add_subplot(1, 2, 2)
    ax.fill_between(grid, speed.min(axis=0), speed.max(axis=0), color='#9b59b6', alpha=0.2,
                    label='Slowest to fastest lap')
    ax.plot(grid, np.median(speed, axis=0), color='#9b59b6', lw=1.2, label='Median lap')
    for k, c in enumerate(corners):
        ax.axvline(c, color='grey', ls=':', lw=0.7)
        ax.text(c, 20, f'C{k + 1}', ha='center', fontsize=8, color='grey')
    ax.set_xlabel('Distance (m)')
    ax.set_ylabel('Speed (km/h)')
    ax.set_ylim(0, None)
    ax.legend(loc='lower right')
    ax.grid(alpha=0.25)
    plt.tight_layout()
    if save:
        os.makedirs(os.path.dirname(save) or '.', exist_ok=True)
        fig.savefig(save, dpi=150, bbox_inches='tight')
    plt.show()


# ---------------------------------------------------------------- track maps (reuses project 02)

class GameCircuit:
    """Looks like FastF1's circuit info, so the drawing functions from track_guide.py work unchanged."""
    def __init__(self, corners):
        self.corners = corners
        self.rotation = 0


def game_telemetry(df, n):
    """One lap in FastF1's column format. Game positions are in metres, FastF1's in decimetres (x10)."""
    lap = lap_data(df, n)
    return pd.DataFrame({
        'Distance': lap['lap_distance'].to_numpy(),
        'X': lap['x'].to_numpy() * 10,
        'Y': -lap['z'].to_numpy() * 10,          # game z points the other way
        'Speed': lap['speed'].to_numpy(),
        'Throttle': lap['throttle'].to_numpy() * 100,
        'Brake': lap['brake'].to_numpy() > 0.1,
        'nGear': lap['gear'].clip(1, 8).to_numpy(),
    })


def real_corners(year, event):
    """Official corner numbers and positions (as a fraction of the lap) from FastF1."""
    import fastf1
    session = fastf1.get_session(year, event, 'Q')
    session.load(weather=False, messages=False)
    corners = session.get_circuit_info().corners
    length = session.laps.pick_fastest().get_telemetry().add_distance()['Distance'].max()
    return corners['Number'].to_numpy(), corners['Distance'].to_numpy() / length


def game_circuit(tel, numbers=None, fractions=None):
    """
    Place corners on the game lap. With official corners: same fraction of the lap
    (the game track is ~1% longer than the real one). Without: corners found from the speed.
    """
    dist = tel['Distance'].to_numpy()
    if fractions is not None:
        d = fractions * dist.max()
    else:
        grid = np.arange(0, dist.max(), 1.0)
        d = find_corners(np.interp(grid, dist, tel['Speed']), grid)
        numbers = np.arange(1, len(d) + 1)
    x, y = np.interp(d, dist, tel['X']), np.interp(d, dist, tel['Y'])
    angle = np.degrees(np.arctan2(y - tel['Y'].mean(), x - tel['X'].mean()))   # labels point outward
    corners = pd.DataFrame({'Number': numbers, 'Letter': '', 'X': x, 'Y': y, 'Angle': angle, 'Distance': d})
    return GameCircuit(corners)


def track_maps(df, lap=None, year=None, event=None, save_prefix=None):
    """Corner table, track character, gear map and driving guide for one of your laps."""
    import sys
    sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '02_track_guide'))
    from track_guide import build_corner_table, track_character, plot_gear_map, plot_driving_guide
    from IPython.display import display

    lap = lap or best_lap(df)
    tel = game_telemetry(df, lap)
    if year and event:
        numbers, fractions = real_corners(year, event)
        circuit = game_circuit(tel, numbers, fractions)
    else:
        circuit = game_circuit(tel)
    table, corners = build_corner_table(tel, circuit)

    print(f'Lap {lap}')
    for k, v in track_character(tel, table).items():
        print(f'  {k}: {v}')
    display(table)
    path = (lambda kind: f'{save_prefix}_{kind}.png') if save_prefix else (lambda kind: None)
    plot_gear_map(tel, circuit, f'My lap {lap}: gear by track position', path('gear_map'))
    plot_driving_guide(tel, circuit, table, corners, f'My lap {lap}: driving guide', path('driving_guide'),
                       legend={'loc': 'upper center', 'bbox_to_anchor': (0.5, 0.0), 'ncol': 4})
    return table


# ---------------------------------------------------------------- me vs a real F1 driver

def real_lap(year, event, driver, session_type='Q'):
    """A real driver's fastest lap from FastF1, in the same column names as compare() uses."""
    import fastf1
    session = fastf1.get_session(year, event, session_type)
    session.load(weather=False, messages=False)
    lap = session.laps.pick_drivers(driver).pick_fastest()
    tel = lap.get_telemetry().add_distance()
    return pd.DataFrame({
        'lap_distance': tel['Distance'].to_numpy(),
        'lap_time_s': tel['Time'].dt.total_seconds().to_numpy(),
        'speed': tel['Speed'].to_numpy(),
        'throttle': tel['Throttle'].to_numpy() / 100,
        'brake': tel['Brake'].to_numpy().astype(float),
        'gear': tel['nGear'].to_numpy(),
    }), lap['LapTime'].total_seconds()


def align_distance(mine, real):
    """
    FastF1's distance is speed x time added up, so it drifts (Miami: 5,342 m vs ~5,412 m real).
    Fix: find the slowest point of each big braking corner in both laps and use them as anchors,
    then stretch the real distance between anchors so the corners line up with the game track.
    """
    my_len, real_len = mine['lap_distance'].max(), real['lap_distance'].max()
    g1, g2 = np.arange(0, my_len, 1.0), np.arange(0, real_len, 1.0)
    c1 = find_corners(np.interp(g1, mine['lap_distance'], mine['speed']), g1)
    c2 = find_corners(np.interp(g2, real['lap_distance'], real['speed']), g2)
    anchors_me, anchors_real = [0.0], [0.0]
    for c in c1:
        k = np.argmin(np.abs(c2 / real_len - c / my_len))        # same corner = closest lap fraction
        if abs(c2[k] / real_len - c / my_len) < 0.02 and c2[k] > anchors_real[-1] and c > anchors_me[-1]:
            anchors_me.append(c)
            anchors_real.append(c2[k])
    anchors_me.append(my_len)
    anchors_real.append(real_len)
    return np.interp(real['lap_distance'], anchors_real, anchors_me)


def official_turns(year, event):
    """
    Official turn numbers, where they are on the fastest real lap of qualifying (FastF1 metres),
    and that lap's distance and speed, so turns_on_lap() can move them onto any of your laps.
    """
    import fastf1
    session = fastf1.get_session(year, event, 'Q')
    session.load(weather=False, messages=False)
    corners = session.get_circuit_info().corners
    tel = session.laps.pick_fastest().get_telemetry().add_distance()
    real = pd.DataFrame({'lap_distance': tel['Distance'].to_numpy(), 'speed': tel['Speed'].to_numpy()})
    return corners['Number'].to_numpy(), corners['Distance'].to_numpy(), real


def turns_on_lap(turns, mine):
    """Where each official turn is on your lap (metres), lined up at the apexes like compare_to_real()."""
    numbers, real_d, real = turns
    on_mine = align_distance(mine, real)                 # real metres -> your metres, at every real sample
    return numbers, np.interp(real_d, real['lap_distance'], on_mine)


def compare_to_real(df, year, event, driver, lap=None, session_type='Q'):
    """
    My lap vs a real lap. The tracks have slightly different lengths, so both are put on
    the same fraction of the lap (0 = line, 1 = line again), then shown in game metres.
    """
    lap = lap or best_lap(df)
    mine = lap_data(df, lap)
    real, real_time = real_lap(year, event, driver, session_type)
    my_len = mine['lap_distance'].max()
    real_d = align_distance(mine, real)                    # real distances moved onto the game track
    grid = np.arange(0, my_len, 1.0)
    out = {'grid': grid, 'lap': lap, 'driver': driver, 'real_time': real_time}
    for col in ['speed', 'throttle', 'brake', 'gear', 'lap_time_s']:
        out[f'{col}_me'] = np.interp(grid, mine['lap_distance'], mine[col])
        out[f'{col}_real'] = np.interp(grid, real_d, real[col])
    out['gap'] = out['lap_time_s_me'] - out['lap_time_s_real']          # > 0 = I'm behind
    out['gap'] -= out['gap'][0]
    numbers, fractions = real_corners(year, event)
    out['corner_numbers'], out['corner_at'] = numbers, fractions * my_len
    return out


def real_corner_table(c):
    """Per official corner: braking point, min speed, gear and time lost vs the real driver."""
    grid, at, me, rd = c['grid'], c['corner_at'], 'me', c['driver']
    edges = np.r_[0, (at[:-1] + at[1:]) / 2, grid[-1]]
    rows = []
    for k, (num, apex) in enumerate(zip(c['corner_numbers'], at)):
        zone = (grid >= edges[k]) & (grid < edges[k + 1])
        i0, i1 = np.where(zone)[0][[0, -1]]
        row = {'Corner': f'T{num}'}
        for who, name in (('me', 'Me'), ('real', rd)):
            spd = c[f'speed_{who}'][zone]
            braking = grid[zone & (grid <= apex + 50) & (c[f'brake_{who}'] > 0.1)]
            row[f'Brake {name} (m)'] = int(braking.min()) if len(braking) else '-'
            row[f'Min speed {name}'] = int(spd.min())
            row[f'Gear {name}'] = int(round(c[f'gear_{who}'][zone][spd.argmin()]))
        row[f'Full throttle {rd} (%)'] = int((c['throttle_real'][zone] >= 0.95).mean() * 100)
        row['Full throttle Me (%)'] = int((c['throttle_me'][zone] >= 0.95).mean() * 100)
        row['Time lost (s)'] = round(c['gap'][i1] - c['gap'][i0], 3)
        rows.append(row)
    return pd.DataFrame(rows)


def plot_vs_real(c, save=None):
    import matplotlib.pyplot as plt
    grid, rd = c['grid'], c['driver']
    me_label = f"Me (lap {c['lap']}, {fmt_time(c['lap_time_s_me'][-1])})"
    real_label = f"{rd} ({fmt_time(c['real_time'])})"
    fig, axes = plt.subplots(4, 1, figsize=(14, 11), sharex=True,
                             gridspec_kw={'height_ratios': [3, 1.5, 1.5, 1]})
    ax = axes[0]
    ax.plot(grid, c['speed_real'], color='#00D2BE', lw=1.4, label=real_label)
    ax.plot(grid, c['speed_me'], color=COLOR_A, lw=1.4, label=me_label)
    for num, x in zip(c['corner_numbers'], c['corner_at']):
        for axx in axes:
            axx.axvline(x, color='grey', ls=':', lw=0.6)
        ax.text(x, 15, f'T{num}', ha='center', fontsize=7, color='grey')
    ax.set_ylim(0, None)
    ax.set_ylabel('Speed (km/h)')
    ax.legend(loc='lower right')
    ax.set_title(f'My lap vs {rd}')
    ax = axes[1]
    ax.plot(grid, c['gap'], color='black', lw=1.2)
    ax.fill_between(grid, c['gap'], 0, color=COLOR_A, alpha=0.25)
    ax.set_ylabel(f'Gap to {rd} (s)')
    ax = axes[2]
    ax.plot(grid, c['throttle_real'] * 100, color='#00D2BE', lw=1)
    ax.plot(grid, c['throttle_me'] * 100, color=COLOR_A, lw=1)
    ax.plot(grid, -c['brake_real'] * 100, color='#00D2BE', lw=1, ls='--')
    ax.plot(grid, -c['brake_me'] * 100, color=COLOR_A, lw=1, ls='--')
    ax.set_ylabel('Throttle (+)\nBrake (-) %')
    ax = axes[3]
    ax.plot(grid, c['gear_real'], color='#00D2BE', lw=1, drawstyle='steps-post')
    ax.plot(grid, c['gear_me'], color=COLOR_A, lw=1, drawstyle='steps-post')
    ax.set_ylabel('Gear')
    ax.set_xlabel('Distance (m, game track)')
    for axx in axes:
        axx.grid(alpha=0.25)
    plt.tight_layout()
    if save:
        fig.savefig(save, dpi=150, bbox_inches='tight')
    plt.show()


def time_loss_split(c):
    """Split the gap: metres where both drivers are flat out (= car) vs everywhere else (= driving)."""
    step = np.diff(c['gap'], prepend=c['gap'][0])
    both_flat = (c['throttle_me'] >= 0.95) & (c['throttle_real'] >= 0.95)
    return {'Both flat out (car: power, drag, setup)': round(step[both_flat].sum(), 2),
            'Braking, corners, part throttle (driving)': round(step[~both_flat].sum(), 2),
            'Total': round(c['gap'][-1], 2)}
