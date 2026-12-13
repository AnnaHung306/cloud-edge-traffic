"""Convert presentation text, never the immutable native traffic observations."""

import re
from decimal import Decimal

NUMBER = r"-?\d+(?:\.\d+)?"
VALUES = rf"{NUMBER}(?:\s*(?:→|至|–|—|～|~|／|/)\s*{NUMBER})*"
SPEED = re.compile(rf"(?P<values>{VALUES})\s*m/s(?![²2^A-Za-z0-9_])")


def speed_kmhr(value):
    return Decimal(str(value)) * Decimal("3.6")


def speed_number(value):
    result = format(speed_kmhr(value), "f")
    return result.rstrip("0").rstrip(".") if "." in result else result


def speed_text(text):
    """Idempotent conversion of speed literals; acceleration keeps its own dimensions."""
    text = re.sub(
        r"距離\s*[/／]\s*1\.4\s*m/s(?![²2^A-Za-z0-9_])",
        "距離（公尺）×3.6／5.04（km/hr）",
        text,
    )
    text = SPEED.sub(
        lambda m: re.sub(NUMBER, lambda n: speed_number(n[0]), m["values"]) + " km/hr",
        text,
    )
    text = re.sub(
        rf"每秒\s*({NUMBER})\s*公尺(?!平方)",
        lambda m: speed_number(m[1]) + " km/hr",
        text,
    )
    text = re.sub(
        rf"({NUMBER})\s*公尺每秒(?!平方)",
        lambda m: speed_number(m[1]) + " km/hr",
        text,
    )
    return re.sub(r"km/h(?!r)", "km/hr", text)
