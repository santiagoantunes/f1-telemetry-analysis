"""
track_guide.py: F1 track guide tool built on FastF1.

Usage (in a notebook, after enabling the FastF1 cache and loading .env):
    from track_guide import track_guide
    track_guide(2026, 'Miami', 'ANT')                        # one driver, qualifying
    track_guide(2026, 'Miami', 'ANT', compare='RUS')         # + who was faster where
    track_guide(2026, 'Miami', 'ANT', compare_session='R')   # + qualifying vs race
"""
import os

import fastf1
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from matplotlib.collections import LineCollection
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.patches import Patch
from adjustText import adjust_text
from IPython.display import display


# ---------------------------------------------------------------------------
# Loading data
# ---------------------------------------------------------------------------

def load_session(year, track, session_type='Q'):
    """Load one session (e.g. 'Q', 'R', 'FP2', 'S')."""
    session = fastf1.get_session(year, track, session_type)
    session.load()
    return session


def fastest_lap(session, driver):
    """A driver's fastest lap in a session, plus its telemetry with distance."""
    lap = session.laps.pick_drivers(driver).pick_fastest()
    tel = lap.get_telemetry().add_distance()
    return lap, tel


# ---------------------------------------------------------------------------
# Corner table and track character
# ---------------------------------------------------------------------------

def build_corner_table(tel, circuit_info):
    """Brake point, speeds, gear and action for every corner."""
    corners = circuit_info.corners.sort_values('Distance').reset_index(drop=True)
    cd = corners['Distance'].to_numpy()

    apexes, window_starts, window_ends = [], [], []
    for i in range(len(cd)):
        lo = cd[i] - 300 if i == 0 else (cd[i - 1] + cd[i]) / 2
        hi = cd[i] + 300 if i == len(cd) - 1 else (cd[i] + cd[i + 1]) / 2
        window = tel[(tel['Distance'] >= lo) & (tel['Distance'] <= hi)]
        apexes.append(window.loc[window['Speed'].idxmin()])
        window_starts.append(window.index[0])
        window_ends.append(window.index[-1])

    rows = []
    for i, (c, apex) in enumerate(zip(corners.itertuples(), apexes)):
        apex_d = apex['Distance']
        prev_apex_d = apexes[i - 1]['Distance'] if i > 0 else 0
        before = tel[(tel['Distance'] > prev_apex_d) & (tel['Distance'] <= apex_d)]

        brake_on = before['Brake'].to_numpy().astype(bool)
        if brake_on.any():
            start = np.where(brake_on)[0][-1]
            while start > 0 and brake_on[start - 1]:
                start -= 1
            brake_d = before['Distance'].iloc[start]
            entry_speed = before['Speed'].iloc[start]
        else:
            brake_d, entry_speed = np.nan, np.nan

        after = tel[tel['Distance'] > apex_d]
        full = after[after['Throttle'] >= 98]
        throttle_d = full['Distance'].iloc[0] - apex_d if not full.empty else np.nan
        min_thr = before['Throttle'].min() if not before.empty else 100
        braked = not np.isnan(brake_d)

        rows.append({
            'Corner': f"T{c.Number}",
            'Action': 'Brake' if braked else ('Flat out' if min_thr >= 95 else 'Lift'),
            'Brake at (m)': round(brake_d) if braked else '-',
            'Braking length (m)': round(apex_d - brake_d) if braked else '-',
            'Entry speed': round(entry_speed) if braked else '-',
            'Min speed': round(apex['Speed']),
            'Gear': int(apex['nGear']),
            'Min throttle (%)': round(min_thr),
            'Full throttle after (m)': round(throttle_d) if not np.isnan(throttle_d) else '-',
            'Real apex?': ('No (part of previous corner)' if apex.name == window_starts[i]
                           else 'No (still slowing for next corner)' if apex.name == window_ends[i]
                           else 'Yes'),
        })
    return pd.DataFrame(rows), corners


