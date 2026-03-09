# DevTrack 🧑‍💻

A team project tracker built for CS students. Track goals, share code snippets, run coding challenges, and chat — all in one place.

---

## Quick Start

```bash
pip install flask werkzeug
python app.py
# → http://localhost:5000
```

---

## Email Setup (Password Reset via Email)

DevTrack supports sending real password reset emails using **Gmail SMTP** (free, no extra server needed).

### Step 1 — Enable Gmail App Password

You need a Gmail **App Password**, not your regular Gmail password. This is a 16-character code Gmail generates specifically for apps like this.

1. Go to [myaccount.google.com/security](https://myaccount.google.com/security)
2. Make sure **2-Step Verification** is ON (required)
3. Go to [myaccount.google.com/apppasswords](https://myaccount.google.com/apppasswords)
4. Click **"Create a new app password"**
5. Give it a name like `DevTrack` → click **Create**
6. **Copy the 16-character password** — you only see it once!

### Step 2 — Edit your `.env` file

Open `project_tracker/.env` and fill in your details:

```env
SECRET_KEY=any-long-random-string-here
MAIL_USERNAME=yourname@gmail.com
MAIL_PASSWORD=xxxx xxxx xxxx xxxx   ← the App Password from Step 1
MAIL_FROM=yourname@gmail.com
```

> **Tip:** Generate a good secret key with:
> ```bash
> python3 -c "import secrets; print(secrets.token_hex(32))"
> ```

### Step 3 — Restart the server

```bash
python app.py
```

The "Forgot password?" page will now show an **Email** option alongside the security question fallback. Users who have set their email in their profile will receive a reset link that expires in **1 hour**.

---

## Password Recovery — How It Works

DevTrack has two recovery methods:

| Method | When it's available | Expires |
|---|---|---|
| **Email link** | User has email in profile + `.env` is configured | 1 hour |
| **Security question** | User set a question/answer in their profile | 15 minutes |

Both methods land on the same "set new password" page with a strength meter.

If email isn't configured, the security question method still works as a full fallback.

---

## Mobile Access

To access from other devices on the same Wi-Fi:

```python
# Change the last line in app.py to:
app.run(debug=True, port=5000, host='0.0.0.0')
```

Then find your local IP:
- **Mac/Linux:** `ifconfig | grep "inet "`
- **Windows:** `ipconfig`

Connect from your phone at `http://192.168.x.x:5000`

---

## Deploy Online (Free)

Push to GitHub and deploy to **[Render.com](https://render.com)** (free tier):

1. Create a repo and push the project
2. New Web Service → connect repo
3. Build command: `pip install flask werkzeug`
4. Start command: `python app.py`
5. Add environment variables from your `.env` in the Render dashboard

---

## Features

- 🏠 **Rooms** — Create private team spaces with invite codes
- 🎯 **Goals** — Track personal and team goals with progress bars
- 💻 **Snippets** — Share and comment on code, filter by language
- ⚔️ **Challenges** — Post and solve coding challenges with a leaderboard
- 💬 **Chat** — Real-time group chat per room (polls every 3s)
- 👤 **Profile** — Photo upload, display name, GitHub, WhatsApp, email
- 🔑 **Password** — Change password in-app + reset via email or security question
- 🌙 **Themes** — Dark and light mode, saved per user

---

## Default Test Accounts

| Username | Password |
|---|---|
| `alex` | `password123` |
| `jordan` | `password123` |

---

## Notes

- The database (`tracker.db`) is created automatically on first run
- Profile pictures are saved to `static/uploads/` — back this up if deploying
- Never commit `.env` to Git — it contains your email password
