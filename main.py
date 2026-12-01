"""WhatsApp GST Invoice Assistant v2 (LangGraph follow-ups).

Send an invoice photo/PDF -> Gemini extracts fields -> LangGraph checks them and
asks you on WhatsApp for anything missing/invalid -> saves to SQLite.
Text commands: "summary", "skip" (while a question is pending).

Run:  uvicorn main:app --port 8000   then   ngrok http 8000
Twilio sandbox "When a message comes in" -> https://<ngrok-id>.ngrok.app/whatsapp
"""
import base64, json, os, re, sqlite3
from datetime import date

import httpx
from google import genai
from google.genai import types
from fastapi import FastAPI, Form
from fastapi.responses import Response
from langgraph.types import Command
from twilio.twiml.messaging_response import MessagingResponse

from agent import build_graph

MODEL = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")  # check AI Studio for current model names
client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
TWILIO_AUTH = (os.getenv("TWILIO_ACCOUNT_SID", ""), os.getenv("TWILIO_AUTH_TOKEN", ""))  # only needed for WhatsApp
app = FastAPI()

db = sqlite3.connect("invoices.db", check_same_thread=False)
db.execute("""CREATE TABLE IF NOT EXISTS invoices(
  id INTEGER PRIMARY KEY, sender TEXT, added TEXT, supplier TEXT, gstin TEXT,
  gstin_ok INTEGER, inv_no TEXT, inv_date TEXT, taxable REAL, cgst REAL,
  sgst REAL, igst REAL, total REAL)""")

EXTRACT_PROMPT = """Extract this Indian GST invoice. Reply with ONLY JSON:
{"supplier": str, "gstin": str, "invoice_no": str, "invoice_date": "YYYY-MM-DD",
 "place_of_supply_state_code": str|null, "taxable_value": num, "gst_rate_percent": num,
 "total": num}. Use null for anything not visible. Do not guess."""

CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def _json(text: str) -> dict:
    """Pull the first {...} block out of the reply, whatever wrapping the model added."""
    m = re.search(r"\{.*\}", text, re.S)
    return json.loads(m.group(0) if m else text)


def _generate(contents) -> str:
    """Ask Gemini for JSON; if this model has no JSON mode, retry as a plain request."""
    try:
        r = client.models.generate_content(
            model=MODEL, contents=contents,
            config=types.GenerateContentConfig(response_mime_type="application/json"))
    except Exception as e:
        if "json" not in str(e).lower():
            raise
        r = client.models.generate_content(model=MODEL, contents=contents)
    return r.text


def gstin_valid(g: str) -> bool:
    """Format check + official mod-36 checksum."""
    if not g or not re.fullmatch(r"\d{2}[A-Z]{5}\d{4}[A-Z][1-9A-Z]Z[0-9A-Z]", g):
        return False
    s = 0
    for i, ch in enumerate(g[:14]):
        p = CHARS.index(ch) * (1 if i % 2 == 0 else 2)
        s += p // 36 + p % 36
    return CHARS[(36 - s % 36) % 36] == g[14]


def extract(data: bytes, mime: str) -> dict:
    return _json(_generate([types.Part.from_bytes(data=data, mime_type=mime), EXTRACT_PROMPT]))


def parse_answer(inv: dict, issues: list, text: str) -> dict:
    """Turn the user's free-text WhatsApp reply into corrected invoice fields."""
    prompt = (f"Invoice so far: {json.dumps(inv)}\nProblems: {issues}\n"
              f"User's reply: {text!r}\n\nReturn ONLY JSON with any of these keys the reply "
              "provides: supplier, gstin (uppercase), invoice_no, invoice_date (YYYY-MM-DD), "
              "taxable_value (number), gst_rate_percent (number), total (number). "
              "Omit keys the reply doesn't address. Never invent values.")
    try:
        return _json(_generate(prompt))
    except Exception:
        return {}


