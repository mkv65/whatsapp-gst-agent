# WhatsApp GST Invoice Assistant

A WhatsApp agent for Indian small businesses. Send a photo or PDF of a purchase invoice and the agent extracts the details, validates the GSTIN, splits the GST correctly, asks you for anything missing, and stores the record. Type `summary` for the month's totals.

## Why this exists

Small businesses and accountants receive invoices over WhatsApp all day, then re-key them into Excel or Tally at month end. Errors in GSTIN or tax split surface late, during GST filing and ITC claims. This agent catches them at the moment the invoice arrives.

## What it does

- **Reads invoices** from images (JPG/PNG) and PDFs using Claude vision, returning structured JSON.
- **Validates GSTIN** with the format rule and the official mod-36 checksum.
- **Splits tax**: CGST + SGST for intra-state supply, IGST for inter-state, based on the supplier's state code versus yours.
- **Asks follow-up questions** on WhatsApp when fields are missing or the GSTIN is invalid. Free-text replies like "rate 18, inv no INV-204" are parsed back into fields.
- **Remembers pending questions** across restarts, so you can answer later.
- **Monthly summary**: invoice count, taxable value, total GST.

## Architecture

```mermaid
flowchart LR
    U[WhatsApp user] --> T[Twilio] --> F[FastAPI /whatsapp]
    F --> E[Claude vision extraction]
    E --> G{LangGraph}
    G -->|check| C[Missing or invalid fields?]
    C -->|yes| A[Ask user, pause with interrupt]
    A -->|reply| P[Claude parses reply] --> C
    C -->|no, or 3 rounds, or skip| S[Save to SQLite]
    S --> U
```

| File | Role |
|---|---|
| `main.py` | FastAPI webhook, extraction, GSTIN checksum, tax split, SQLite storage |
| `agent.py` | LangGraph state machine with human-in-the-loop pause and SQLite checkpoints |

## Setup

1. `python -m venv venv && source venv/bin/activate`
2. `pip install -r requirements.txt`
3. Set environment variables:
   ```
   export ANTHROPIC_API_KEY="..."
   export TWILIO_ACCOUNT_SID="..."
   export TWILIO_AUTH_TOKEN="..."
   export OWN_STATE_CODE="07"   # first two digits of your GSTIN
   ```
4. `uvicorn main:app --port 8000`
5. In a second terminal: `ngrok http 8000`
6. In the Twilio WhatsApp sandbox settings, set "When a message comes in" to `https://<your-ngrok-address>/whatsapp` (POST).
7. Join the sandbox from your phone and send an invoice.

## Example

```
You:  [photo of invoice, GST rate cropped out]
Bot:  I need a few details:
      - GST rate % is missing
      Reply in one message, or send skip to save as-is.
You:  18
Bot:  Saved: ABC Traders #INV-204
      GSTIN 07AAAAA0000A1Z5: valid
      Taxable ₹10000 | CGST ₹900 SGST ₹900 IGST ₹0
      Total ₹11800
```

## Known limitations

- Prototype on the Twilio sandbox; production use needs the Meta WhatsApp Cloud API and a business number.
- Extraction runs inside the webhook request, so very slow documents can hit Twilio's timeout. Background processing is planned.
- GSTIN validation checks format and checksum only. It does not confirm the GSTIN is active on the GST portal.
- Handles one invoice per message and assumes a single tax rate per invoice.
- Always review extracted figures before using them for filing.

## Roadmap

- [ ] Background processing to avoid webhook timeouts
- [ ] Excel/CSV export of monthly invoices
- [ ] ITC mismatch check against GSTR-2B
- [ ] Multi-rate invoices and HSN-level line items
- [ ] Migration to the Meta WhatsApp Cloud API

## Tech stack

Python, FastAPI, Twilio WhatsApp, Claude (vision + structured extraction), LangGraph, SQLite.
