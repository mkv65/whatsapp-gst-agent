# WhatsApp GST Invoice Assistant
![Valid GSTIN: invoice saved with tax split](demo-valid.png.jpg)
![Invalid GSTIN: bot asks for a correction](demo-invalid.png.jpg)




A WhatsApp agent for Indian small businesses. Send a photo or PDF of a purchase invoice and the agent extracts the details, validates the GSTIN, splits the GST correctly, asks you for anything missing, and stores the record. Type `summary` for the month's totals.

## Why this exists

Small businesses and accountants receive invoices over WhatsApp all day, then re-key them into Excel or Tally at month end. Errors in GSTIN or tax split surface late, during GST filing and ITC claims. This agent catches them when the invoice arrives.

## What it does

- **Reads invoices** from images (JPG/PNG) and PDFs using Gemini vision, returning structured JSON.
- **Validates GSTIN** with the format rule and the official mod-36 checksum.
- **Splits tax**: CGST + SGST for intra-state supply, IGST for inter-state, based on the supplier's state code versus yours.
- **Asks follow-up questions** when fields are missing or the GSTIN is invalid. Free-text replies are parsed back into fields. Send `skip` to save as-is.
- **Remembers pending questions** across restarts (LangGraph checkpoints in SQLite).
- **Monthly summary**: invoice count, taxable value, total GST.

## Architecture

```mermaid
flowchart LR
    U[WhatsApp user] --> V[Vonage Messages API sandbox] --> F[FastAPI /inbound]
    F --> E[Gemini vision extraction]
    E --> G{LangGraph}
    G -->|check| C[Missing or invalid fields?]
    C -->|yes| A[Ask user, pause with interrupt]
    A -->|reply| P[Gemini parses reply] --> C
    C -->|no, or 3 rounds, or skip| S[Save to SQLite]
    S --> R[Reply via Vonage] --> U
```

| File | Role |
|---|---|
| `vonage_app.py` | WhatsApp webhook for the Vonage Messages API sandbox (receives invoices, sends replies) |
| `main.py` | Shared logic: Gemini extraction, GSTIN checksum, tax split, SQLite storage. Also contains an alternative Twilio webhook |
| `agent.py` | LangGraph state machine with human-in-the-loop pause and SQLite checkpoints |
| `local_app.py` | Streamlit page to test the same logic in a browser, no WhatsApp needed |

## Run locally (no WhatsApp needed)

1. Install Python 3.10 or newer, then: `pip install -r requirements.txt`
2. Set your Gemini API key from Google AI Studio and your own GST state code:
   - Windows: `set GEMINI_API_KEY=your-key` and `set OWN_STATE_CODE=07`
   - Mac/Linux: `export GEMINI_API_KEY=your-key` and `export OWN_STATE_CODE=07`
3. Run `python -m streamlit run local_app.py`
4. Open `http://localhost:8501`, upload an invoice, and answer any questions in the chat box.

`OWN_STATE_CODE` is the first two digits of your own GSTIN. Set `GEMINI_MODEL` to use a different Gemini model.

## Run on WhatsApp (Vonage sandbox)

1. Create a free Vonage account and open **Messages API Sandbox**. Add WhatsApp to the sandbox by scanning the QR code from your phone.
2. Create a Vonage application with the Messages capability. Download its `private.key` into the project folder and note the Application ID.
3. Set `GEMINI_API_KEY`, `OWN_STATE_CODE` and `VONAGE_APPLICATION_ID`.
4. Start the server: `python -m uvicorn vonage_app:app --port 8000`
5. In a second terminal: `ngrok http 8000`
6. On the sandbox page, set the Inbound URL to `https://<your-ngrok-address>/inbound` and the Status URL to `https://<your-ngrok-address>/status`, then save.
7. Send an invoice photo to the sandbox number from your phone.

Never commit `private.key` or your API keys.

## Example

```
You:  [invoice photo, GST rate not readable]
Bot:  I need a few details:
      - GST rate % is missing
      Reply in one message, or send skip to save as-is.
You:  18
Bot:  Saved: ABC Traders #INV-204
      GSTIN 07AAAAA0000A1Z4: valid ✅
      Taxable ₹10000 | CGST ₹900 SGST ₹900 IGST ₹0
      Total ₹11800

You:  [invoice with GSTIN 07AAAAA0000A1Z5]
Bot:  I need a few details:
      - GSTIN 07AAAAA0000A1Z5 looks invalid, please re-check it
```

## Known limitations

- The WhatsApp bot runs on the Vonage sandbox: it is limited to allow-listed numbers and a fair-use cap of 100 messages a month. Production use needs a WhatsApp Business number.
- The bot only answers while the server and the ngrok tunnel are running on the host machine.
- GSTIN validation checks format and checksum only. It does not confirm the GSTIN is active on the GST portal.
- Handles one invoice per message and assumes a single tax rate per invoice.
- AI extraction can misread numbers, so always review the figures before using them for filing.
- The Twilio webhook in `main.py` is an alternative that I could not test end to end, because Twilio trial accounts block inbound WhatsApp webhooks.

## Roadmap

- [ ] Excel/CSV export of monthly invoices
- [ ] ITC mismatch check against GSTR-2B
- [ ] Multi-rate invoices and HSN-level line items
- [ ] Cloud deployment and a production WhatsApp Business number

## Tech stack

Python, FastAPI, Vonage Messages API (WhatsApp), Gemini (vision + structured extraction), LangGraph, SQLite, Streamlit.
