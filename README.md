# Haltkey

**Stop drunk driving before the guest reaches the car.**

Haltkey is a venue system for bars, clubs, hotels and corporate events. The venue holds the
guest's car access from check-in, a wearable bracelet and AI watch how the night is going, and
the car is only handed back after the bracelet is returned **and** a breath test passes.

Built for **HackRift 2026**: *How might we harness AI to make the world more sustainable,
inclusive, safe, and resilient by building practical solutions to real-world challenges?*

> All readings, devices, guests, plates and the venue in this demo are **simulated**.
> The CCTV clips are recorded footage processed offline by YOLO11.

![Guest app showing the AI nudge](haltkey-app/docs/screenshots/1-guest-ai-nudge.jpg)

## The problem

Most drunk-driving fixes act **at the car**: an in-car breathalyzer, or a police check on the
road. By then the person is already at the wheel and the venue that served them has no part in
it. Staff who try to stop a guest face an argument in the car park.

## How Haltkey works

1. **Check-in.** The guest gets a transdermal bracelet. Their car key goes into a smart locker
   (or their digital key / car park exit is held). The car is in the venue's custody from the start.
2. **AI early warning.** An XGBoost model predicts each guest's chance of being over the limit in
   30 minutes from the bracelet trend and the venue's drink log. At 50%+ the guest gets a
   private nudge on their phone offering a ride home, often before the bracelet shows anything.
3. **Lock.** When the bracelet reading, or its 30-minute trend, crosses the limit (0.08%), the
   car is locked. Security and the bar get an alert. Nobody has to confront anyone.
4. **Car park camera.** YOLO11 watches the car park. Someone at a locked car alerts security.
5. **Return to unlock.** At checkout the guest returns the bracelet and takes a breath test.
   Pass: the car is released. Fail: the car stays locked and the app offers a ride home, a
   designated driver or overnight parking.

The breath test is always the final gate. The AI warns early; it never releases a car.

## The bracelet

A reusable sensor pod on a platinum-cured silicone strap. **Wear detection and alcohol detection
are separate checks**, so a reading of zero from a sober guest is never confused with an empty wrist.

| Assembled | Inside (exploded, x-ray) | Skin side |
|---|---|---|
| ![Haltkey bracelet assembled](haltkey-app/docs/bracelet/bracelet-assembled.jpg) | ![Exploded view](haltkey-app/docs/bracelet/bracelet-exploded.jpg) | ![Underside sensors](haltkey-app/docs/bracelet/bracelet-underside.jpg) |

| Job | Parts |
|---|---|
| Alcohol check | Membrane-sealed port into a vapour-sampling chamber with an electrochemical ethanol sensor and an SHT40 humidity sensor |
| Wear check | Capacitive skin electrodes, TMP117 skin-temperature pad, soft silicone gasket (optional optical pulse window later) |
| Tamper | Reusable adjustable clasp with a Hall-effect sensor and magnet; a continuity wire in the strap makes a cut count as tampering |
| Staff and kiosk | Status light (teal monitoring, coral locked), NFC for checkout tap, Bluetooth to the venue console, haptic nudge |
| Charging | Sealed contacts on the pod and a pogo-pin dock, so there is no exposed USB port |

Pod 40 × 32 × 13 mm, strap 24 mm. In the app, open **Security view → Bracelet 3D** to orbit,
explode and x-ray the model, or go to http://127.0.0.1:8000/bracelet/. This is a concept model:
sensor module, battery and clasp hardware are placeholder sizes until supplier parts are chosen.

## Where the AI is

| AI | What it does | Results |
|---|---|---|
| **XGBoost** risk forecast | Predicts P(over the limit in 30 min) for every guest. Drives the guest nudge and the "AI risk" column in the security console | On 400 held-out simulated guests: 88% of over-limit guests warned 10+ min early (rule: 77%), false alarms 14% (rule: 29%), AUC 0.987 |
| **YOLO11** car park camera | Tracks people and cars; flags anyone at a locked car | 4 approaches detected at the watched car on the demo clip |
| **YOLO11** crowd monitoring | Anonymous headcount per club camera, with Normal / Busy / Over limit | Level 1 averages 28.5 people in view; tracking numbers only, no face recognition |

![XGBoost vs rule-based warning](haltkey-app/docs/ai/warning_comparison.png)

## Screenshots

| Security console: car locked, AI risk per guest | CCTV: YOLO11 crowd counts and car park alert |
|---|---|
| ![Security console](haltkey-app/docs/screenshots/2-security-car-locked.jpg) | ![CCTV](haltkey-app/docs/screenshots/3-cctv-yolo11.jpg) |

**End-of-night report** for the venue: zero cars released over the limit, who was held back,
what the AI and cameras caught, and how every guest got home.

![Night report](haltkey-app/docs/screenshots/4-night-report.jpg)

## Run it

Needs Python 3.10 or newer.

```bash
cd haltkey-app
python -m venv .venv
source .venv/bin/activate          # Windows: .\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m haltkey
```

Open http://127.0.0.1:8000 and click **▶ Demo mode**. It plays one guest's night in 11 captioned
steps on the live app: press **Next ▶** (or space) to advance, **Auto-play** for hands-free, **Exit
demo** to explore freely.

On a Mac, XGBoost also needs `brew install libomp`. Without it the app still runs on a
rule-based forecast.

## What's real and what's simulated

- **Real:** the custody-and-return logic, the XGBoost models and their evaluation, YOLO11
  detection and tracking on the recorded footage, the venue console, alerts and report.
- **Simulated:** the bracelet and breathalyser (a physiology model with a realistic 40-minute
  skin lag), the guests and venue, and the AI training data. Real-world accuracy would need
  data from real bracelets.
- **Staged:** which car on camera belongs to which guest comes from check-in, not the video.
  Cameras never identify people.

## More detail

[haltkey-app/README.md](haltkey-app/README.md) covers the architecture, every API endpoint,
model training (`python -m haltkey.train`), video processing (`python -m haltkey.vision`,
`python -m haltkey.crowd`), the tests and the limitations of each part.
