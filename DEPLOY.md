# DevTrack — Deploy to the Internet

A step-by-step guide to make DevTrack publicly accessible for free.

---

## What Changed

The app now auto-detects its environment:

| | Local (your laptop) | Production (Render) |
|---|---|---|
| **Database** | SQLite (`tracker.db`) | PostgreSQL (free, permanent) |
| **Avatar storage** | `static/uploads/` folder | Cloudinary (free CDN) |
| **How it knows** | No `DATABASE_URL` env var | Render sets `DATABASE_URL` automatically |

You don't need to change any code — it just works in both modes.

---

## Step 1 — Push to GitHub (5 min)

1. Create a free account at **github.com** if you don't have one
2. Create a new **private** repository called `devtrack`
3. In your project folder, run:

```bash
git init
git add .
git commit -m "Initial commit"
git remote add origin https://github.com/YOUR_USERNAME/devtrack.git
git push -u origin main
```

> ⚠️ The `.gitignore` already excludes `.env` and `tracker.db` so your passwords and local data stay safe.

---

## Step 2 — Get a Free Cloudinary Account (3 min)

Cloudinary stores your profile pictures permanently in the cloud.

1. Go to **cloudinary.com** → Sign Up Free (no credit card)
2. After signup, go to your **Dashboard**
3. Copy the **"API Environment variable"** — it looks like:
   ```
   CLOUDINARY_URL=cloudinary://123456789:abc123def@yourcloudname
   ```
4. Save this somewhere — you'll paste it into Render in Step 4

---

## Step 3 — Create a Render Account (2 min)

1. Go to **render.com** → Sign Up with GitHub
2. Authorize Render to access your GitHub account

---

## Step 4 — Deploy with One Click (5 min)

### Option A: Blueprint Deploy (easiest)

1. In Render dashboard → **New** → **Blueprint**
2. Connect your `devtrack` GitHub repo
3. Render reads `render.yaml` and sets everything up automatically:
   - Creates a free PostgreSQL database
   - Creates the web service
   - Generates a secure `SECRET_KEY`
4. You'll see a few environment variables marked `sync: false` — paste these in:
   - `CLOUDINARY_URL` → paste what you copied in Step 2
   - `MAIL_USERNAME` → your Gmail address (optional, for password reset)
   - `MAIL_PASSWORD` → your Gmail App Password (optional)
   - `MAIL_FROM` → same as MAIL_USERNAME
5. Click **Apply** → wait ~3 minutes for first deploy

### Option B: Manual Setup

1. Render dashboard → **New** → **Web Service**
2. Connect your GitHub repo
3. Set:
   - **Runtime:** Python
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `gunicorn app:app --bind 0.0.0.0:$PORT --workers 2 --timeout 120`
4. Add a **PostgreSQL** database:
   - New → PostgreSQL → name it `devtrack-db` → Free plan
   - Copy the **Internal Database URL**
5. Back in your Web Service → **Environment** tab, add:
   ```
   DATABASE_URL     = <paste Internal Database URL>
   SECRET_KEY       = <any long random string>
   CLOUDINARY_URL   = <from Step 2>
   APP_NAME         = DevTrack
   ```
6. Click **Deploy**

---

## Step 5 — Share It!

After deploy (~3 min), Render gives you a URL like:
```
https://devtrack-xxxx.onrender.com
```

Share this with your friends! They register, you invite them to rooms via the invite code or `/register?invite=YOURCODE`.

---

## Setting Up Gmail for Password Reset (Optional)

So friends can reset passwords via email:

1. Make sure your Gmail has **2-Step Verification** enabled
   - `myaccount.google.com` → Security → 2-Step Verification
2. Create an **App Password**:
   - `myaccount.google.com` → Security → App passwords
   - Select "Mail" + "Other" → name it "DevTrack"
   - Copy the 16-character code (e.g. `abcd efgh ijkl mnop`)
3. In Render → your service → **Environment** tab:
   ```
   MAIL_HOST      = smtp.gmail.com
   MAIL_PORT      = 587
   MAIL_USERNAME  = yourname@gmail.com
   MAIL_PASSWORD  = abcdefghijklmnop   ← no spaces
   MAIL_FROM      = yourname@gmail.com
   ```
4. Save → Render redeploys automatically

---

## Free Tier Limits

| Service | Free Limit | Notes |
|---|---|---|
| **Render Web** | 750 hrs/month | Sleeps after 15 min idle, wakes in ~30s |
| **Render PostgreSQL** | 1GB storage, 90 days | Upgrade $7/mo for permanent |
| **Cloudinary** | 25GB storage, 25GB bandwidth | More than enough for avatars |

> 💡 **Tip:** Render free databases expire after 90 days. For a permanent free database, use [Supabase](https://supabase.com) (free forever, PostgreSQL) and paste its connection string as `DATABASE_URL` instead.

---

## Running Locally (unchanged)

```bash
pip install flask werkzeug
python app.py
# → http://localhost:5000
```

No `.env` needed for basic local use. Add `.env` only if you want email/Cloudinary locally too.

---

## Troubleshooting

**App crashes on first deploy:**
- Check Render logs → usually a missing environment variable
- Make sure `DATABASE_URL` is set

**"relation does not exist" error:**
- The DB tables weren't created. Trigger `init_db()` by redeploying or adding a one-off job

**Avatars not showing after deploy:**
- `CLOUDINARY_URL` not set or incorrectly pasted — check for extra spaces

**App is slow to respond:**
- Normal on free tier — it "sleeps" after 15 min. First request after sleep takes ~30s to wake up. Active apps respond instantly.
