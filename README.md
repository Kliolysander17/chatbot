<img src="frontend/logo.svg" alt="Stod logo" width="96">

# Stod

A web-based question-and-answer chatbot powered by Gemini, with user accounts and saved chat history.

## Features
- Log in with email or username
- Manage all chats in one overlay: select and delete several at once
- Chat titles are never duplicated
- Sign up, log in, and log out, with passwords hashed using bcrypt
- Each user sees only their own chats
- Create, open, rename, and delete chats from a menu
- Attach images, PDF, and text files (up to 3 files of 5 MB each)
- Optional web search with Google, showing sources (availability depends on your Gemini tier)
- Search chats by title or content
- Select part of an answer and ask about it
- Ratings adjust later answers for that user (the model itself is not trained)
- Reloading keeps you on the same chat or project
- Copy, rate, read aloud, and share each answer
- Projects with their own instructions and shared files that group related chats
- Short chat titles written by Gemini
- Collapsible sidebar that also works on phones
- Replies appear gradually (streaming)
- Chatbot behaviour is configurable in `system_prompt.txt`
- Clear messages for empty input, wrong login, exhausted quota, and failed requests

## Tech stack
Python, FastAPI, HTML, CSS, JavaScript, SQLite, bcrypt, Gemini (official `google-genai` SDK), pytest

## Project structure
```
backend/    configuration, authentication, database, Gemini API
frontend/   web page, styling, and browser code
tests/      automated tests
```

## Getting started
Requires Python 3.10 or newer and a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).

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

Add your API key and a Gemini model name to `.env`, then run this from the project folder:
```bash
python -m uvicorn backend.app:app
```
Then open http://localhost:8000.

## Running tests
```bash
pytest
```
The tests use a temporary database and never call the real API.

## Screenshots
_Coming soon._

<!--
Save images in docs/screenshots/, then move these lines outside the comment:
![Login page](docs/screenshots/login.png)
![Chat page](docs/screenshots/chat.png)
-->

## Limitations
- Each new chat uses one extra request to write its title
- No password reset
- Email addresses are not verified
- Attached files are stored in the database and sent again with each question, which uses more quota
- No limit on failed login attempts
- Built for local use; a public deployment needs HTTPS and persistent storage
- Long chats send their full history with every question, which uses more quota
- On the Gemini free tier, Google may use prompts and replies to improve its products
