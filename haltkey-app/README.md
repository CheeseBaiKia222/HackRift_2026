# Haltkey (working name): venue demo

A drunk-driving prevention system built around a venue's **custody-and-return loop**:
guests wear a transdermal bracelet, the venue holds their car access, a reading over the
limit locks the car, and the car is only released when the bracelet is returned **and** a
breath test passes.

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

## Demo mode (for the pitch)

Click **▶ Demo mode** in the header. A caption bar walks through one guest's night in 12 steps,
driving the real app (nothing is pre-recorded):

1. Ryan checks in; his car key goes into the locker.
2. A beer and a cocktail: the bracelet still reads about 0 (skin lag).
3. Third drink: the XGBoost **AI nudge** offers a ride while the bracelet still reads about 0.
4. Security sees the same AI risk score.
5. He snoozes the nudge and orders a shot.
6. **Car locked** before he reaches it; security and the bar are alerted.
7. Car park camera: **YOLO11** sees someone at his locked car and alerts security.
8. Kiosk: bracelet returned, **breath test fails** (about 0.10%).
9. He books a ride; the car stays overnight.
10. **Next morning** (07:00): sober breath test, car collected.
11. Recap of the four layers.
12. The venue's **end-of-night report**.

Press **Next ▶**, the space bar or → to advance, **Auto-play** for a hands-free run (9 s per step,
good for recording a backup video), and **Exit demo** or Esc to hand the app back with the clock
running. The demo resets the venue, pauses the clock and adds a fresh guest, so the story plays
out the same way every time; only the demo guest's alerts pop up while it runs.

## Project layout

```
haltkey-app/
├── haltkey/
│   ├── config.py      All tunable constants: lag, absorption, limits, drink sizes
│   ├── physiology.py  Widmark blood-alcohol model (absorption + elimination)
│   ├── devices.py     Mock hardware: bracelet, breathalyser, key locker, digital key, exit barrier
│   ├── models.py      Status enum and plain data types
│   ├── engine.py      Venue simulation: check-in, lock rules, kiosk, alternatives, JSON views
│   ├── ml.py          XGBoost features + model loading (rule fallback)
│   ├── train.py       Generates simulated nights, trains and evaluates the model
│   ├── vision.py      YOLO11 car park processing (annotated video + events)
│   ├── crowd.py       YOLO11 anonymous crowd counts for the club cameras
│   ├── ai_model/      Trained model files + metrics.json
│   ├── seed.py        Five sample guests so the demo opens mid-evening (21:10)
│   ├── api.py         FastAPI app: background clock + REST endpoints + serves the frontend
│   └── __main__.py    `python -m haltkey` entry point
├── static/
│   ├── index.html     Guest app, lag chart, checkout kiosk and venue console
│   ├── app.js         Thin client: polls /api/state every 500 ms, posts actions
│   └── demo.js        Scripted pitch demo (caption bar + step controller)
└── tests/             pytest: physiology, lag, lock rules, tamper, kiosk, HTTP loop
```

## How the simulation works

| Piece | Model |
|---|---|
| True BAC | Widmark: grams in body / (r × weight × 10). Absorption rate 4/hr, elimination 0.015 %/hr. r = 0.68 male, 0.55 female |
| Bracelet | True BAC from 40 min earlier, smoothed over 12 min, ±0.002 % noise. Returns `None` with no skin contact |
| Reading lock | Bracelet estimate ≥ limit → car locked |
| Predictive lock | Estimate ≥ half the limit and (estimate + 20-min trend × 30 min) ≥ limit → car locked |
| AI nudge | XGBoost model (see **AI risk forecast** below) predicts the chance of being over the limit in 30 min. Risk ≥ 50% shows the guest a "Heads up" card offering a ride before any lock. Falls back to a hand-written rule if the model or xgboost is missing |
| Sensor checks | Both simulated skin contact and a separate sweat-signal input are required. Missing either pauses readings and retains the last value. This does not verify wrist placement or identity. |
| Bracelet break | Removal pauses sensing and holds the last displayed reading, labelled stale. Rewearing resumes the current simulated estimate; missing history is not filled in. Vehicle stays in custody. |
| Tamper | Broken clasp → session voided, staff-witnessed breath test required; rewearing blocked |
| Kiosk | Return bracelet → breath test (current BAC, ±0.002 %) → release if under limit |
| Alternatives | Available on Guest home immediately after reset/check-in, before any warning or lock: ride home, trusted designated driver, or overnight parking. Vehicle stays in custody until the required handover/collection checks pass. |
| Next-morning pickup | After a ride home or overnight parking, the car is held until 07:00. Then the guest returns the bracelet (if not already) and takes a breath test at the kiosk: pass releases the car, fail keeps it held for a retest. **Skip to 07:00** in Demo controls jumps the clock there |

