import math
from typing import Any

def clean_json(obj: Any):
    """
    Recursively replace NaN / inf with None so FastAPI can serialize safely.
    """
    if isinstance(obj, float):
        if math.isnan(obj) or math.isinf(obj):
            return None
        return obj

    if isinstance(obj, dict):
        return {k: clean_json(v) for k, v in obj.items()}

    if isinstance(obj, list):
        return [clean_json(v) for v in obj]

    return obj
