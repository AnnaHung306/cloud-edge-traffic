"""Separate public client and private worker credentials; local loopback may run keyless."""

import os


def cloud_headers():
    key = os.getenv("CLOUD_API_KEY", "")
    return {"Authorization": "Bearer " + key} if key else {}