def split_tax(inv: dict, own_state: str):
    """Intra-state -> CGST+SGST; inter-state -> IGST."""
    taxable, rate = inv.get("taxable_value") or 0, inv.get("gst_rate_percent") or 0
    tax = round(taxable * rate / 100, 2)
    supplier_state = (inv.get("gstin") or "")[:2]
    if supplier_state and supplier_state == own_state:
        return tax / 2, tax / 2, 0.0
    return 0.0, 0.0, tax


def save_invoice(sender: str, inv: dict) -> str:
    ok = gstin_valid(inv.get("gstin") or "")
    cgst, sgst, igst = split_tax(inv, os.getenv("OWN_STATE_CODE", "07"))
    db.execute("INSERT INTO invoices(sender,added,supplier,gstin,gstin_ok,inv_no,inv_date,"
               "taxable,cgst,sgst,igst,total) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
               (sender, date.today().isoformat(), inv.get("supplier"), inv.get("gstin"),
                int(ok), inv.get("invoice_no"), inv.get("invoice_date"),
                inv.get("taxable_value"), cgst, sgst, igst, inv.get("total")))
    db.commit()
    return (f"Saved: {inv.get('supplier')} #{inv.get('invoice_no')}\n"
            f"GSTIN {inv.get('gstin')}: {'valid ✅' if ok else 'INVALID ⚠️ saved unverified'}\n"
            f"Taxable ₹{inv.get('taxable_value')} | CGST ₹{cgst} SGST ₹{sgst} IGST ₹{igst}\n"
            f"Total ₹{inv.get('total')}")


def summary(sender: str) -> str:
    ym = date.today().strftime("%Y-%m")
    row = db.execute("""SELECT COUNT(*), COALESCE(SUM(taxable),0), COALESCE(SUM(cgst+sgst+igst),0)
        FROM invoices WHERE sender=? AND added LIKE ?""", (sender, ym + "%")).fetchone()
    return f"{ym}: {row[0]} invoices | taxable ₹{row[1]:,.2f} | GST ₹{row[2]:,.2f}"


graph = build_graph(gstin_valid, parse_answer, save_invoice)


def run(sender: str, payload) -> str:
    """Invoke or resume the graph; return the text to send back on WhatsApp."""
    out = graph.invoke(payload, {"configurable": {"thread_id": sender}})
    if out.get("__interrupt__"):  # paused: waiting for the user's answer
        return out["__interrupt__"][0].value["question"]
    return out["result"]


def is_pending(sender: str) -> bool:
    return bool(graph.get_state({"configurable": {"thread_id": sender}}).next)


@app.post("/whatsapp")
async def whatsapp(From: str = Form(...), Body: str = Form(""),
                   NumMedia: int = Form(0), MediaUrl0: str = Form(None),
                   MediaContentType0: str = Form(None)):
    reply = MessagingResponse()
    try:
        if NumMedia and MediaContentType0 in ("image/jpeg", "image/png", "application/pdf"):
            prefix = ""
            if is_pending(From):  # new invoice arrived mid-question: save the old one as-is
                prefix = run(From, Command(resume="skip")) + "\n\n"
            async with httpx.AsyncClient(follow_redirects=True) as h:
                data = (await h.get(MediaUrl0, auth=TWILIO_AUTH)).content
            inv = extract(data, MediaContentType0)
            state = {"sender": From, "inv": inv, "issues": [], "rounds": 0, "result": ""}
            reply.message(prefix + run(From, state))
        elif Body.strip().lower() == "summary":
            reply.message(summary(From))
        elif is_pending(From):
            reply.message(run(From, Command(resume=Body)))
        else:
            reply.message("Send an invoice photo or PDF. Type *summary* for this month's totals.")
    except Exception as e:  # keep the bot alive; never echo internals to the user
        print("error:", e)
        reply.message("Couldn't read that invoice. Try a clearer, straight-on photo.")
    return Response(str(reply), media_type="application/xml")
