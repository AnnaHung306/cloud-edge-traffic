"""Read-only tracing of owned native stops in the retained V9 fault scenario."""

import json
import os

from experiments.advance_matrix import ROOT, read
from simulation.autonomous_runner import run
from simulation.city.approach_alignment import ApproachAlignment


def main():
    for line in (ROOT / "work/research.env").read_text(encoding="utf-8").splitlines():
        key, value = line.split("=", 1)
        os.environ[key] = value
    config = read(ROOT / "results/20261209-110959-local-968300/config.json")
    config["max_seconds"] = 700
    folder = ROOT / "results/diagnostic-owned-stops-v9"
    folder.mkdir(exist_ok=True)
    trace = (folder / "stop-trace.ndjson").open("w", encoding="utf-8")
    original = ApproachAlignment.update
    previous = None

    def update(self, now, observations, incidents):
        nonlocal previous
        vid = "v000248"
        car = observations.current.get(vid)
        before = dict(self.gates.get(vid, {}))
        result = original(self, now, observations, incidents)
        if car:
            state = {
                "edge": car["edge"],
                "lane": car["lane"],
                "stops": [repr(s) for s in self.c.vehicle.getStops(vid)],
                "before": before,
                "gate": self.gates.get(vid),
                "upstream": self.upstream.get(vid),
                "owner": self.owners.get(car["edge"]),
                "yields": self.yields.get(car["edge"]),
            }
            if state != previous:
                trace.write(json.dumps({"time": now, **state}) + "\n")
                trace.flush()
                previous = state
            if (
                car["edge"] in self.incoming
                and state["stops"]
                and vid not in self.gates
                and vid not in self.upstream
            ):
                raise RuntimeError(
                    "Reproduced native stop without controller ownership: " + str(state)
                )
        return result

    ApproachAlignment.update = update
    urls = {f"R{letter}": f"http://127.0.0.1:{8201 + i}" for i, letter in enumerate("ABCD")}
    try:
        run(folder, config, urls)
    finally:
        ApproachAlignment.update = original
        trace.close()


if __name__ == "__main__":
    main()
