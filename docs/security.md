# Security

## Authentication

- Login: `POST /auth/login` (OAuth2 password form; the e-mail goes in `username`). Returns a signed JWT (HS256)
  valid for `ACCESS_TOKEN_MINUTES` (default 60). Send it as `Authorization: Bearer <token>`.
- Passwords are hashed with Argon2 (`pwdlib`). Minimum 12 characters, mixing upper case, lower case and digits.
- Unknown e-mails and wrong passwords get the same answer, and a password hash is checked in both cases, so
  responses do not reveal which accounts exist.
- 5 failed logins for one e-mail within 15 minutes lock it for the rest of the window (HTTP 429). The counter
  is in memory: it resets on restart and is per process; use a shared store such as Redis with several servers.
- Deactivated users are rejected on every request, even with a token issued earlier.
- `JWT_SECRET` must be at least 32 characters outside development; the app refuses to start otherwise. In
  development a temporary secret is generated when it is missing (logins end on restart).
- Tokens cannot be revoked before they expire, apart from deactivating the user. Keep the lifetime short.

## Roles

- `admin`: manages users, departments and documents, reads every document, sees statistics and the audit log.
- `employee`: asks questions, reads documents they have access to, manages their own conversations and feedback.

The first administrator is created on the command line (`python -m app.database.create_admin`); the password
is typed in, never passed as an argument.

## Document-level access

Each document has a department and a visibility:

- `company`: every employee.
- `department`: employees of that department.
- `restricted`: nobody except explicit grants.

Explicit grants (`PUT /documents/{id}/access`) add individual users or whole departments to any document.

For every question the allowed document ids are read from PostgreSQL and passed to Qdrant as part of the search
filter, including the keyword and semantic parts of hybrid search. Chunks from other documents are never fetched,
so they cannot reach the prompt, the citations or the answer. The optional `department` filter of `/chat/ask`
narrows this set and can never widen it. Document details, lists and file downloads apply the same rule and
answer 404 (not 403) for documents the user may not read, so their existence is not revealed.

Tested in `tests/test_access_control.py`: the text of another department's document never appears in any LLM
prompt, sources or citations; lists, details and downloads follow the same rules; a user without a department
cannot match grants meant for others.

Known limit: a saved conversation keeps the quotes it showed. If a user's access is later removed, the old
conversation still shows those quotes (new questions do not use the document).

## Uploads

- Administrators only. Allowed types: PDF, DOCX, TXT, checked by extension and by content (PDF header, DOCX zip,
  no binary data in TXT). Size limit `MAX_UPLOAD_MB` (default 20), enforced while reading.
- Files are stored as `<document id><extension>`; the uploaded file name is never used as a path.
- Processing runs in the background; failures are recorded on the document without internal details.

## Documents are untrusted input

Documents may contain text aimed at the AI (prompt injection). Source text is wrapped in `<source>` blocks that
the text cannot close or imitate; the prompts say sources are data; the LLM has no tools and cannot reach files or
permissions; every claim must quote a retrieved source. The evaluation set contains injected instructions to measure
how the model behaves.

## Audit log

Recorded with the acting user and time: logins and failed logins, user creation and changes (a password reset is
logged as "reset", never the password), department creation, document upload, change, access change, re-index and
deletion, and administrators created from the command line. `GET /admin/audit-logs` (administrators only).

## Other measures

- All request bodies are validated with Pydantic (lengths, allowed values, e-mail format, dates).
- Responses carry `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer` and `Cache-Control: no-store`.
- CORS only allows the origins in `CORS_ORIGINS`.
- Secrets (Groq key, JWT secret, database password) come from environment variables; `.env` is git-ignored.

## Web interface

- The access token is kept in the browser's `sessionStorage`, not `localStorage`: it is gone when the tab
  closes. Any 401 answer clears it and returns to the login page.
- React escapes all text it shows, and the app never inserts HTML from the API, so document text,
  quotes and model output cannot run scripts in the page.
- Original files are opened through an authenticated request and shown from a local blob, so the token
  is never put in a URL.
- Admin pages are hidden from employees only for convenience; every permission is enforced by the API.
- When the website is served by the backend (`app.web`), pages carry a Content-Security-Policy that allows
  only the site's own scripts, styles and fonts (plus `blob:` for opened documents), and forbid being shown
  inside another site's frame.

## Permission tests

`tests/test_permission_matrix.py` checks access over the real sample documents. Six kinds of users (an
administrator, an employee of each of the four departments, and one without a department) each ask all 101
evaluation questions through the chat API. The stand-in model quotes every passage it receives and declares
conflicts between all of them, to make any leak visible. The expected access is written out in the test
from `metadata.json`, independently of the application's code, and every document seen in a prompt, a
source, a citation or a conflict must be allowed. The tests also check that:

- each user's document list is exactly what they may read, and the other files answer 404;
- moving an employee to another department changes their access on the next question;
- making a document restricted hides it, a grant to one person shows it to that person only, and revoking
  the grant hides it again;
- deactivating a user stops their existing login token at once.

## Deployment

- The container runs as an unprivileged user, and the files it writes are not readable by other users (umask 027).
- PostgreSQL and Qdrant ports are published on 127.0.0.1 only; the database password comes from `POSTGRES_PASSWORD`.
- In production (`ENVIRONMENT=production`) the app refuses to start without a `JWT_SECRET` of 32+ characters.
- The app serves plain HTTP and must be put behind HTTPS (see `docs/deployment.md`).
- A provider rate limit gives users a clear "try again later" message (HTTP 429) instead of a server error.

## Public demo

The Hugging Face Space (`docs/huggingface.md`) is reachable by anyone, so it adds a few limits:

- The demo login is published on purpose. It is an ordinary employee of the HR department, so
  it sees only what such an employee may see. Its password cannot be changed through the app
  (403), so no visitor can lock the others out.
- Each user can ask `QUESTIONS_PER_HOUR` questions per hour (20 in the Space), which keeps one
  visitor from using up the Groq key. Like the login limit, it is kept in memory.
- The Space shows the app inside a frame on huggingface.co, so `FRAME_ANCESTORS` names that site
  in the Content-Security-Policy. Every other site is still refused. Without the setting, no site
  may frame the app and X-Frame-Options is DENY.
- Secrets (Groq key, admin password) are Space secrets, never in the Space's files. When
  `JWT_SECRET` is not set, a new one is generated at each start.
