"""Tunable constants for the Haltkey simulation.

All alcohol figures are simulated. BAC is expressed in percent (g per 100 ml blood),
so 0.08 means 80 mg/100 ml, Singapore's legal driving limit.
"""

# Clock: simulated minute 0 is 20:00 venue time.
START_MINUTE_OF_DAY = 20 * 60

# Physiology (Widmark model with first-order absorption).
ABSORPTION_RATE_PER_HOUR = 4.0      # stomach -> blood rate constant
ELIMINATION_PCT_PER_HOUR = 0.015    # %BAC cleared per hour
WIDMARK_R = {"male": 0.68, "female": 0.55}

# Transdermal bracelet sensor.
SENSOR_LAG_MIN = 40                 # skin vapour trails blood alcohol by ~40 min
SENSOR_SMOOTHING_MIN = 12           # first-order smoothing of the lagged signal
SENSOR_NOISE_PCT = 0.004            # peak-to-peak noise on each reading

# Lock rules.
DEFAULT_LIMIT_PCT = 0.08
ALLOWED_LIMITS = (0.08, 0.05, 0.03)
PREDICT_HORIZON_MIN = 30            # how far ahead predictive lock projects the trend
PREDICT_SLOPE_WINDOW_MIN = 20       # window used to measure the trend
PREDICT_MIN_FRACTION = 0.5          # only predict once reading >= half the limit

# Breathalyser.
BREATH_NOISE_PCT = 0.004
UG_BREATH_PER_PCT_BAC = 437.5       # 0.08% BAC ~= 35 ug/100 ml breath (SG breath limit)

# Drinks served at the venue: grams of pure alcohol (SG standard drink = 10 g).
DRINKS = {
    "beer": (13, "Beer (330ml)"),
    "wine": (15, "Wine (150ml)"),
    "shot": (10, "Spirit shot"),
    "cocktail": (20, "Cocktail"),
}

# Alternatives offered when a car stays locked.
RIDE_ETA_MIN = 8
# Cars held after a ride home or overnight parking can be collected from 07:00 the next
# morning (11 h after the 20:00 start), with a sober breath test at the kiosk.
PICKUP_FROM_MIN = 11 * 60

# Made-up staff who can receive alerts. Team "all" sees every alert.
STAFF = (
    {"id": "manager", "name": "Duty manager", "team": "all"},
    {"id": "aisha", "name": "Aisha", "team": "security"},
    {"id": "ben", "name": "Ben", "team": "security"},
    {"id": "chloe", "name": "Chloe", "team": "bar"},
)

# Standard car bays shown on the supplied demo car park plan.
PARKING_BAYS = tuple(f"{row}{number:02d}" for row, count in (("A", 18), ("B", 18), ("C", 18), ("D", 18), ("E", 18), ("F", 16)) for number in range(1, count + 1))

# Early-warning nudge (risk forecast shown to the guest before any lock).
NUDGE_RISK = 0.5                    # forecast probability that triggers a nudge
NUDGE_SNOOZE_MIN = 20               # "Remind me later" delay
FORECAST_R = 0.62                   # population-average Widmark r for the drink-log estimate
