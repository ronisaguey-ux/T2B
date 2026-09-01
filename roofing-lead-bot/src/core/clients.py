from src.config.api_control_center import APIControlCenter

def get_apollo_headers():
    if not APIControlCenter.APOLLO:
        raise ValueError("Apollo Key Missing")
    return {"Cache-Control": "no-cache", "X-Api-Key": APIControlCenter.APOLLO}

def get_openrouter_headers():
    return {
        "Authorization": f"Bearer {APIControlCenter.OPENROUTER}",
        "HTTP-Referer": "https://t2b-engine.local"
    }