def track_character(tel, corner_table):
    """Summary numbers that describe what kind of track this is."""
    dist = tel['Distance'].to_numpy()
    step = np.diff(dist, prepend=dist[0])                 # meters covered by each sample
    full_pct = step[tel['Throttle'].to_numpy() >= 95].sum() / dist[-1] * 100

    real = corner_table[corner_table['Real apex?'] == 'Yes']
    slow = int((real['Min speed'] < 120).sum())
    medium = int(((real['Min speed'] >= 120) & (real['Min speed'] < 200)).sum())
    fast = int((real['Min speed'] >= 200).sum())

    braking = corner_table[corner_table['Action'] == 'Brake']
    heavy = int(sum(1 for _, r in braking.iterrows() if r['Entry speed'] - r['Min speed'] >= 150))

    # Rough rule of thumb, not a real setup model
    if full_pct >= 70 and slow <= 3:
        downforce = 'Low downforce (prioritize top speed)'
    elif full_pct >= 58:
        downforce = 'Medium downforce (balance straights and corners)'
    else:
        downforce = 'High downforce (prioritize cornering grip)'

    return {
        'Full throttle (% of lap)': round(full_pct),
        'Top speed (km/h)': round(tel['Speed'].max()),
        'Braking zones': len(braking),
        'Heavy braking zones (≥150 km/h lost)': heavy,
        'Slow corners (<120 km/h)': slow,
        'Medium corners (120–200 km/h)': medium,
        'Fast corners (≥200 km/h)': fast,
        'Suggested setup': downforce,
    }


# ---------------------------------------------------------------------------
# Drawing helpers
# ---------------------------------------------------------------------------

def rotate(xy, angle):
    """Rotate points by an angle (radians)."""
    rot = np.array([[np.cos(angle), np.sin(angle)],
                    [-np.sin(angle), np.cos(angle)]])
    return np.matmul(xy, rot)


def track_segments(tel, circuit_info):
    """Rotate the track and cut it into small line segments for coloring."""
    angle = circuit_info.rotation / 180 * np.pi
    xy = rotate(np.column_stack([tel['X'], tel['Y']]), angle)
    points = xy.reshape(-1, 1, 2)
    return np.concatenate([points[:-1], points[1:]], axis=1), angle


def label_corner(ax, corner, angle, text, distance):
    """Place a label pushed outward from a corner. Returns the text and the corner point."""
    offset = rotate(np.array([distance, 0]), corner['Angle'] / 180 * np.pi)
    label_xy = rotate(np.array([corner['X'], corner['Y']]) + offset, angle)
    point_xy = rotate(np.array([corner['X'], corner['Y']]), angle)
    t = ax.text(label_xy[0], label_xy[1], text, fontsize=7, ha='center', va='center',
                bbox=dict(boxstyle='round', facecolor='white', edgecolor='grey'))
    return t, point_xy


def spread_labels(ax, labels, segments):
    """Move labels so they don't overlap each other or the track."""
    if not labels:
        return
    texts = [t for t, _ in labels]
    targets = np.array([p for _, p in labels])
    track = segments[::5, 0, :]
    adjust_text(texts, ax=ax,
                x=track[:, 0], y=track[:, 1],
                target_x=targets[:, 0], target_y=targets[:, 1],
                arrowprops=dict(arrowstyle='-', color='grey', lw=0.8),
                expand=(1.3, 1.6))


def new_track_axes(segments, figsize=(11, 8)):
    """Blank figure sized to the track, no axes."""
    fig, ax = plt.subplots(figsize=figsize)
    pts = segments[:, 0, :]
    pad = 0.08 * (pts.max(axis=0) - pts.min(axis=0))
    ax.set_xlim(pts[:, 0].min() - pad[0], pts[:, 0].max() + pad[0])
    ax.set_ylim(pts[:, 1].min() - pad[1], pts[:, 1].max() + pad[1])
    ax.set_aspect('equal')
    ax.axis('off')
    return fig, ax


def finish(fig, save_path):
    if save_path:
        fig.savefig(save_path, dpi=150, bbox_inches='tight')
    plt.show()


# ---------------------------------------------------------------------------
# Maps and charts
# ---------------------------------------------------------------------------

def plot_gear_map(tel, circuit_info, title, save_path=None):
    segments, angle = track_segments(tel, circuit_info)
    cmap = plt.get_cmap('viridis', 8)
    lc = LineCollection(segments, cmap=cmap, norm=BoundaryNorm(np.arange(0.5, 9.5, 1), cmap.N),
                        linewidth=5)
    lc.set_array(tel['nGear'].to_numpy().astype(float)[:-1])

    fig, ax = new_track_axes(segments, figsize=(10, 8))
    ax.add_collection(lc)
    fig.colorbar(lc, ax=ax, ticks=range(1, 9), shrink=0.6).set_label('Gear')
    labels = [label_corner(ax, c, angle, f"T{c['Number']}", 500)
              for _, c in circuit_info.corners.iterrows()]
    spread_labels(ax, labels, segments)
    ax.set_title(title)
    finish(fig, save_path)


