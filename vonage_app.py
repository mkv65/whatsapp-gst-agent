"""WhatsApp GST Invoice Assistant on the Vonage Messages API Sandbox.

Same Gemini extraction, GSTIN check, tax split and LangGraph follow-ups as main.py;
only the WhatsApp plumbing differs (Vonage instead of Twilio).

Run:  python -m uvicorn vonage_app:app --port 8000     then   ngrok http 8000
Vonage dashboard > Messages API Sandbox > Inbound URL  = https://<ngrok>/inbound
                                          Status URL   = https://<ngrok>/status

Needs env vars: GEMINI_API_KEY, OWN_STATE_CODE, VONAGE_APPLICATION_ID
and the application's private key saved as private.key (or set VONAGE_PRIVATE_KEY_PATH).
Never commit private.key to GitHub.
"""
import os
import time
import uuid

import httpx
import jwt  # pip install pyjwt cryptography
from fastapi import BackgroundTasks, FastAPI, Request
from langgraph.types import Command

import main as core  # extraction, validation, tax split, LangGraph agent, summary

APP_ID = os.environ["VONAGE_APPLICATION_ID"]
KEY_PATH = os.getenv("VONAGE_PRIVATE_KEY_PATH", "private.key")
PRIVATE_KEY = open(KEY_PATH).read()
SANDBOX_URL = "https://messages-sandbox.nexmo.com/v1/messages"

app = FastAPI()
seen: set = set()  # Vonage retries on slow replies, so ignore repeated message ids


def token() -> str:
    """Short-lived JWT that proves we own the Vonage application."""
    now = int(time.time())
    claims = {"application_id": APP_ID, "iat": now, "exp": now + 300, "jti": str(uuid.uuid4())}
    return jwt.encode(claims, PRIVATE_KEY, algorithm="RS256")


def send(to: str, sender: str, text: str):
    r = httpx.post(SANDBOX_URL, timeout=30,
                   headers={"Authorization": f"Bearer {token()}"},
                   json={"to": to, "from": sender, "channel": "whatsapp",
                         "message_type": "text", "text": text})
    if r.status_code >= 300:
        print("send failed:", r.status_code, r.text)


def download(url: str):
    """Fetch the invoice file Vonage hosts. Tries with the JWT first, then without."""
    with httpx.Client(follow_redirects=True, timeout=60) as h:
        r = h.get(url, headers={"Authorization": f"Bearer {token()}"})
        if r.status_code >= 300:
            r = h.get(url)
        r.raise_for_status()
        return r.content, r.headers.get("content-type", "")


def handle(msg: dict):
    user, sandbox_no = msg["from"], msg["to"]

    def reply(text: str):
        send(user, sandbox_no, text)

    try:
        kind = msg.get("message_type")
        if kind in ("image", "file"):
            media = msg.get(kind) or {}
            name = (media.get("name") or "").lower()
            if kind == "file" and not name.endswith(".pdf"):
                return reply("Please send the invoice as a photo, or as a PDF file.")
            data, ctype = download(media["url"])
            if kind == "file":
                mime = "application/pdf"
            else:
                mime = ctype.split(";")[0] if ctype.startswith("image/") else "image/jpeg"
            prefix = ""
            if core.is_pending(user):  # unanswered question: save the earlier invoice as-is
                prefix = core.run(user, Command(resume="skip")) + "\n\n"
            inv = core.extract(data, mime)
            state = {"sender": user, "inv": inv, "issues": [], "rounds": 0, "result": ""}
            reply(prefix + core.run(user, state))
        elif kind == "text":
            text = (msg.get("text") or "").strip()
            if text.lower() == "summary":
                reply(core.summary(user))
            elif core.is_pending(user):
                reply(core.run(user, Command(resume=text)))
            else:
                reply("Send an invoice photo or PDF. Type *summary* for this month's totals.")
        else:
            reply("Please send an invoice photo or PDF.")
    except Exception as e:  # keep the bot alive; never echo internals to the user
        print("error:", repr(e))
        reply("Couldn't read that invoice. Try a clearer, straight-on photo.")


@app.post("/inbound")
async def inbound(request: Request, background: BackgroundTasks):
    msg = await request.json()
    print("inbound:", {k: v for k, v in msg.items() if k != "profile"})  # helps debugging
    uid = msg.get("message_uuid")
    if msg.get("channel") == "whatsapp" and uid and uid not in seen:
        seen.add(uid)
        background.add_task(handle, msg)  # answer Vonage with 200 right away
    return {"ok": True}


@app.post("/status")
async def status():
    return {"ok": True}
