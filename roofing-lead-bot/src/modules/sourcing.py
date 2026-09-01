import httpx
from src.core.clients import get_apollo_headers

async def fetch_apollo_leads(query_params: dict):
    url = "https://api.apollo.io/v1/mixed_people/search"
    headers = get_apollo_headers()
    
    async with httpx.AsyncClient() as client:
        res = await client.post(url, headers=headers, json=query_params)
        res.raise_for_status()
        return res.json().get("people", [])
