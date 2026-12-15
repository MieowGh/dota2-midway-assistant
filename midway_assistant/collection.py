"""Private collection checklist and hero pool filtering."""
import json


def read_collection(path, relics):
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return set(), True
    if not isinstance(raw, dict) or not isinstance(raw.get("missing"), list):
        return set(), True
    return {k for k in raw["missing"] if isinstance(k, str) and k in relics}, raw.get("enabled") is not False


def hero_targets(data, hero, missing):
    row = data["heroes"][hero]
    return missing.intersection(row["relic"] + row["flex"])
