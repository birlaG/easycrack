# EasyCrack

Students solve previous year papers one question at a time. After answering, **Open full note**
opens one full handwritten-style note: why the answer is right, every option explained, detailed
sections with tables and diagrams, "asked in" links to other uploaded papers, traps, practice
questions and quick revision. It is written once and is the same for every student.

## Try it on your computer
    python -m venv venv && source venv/bin/activate      # Windows: venv\Scripts\activate
    pip install -r requirements.txt
    python manage.py migrate
    python manage.py createsuperuser
    python manage.py load_bihar_adae    # Bihar ADAE Agri. Engg. paper, 100 questions for all students
    python manage.py seed_demo          # optional small sample
    python manage.py runserver

Student site: http://127.0.0.1:8000  ·  Admin: http://127.0.0.1:8000/admin/

For real uploads copy `.env.example` to `.env`, add at least one AI key (below), set
`DJANGO_DEBUG=1` locally and remove the `REDIS_URL` line if you have no Redis.
Without Redis the admin page waits until processing finishes.

## Run on GitHub Codespaces
1. In GitHub: Settings > Codespaces > **New secret** `GEMINI_API_KEY`, allowed for this repository.
2. On the repository page: **Code > Codespaces > Create codespace on main**. Setup runs by itself.
3. In its terminal:

       python manage.py createsuperuser
       python manage.py check_ai
       python manage.py runserver

4. Open port 8000 from the **Ports** tab (add `/admin/` for the admin). Keep the port private.

## Selling exams (Razorpay)
- Each exam has its own **Price** and **Free questions** (default 5), set in Admin > Exams.
  Price 0 means the whole exam is free.
- A student answers that many questions free, then pays **once** for that exam. No renewal.
- A paper shared with a free exam, or with an exam the student bought, is open to them.
- Mock tests need the whole exam unlocked.
- Put `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET` in `.env` (start with `rzp_test_` keys). Without
  them everything is free.
- On the live server add a webhook in the Razorpay dashboard: `https://your-domain/razorpay/webhook/`,
  event `order.paid`, and put its secret in `RAZORPAY_WEBHOOK_SECRET`.
- Payments are listed in Admin > Orders. After a refund tick **Revoked** there.
- Razorpay asks for terms, privacy, refund and contact pages before going live; they are not included.

## Login and profile
- Students log in with a **mobile number and OTP**; the first login creates the account. They have a
  Profile page (name, email, target exam, purchases) and a Plans page.
- Real SMS needs an MSG91 account with a DLT-approved OTP template: set `MSG91_AUTH_KEY` and
  `MSG91_TEMPLATE_ID`. In development without them the OTP is shown on screen; with
  `DJANGO_DEBUG=0` login is refused instead.
- Without Razorpay keys, Codespaces uses **test payments** (no money). `TEST_PAYMENTS=0` turns
  them off. They never work with `DJANGO_DEBUG=0`.
- Admins keep username and password at `/admin/`.

## One device per account
Logging in on a second device signs out the first. Staff accounts are exempt. It limits password
sharing but does not stop people taking turns.

## Practice and phones
Timed mock tests (optional negative marking), saved questions, a progress page, and swipe between
questions. On a phone use the browser's **Add to Home screen** to install it (needs HTTPS).

## Syllabus, topics and revision
- Admin > Exams: upload or paste the **syllabus** and save. AI makes the topic list and puts every
  question under its topics. Fix names in Admin > Topics, and a question's topics in Admin > Questions.
- Uploading again only adds topics; delete old ones yourself. New papers are tagged by themselves.
- Students get topic-wise practice and a weightage table (open to all), and with the paid exam a
  weak/strong tracker and a revision queue (wrong answers return after 1, 3, 7 and 15 days).
- The Bihar demo has a sample topic list made from the paper, **not** the official syllabus. Delete
  those topics before uploading the real one.

## AI models
Add any of these keys to `.env`. Each request goes to the first model in this order that has a key;
if it fails or hits its limit, the next one is tried.

