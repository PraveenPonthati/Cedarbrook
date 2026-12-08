# Cedarbrook Hospital · Voice Appointment Agent

Talk to an AI receptionist in your browser. It books, moves and cancels OPD appointments by voice, in
**English, Hindi or Marathi**, and passes emergencies and complaints to the front desk.
All doctors, patients and numbers are fictional.

## What you need

- **Python 3.11 or newer** (3.12 recommended): <https://www.python.org/downloads/>
- **Google Chrome or Edge** (for the microphone)
- **5 free API keys** (table below)

## Start it in 3 steps

1. **Unzip** this folder anywhere.
2. **Start it:**
   - Windows: double-click **`start.bat`**
   - Mac / Linux: open a terminal in this folder and run `python3 run.py`

   The first start takes a few minutes. It sets up everything by itself and creates a file called **`.env`**.
3. **Add your keys:** open `.env` in Notepad, paste your keys after the `=` signs, save, and start it again.

Then open **<http://localhost:8000>** in Chrome, sign in with your name and phone number (or email), press
**Start call** and allow the microphone.

## API keys (put them in `.env`)

| Key in `.env` | Get it from | Used for |
|---|---|---|
| `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` | cloud.livekit.io → your project → Settings → API keys | the live call (audio over the internet) |
| `DEEPGRAM_API_KEY` | console.deepgram.com | speech to text |
| `CARTESIA_API_KEY`, `CARTESIA_VOICE_ID` | play.cartesia.ai (copy a voice id from the playground) | text to speech |
| `GROQ_API_KEY` | console.groq.com | the AI brain (or use `OPENAI_API_KEY` instead) |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | cloud.langfuse.com | *optional*: call traces |

Run `python run.py check` to see which keys are still missing.

## Pages

| Page | Who | What it does |
|---|---|---|
| <http://localhost:8000> | patients | the call, your latest booking, appointment slips, **My history** |
| <http://localhost:8000/staff> | front desk (login) | live doctor availability, people waiting, appointments, patients, today's calls |
| <http://localhost:8000/admin> | admin (login) | system diagnostics, latency, cost, call records |

**Staff and admin logins** are created on the first start and saved in `.env`
(`STAFF_USERNAME` / `STAFF_PASSWORD`, `ADMIN_USERNAME` / `ADMIN_PASSWORD`). Change them there if you like.

## Commands

```bash
python run.py              # start everything (web app + voice agent)
python run.py check        # which keys are set / missing
python run.py --api-only   # web pages only, no voice agent
python run.py test         # run the automatic tests (no keys needed)
```

Stop it with **Ctrl+C** (or close the window). To use another port: set `PORT=8020` in `.env`.

## Good to know

- Bookings are saved in `data/cedarbrook.db`. Delete that file to start fresh.
- The OPD is open Monday to Saturday. You can book from tomorrow up to 14 days ahead.
- After a booking the agent asks *"anything else, or shall I end the call?"*. Say "no, that's all", or stay silent
  for 10 seconds, and it hangs up.
- Groq's free tier has a daily token limit. If the agent starts saying the line is busy, wait or use a paid key.
- **Never share your `.env` file.** It holds your keys and passwords.

## Problems?

| Problem | Fix |
|---|---|
| `python` is not recognised | Install Python and tick **"Add python.exe to PATH"** in the installer |
| "Microphone access is blocked" | Click the lock icon in the address bar and allow the microphone |
| The page opens but calls do not connect | Run `python run.py check`; one of the voice keys is missing or wrong |
| "port 8000 is in use" | Another copy is already running: close it, or set `PORT=8020` in `.env` |

## Putting it online

It needs an always-on host with a disk (Render, Railway, Fly.io or a small VM) using the included `Dockerfile`.
Vercel does not work for this. Details, the safety rules, costs and the test scripts are in
[`docs/DETAILS.md`](docs/DETAILS.md).
