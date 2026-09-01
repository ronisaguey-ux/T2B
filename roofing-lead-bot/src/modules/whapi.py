import httpx
from src.config.api_control_center import APIControlCenter

async def send_whatsapp_message(to_number: str, text: str):
    url = "https://panel.whapi.cloud/api/messages/text"
    headers = {
        "Authorization": f"Bearer {APIControlCenter.WHAPI}",
        "Content-Type": "application/json"
    }
    payload = {"to": to_number, "body": text}
    
    async with httpx.AsyncClient() as client:
        res = await client.post(url, headers=headers, json=payload)
        return res.json()
