"""
Pre-drive briefing for F1 25: setup, strategy and what to practise.

The knowledge here comes from (checked Dec 2026):
- EA: F1 25 car setups guide (help.ea.com) and "F1 25: 2026 Season Edition master setup, assists & track guide" (ea.com)
- F1Laps: meta setups built from the top 100 fastest setups per track (f1laps.com)
- Traxion: F1 25 setup guide (traxion.gg)
- SimRacingSetup: F1 25 race strategy guide and brake bias / differential guide (simracingsetup.com)
It is a starting point to adjust from, not a perfect setup. Apex (the future guru) can reuse it.
"""
import numpy as np

SOURCES = [
    {'name': 'EA · F1 25 car setups guide', 'url': 'https://help.ea.com/en/articles/f1/f1-25/car-setups-guide'},
    {'name': 'EA · 2026 Season Edition setup & track guide', 'url': 'https://www.ea.com/games/f1/f1-25/news/f1-25-2026-season-edition-tips-and-tricks'},
    {'name': 'F1Laps · meta setups (top 100 fastest)', 'url': 'https://www.f1laps.com/f1-25/setups/miami/meta/'},
    {'name': 'Traxion · F1 25 setup guide', 'url': 'https://traxion.gg/f1-25-setup-guide/'},
    {'name': 'SimRacingSetup · F1 25 race strategy guide', 'url': 'https://simracingsetup.com/ea-sports-f1/f1-25-race-strategy-guide/'},
]

# Real Grand Prix lap counts (the game's % race lengths are a share of these)
RACE_LAPS = {
    'Melbourne': 58, 'Shanghai': 56, 'Suzuka': 53, 'Bahrain': 57, 'Jeddah': 50, 'Miami': 57, 'Imola': 63,
    'Monaco': 78, 'Barcelona': 66, 'Montreal': 70, 'Austria': 71, 'Silverstone': 52, 'Spa': 44,
    'Hungaroring': 70, 'Zandvoort': 72, 'Monza': 53, 'Baku': 51, 'Singapore': 62, 'Austin': 56,
    'Mexico': 71, 'Interlagos': 71, 'Las Vegas': 50, 'Qatar': 57, 'Abu Dhabi': 58,
}

# wing starting points per downforce level (F1 25 wings go 0-50; most tracks suit low numbers)
AERO = {'low': (7, 6), 'medium': (12, 12), 'high': (24, 24)}


def downforce_level(character):
    text = (character or {}).get('Suggested setup', 'Medium').lower()
    return 'low' if text.startswith('low') else 'high' if text.startswith('high') else 'medium'


def setup(character, notes=()):
    """
    A starting setup with the reason for every value. `notes` are personal findings
    (e.g. slides in a corner) that nudge a value, so the setup fits how you drive.
    """
    level = downforce_level(character)
    fw, rw = AERO[level]
    stability = any(n.get('kind') == 'slides' for n in notes)
    if stability:
        rw += 2                                           # more rear wing = less oversteer
    off_diff = 50 if stability else 40

    groups = [
        ('Aerodynamics', [
            ('Front wing', fw, '0–50',
             f'{level.capitalize()} downforce track. More wing = more grip in corners but less top speed. Adding front wing makes the car turn in sharper (more oversteer).'),
            ('Rear wing', rw, '0–50',
             'Keeps the rear planted. Raise it 1–2 steps if the rear steps out; lower it for more straight-line speed.'
             + (' Raised 2 steps because your laps show slides.' if stability else '')),
        ]),
        ('Transmission', [
            ('Differential on throttle', '100%', '10–100%',
             'How much the rear wheels are locked together when accelerating. 100% is fastest; drop 10–20% if you get wheelspin or snap oversteer out of slow corners.'),
            ('Differential off throttle', f'{off_diff}%', '10–100%',
             'Behaviour while braking and coasting into corners. Lower = car rotates more but is looser; higher = more stable.'
             + (' Set higher because of your slides.' if stability else '')),
        ]),
        ('Suspension geometry', [
            ('Front / rear camber', '−3.50° / −2.00°', '−3.5 to −2.5 / −2.2 to −0.7',
             'Tilts the tyres so more rubber touches the ground in corners. The fastest setups all use these values.'),
            ('Front / rear toe', '0.00° / 0.10°', '0–0.5°',
             'Keep it close to zero: more toe sharpens turn-in but adds drag, heat and wear.'),
        ]),
        ('Suspension', [
            ('Front / rear suspension', '41 / 6', '1–41',
             'Very stiff front and soft rear is what the fastest setups use: sharp steering, rear traction.'),
            ('Front / rear anti-roll bar', '10 / 10', '1–21',
             'Controls body roll. Stiffer rear bar = more rotation (oversteer); softer rear = more traction.'),
            ('Front / rear ride height', '22 / 47', '10–40 / 40–100',
             'Lower is faster (less drag, lower centre of gravity) until the car bottoms out over bumps and kerbs.'),
        ]),
        ('Brakes', [
            ('Brake pressure', '100%', '80–100%',
             'Maximum stopping power. Lower it to 90–95% only if you keep locking up.'),
            ('Front brake bias', '55%', '50–70%',
             'Share of braking on the front tyres. Move it forward (56–58%) for big straight-line stops, back (52–54%) for corners you brake into while turning. As the rear tyres wear, move it slightly forward. You can change it while driving.'),
        ]),
        ('Tyres', [
            ('Front tyre pressure', '29.0 psi', '22.5–29.5',
             'The fastest setups run the fronts near the maximum.'),
            ('Rear tyre pressure', '21.5 psi', '20.5–26.5',
             'Fastest setups keep the rears low for traction. Lower pressure = more grip; higher = tyres last longer.'),
        ]),
    ]
    return {'level': level, 'groups': [{'name': n, 'items': [
        {'item': i, 'value': v, 'range': r, 'why': w} for i, v, r, w in items]} for n, items in groups]}


