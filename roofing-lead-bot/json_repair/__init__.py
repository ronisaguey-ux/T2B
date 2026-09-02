import json
import re

def repair_json(json_str: str, return_objects: bool = False):
    """Repair truncated or malformed JSON."""
    if not json_str:
        return {} if return_objects else "{}"
    clean = re.sub(r"^```(?:json)?|```$", "", json_str.strip(), flags=re.MULTILINE).strip()
    try:
        data = json.loads(clean)
        return data if return_objects else json.dumps(data)
    except Exception:
        # Best effort repair
        m = re.search(r"\{.*\}", clean, re.DOTALL)
        if m:
            try:
                data = json.loads(m.group(0))
                return data if return_objects else json.dumps(data)
            except Exception:
                pass
        return {} if return_objects else "{}"

__all__ = ["repair_json"]
