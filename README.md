# F1 Telemetry Analysis

Formula 1 telemetry projects built with Python: real 2026 session data from [FastF1](https://docs.fastf1.dev), and my own laps recorded live from the F1 25 game on PS5.

| # | Project | What it does |
|---|---|---|
| 01 | [Lap Comparison](01_lap_comparison/lap_comparison.ipynb) | Where did Antonelli find 0.399 s over his teammate Russell at the 2026 Miami GP? |
| 02 | [Track Guide](02_track_guide/) | A reusable tool that builds a driving guide for any track, driver and session |
| 03 | [PS5 Telemetry](03_ps5_telemetry/) | A live recorder for the F1 25 game, plus an analysis of my own laps against each other and against Antonelli's pole lap |

---

## 01: Lap Comparison: Antonelli vs Russell (2026 Miami GP Qualifying)

**Question:** Antonelli took pole by 0.399 s over Russell. They drive the same car, so where did that time come from?

| Sector | ANT | RUS | ANT faster by |
|---|---|---|---|
| S1 | 29.743 | 29.977 | 0.234 s |
| S2 | 33.431 | 33.559 | 0.128 s |
| S3 | 24.624 | 24.661 | 0.037 s |
| **Lap** | **1:27.798** | **1:28.197** | **0.399 s** |

![Time gap](01_lap_comparison/images/time_gap.png)

**Findings**

1. **Antonelli built most of his advantage in Sector 1**, carrying more speed through the fast T4–T6 section and a higher minimum speed at T8.
2. **Russell was faster at the end of the T10–T11 straight.** Both were at 100% throttle, but Antonelli's speed dropped earlier (about 5 km/h slower at 2,700–2,900 m), which is consistent with an earlier energy-deployment limit under the 2026 rules. Slipstream or drag differences can't be ruled out.
3. **Different technique in the slowest corners.** At T16 and T17, Russell used 1st gear while Antonelli held 2nd and braked about 40 m earlier at T17. The net effect was small (S3: 0.037 s).
4. **Data alignment matters.** Merged car and position telemetry brought the time-gap plot within about 0.02–0.03 s of the official sector times, vs about 0.07 s with car data only.

More charts: [speed trace](01_lap_comparison/images/speed_trace.png) · [speed, throttle, brake and gear](01_lap_comparison/images/ANT_vs_RUS.png)

---

## 02: Track Guide

`track_guide.py` turns any session into a driving guide with one line:

```python
from track_guide import track_guide

track_guide(2026, 'Miami', 'ANT')                         # guide + track character
track_guide(2026, 'Miami', 'ANT', compare='RUS')          # + who was faster where
track_guide(2026, 'Miami', 'ANT', compare_session='R')    # + qualifying vs race
```

**What it produces:** track character (full-throttle %, braking zones, corner types, suggested downforce), a corner table (braking point, speeds, gear and action for every corner), a gear map, a driving guide map, a mini-sector map of who was faster where, and a qualifying vs race comparison.

![Driving guide](02_track_guide/images/2026_Miami_ANT_Q_driving_guide.png)

![Mini-sectors](02_track_guide/images/2026_Miami_ANT_Q_vs_RUS_minisectors.png)

**Findings (Miami)**

- **Track character:** 68% of the lap at full throttle, 343 km/h top speed, 9 braking zones (3 heavy: T1, T11, T17), mostly slow corners, which suggests medium downforce.
- **Qualifying vs race:** Antonelli's race lap was about 4.2 s slower. Fast corners lost the most speed (T3: −34 km/h, T5: −23, T6: −19), while slow corners barely changed (within 1–4 km/h).
- **Lift and coast:** the race lap shows a lift before braking into T1 and T17, which doesn't appear in qualifying.

More: [qualifying vs race](02_track_guide/images/2026_Miami_ANT_Q_vs_R.png) · [gear map](02_track_guide/images/2026_Miami_ANT_Q_gear_map.png)

---

## 03: PS5 Telemetry (F1 25)

The F1 25 game streams telemetry over Wi-Fi. `recorder.py` catches those packets, decodes the raw bytes using EA's UDP specification and saves every lap at **60 samples per second**, about 10 times more often than public F1 data. `ps5_analysis.py` then cleans the recording and compares laps.

### My lap vs Antonelli's pole lap (Miami)

![Me vs Antonelli](03_ps5_telemetry/images/miami_me_vs_ANT.png)

My best valid lap (1:34.061 in this chart, 1:34.070 by the game's timer) vs Antonelli's 1:27.798.

| Where the 6.27 s went | Time |
|---|---|
| Both flat out (car: power, drag, setup) | 3.92 s |
| Braking, corners, part throttle (driving) | 2.35 s |

- **Most of the gap is the car.** On the straights after T8 and T16 we're both at full throttle, but he reaches 330 km/h about 590 m earlier.
- **The 2026 energy limit shows up again.** At the end of the back straight, Antonelli's speed drops from 343 to 325 km/h at full throttle, the same pattern as in project 01.
- **Where I lose time driving:** T4–T6 (he carries 40–55 km/h more on part throttle, while I lift completely), T8 (he brakes 15 m earlier and carries 24 km/h more), T11 (90 vs 43 km/h) and the T16 exit (he stays in 2nd gear, while I drop to 1st).
- **Where I matched or beat him:** T17 (same braking point and minimum speed) and T13–T14.

### My laps against each other

![Lap 12 vs lap 17](03_ps5_telemetry/images/miami_lap12_vs_lap17.png)

- **16 laps** recorded in Time Trial. My fastest lap (1:32.745) was 1.3 s quicker than my best valid lap (1:34.070), but it was invalid.
- **About 1.0 s came from T11–T16:** on the slower lap I built brake pressure gradually, arrived too fast, and dropped to 1st gear at 43 km/h. The faster lap braked at 100% straight away.
- **Track limits cost the most:** only 3 of 16 laps were valid, with hotspots at T1–T2 and T17–T18.

### Consistency over 16 laps

![Consistency](03_ps5_telemetry/images/miami_consistency.png)

- **Most time to find:** T12–T16 (1.0 s on average vs my best), mostly from slides and spins.
- **Least consistent braking:** T8 (±46 m) and T17 (±36 m).
- **Ideal lap** (my best time in every corner added up): 1:31.0.

More: [my driving guide](03_ps5_telemetry/images/miami_my_best_driving_guide.png) · [my gear map](03_ps5_telemetry/images/miami_my_best_gear_map.png)

### How it works

- **Recording:** every packet starts with a 29-byte header (packet type and which car is mine). The recorder decodes 4 packet types (motion, session, lap data, car telemetry) with Python's `struct` and writes one row per telemetry packet.
- **Cleaning:** a flashback makes the game's frame counter jump backward, so a sample is kept only if every later sample has a higher frame number. The same rule removes pauses. Out laps and laps with Wi-Fi dropouts are excluded.
- **Comparing laps:** every lap is resampled to one point per metre with `np.interp`, so laps can be compared at the same place on track. Corners are found automatically from the speed (the slowest point within 150 m after losing at least 25 km/h).
- **Track maps:** my lap is converted to FastF1's format so the drawing functions from project 02 work unchanged. Official corner numbers are placed at the same fraction of the lap.
- **Me vs a real driver:** FastF1 measures distance by adding up speed × time, which drifts (5,342 m vs the game's 5,410 m at Miami). The two laps are aligned at the slowest point of each big corner, and the real lap's distance is stretched in between.

### Using it

```python
df = load_session()                                # newest recording, cleaned
show_lap_table(df)                                 # lap and sector times, validity
plot_comparison(df, 12, 17)                        # any two of my laps
plot_consistency(df)                               # consistency map
track_maps(df, year=2026, event='Miami')           # gear map + driving guide
vs = compare_to_real(df, 2026, 'Miami', 'RUS')     # any real driver, track and session
plot_vs_real(vs)
```

**Coming next:** a live dashboard in the browser (speed, gear, inputs, tyres, live delta to my best lap) and a voice coach that gives race-engineer style feedback on the straights.

---

## Limitations

- Public F1 telemetry is sampled only a few times per second, and the brake channel is on/off, not brake pressure.
- Energy deployment isn't in the public data, so conclusions about it are inferences.
- The downforce suggestion is a rule of thumb, not a setup model.
- The game car and the real car aren't the same, so a game-vs-real comparison shows driving differences best in the corners. Time lost while both are flat out is mostly the car.
- On a controller, the throttle is often fully pressed or fully released, so part-throttle use looks different from a real driver's.

## How to run

```bash
git clone https://github.com/santiagoantunes/f1-telemetry-analysis.git
cd f1-telemetry-analysis
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

FastF1 needs an F1 account to download session data. Create a `.env` file in the project folder:

```
F1_USERNAME=your_email
F1_PASSWORD=your_password
```

Then open any notebook and run the cells in order. Downloaded data is cached in `cache/`, shared by all projects.

**Recording from the game (F1 25):**
1. Find your computer's IP address (Mac: `ipconfig getifaddr en0`). The console and computer must be on the same network.
2. In the game, go to **Settings → Telemetry Settings**: UDP Telemetry **On**, Broadcast Mode **Off**, IP Address **your computer's IP**, Port **20777**, Send Rate **60 Hz**, Format **2025**.
3. Run `python3 recorder.py` in `03_ps5_telemetry/`, drive, and press **Ctrl + C** when you're done. The recording is saved in `03_ps5_telemetry/laps/`.
4. Open `03_ps5_telemetry/analysis.ipynb` and click **Run All**.

## Project structure

```
├── 01_lap_comparison/
│   ├── lap_comparison.ipynb
│   └── images/
├── 02_track_guide/
│   ├── track_guide.py         ← track guide functions
│   ├── track_guide.ipynb
│   └── images/
├── 03_ps5_telemetry/
│   ├── recorder.py            ← records F1 25 telemetry over Wi-Fi
│   ├── ps5_analysis.py        ← cleaning, lap comparison, consistency, me vs real driver
│   ├── analysis.ipynb
│   ├── laps/                  ← my recordings (CSV)
│   └── images/
├── requirements.txt
└── README.md
```

## Tools

Python · FastF1 · pandas · NumPy · matplotlib · adjustText · Jupyter · UDP sockets (`socket`, `struct`)

## Author

Santiago Antunes, Mechanical Engineering, University of Florida · [LinkedIn](https://www.linkedin.com/in/santiago-antunes/)
