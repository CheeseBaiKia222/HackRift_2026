# Haltkey (working name): venue demo

A drunk-driving prevention system built around a venue's **custody-and-return loop**:
guests wear a transdermal bracelet, the venue holds their car access, a reading over the
limit locks the car, and the car is only released when the bracelet is returned **and** a
breath test passes **and** an AI forecast says the guest will stay under the limit for the next hour.

All alcohol readings, devices, venue, guests and plates are **simulated**.

## Run it (Windows PowerShell)

```powershell
cd haltkey-app
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m haltkey
```

Open http://127.0.0.1:8000 for the app and http://127.0.0.1:8000/docs for the interactive API docs.
macOS/Linux: use `source .venv/bin/activate` instead of the Activate line.

Run the tests:

```powershell
pip install -r requirements-dev.txt
pytest -q
```

## Project layout

```
haltkey-app/
├── haltkey/
│   ├── config.py      All tunable constants: lag, absorption, limits, drink sizes
│   ├── physiology.py  Widmark blood-alcohol model (absorption + elimination)
│   ├── devices.py     Mock hardware: bracelet, breathalyser, key locker, digital key, exit barrier
│   ├── forecast.py    AI release-risk forecast: features, neural network, risk
│   ├── model_data/    Trained weights and saved evaluation results
│   ├── models.py      Status enum and plain data types
│   ├── engine.py      Venue simulation: check-in, lock rules, kiosk, alternatives, JSON views
│   ├── seed.py        Five sample guests so the demo opens mid-evening (21:10)
│   ├── api.py         FastAPI app: background clock + REST endpoints + serves the frontend
│   └── __main__.py    `python -m haltkey` entry point
├── static/
│   ├── index.html     Guest app, lag chart, checkout kiosk and venue console
│   └── app.js         Thin client: polls /api/state every 500 ms, posts actions
├── training/          Simulated people, model training and evaluation
└── tests/             pytest: physiology, lag, lock rules, tamper, kiosk, HTTP loop
```

## How the simulation works

| Piece | Model |
|---|---|
| True BAC | Widmark: grams in body / (r × weight × 10). Absorption rate 4/hr, elimination 0.015 %/hr. r = 0.68 male, 0.55 female |
| Guest variation | Guests checked in through the app get random absorption, elimination, sensor lag (25–80 min) and sensor gain. Hidden from the rules and the AI |
| Bracelet | True BAC from 40 min earlier (sample guests), smoothed over 12 min, ±0.002 % noise. Returns `None` with no skin contact |
| Reading lock | Bracelet estimate ≥ limit → car locked |
| AI lock (default) | AI forecast gives ≥ 70 % chance of being over the limit within 60 min → car locked |
| Trend lock (old rule) | Estimate ≥ half the limit and (estimate + 20-min trend × 30 min) ≥ limit → car locked |
| Tamper | Bracelet removed or clasp broken before checkout → session voided, staff-witnessed breath test required |
| Kiosk | Return bracelet → breath test (current BAC, ±0.002 %) → release if under limit and AI risk < 10 %. The AI can add a hold, never override a failed breath test |
| Alternatives | Ride home, designated driver (must blow under 0.02 %), or overnight parking. Held cars can be collected from 07:00 with a breath test |

Breath readings are also shown in µg/100 ml breath (0.08 % BAC ≈ 35 µg, Singapore's breath limit).

## The AI forecast

A breath test only says where someone is *now*. Anyone who has just finished a round can pass it and
go over the limit on the drive home. The forecast closes that gap.

- **Sees:** bracelet readings, recorded drinks, weight, sex and the breath result. Never the true BAC.
- **Does:** the Widmark formula makes a first forecast, then a small neural network corrects it and estimates its own error.
- **Returns:** expected BAC for the next 60 minutes, the chance of going over the limit, and a retest time.

Results on simulated people it never saw in training (also in the app's **AI evidence** tab):

| Who decides at the kiosk | Over the limit within an hour of release | Safe guests held needlessly |
|---|---|---|
| Breath test only | 890 of 13,318 (6.7 %) | 0 |
| Breath + formula, equally cautious | 97 of 11,480 (0.8 %) | 1,045 (8.4 %) |
| **Breath + AI** | **48 of 11,431 (0.4 %)** | 1,045 (8.4 %) |

Limits: training and test people come from the same kind of simulator, so this shows the method works,
not that it is accurate on real people. For locking during the evening the AI is only about as good as the formula.

Retrain or re-evaluate:

```powershell
pip install -r requirements-train.txt
python -m training.train
python -m training.evaluate
```

## API

| Method | Path | Body |
|---|---|---|
| GET | `/api/state` | — |
| GET | `/api/guests/{id}/history` | — |
| POST | `/api/clock` | `{"speed": 0 \| 10 \| 60 \| 300}` |
| POST | `/api/clock/skip` | `{"minutes": 30}` |
| POST | `/api/reset` | `{"scenario": "evening \| last_round"}` (optional) |
| GET | `/api/evaluation` | — |
| POST | `/api/settings` | `{"limit": 0.08 \| 0.05 \| 0.03, "mode": "ai \| trend \| reading"}` |
| POST | `/api/guests` | `{"name", "weight_kg", "sex": "male\|female", "access": "locker\|digital\|gate"}` |
| POST | `/api/guests/{id}/drinks` | `{"kind": "beer\|wine\|shot\|cocktail", "recorded": true}` |
| POST | `/api/guests/{id}/tamper` | `{"kind": "remove\|break"}` |
| POST | `/api/guests/{id}/kiosk/return` | — |
| POST | `/api/guests/{id}/kiosk/breath` | — |
| POST | `/api/guests/{id}/kiosk/driver-test` | `{"driver_bac": 0.0}` (simulated) |
| POST | `/api/guests/{id}/alternative` | `{"choice": "ride\|driver\|overnight"}` |

Rule violations return 400 with a `detail` message, unknown guests 404, bad input 422.

## Swapping in real hardware

The engine only calls the interfaces in `devices.py`. To pilot with real devices, keep the
method names and replace the internals:

- `TransdermalBracelet.sample()` → read the sensor over BLE instead of computing from the lagged true BAC.
- `Breathalyser.measure()` → call the kiosk breathalyser's SDK.
- `KeyLocker` / `DigitalKey` / `ExitBarrier` `.lock()` / `.release()` → locker controller, OEM digital-key API, car park gate controller.

State is in memory and resets on restart. A pilot would add a database, staff login and audit log.
