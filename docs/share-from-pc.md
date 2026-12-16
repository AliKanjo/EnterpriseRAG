# Share the demo from your own computer (free)

Cloudflare's free "quick tunnel" gives the app running on your computer a public
`https://...trycloudflare.com` address. No account and no router settings are needed.

- The link works only while your computer is on and both windows below are open.
- Each start gives a new address, so send the new link each time.
- Visitors use the same database as you: they see your documents (as far as the demo
  account may) and use your Groq key. Each person can ask QUESTIONS_PER_HOUR questions per hour.

The commands are for Windows PowerShell.

## Once

1. Install cloudflared:

       winget install --id Cloudflare.cloudflared

   Close PowerShell and open it again, so the new command is found.

2. Add these lines to `backend\.env` (choose your own demo password: at least 12
   characters, with upper-case letters, lower-case letters and digits):

       DEMO_EMAIL=employee@example.com
       DEMO_PASSWORD=Try-the-demo-2026
       DEMO_SHOW_LOGIN=true
       QUESTIONS_PER_HOUR=20

3. Create the demo account (an employee of the HR department):

       cd enterpriserag
       .venv\Scripts\activate
       cd backend
       python -m app.demo_setup

   It prints `Demo account ready: employee@example.com (HR)`. The line about the
   administrator being skipped is expected: your admin account already exists.

4. Make sure your own admin password is strong: the login page is now public.

## Each time

Window 1, the app (after a `git pull`, run `npm run build` in `frontend` first):

    cd enterpriserag
    .venv\Scripts\activate
    cd backend
    uvicorn app.web:app --port 8000

Window 2, the tunnel:

    cloudflared tunnel --url http://localhost:8000

After a few seconds window 2 shows a box with an address like
`https://some-random-words.trycloudflare.com`. Open it to check, then share it.
The login page shows the demo login with a "Fill in" button.

To stop sharing, press Ctrl+C in window 2. The app keeps running on your computer only.

## Notes

- Changing a line in `backend\.env` needs a restart of window 1.
- `DEMO_SHOW_LOGIN=false` hides the demo box; then give the demo login yourself.
- Uploads, users and settings stay admin-only. The demo password cannot be changed
  from the app.
