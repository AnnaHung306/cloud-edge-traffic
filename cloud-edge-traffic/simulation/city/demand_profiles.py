"""Synthetic time-varying commuting demand; vehicle physics keeps normal seconds."""

PERIODS = (
    ("night", 0, 0.12, 0.4, "02:00–06:00"),
    ("am_peak", 0.12, 0.36, 5.0, "07:00–09:00"),
    ("interpeak", 0.36, 0.55, 1.0, "10:00–16:00"),
    ("pm_peak", 0.55, 0.80, 6.0, "17:00–19:00"),
    ("recovery", 0.80, 1, 0.3, "20:00–24:00"),
)
RESIDENTIAL = ("J01", "J03", "J04", "J06", "J19", "J21", "J22", "J24")
JOBS = ("J08", "J11", "J14", "J17")
WEST = ("W1", "W2")
EAST = ("E1", "E2")


def schedule(profile, duration):
    if profile == "commute_day":
        return [
            {
                "name": n,
                "start": a * duration,
                "end": b * duration,
                "relative_rate": rate,
                "represented_clock": clock,
            }
            for n, a, b, rate, clock in PERIODS
        ]
    if profile == "spillback":
        return [
            {
                "name": "surge",
                "start": 0,
                "end": duration * 0.65,
                "relative_rate": 8,
                "represented_clock": "集中幹道壓力",
            },
            {
                "name": "recovery",
                "start": duration * 0.65,
                "end": duration,
                "relative_rate": 0.2,
                "represented_clock": "需求退潮",
            },
        ]
    return [
        {
            "name": "offpeak" if profile == "offpeak" else "uniform",
            "start": 0,
            "end": duration,
            "relative_rate": 1,
            "represented_clock": "離峰" if profile == "offpeak" else "均勻需求",
        }
    ]


def sample(rng, profile, duration):
    periods = schedule(profile, duration)
    period = rng.choices(
        periods, weights=[(p["end"] - p["start"]) * p["relative_rate"] for p in periods]
    )[0]
    depart = round(rng.uniform(period["start"], period["end"]) * 2) / 2
    x = rng.random()
    if profile == "spillback":
        origin = rng.choice(("W1", "W2", "N1", "S1")) if x < 0.35 else "W1"
        destination, kind = "E2", "arterial_funnel"
    elif period["name"] == "am_peak" and x < 0.60:
        origin, destination, kind = rng.choice(RESIDENTIAL), rng.choice(JOBS), "residential_to_work"
    elif period["name"] == "pm_peak" and x < 0.60:
        origin, destination, kind = rng.choice(JOBS), rng.choice(RESIDENTIAL), "work_to_residential"
    elif x < 0.85:
        origin, destination, kind = rng.choice(WEST), rng.choice(EAST), "arterial_through"
        if rng.random() < 0.5:
            origin, destination = destination, origin
    else:
        origin, destination, kind = rng.choice(RESIDENTIAL), rng.choice(JOBS), "local_service"
    return origin, destination, depart, period["name"], kind
