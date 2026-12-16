# Public demo on Hugging Face Spaces

A Hugging Face Space runs the whole app at an address anyone can open.
It suits a demo for a CV or a portfolio.

Cost: Docker Spaces are no longer free. Since late 2026, Hugging Face asks for a PRO
subscription to host a Docker or Gradio Space, even on the basic CPU hardware; creating
one without it fails with "402 Payment Required". Only static Spaces (plain web pages,
no server) stay free, and this app needs a server.

It does not suit real company documents:

- The basic hardware has no lasting storage. Every restart (after a rebuild, or after the Space
  wakes from sleep) starts again with the 11 sample documents. Uploads, extra users and chat
  history are lost.
- A free Space sleeps after about 48 hours without visitors. The next visitor wakes it,
  which takes a minute or two.
- The Space is public, so anyone can open the login page. Only people who log in can ask
  questions, and each person can ask 20 questions per hour (QUESTIONS_PER_HOUR), so your
  Groq key is not used up by one visitor.

## What runs

The Space holds two files from `deploy/huggingface/`:

- `README.md`: the Space settings (Docker, port 8000) and the text on the Space page.
- `Dockerfile`: downloads this repository from GitHub (the `main` branch), builds the
  website, installs the two local AI models, and starts the app.

At each start, `python -m app.demo_setup` loads the sample documents and creates two accounts:

- the administrator, `admin@example.com` (or ADMIN_EMAIL), with the password ADMIN_PASSWORD.
  Keep this one to yourself.
- the demo employee, `employee@example.com`, in the HR department, with the password
  DEMO_PASSWORD. The login page shows it to every visitor with a "Fill in" button, and its
  password cannot be changed, so nobody can lock others out.

The database is SQLite and the search index is a Qdrant folder, both in `/data`, in the
same container. No other server is needed.

## Steps

1. Make an account on huggingface.co, if you have none.

2. Click your profile picture, then "New Space".
   - Space name: for example `enterprise-rag`.
   - License: your choice (for example MIT).
   - SDK: Docker, then the "Blank" template.
   - Hardware: "CPU basic" (needs PRO, see above).
   - Visibility: Public (so others can open it).
   - Click "Create Space".

3. Add the secrets before the first build. In the Space, open "Settings", then
   "Variables and secrets", and click "New secret" three times:
   - `GROQ_API_KEY`: your Groq key.
   - `ADMIN_PASSWORD`: a strong password for your admin login.
   - `DEMO_PASSWORD`: the password visitors will see, for example `Try-the-demo-2026`.

   Both passwords need at least 12 characters, with upper-case letters, lower-case letters
   and digits. A password that does not meet that is skipped, and the startup log says so.

   Secrets stay hidden: visitors to a public Space can read its files, but never its secrets.
   Never put the key in the Dockerfile or the README.

4. Upload the two files. Open the "Files" tab, click "Add file", then "Upload files".
   Drag in `deploy/huggingface/Dockerfile` and `deploy/huggingface/README.md` from your copy
   of this repository (the README replaces the one the Space made), then click
   "Commit changes to main".

5. The build starts by itself. The "Logs" button at the top shows its progress. The first
   build takes about 10 to 20 minutes. When the status turns "Running", the startup log ends
   with lines like these:

       Administrator ready: admin@example.com
       Demo account ready: employee@example.com (HR)
       Uvicorn running on http://0.0.0.0:8000

6. Open the "App" tab, click "Fill in" in the demo box, and sign in. To share it, use the
   Space address, for example `https://huggingface.co/spaces/<your-name>/enterprise-rag`.

## Updating

After pushing changes to `main` on GitHub, open the Space "Settings" and click
"Factory rebuild". The build downloads the latest `main`.

## Changing the defaults

In "Settings", then "Variables and secrets", "New variable" sets a normal value:

- `ADMIN_EMAIL`: another e-mail for the admin login.
- `QUESTIONS_PER_HOUR`: the limit per person (0 means no limit).
- `DEMO_SHOW_LOGIN`: `false` hides the demo box on the login page. Then share the demo
  login yourself.
- `GROQ_MODEL`: another Groq model.

Changing a variable or secret restarts the Space.

## When something goes wrong

- The build fails: open "Logs", then "Build", and look at the last lines.
- "Runtime error" after the build: open "Logs", then "Container". A missing GROQ_API_KEY
  does not stop the start; questions then fail with a message about the key.
- No demo box on the login page: DEMO_PASSWORD is missing or too weak (see step 3).
- "You can ask 20 questions per hour": the limit for that person; wait, or raise
  QUESTIONS_PER_HOUR.
- Answers fail with "rate limit": Groq's free limits for your key are reached. Wait a minute.
