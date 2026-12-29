"""Optional local Magpie model catalogue. Only use a route the learner has chosen."""
import json
import re
import urllib.request
from model_provider import _StayOnEndpoint

BASE = "http://127.0.0.1:3425/v1"


def models():
    try:
        req = urllib.request.Request(BASE + "/models", headers={"Accept": "application/json"})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _StayOnEndpoint())
        with opener.open(req, timeout=3) as stream:
            rows = json.loads(stream.read(500000)).get("data", [])
        result = []
        for row in rows:
            name = row.get("id", "")
            if re.fullmatch(r"[\w.-]{1,42}/[\w.-]{1,110}", name):
                result.append({"id": name, "free": row.get("free") is True,
                               "label": str(row.get("display_name") or name)[:100]})
        return result
    except (ValueError, OSError, AttributeError, TypeError):
        return []
