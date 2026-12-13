"""Create new deployment credentials locally; print paths rather than credentials."""

import argparse
import os
import re
import secrets
from pathlib import Path


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", required=True)
    parser.add_argument("--output", default=".env.cloud")
    args = parser.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?", args.host):
        raise SystemExit("Specify a DNS hostname without scheme, port, or path")
    target = Path(args.output)
    client = target.with_name(target.name + ".client")
    if target.exists() or client.exists():
        raise SystemExit("Credential file exists; choose a new output path")
    keys = {
        name: secrets.token_hex(32)
        for name in ("CLOUD_API_KEY", "WORKER_API_KEY", "EMERGENCY_SECRET")
    }
    values = {"TRAFFIC_CLOUD_HOST": args.host, "CONTROL_CPUS": "1", "WORKER_CPUS": "1", **keys}
    for path, body in (
        (target, values),
        (client, {"CLOUD_URL": "https://" + args.host, "CLOUD_API_KEY": keys["CLOUD_API_KEY"]}),
    ):
        with os.fdopen(
            os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8"
        ) as output:
            output.write("\n".join(k + "=" + v for k, v in body.items()) + "\n")
    print("Created server credentials: " + str(target))
    print("Created client-only credentials: " + str(client))


if __name__ == "__main__":
    main()
