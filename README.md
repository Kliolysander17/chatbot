<div align="center">
  <img src="frontend/logo.svg" alt="Stod logo" width="96">
  <h1>Stod</h1>
  <p>A question-and-answer chatbot powered by Gemini, with accounts and saved chat history.</p>
</div>

## Screenshots

![Home page](docs/screenshots/home.png)
![Dark mode](docs/screenshots/dark.png)
![Settings](docs/screenshots/settings.png)

## Features

**Accounts**
- Log in with email, username, or Google
- Passwords are hashed with bcrypt, and each user sees only their own data
- Forgot password by email code, and optional two-step verification
- See logged-in devices and log them out
- Logins pause for 15 minutes after repeated wrong passwords

**Chats**
- Replies appear as they are written, and can be stopped
- Edit a question or regenerate the last answer
- Short, unique titles written by Gemini
- Rename, delete, search, or select several chats at once
- Projects with their own instructions and shared files

**Answers**
- Attach images, PDF, and text files (up to 3 files of 5 MB each)
- Optional Google Search with sources (off by default, depends on your Gemini plan)
- Select part of an answer and ask about it
- Copy, rate, read aloud, and share
- Copy button on code blocks
- Ratings adjust later answers for that user (the model itself is not trained)

**Settings**
- Profile, security, appearance, answer style, chat behaviour, read-aloud voice
- Export chats, delete all chats, delete old chats automatically, delete the account

**Interface**
- Light and dark mode
- Collapsible sidebar that also works on phones

## Tech stack

Python, FastAPI, SQLite, HTML, CSS, JavaScript, the official `google-genai` SDK, and pytest.

## Getting started

You need Python 3.10 or newer and a Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey).

```bash
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
copy .env.example .env          # macOS/Linux: cp .env.example .env
```

Fill in `.env`:

| Name | Required | Value |
|------|----------|-------|
| `GEMINI_API_KEY` | Yes | Your Gemini API key |
| `GEMINI_MODEL` | Yes | A Gemini model name |
| `GOOGLE_CLIENT_ID` | No | For Google login |
| `GOOGLE_CLIENT_SECRET` | No | For Google login |
| `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD` | No | To send codes by email |
| `GITHUB_URL` | No | Shown under Settings > Help |

Start the app, then open http://localhost:8000:

```bash
python -m uvicorn backend.app:app
```

The chatbot's behaviour can be changed in `system_prompt.txt`.

## Email codes (optional)

Password reset and email verification use 6-digit codes. Without SMTP settings the code is **printed in the terminal** that runs the server, which is enough for local testing. To send real email with Gmail, turn on 2-Step Verification for your Google account, create an [App password](https://myaccount.google.com/apppasswords), and set:

```
SMTP_HOST=smtp.gmail.com
SMTP_PORT=587
SMTP_USER=you@gmail.com
SMTP_PASSWORD=your_app_password
```

## Google login (optional)

1. In the [Google Cloud Console](https://console.cloud.google.com/auth/clients), create a project and set up the consent screen. While the app is in testing, add your Gmail address as a test user.
2. Create an OAuth client of type **Web application** with these **authorized redirect URIs**:
   - `http://localhost:8000/api/auth/google/callback`
   - `http://127.0.0.1:8000/api/auth/google/callback`
3. Put the client ID and secret in `.env`.

The button icon (`frontend/google-g.svg`) comes from Google's [sign-in branding assets](https://developers.google.com/identity/branding-guidelines).

To connect Google to an existing account, log in first, then choose **Connect Google** in the account menu.

## Deploy (Render, free plan)
1. Push the project to GitHub.
2. In Render choose **New > Web Service** and connect the repository.
3. Set:
   - Build command: `pip install -r requirements.txt`
   - Start command: `uvicorn backend.app:app --host 0.0.0.0 --port $PORT --proxy-headers --forwarded-allow-ips="*"`
   - Instance type: Free
4. Add the environment variables `GEMINI_API_KEY` and `GEMINI_MODEL`.
5. For Google login, also add `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`, and register
   `https://<your-app>.onrender.com/api/auth/google/callback` as a redirect URI in Google Cloud.

The free plan is for demos: accounts, chats and uploads are erased when the service
restarts, sleeps or redeploys, and it cannot send email.

## Tests

```bash
pytest
```

Tests use a temporary database and never call Google or Gemini.

## Project structure

```
backend/     configuration, login, database, Gemini API
frontend/    web page, styles, browser code
tests/       automated tests
```

## Limitations

- Data is stored in a local SQLite file, so hosts without a persistent disk lose it on restart.
- Login limits are kept in memory and reset when the server restarts.
- Web search is off by default; set `ENABLE_WEB_SEARCH=true` if your Gemini plan includes it.
- Email verification is optional and does not block any feature.
- Long chats and attached files are sent again with each question, which uses more quota.
- Each new chat uses one extra request to write its title.
- On the Gemini free tier, Google may use prompts and replies to improve its products.
