# Q&A Chatbot

A web-based question-and-answer chatbot powered by Gemini.

## Features
- Sign up, log in, and log out (passwords hashed with bcrypt)
- Each user sees only their own chats
- Replies appear gradually (streaming)
- Chatbot behaviour is configurable in `system_prompt.txt`
- Clear error messages
- Chat history saved in SQLite
- Create, open, rename, and delete chats

## Tech stack
Python, Streamlit, SQLite, bcrypt, Gemini

## Getting started
Requires Python 3.10 or newer.

Windows:
```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
```

macOS/Linux:
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Add your API key and a Gemini model name to `.env`, then run:
```bash
streamlit run frontend/app.py
```

## Running tests
```bash
pytest
```

## Screenshots
Coming soon.

## Limitations
- Reloading the page logs you out
- No password reset
- No limit on failed login attempts
