"""Keep native SUMO schema lookup working under Windows Unicode checkouts."""

import hashlib
import os
import shutil
import tempfile
from pathlib import Path

import sumo


def prepare_sumo_environment():
    home = Path(sumo.SUMO_HOME).resolve()
    if os.name == "nt" and not str(home).isascii():
        tag = hashlib.sha256(str(home).encode()).hexdigest()[:10]
        resources = Path(tempfile.gettempdir()) / ("flowlab-sumo-xsd-" + tag)
        # Native narrow-character SUMO_HOME lookup cannot resolve this Chinese path.
        # Mirror official, unchanged XSD resources; executable and models stay in the venv.
        schemas = resources / "data" / "xsd"
        if not (schemas / "net_file.xsd").exists():
            shutil.copytree(home / "data" / "xsd", schemas, dirs_exist_ok=True)
        os.environ["SUMO_HOME"] = str(resources)
    else:
        os.environ["SUMO_HOME"] = str(home)
    for binary in ("sumo", "netconvert"):
        suffix = ".exe" if os.name == "nt" else ""
        os.environ[binary.upper() + "_BINARY"] = str(home / "bin" / (binary + suffix))
