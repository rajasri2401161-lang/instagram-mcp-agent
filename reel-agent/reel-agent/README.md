# Reel Agent
FastAPI + PostgreSQL + React. For one user, running one backend process.

## Run
Needs Python 3.11+, Node 20+, Docker, ffmpeg.

    docker compose up -d
    cd backend
    python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    cp .env.example .env    # fill it in
    python -c "from cryptography.fernet import Fernet;print(Fernet.generate_key().decode())"  # TOKEN_KEY
    uvicorn main:app --port 8000
    # second terminal
    cd frontend && npm install && npm run dev

Open http://localhost:5173. Tables are created from `backend/schema.sql` on startup.

## Meta setup
1. Switch your Instagram account to Business or Creator.
2. At developers.facebook.com create an app and add the Instagram product, "API setup with Instagram login".
3. Permissions: `instagram_business_basic`, `instagram_business_content_publish`.
4. Expose port 8000 over HTTPS (e.g. `cloudflared tunnel --url http://localhost:8000`). Register `<tunnel>/auth/callback` as the redirect URI and put the same value in `IG_REDIRECT_URI`.
5. Copy the Instagram app ID and secret into `.env`.
6. Add your account as an Instagram tester and accept the invite. Publishing for other people's accounts needs App Review (Advanced Access).

## Storage and AI
Use a private S3 or Cloudflare R2 bucket. The app gives Meta a 2-hour signed URL. Set `S3_ENDPOINT` for R2.
Create a Gemini key and set `GEMINI_MODEL` to a current model that accepts images.

## Behaviour
- Scheduled posts go out only while the backend is running; overdue ones publish when it restarts.
- `unknown` means the publish result could not be confirmed. Check Instagram; the app will not retry it.
- `failed` posts can be opened and published again.
- Video analysis uses four frames, not audio.

## Not included
Automated tests, login rate limiting beyond a 1 s delay, editing or deleting posts on Instagram, multiple users.
Before hosting publicly, add HTTPS and proper rate limiting.

## Manual test checklist
Connect and see profile; upload a valid and an invalid file; generate and edit a caption; publish one Reel;
schedule one 5 minutes ahead, restart the backend, confirm it posts once; schedule then cancel;
revoke app access and confirm the post shows `failed`.