def plot_driving_guide(tel, circuit_info, corner_table, corners, title, save_path=None,
                       legend=None):
    segments, angle = track_segments(tel, circuit_info)
    brake = tel['Brake'].to_numpy().astype(bool)
    thr = tel['Throttle'].to_numpy()
    spd = tel['Speed'].to_numpy()
    dspd = np.diff(spd, prepend=spd[0])

    state = np.full(len(tel), 3)                      # 3 = building throttle (exit)
    state[thr >= 95] = 0                              # 0 = full throttle
    state[(thr < 95) & (~brake) & (dspd <= 0)] = 1    # 1 = lift
    state[brake] = 2                                  # 2 = braking

    colors = ['#2ecc71', '#f1c40f', '#e74c3c', '#3498db']
    lc = LineCollection(segments, cmap=ListedColormap(colors),
                        norm=BoundaryNorm([-0.5, 0.5, 1.5, 2.5, 3.5], 4), linewidth=5)
    lc.set_array(state[:-1])

    fig, ax = new_track_axes(segments)
    ax.add_collection(lc)
    ax.legend(handles=[Patch(color=colors[0], label='Full throttle'),
                       Patch(color=colors[1], label='Lift'),
                       Patch(color=colors[2], label='Braking'),
                       Patch(color=colors[3], label='Building throttle (exit)')],
              **(legend or {'loc': 'lower right'}))
    labels = [label_corner(ax, c, angle,
                           f"{row['Corner']}\nGear {row['Gear']} · {row['Min speed']} km/h", 700)
              for (_, c), (_, row) in zip(corners.iterrows(), corner_table.iterrows())
              if row['Action'] == 'Brake']
    spread_labels(ax, labels, segments)
    ax.set_title(title)
    finish(fig, save_path)


def minisector_winners(tel_a, tel_b, n=25):
    """Split the lap into n equal mini-sectors; return the edges and who was faster (0=A, 1=B)."""
    max_d = min(tel_a['Distance'].max(), tel_b['Distance'].max())
    edges = np.linspace(0, max_d, n + 1)
    t_a = np.interp(edges, tel_a['Distance'], tel_a['Time'].dt.total_seconds())
    t_b = np.interp(edges, tel_b['Distance'], tel_b['Time'].dt.total_seconds())
    sector_a, sector_b = np.diff(t_a), np.diff(t_b)       # time spent in each mini-sector
    winners = (sector_b < sector_a).astype(int)
    return edges, winners, sector_a - sector_b


def plot_minisectors(tel_a, tel_b, name_a, name_b, circuit_info, title,
                     color_a='#00D2BE', color_b='#FF8700', n=25, save_path=None):
    edges, winners, gains = minisector_winners(tel_a, tel_b, n)
    segments, angle = track_segments(tel_a, circuit_info)
    seg_d = tel_a['Distance'].to_numpy()[:-1]
    seg_sector = np.clip(np.searchsorted(edges, seg_d, side='right') - 1, 0, n - 1)

    lc = LineCollection(segments, cmap=ListedColormap([color_a, color_b]),
                        norm=BoundaryNorm([-0.5, 0.5, 1.5], 2), linewidth=6)
    lc.set_array(winners[seg_sector])

    fig, ax = new_track_axes(segments)
    ax.add_collection(lc)
    wins_a, wins_b = int((winners == 0).sum()), int((winners == 1).sum())
    ax.legend(handles=[Patch(color=color_a, label=f'{name_a} faster ({wins_a}/{n})'),
                       Patch(color=color_b, label=f'{name_b} faster ({wins_b}/{n})')],
              loc='lower right')
    labels = [label_corner(ax, c, angle, f"T{c['Number']}", 500)
              for _, c in circuit_info.corners.iterrows()]
    spread_labels(ax, labels, segments)
    ax.set_title(title)
    finish(fig, save_path)
    return wins_a, wins_b


def plot_speed_compare(tel_a, tel_b, name_a, name_b, circuit_info, title,
                       color_a='#00D2BE', color_b='#FF8700', save_path=None):
    """Speed and throttle traces of two laps on top of each other."""
    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(14, 7), sharex=True,
                                   gridspec_kw={'height_ratios': [3, 1]})
    for tel, name, color in [(tel_a, name_a, color_a), (tel_b, name_b, color_b)]:
        ax1.plot(tel['Distance'], tel['Speed'], color=color, label=name)
        ax2.plot(tel['Distance'], tel['Throttle'], color=color)
    for _, c in circuit_info.corners.iterrows():
        for ax in (ax1, ax2):
            ax.axvline(c['Distance'], color='grey', linestyle='--', alpha=0.3)
        ax1.text(c['Distance'], ax1.get_ylim()[0] + 5, f"T{c['Number']}", ha='center', fontsize=7)
    ax1.set_ylabel('Speed (km/h)')
    ax2.set_ylabel('Throttle (%)')
    ax2.set_xlabel('Distance (m)')
    ax1.legend()
    ax1.set_title(title)
    plt.tight_layout()
    finish(fig, save_path)


