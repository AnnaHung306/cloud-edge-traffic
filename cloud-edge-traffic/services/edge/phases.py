"""One physical transition rule shared by edge decisions and the SUMO adapter."""


def advance_signal(report, desired, mode):
    count = int(report["phase_count"])
    if not 0 <= desired < count:
        raise ValueError("unknown phase")
    phase, stage, since = int(report["phase"]), report["stage"], float(report["phase_since"])
    next_phase = int(report["next_phase"])
    switches = int(report["switches"])
    now = float(report["simulation_time"])
    age = now - since
    if stage == "yellow" and age >= 3:
        stage, since = "all-red", now
    elif stage == "all-red" and age >= 1 and not report.get("internal_vehicles", 0):
        phase, stage, since = next_phase, "green", now
    elif stage == "green":
        target = (phase + 1) % count if mode == "fixed" and age >= 30 else desired
        if age >= 45 and not report.get("suppress_max_cycle", False):
            target = (phase + 1) % count
        if target != phase and age >= report.get("minimum_green", 10):
            next_phase, stage, since = target, "yellow", now
            switches += 1
    return {
        "phase": phase,
        "stage": stage,
        "phase_since": since,
        "next_phase": next_phase,
        "switches": switches,
    }
