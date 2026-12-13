"""Independent, recorded event randomness and bounded stochastic fault generation."""

import random
import secrets


def prepare_incidents(config):
    config = dict(config)
    supplied = config.get("incident_seed")
    automatic = supplied is None or supplied == ""
    seed = secrets.randbits(32) if automatic else int(supplied)
    if not 0 <= seed <= 2**32 - 1:
        raise ValueError("incident seed must be between 0 and 4294967295")
    mode = config.get("incident_mode", "rare")
    if mode not in ("off", "rare", "random"):
        raise ValueError("select a random incident mode or off")
    maximum = int(config.get("max_incidents", 3))
    if not 1 <= maximum <= 5:
        raise ValueError("incident limit must be between 1 and 5")
    rate = float(config.get("breakdown_rate", 0.0001 if mode == "random" else 0.000001))
    if not 0 <= rate <= 0.0001:
        raise ValueError("invalid breakdown probability")
    config.update(
        incident_seed=seed,
        incident_seed_source=config.get(
            "incident_seed_source", "automatic" if automatic else "specified"
        ),
        max_incidents=maximum,
        incident_mode=mode,
        breakdown_rate=rate,
    )
    return config


class RandomIncidents:
    def __init__(self, config, step):
        self.config, self.step = config, step
        self.rng = random.Random(config["incident_seed"])
        self.trials = 0
        self.next_eligible = 0

    def choose(self, candidates, now, existing):
        mode = self.config.get("incident_mode", "rare")
        if mode == "off" or len(existing) >= self.config["max_incidents"]:
            return None
        if now < self.next_eligible:
            return None
        active_edges = {i["edge"] for i in existing if i["status"] != "cleared"}
        used = {i["vehicle_id"] for i in existing}
        # Stable ordering permits replay; shuffling avoids always favouring the first vehicle.
        pool = sorted(c for c in candidates if c[0] not in used and c[1] not in active_edges)
        self.rng.shuffle(pool)
        probability = 1 - (1 - self.config["breakdown_rate"]) ** self.step
        for candidate in pool:
            self.trials += 1
            if self.rng.random() < probability:
                self.next_eligible = now + 30
                return candidate
        return None