def fmt_lap(td):
    s = td.total_seconds()
    return f"{int(s // 60)}:{s % 60:06.3f}"


# ---------------------------------------------------------------------------
# Main function
# ---------------------------------------------------------------------------

def track_guide(year, track, driver, session_type='Q', compare=None, compare_session=None,
                save=True):
    """
    Full track guide for any track.

    year, track, driver : e.g. 2026, 'Miami', 'ANT'
    session_type        : 'Q' (default), 'R', 'FP1', 'FP2', 'FP3', 'S'
    compare             : another driver code (e.g. 'RUS') -> mini-sector map + speed comparison
    compare_session     : another session for the SAME driver (e.g. 'R') -> qualifying vs race
    save                : save all charts into the images/ folder
    """
    session = load_session(year, track, session_type)
    circuit_info = session.get_circuit_info()
    event = session.event['EventName']
    lap, tel = fastest_lap(session, driver)

    corner_table, corners = build_corner_table(tel, circuit_info)
    name = f"{year}_{track}_{driver}_{session_type}".replace(' ', '_')
    os.makedirs('images', exist_ok=True)
    path = lambda kind: f"images/{name}_{kind}.png" if save else None

    print(f"{event} {year} · {session_type} · {driver} · fastest lap {fmt_lap(lap['LapTime'])}\n")

    # 1. Track character
    print('TRACK CHARACTER')
    for key, value in track_character(tel, corner_table).items():
        print(f"  {key}: {value}")
    print()

    # 2. Corner table and maps
    display(corner_table)
    plot_gear_map(tel, circuit_info, f"{event} – {driver}: Gear by Track Position", path('gear_map'))
    plot_driving_guide(tel, circuit_info, corner_table, corners,
                       f"{event} – {driver}: Driving Guide", path('driving_guide'))

    # 3. Compare with another driver (same session)
    if compare:
        lap_b, tel_b = fastest_lap(session, compare)
        gap = (lap_b['LapTime'] - lap['LapTime']).total_seconds()
        print(f"\n{driver} {fmt_lap(lap['LapTime'])} vs {compare} {fmt_lap(lap_b['LapTime'])} "
              f"(gap {gap:+.3f} s)")
        plot_minisectors(tel, tel_b, driver, compare, circuit_info,
                         f"{event} – {driver} vs {compare}: Who Was Faster Where",
                         save_path=path(f'vs_{compare}_minisectors'))
        plot_speed_compare(tel, tel_b, driver, compare, circuit_info,
                           f"{event} – {driver} vs {compare}",
                           save_path=path(f'vs_{compare}_speed'))

    # 4. Compare with another session (same driver)
    if compare_session:
        session_b = load_session(year, track, compare_session)
        lap_b, tel_b = fastest_lap(session_b, driver)
        table_b, _ = build_corner_table(tel_b, circuit_info)
        print(f"\n{driver}: {session_type} {fmt_lap(lap['LapTime'])} vs "
              f"{compare_session} {fmt_lap(lap_b['LapTime'])}")

        diff = pd.DataFrame({
            'Corner': corner_table['Corner'],
            f'Action {session_type}': corner_table['Action'],
            f'Action {compare_session}': table_b['Action'],
            f'Min speed {session_type}': corner_table['Min speed'],
            f'Min speed {compare_session}': table_b['Min speed'],
            'Speed diff (km/h)': table_b['Min speed'] - corner_table['Min speed'],
            f'Gear {session_type}': corner_table['Gear'],
            f'Gear {compare_session}': table_b['Gear'],
        })
        display(diff)
        plot_speed_compare(tel, tel_b, f'{driver} {session_type}', f'{driver} {compare_session}',
                           circuit_info, f"{event} – {driver}: {session_type} vs {compare_session}",
                           color_b='#9b59b6', save_path=path(f'vs_{compare_session}'))
        plot_driving_guide(tel_b, circuit_info, table_b, corners,
                           f"{event} – {driver} ({compare_session}): Driving Guide",
                           path(f'{compare_session}_driving_guide'))

    return corner_table