def strategy(track, length):
    """Tyre plan for a race length: '5', '25', '35', '50' or '100' (%)."""
    full = RACE_LAPS.get(track)
    laps = 5 if length == '5' else (round(full * int(length) / 100) if full else None)
    window = lambda a, b: f'laps {max(1, round(laps * a))}–{round(laps * b)}' if laps else f'{int(a*100)}–{int(b*100)}% of the race'
    tips = ['A pit stop costs about 20–25 s, so only stop when fresher tyres win that back.',
            'Pit before a set reaches about 65–75% wear.',
            'Race fuel: enough for the distance plus about one extra lap.']
    if track == 'Monaco' and length != '5':
        plans = [{'name': 'Two stops (Monaco rule)', 'stints': ['Medium', 'Hard', 'Soft'],
                  'when': f'stops around {window(0.3, 0.35)} and {window(0.65, 0.7)}',
                  'why': 'Like the real 2025 rule, the game makes you stop twice at Monaco.'}]
    elif length == '5':
        plans = [{'name': 'No stop', 'stints': ['Soft'], 'when': 'flat out, all 5 laps',
                  'why': 'Softs are the fastest tyre and 5 laps won\'t wear them out. If the strategy screen forces a second compound, follow it.'}]
        tips = ['Start with minimum fuel: the lighter car is faster.', 'Push from lap 1: tyre wear barely matters.']
    elif length in ('25', '35'):
        plans = [
            {'name': 'One stop · Medium → Soft', 'stints': ['Medium', 'Soft'], 'when': f'pit {window(0.5, 0.6)}',
             'why': 'The most common short-race plan: a safe first stint, then the fast tyre for the end.'},
            {'name': 'One stop · Soft → Medium', 'stints': ['Soft', 'Medium'], 'when': f'pit {window(0.35, 0.45)}',
             'why': 'Attack at the start to gain places, then manage the medium to the flag.'},
        ]
        if length == '35':
            plans.append({'name': 'One stop · Hard → Soft', 'stints': ['Hard', 'Soft'], 'when': f'pit {window(0.6, 0.7)}',
                          'why': 'A long first stint on hards, then softs when the car is light.'})
        tips.insert(0, 'In a dry race you must use two different dry compounds, so at least one stop.')
    elif length == '50':
        plans = [
            {'name': 'One stop · Medium → Hard', 'stints': ['Medium', 'Hard'], 'when': f'pit {window(0.4, 0.5)}',
             'why': 'Usually the safest and fastest at half distance.'},
            {'name': 'Two stops · Soft → Medium → Soft', 'stints': ['Soft', 'Medium', 'Soft'],
             'when': f'stops around {window(0.25, 0.3)} and {window(0.65, 0.7)}',
             'why': 'Only worth it with a fast car that can pass, or if the track eats tyres.'},
        ]
    else:
        plans = [
            {'name': 'One stop · Medium → Hard', 'stints': ['Medium', 'Hard'], 'when': f'pit {window(0.35, 0.45)}',
             'why': 'Works on tracks that are easy on tyres.'},
            {'name': 'Two stops · Medium → Hard → Soft', 'stints': ['Medium', 'Hard', 'Soft'],
             'when': f'stops around {window(0.3, 0.35)} and {window(0.7, 0.75)}',
             'why': 'Often faster over full distance: softer tyres, less time lost to wear.'},
        ]
    return {'laps': laps, 'plans': plans, 'tips': tips}


def personal_notes(df, pa):
    """What your own recordings at this track say: slides, inconsistent braking, time to find."""
    notes = []
    try:
        table = pa.consistency_table(df)
    except Exception:
        return notes
    g = pa.all_laps_on_grid(df)
    grid = g['grid']
    best = g['laps'].index(pa.best_lap(df))
    corners = pa.find_corners(g['speed'][best], grid)
    edges = np.r_[0, (corners[:-1] + corners[1:]) / 2, grid[-1]]
    for k in range(len(corners)):
        zone = (grid >= edges[k]) & (grid < edges[k + 1])
        mins = g['speed'][:, zone].min(axis=1)
        slides = int((mins < 0.65 * np.median(mins)).sum())      # far slower than usual = a slide or spin
        if slides >= 2:
            notes.append({'kind': 'slides', 'corner': f'C{k + 1}', 'd': float(corners[k]), 'count': slides,
                          'text': f'{slides} of your laps had a big slide or spin in C{k + 1}. The setup adds rear stability; on track, be patient with the throttle on exit.'})
    for _, row in table.sort_values('Time to find (s)', ascending=False).head(3).iterrows():
        spread = row['Brake spread (± m)']
        text = f"{row['Corner']}: {row['Time to find (s)']:.2f} s between your average and your best there."
        if spread == spread and spread >= 25:                   # not NaN and large
            text += f' Your braking point moves ±{spread:.0f} m: pick a fixed marker and brake there every lap.'
        notes.append({'kind': 'practise', 'corner': row['Corner'], 'text': text})
    return notes


ERS_TIPS = [
    'Set ERS activation to Hold, so boost only runs while you hold the button.',
    'Use short 1–2 second bursts leaving slow corners in 4th or 5th gear onto long straights.',
    'After you let go, power fades over about 3.5 s, so brief taps go a long way.',
]