| Order | Model | Key in `.env` | Cost |
|---|---|---|---|
| 1 | Claude Fable 5.2, then Opus 5.6 | `ANTHROPIC_API_KEY` | paid |
| 2 | Claude through Puter | `PUTER_AUTH_TOKEN` (puter.com dashboard) | monthly free allowance |
| 3 | Gemini 4 Hydrogen, 3.8 Flash, 3.5 Flash-Lite | `GEMINI_API_KEY` (Google AI Studio) | free tier |
| 4 | gpt-oss 120B | `GROQ_API_KEY` | free tier |
| 5 | Any free model | `OPENROUTER_API_KEY` | free tier |
| 6 | Your own (Ollama) | `LOCAL_AI_URL` and `LOCAL_AI_MODEL` | your server |

After adding keys run `python manage.py check_ai`; it shows which models work.

- Admin shows which model wrote each note and addition. Filter Questions by it, check the free-model
  ones carefully, and **Regenerate** them later with a better model if you want.
- Only Claude's confident doubt answers join the shared note by themselves; others wait in
  **Additions** for your approval (`AI_TRUSTED` changes this).
- Puter, Groq and local models read text only here, so scanned pages and photos go to the others.
- Free limits can run out in the middle of a paper. Later, filter Questions by AI status `failed`
  and regenerate.
- Free tiers may use what you send to improve their products (Google's does). Send nothing private.
- To change the order or models, set `AI_CHAIN` (see `.env.example`).

## The Bihar ADAE demo
100 English questions. The booklet has **no answer key**: the answers were worked out by an AI and
must be checked. Shaky ones show a "Please verify" line to students. Full sample notes: questions
7, 8, 62, 82 and 83. To make the other notes, set your API key, then in Admin > Questions select them
and **Regenerate explanation** (try 3 to 5 first). The year is stored as 2023 (from the paper code);
change it in Admin if the exam was held in another year. When you have the official key, paste it into
the paper's answer key and check each changed question in Admin.

## Admin steps
1. **Exams**: add the exam. On the same page move existing papers and study material into it, or
   choose **Also add all papers of** another exam. A paper can be in many exams; its questions, notes
   and students' progress are shared, so nothing is generated again. Removing or deleting never
   deletes the paper. In **Papers** you can also tick papers and **Add to** / **Remove from** an exam.
2. **Materials**: upload notes, books, notebook photos, syllabus or paste articles. Wait for `done`.
3. **Papers**: upload the old paper and paste the official answer key.
4. **Questions**: read the red "Check" column, open **Read** to check the note, then **Publish**.
   Nothing reaches students before this.
5. **Additions**: doubts that brought new material. Confident answers are added at once
   (`NOTE_AUTO_ADD=0` makes you approve each one). Hide or approve them here.
6. Added new material later? In **Materials**, select it and run **Add new points to existing
   notes**. The old note stays; only new points are appended. (**Regenerate** rewrites a note.)
   A new paper needs nothing: "asked in" labels appear on old notes by themselves.

## Good to know
- Claude Fable 5.2 costs $8 / $40 per million input / output tokens, very roughly $0.40-0.70 per
  question note (an estimate, not measured). Leave `ANTHROPIC_API_KEY` empty to use only free models.
- Notes are written once, in the paper's language (empty = its first exam's language).
- Upgrading from the first version: delete `db.sqlite3` and run `migrate` again.
- The AI is not trained on your files. It searches them for each question, so new uploads are used
  as soon as they are processed (for new or regenerated explanations).
- Explanations are made once per question and reused, so student views cost nothing extra.
  Doubts cost per use; `DOUBTS_PER_DAY` limits them.
- "Asked in" links come only from your published papers. They match on concept names, so merge
  duplicates if the same idea appears under two names.
- Search is keyword based (SQLite FTS5). Material in Hindi with legacy fonts may extract wrongly;
  check a sample. Test with one small paper before uploading many.
- Upload only material you have the right to use.

## Server (Ubuntu)
Set `DJANGO_DEBUG=0`, a real `DJANGO_SECRET_KEY`, your domain, and Redis. Then:

    python manage.py migrate && python manage.py collectstatic --noinput
    gunicorn config.wsgi -b 127.0.0.1:8000 --workers 3 --timeout 120
    celery -A config worker -l info --concurrency 2

Run both as systemd services behind Nginx with HTTPS:

    client_max_body_size 100M;
    location /static/        { alias /srv/easycrack/staticfiles/; }
    location /media/figures/ { alias /srv/easycrack/media/figures/; }   # not the books or papers
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-Proto $scheme;
    }

Back up `db.sqlite3` (use `sqlite3 db.sqlite3 ".backup copy.db"`) and `media/`.
Add rate limiting on `/login/` in Nginx before opening to the public.
