# Antonelli vs Russell: 2026 Miami GP Qualifying Telemetry

A lap comparison of the two Mercedes drivers' fastest qualifying laps at the 2026 Miami Grand Prix, built with Python and [FastF1](https://docs.fastf1.dev).

**Question:** Antonelli took pole by 0.399 s over his teammate Russell. They drive the same car, so where did that time come from?

## Approach

1. Loaded 2026 Miami qualifying data with FastF1 and picked each driver's fastest lap.
2. Compared speed, throttle, brake and gear against distance, with all 19 corners labeled.
3. Built a time-gap (delta) plot across the lap, with sector boundaries calculated from the official sector times.
4. Checked the delta plot against the official sector times to confirm it was accurate.

## Results

| Sector | ANT | RUS | ANT faster by |
|---|---|---|---|
| S1 | 29.743 | 29.977 | 0.234 s |
| S2 | 33.431 | 33.559 | 0.128 s |
| S3 | 24.624 | 24.661 | 0.037 s |
| **Lap** | **1:27.798** | **1:28.197** | **0.399 s** |

### Speed trace
![Speed trace](images/speed_trace.png)

### Speed, throttle, brake and gear
![Telemetry comparison](images/ANT_vs_RUS.png)

### Time gap across the lap
Rising line = Antonelli gaining, falling line = Russell gaining.

![Time gap](images/time_gap.png)

## Findings

**1. Antonelli built most of his advantage in Sector 1.**
0.234 s of the 0.399 s gap came in S1. The speed trace shows him carrying more speed through the fast T4–T6 section and a higher minimum speed at T8.

**2. Russell was faster at the end of the T10–T11 straight.**
Both drivers held 100% throttle from T10 to T11, but Antonelli's speed began dropping earlier, about 5 km/h slower than Russell at 2,700 m and 2,900 m. With identical throttle, this points to energy deployment (2026 cars can run short of deployable battery energy on long straights). Slipstream or drag differences could also explain it, so this is a likely cause rather than a confirmed one.

**3. Different technique in the slowest corners.**
At T16 and T17, Russell dropped to 1st gear while Antonelli stayed in 2nd. At T17, Antonelli also began braking about 40 m earlier, suggesting he braked earlier and rolled more speed through the corner in a higher gear. The net effect was small: S3 was the closest sector (0.037 s).

**4. Data alignment matters.**
The first time-gap plot, using car data only, was off by about 0.07 s against the official S2 time. Switching to merged telemetry (car + position data) reduced the error to about 0.02–0.03 s. A remaining spike at T17 reverses within about 100 m and doesn't match the speed traces, so it's treated as an artifact. Official sector times were used as the reference throughout.

**Engineering takeaway:** Antonelli won the lap through corner speed in Sector 1. If his car ran short of energy on the T10–T11 straight, a different deployment plan there could have extended his margin.

## Limitations

- Public F1 telemetry is sampled only a few times per second, and the brake channel is on/off rather than brake pressure.
- Energy deployment isn't in the public data, so Finding 2 is an inference, not a measurement.

## How to run

```bash
git clone <this repo>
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

Then open `lap_comparison.ipynb` in VS Code or Jupyter and run the cells in order. Downloaded data is cached in `cache/`.

## Tools

Python · FastF1 · pandas · NumPy · matplotlib · Jupyter

## Author

Santiago Antunes, Mechanical Engineering, University of Florida
