"""Local browser version of the GST invoice assistant (no Twilio, no WhatsApp needed).

Upload an invoice, answer the agent's follow-up questions in the chat box,
type "summary" for this month's totals. Uses the same Gemini extraction,
GSTIN check, tax split and LangGraph flow as the WhatsApp bot (main.py).

Run:  python -m streamlit run local_app.py
Needs: GEMINI_API_KEY (and optionally OWN_STATE_CODE) set in the same window.
"""
import uuid

import streamlit as st
from langgraph.types import Command

import main  # same extraction, validation, tax split and LangGraph agent

st.set_page_config(page_title="GST Invoice Assistant", page_icon="🧾")
st.title("🧾 GST Invoice Assistant (local test)")
st.caption("Same logic as the WhatsApp bot. Upload an invoice, then answer any questions below.")

if "thread" not in st.session_state:
    st.session_state.thread = "local-" + uuid.uuid4().hex[:8]
    st.session_state.msgs = []
    st.session_state.last_file = None

me = st.session_state.thread


def say(role: str, text: str):
    st.session_state.msgs.append((role, text))


uploaded = st.file_uploader("Invoice photo or PDF", type=["jpg", "jpeg", "png", "pdf"])
if uploaded and uploaded.file_id != st.session_state.last_file:
    st.session_state.last_file = uploaded.file_id
    mime = "image/jpeg" if uploaded.type == "image/jpg" else uploaded.type
    say("user", f"Uploaded {uploaded.name}")
    try:
        with st.spinner("Reading invoice..."):
            if main.is_pending(me):  # unanswered question: save the previous invoice as-is
                say("assistant", main.run(me, Command(resume="skip")))
            inv = main.extract(uploaded.getvalue(), mime)
            state = {"sender": me, "inv": inv, "issues": [], "rounds": 0, "result": ""}
            say("assistant", main.run(me, state))
    except Exception as e:
        say("assistant", f"Couldn't process that invoice: {e}")

text = st.chat_input("Answer a question, or type 'summary'")
if text:
    say("user", text)
    try:
        if text.strip().lower() == "summary":
            say("assistant", main.summary(me))
        elif main.is_pending(me):
            with st.spinner("Thinking..."):
                say("assistant", main.run(me, Command(resume=text)))
        else:
            say("assistant", "Upload an invoice first, or type 'summary'.")
    except Exception as e:
        say("assistant", f"Something went wrong: {e}")

for role, msg in st.session_state.msgs:
    with st.chat_message(role):
        st.text(msg)
