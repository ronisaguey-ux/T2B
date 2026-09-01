from fastapi import FastAPI, Request, BackgroundTasks
import logging
from src.core.orchestrator import process_incoming_message

app = FastAPI()

@app.post("/webhooks/findymail")
async def findymail_callback(request: Request, bg_tasks: BackgroundTasks):
    payload = await request.json()
    if payload.get("deliverability") == "deliverable":
        logging.info(f"Verified lead: {payload.get('email')}")
        return {"status": "accepted"}
    return {"status": "rejected"}

@app.post("/webhooks/whapi")
async def whapi_webhook(request: Request):
    payload = await request.json()
    messages = payload.get("messages", [])
    for msg in messages:
        if not msg.get("from_me"):
            chat_id = msg.get("chat_id") or msg.get("from")
            text_body = msg.get("text", {}).get("body")
            if chat_id and text_body:
                # Dispatch handling of incoming message to orchestrator asynchronously
                await process_incoming_message(chat_id, text_body)
    return {"status": "success"}