Breath readings are also shown in µg/100 ml breath (0.08 % BAC ≈ 35 µg, Singapore's breath limit).

## AI risk forecast (XGBoost)

The nudge is driven by two XGBoost models in `haltkey/ai_model/`: a classifier for
**P(over the limit in 30 min)** and a regressor for **BAC in 30 min**.

- **Inputs** (`haltkey/ml.py`, shared by training and the live app): bracelet reading and
  trend, sensor state, the venue's drink log (grams, drinks, time since first/last drink),
  check-in details (weight, sex) and the venue limit. The simulated true BAC is never an input.
- **Training data** (`haltkey/train.py`): 2,000 simulated guest-nights with random weight,
  sex, arrival and drinking pattern. Trained on 1,600, tested on 400 guests it never saw.
- **Results on the 400 test guests** (0.08% limit):

| | XGBoost nudge | Hand-written rule nudge | Bracelet lock (no AI) |
|---|---|---|---|
| Over-limit guests warned 10+ min early | **88%** | 77% | 9% |
| Median warning before passing the limit | **18 min** | 16 min | 32 min *late* |
| False alarms (never passed the limit) | **14%** | 29% | 21% |
| AUC | **0.987** | 0.967 | — |

Charts for slides: `docs/ai/warning_comparison.png`, `docs/ai/feature_importance.png`,
`docs/ai/example_night.png`.

Retrain (about 15 s on a laptop CPU, no GPU needed):

```
pip install -r requirements-dev.txt
python -m haltkey.train
```

**Mac:** XGBoost needs OpenMP: `brew install libomp`. Without it the app still runs and
uses the hand-written rule (the nudge card then says "Rule-based forecast").

**Limitation:** all training data is simulated from a physiology model, so the model learns
the simulator, not real people. These numbers show the pipeline works; real-world accuracy
needs retraining on real pilot data.

## AI car park camera (YOLO11)

Camera 03 in the **CCTV** tab plays car park footage processed by **YOLO11s + ByteTrack**:
people and cars are detected and tracked in every frame, and anyone who stands at the
**watched car** is flagged.

- **Processing** (`haltkey/vision.py`, run once before the demo, about 15 s on a Mac's GPU):
  pre-trained YOLO11s (COCO, no training) tracks people and cars. The watched car is picked
  automatically: a parked car that stays fully in view, barely moves and has the most people
  near it. An *approach* = a tracked person's feet inside that car's box (slightly enlarged)
  for 8+ frames in a row. The car box itself is the bay, so it still works when the view shifts.
- **Outputs:** `static/CCTV/Carpark_CCTV_ai.mp4` (annotated, H.264) and
  `static/CCTV/carpark_events.json` (approach times and person track IDs).
- **In the app:** pick whose car is the watched one (defaults to a held car). As the video
  plays, each approach calls `POST /api/cctv/approach`. If that car is held (locked, voided,
  ride home, designated driver, overnight), security gets a **"Person at locked car"** alert;
  otherwise the approach is only logged.

On the demo clip: about 16 people and 8 cars per frame; 4 approaches at the watched car.

Re-run:

```
pip install -r requirements-vision.txt
python -m haltkey.vision
```

**What is real and what is staged:** detection, tracking and the approach rule are real
YOLO11 output on the footage. Linking the car on camera to a guest is chosen in the app, and
plates come from check-in, not from the video. The footage is recorded and replayed in sync,
not a live feed. **Licence:** `ultralytics` (YOLO11) is AGPL-3.0; a commercial product would
need an Ultralytics licence or another detector.

## End-of-night report

The **Night report** tab (Security view) sums up the night for the venue, live from the
simulation (`GET /api/report`, `Venue.report()` in `engine.py`):

- **Headline:** cars released over the limit (always 0: every release needs a passed breath
  test), guests held back from driving at risk (car locked, or a ride booked from a nudge),
  guests home safe, guests checked in.
- **AI early warning:** nudges sent, rides booked from a nudge, average minutes between the nudge
  and the lock, predictive versus reading-only locks.
- **Safety and staff:** cars locked, tamper locks, failed breath tests, YOLO11 camera alerts,
  staff alerts answered and median response time.
- **How guests got home:** drove home sober, ride, designated driver, overnight, still at venue;
  bracelets returned intact for reuse.
- **Guest by guest:** drinks, peak bracelet reading, nudge time, lock time and reason, last
  breath test, outcome.

"Held back at risk" includes predictive locks, so it can include a guest who would have stayed
under the limit (Priya in the sample data); the breath test at checkout settles it.

## AI crowd monitoring (YOLO11)

Cameras 01 and 02 (Level 1 and Level 2) play club footage processed by **YOLO11s + ByteTrack**,
counting people **anonymously**: each person gets a tracking number only. There is no face
recognition and no link to guest names. Names in Haltkey come from bracelet check-in, never
from cameras.

- **Processing** (`haltkey/crowd.py`, run once before the demo, about 20 s on a Mac's GPU):
  people are tracked at 1280 px (they are small in these wide shots; 640 px finds about half).
  Headcount = people in view, smoothed with a 1-second rolling median.
- **Limits:** each camera view has a venue-set limit (`CAMERAS` in `crowd.py`, 30 for both).
  Busy from 75% of the limit, *over limit* at or above it.
- **Outputs:** `static/CCTV/ClubLvl1_ai.mp4`, `ClubLvl2_ai.mp4` (annotated, H.264) and
  `static/CCTV/crowd_counts.json` (headcount every 0.5 s).
- **In the app:** under each club camera, a live headcount, a Normal / Busy / Over limit badge
  and a fill bar follow the video as it plays.

On the demo clips: Level 1 averages 28.5 people in view (peak 31, so it briefly goes over
limit); Level 2 averages 21.5 (peak 23, normal to busy).

Re-run with `python -m haltkey.crowd` (needs `requirements-vision.txt`).

**Limits of this demo:** counts are people *detected in view*, not everyone on the level;
seated or hidden people can be missed in dark, crowded scenes. The limits are example values,
not fire-code capacities. Crowding shows on the CCTV tab only; it does not raise staff alerts
(those are tied to a guest).

## API

| Method | Path | Body |
|---|---|---|
| GET | `/api/state` | — |
| GET | `/api/guests/{id}/history` | — |
| GET | `/api/report` | — (end-of-night report) |
| POST | `/api/clock` | `{"speed": 0 \| 10 \| 60 \| 300}` |
| POST | `/api/clock/skip` | `{"minutes": 30}` |
| POST | `/api/clock/morning` | — (jump to 07:00 next morning) |
| POST | `/api/reset` | — |
| POST | `/api/settings` | `{"limit": 0.08 \| 0.05 \| 0.03, "predictive": true}` |
| POST | `/api/guests` | `{"name", "weight_kg", "sex": "male\|female", "access": "locker\|digital\|gate"}` |
| POST | `/api/guests/{id}/drinks` | `{"kind": "beer\|wine\|shot\|cocktail"}` |
| POST | `/api/guests/{id}/bracelet/signal` | `{"sensed": true \| false}` (demo input) |
| POST | `/api/guests/{id}/bracelet/wear` | — |
| POST | `/api/guests/{id}/tamper` | `{"kind": "remove\|break"}` |
| POST | `/api/guests/{id}/kiosk/return` | — |
| POST | `/api/guests/{id}/kiosk/breath` | — |
| POST | `/api/guests/{id}/kiosk/driver-test` | — |
| POST | `/api/guests/{id}/kiosk/morning` | — (next-morning breath test for a car held after a ride or overnight parking) |
| POST | `/api/cctv/approach` | `{"guest_id": 1, "person_track": 94}` (car park camera saw someone at this car) |
| POST | `/api/guests/{id}/nudge/snooze` | — (hides the nudge for 20 min) |
| POST | `/api/guests/{id}/alternative` | `{"choice": "ride\|driver\|overnight"}` |
| POST | `/api/guests/{id}/ride/cancel` | — |
| POST | `/api/demo/morning-retest` | — (reset to a paused failed-pickup scenario at 07:00) |
| POST | `/api/demo/start` | — (fresh venue + story guest, clock paused; returns `guest_id`) |
| POST | `/api/demo/advance` | `{"guest_id", "until": "nudge\|locked", "max_minutes": 240}` |
| POST | `/api/alerts/{id}/ack` | `{"staff_id": "manager\|aisha\|ben\|chloe"}` |

Rule violations return 400 with a `detail` message, unknown guests or alerts 404, bad input 422.

## Swapping in real hardware

The engine only calls the interfaces in `devices.py`. To pilot with real devices, keep the
method names and replace the internals:

- `TransdermalBracelet.sample()` → read the sensor over BLE instead of computing from the lagged true BAC.
- `Breathalyser.measure()` → call the kiosk breathalyser's SDK.
- `KeyLocker` / `DigitalKey` / `ExitBarrier` `.lock()` / `.release()` → locker controller, OEM digital-key API, car park gate controller.

State is in memory and resets on restart. A pilot would add a database, staff login and audit log.

New sessions default to skin contact OK and Sensor ready. Use **Simulate holding bracelet** to demonstrate contact without a valid sweat signal, and **Wear correctly** to restore it. With an older running server, the frontend retains its implicit sensing default; restart the server to enable the new simulation action. Explicit sensor-failure states are preserved.

The UI uses **Sensor ready** for sensor availability, independent of alcohol concentration: a valid zero is still a ready sensor. Drink counts are simulated venue records, not measurements or counts inferred by the bracelet.

## Staff alerts

The **Alerts** tab in Security view shows a count of alerts nobody has claimed, and new alerts pop up on every Security tab.

| What happens | Security | Bar |
|---|---|---|
| Car locked by a reading or the predictive rule | Car locked | Check in with guest |
| Bracelet clasp broken | Bracelet broken | — |
| Guest fails the kiosk breath test | Failed breath test | Check in with guest, if not already told |
| Designated driver fails the breath test | Driver failed | — |

The limit is about driving, so the bar alert is a heads-up (offer water, ask how they are getting home). Whether to keep serving is up to the bartender.

**Receiving alerts as** switches between made-up staff (`STAFF` in `config.py`): security and bar see their own alerts, the duty manager sees all. **I'm on it** claims an alert and records who responded. Releasing the car closes that guest's alerts. Alerts only appear in this app; nothing is sent to phones. Restart the Python server to enable them.

Run the checks with `pytest -q tests/test_alerts.py` and `node tests/test_staff_alerts.cjs`.

## Monitoring map demo

The Monitoring tab displays Level 1, Level 2 and car park floor plans with named moving patron circles. All circles and per-map counts come from the same guest records as Patron list: each patron appears on exactly one map. Map assignments are deterministic demo assignments, and movement follows predefined routes using the simulation clock. No real location or camera tracking is performed. Pause demo freezes movement and the shared simulation; Resume demo runs at 60×. Patron list location buttons open the corresponding map. New check-ins automatically add a circle.

Run the map checks with `node tests/test_monitoring_maps.cjs`.

## Failed morning pickup demo

In Demo controls, **Failed pickup demo (resets data)** opens a paused 07:00 scenario for
one made-up guest who drank late. It replaces the current simulation data. The bracelet
is already returned and the 06:00 test is labelled **Previous test**; it cannot count as
the collection result. Run **Morning breath test** to show a failure while the car and bay
remain held. Then click **Advance to retest (demo)** and **Retest** to complete collection.
The advance button only moves simulation time; a fresh passing test still releases the car.
The existing scripted demo keeps its successful next-morning pickup sequence.

## Vehicle plates at check-in

Check-in accepts an optional vehicle licence plate (up to 20 characters). Plates are
converted to uppercase with extra whitespace removed; letters, digits, spaces and single
hyphens are supported. **Randomise** fills an editable demo plate. Leaving the field blank
keeps the existing automatic demo plate generation. Demo plates are illustrative and do
not verify a vehicle registration. The API accepts the optional `plate` field on `POST /api/guests`.

## Car park states

The standard spaces A01–E18 and F01–F16 use the provided LotAssets: grey occupied, red locked, green free. Each checked-in vehicle receives a unique bay; alcohol/predictive/tamper locks turn its bay red. Ride-home, designated-driver-pending and overnight choices retain the occupied locked bay. In this conceptual demo, successful vehicle release also represents departure and frees the bay for another check-in. Occupied bay buttons open patron details. Accessible/EV/motorcycle spaces are not allocated by this demo. Restart the Python server to enable authoritative bay assignment; older APIs use a display-only fallback.

## Bracelet 3D viewer

`static/bracelet/` is an interactive 3D model of the bracelet, served at `/bracelet/`
(Security view → **Bracelet 3D**). It loads three.js from jsDelivr, so it needs internet.
`bracelet-ok.webp` and `bracelet-locked.webp` are the pictures in the guest app's Bracelet card;
the one shown follows the session (coral when the car is locked or the clasp was broken).
Renders for the README are in `docs/bracelet/`.

## Trusted designated-driver demo

In Guest app, select **Hand keys to a designated driver**. Choose a fictional saved contact or a friend already at the venue, or add a demo name/phone number. **Simulate call** and **Simulate message** create only in-memory requests: they do not access device contacts, dial, send messages or contact external services.

Simulate acceptance, decline or no response. After acceptance, simulate arrival. Back to home preserves the request; choosing another travel arrangement invalidates it. In Security → Operations, confirm the nominated driver's identity and patron consent, return the patron's bracelet, then simulate a passing or failed driver breath test. The server enforces all handover gates. Failed tests keep the car locked and parked; a pass releases it to the nominated person and frees the bay. Identity checks and all breath readings remain simulations.

API additions: `POST /api/guests/{id}/driver/contacts` (`name`, `phone`, `source: here|contact`); `/driver/request` (`contact_id`, `channel: call|message`); `/driver/event` (`action: accept|decline|no_response|arrive|verify|cancel`). The existing `/kiosk/driver-test` accepts optional `driver_bac` for the demo (default 0; use 0.12 to demonstrate a failure).
