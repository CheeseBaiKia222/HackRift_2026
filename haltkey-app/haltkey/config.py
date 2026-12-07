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

# AI release-risk forecast (see forecast.py). Risk = chance of being over the limit
# at any point in the next 60 minutes.
MODES = ("ai", "trend", "reading")
AI_RELEASE_MAX_RISK = 0.10          # kiosk: hold the car at or above this risk
AI_LOCK_RISK = 0.70                 # during the evening: lock at or above this risk

# A designated driver has no bracelet history to forecast from, so the bar is stricter.
DRIVER_LIMIT_PCT = 0.02

# Cars held overnight can be collected from this time.
COLLECT_MINUTE_OF_DAY = 7 * 60
