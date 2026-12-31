# F1 Telemetry Analysis

Formula 1 telemetry projects built with Python and [FastF1](https://docs.fastf1.dev), using real 2026 session data.

| # | Project | What it does |
|---|---|---|
| 01 | [Lap Comparison](01_lap_comparison/lap_comparison.ipynb) | Where did Antonelli find 0.399 s over his teammate Russell at the 2026 Miami GP? |
| 02 | [Track Guide](02_track_guide/) | A reusable tool that builds a driving guide for any track, driver and session |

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
4. **Data alignment matters.** Merged car and position telemetry brought the time-gap plot within about 0.02–0.03 s of the official sector times, vs about 0.07 s with car data only. Remaining spikes in braking zones are treated as artifacts.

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

**What it produces**

- **Track character:** full-throttle %, braking zones, slow/medium/fast corners and a suggested downforce level
- **Corner table:** braking point, entry and minimum speed, gear and action (brake / lift / flat out) for every corner
- **Gear map** and **driving guide map**
- **Mini-sector map:** the lap split into 25 sections, each colored by the faster driver
- **Qualifying vs race comparison** for the same driver

### Driving guide: Miami, Antonelli (qualifying)
![Driving guide](02_track_guide/images/2026_Miami_ANT_Q_driving_guide.png)

### Who was faster where: Antonelli vs Russell
![Mini-sectors](02_track_guide/images/2026_Miami_ANT_Q_vs_RUS_minisectors.png)

### Qualifying vs race: Antonelli
![Qualifying vs race](02_track_guide/images/2026_Miami_ANT_Q_vs_R.png)

**Findings (Miami)**

- **Track character:** 68% of the lap at full throttle, 343 km/h top speed, 9 braking zones (3 heavy: T1, T11, T17), mostly slow corners, which suggests medium downforce.
- **Qualifying vs race:** Antonelli's race lap was about 4.2 s slower. Fast corners lost the most speed (T3: −34 km/h, T5: −23, T6: −19, often one gear lower), while slow corners barely changed (T11, T16, T17: within 1–4 km/h). A heavier car on worn tires loses the most where grip matters most.
- **Lift and coast:** the race lap shows a lift before braking into T1 and T17, which doesn't appear in qualifying.

**How it works:** corner positions come from FastF1's circuit info. Each corner's apex is the slowest point within its own window (halfway to its neighbors), and braking points are found by walking back from the apex to where the brake was first applied. Labels are placed with [adjustText](https://github.com/Phlya/adjustText) so they don't overlap.

---

## Limitations

- Public F1 telemetry is sampled only a few times per second, and the brake channel is on/off, not brake pressure.
- Energy deployment isn't in the public data, so conclusions about it are inferences.
- The downforce suggestion is a rule of thumb, not a setup model.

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

Then open either notebook and run the cells in order. Downloaded data is cached in `cache/`, shared by both projects.

## Project structure

```
├── 01_lap_comparison/
│   ├── lap_comparison.ipynb
│   └── images/
├── 02_track_guide/
│   ├── track_guide.py
│   ├── track_guide.ipynb
│   └── images/
├── requirements.txt
└── README.md
```

## Tools

Python · FastF1 · pandas · NumPy · matplotlib · adjustText · Jupyter

## Author

Santiago Antunes, Mechanical Engineering, University of Florida · [LinkedIn](https://www.linkedin.com/in/santiago-antunes/)
