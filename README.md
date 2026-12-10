# Knowledge Assistant: Excel POC

A chat assistant that answers general questions and questions about a company's Excel reports and any file attached to a chat. It runs **entirely on one Windows machine**:
- The language model runs locally in Ollama.
- The data stays in a local PostgreSQL database.
- Nothing is sent to an outside service.

The one exception is the optional **voice input** button. It uses the browser's own speech recognition, which sends the *audio* to the browser maker's online service (Microsoft for Edge, Google for Chrome). It can be switched off for confidential use (see [Voice input](#voice-input)).

This POC is the first slice of a larger platform. Documents, HR data and SharePoint/OneDrive sources come later on the same design.

**Contents:**
- [Requirements](#requirements)
- [Install on a new Windows machine](#install-on-a-new-windows-machine)
- [Running it day to day](#running-it-day-to-day)
- [Updating to a new version](#updating-to-a-new-version)
- [Troubleshooting](#troubleshooting)
- [Using it](#using-it)
- [Can it be used over the network or the internet?](#can-it-be-used-over-the-network-or-the-internet)
- [Configuration](#configuration-backendenv)
- [Tests and evaluation](#tests-and-evaluation)
- [How it works](#how-it-works)
- [POC shortcuts](#poc-shortcuts-to-revisit-before-production)

---

## Requirements

### Hardware

The model, `gpt-oss:20b`, is the one that matters: it needs about **13 GB of memory**, split across the GPU's memory (VRAM) and normal RAM.

| | Minimum | Recommended | Notes |
|---|---|---|---|
| RAM | 16 GB | 32 GB | Windows, PostgreSQL and the app need room beside the model |
| GPU | none | NVIDIA, 8 GB VRAM or more | Developed on an RTX PRO 2000 (8 GB), where answers take about 5–60 s |
| Disk | 30 GB free | 50 GB | Model 14 GB, packages about 1 GB, plus uploaded files |
| CPU | 4 cores | 8+ cores | Matters a lot without a GPU |

**Without a GPU** the app works, but the model runs on the CPU and answers are **several times slower**. This hasn't been measured on a CPU-only machine yet. To measure it, run `backend\evals\bench_latency.py` on that machine; it writes `docs\latency.md`.

**Virtual machines usually have no GPU,** unless one is assigned to the VM.

`check-machine.ps1` tells you what the machine has (see step 1).

### Software

| Software | Version | Download | Used for |
|---|---|---|---|
| Windows | 10, 11 or Server 2019+ | | Developed on Windows 11 |
| Python | **3.12** | https://www.python.org/downloads/windows/ | The server |
| Node.js | 20.19+ or 22.12+ (the LTS is fine) | https://nodejs.org | Building the web app (once per update) |
| PostgreSQL | 16 or newer (developed on 19) | https://www.postgresql.org/download/windows/ | Storing data, file contents and chats |
| Ollama | a recent version (developed on 0.40) | https://ollama.com/download/windows | Running the model locally |
| A browser | Edge or Chrome | | Using the app |

Everything is installed natively on Windows. No Docker is needed.

---

## Install on a new Windows machine

The steps below take about 30–60 minutes, most of it downloads. Run the commands in **PowerShell**.

### 1. Check the machine

Copy the project to the machine first (step 3), or just copy `check-machine.ps1`, then run:

```powershell
powershell -ExecutionPolicy Bypass -File .\check-machine.ps1
```

It changes nothing. It lists RAM, GPU, disk and each piece of software as **OK**, **WARN** or **MISSING**, with what to do. Run it again after step 2 to confirm everything is in place.

### 2. Install the software

1. **Python 3.12:** run the installer and tick **"Add python.exe to PATH"**.
2. **Node.js:** install the LTS with the default options.
3. **PostgreSQL:**
   1. Run the installer with the default components.
   2. **Write down the password** you set for the `postgres` user, and the **port** (default `5432`).
   3. When it finishes, it offers to launch "Stack Builder"; that isn't needed.
4. **Ollama:**
   1. Install it. Ollama then runs in the background (an icon in the system tray) and starts with Windows.
   2. Download the model (about 14 GB):
      ```powershell
      ollama pull gpt-oss:20b
      ```
   3. Set Ollama's settings, so the model stays in memory and two chats can answer at once:
      ```powershell
      setx OLLAMA_KEEP_ALIVE 24h
      setx OLLAMA_NUM_PARALLEL 2
      setx OLLAMA_MAX_LOADED_MODELS 2
      ```
   4. Quit Ollama from the tray icon and start it again from the Start menu, so it reads them.

Close and reopen PowerShell after installing, so the new programs are found.

### 3. Copy the project

Put the project in a folder of its own, for example `C:\knowledge-assistant`. Copy the project **without** these folders and files. They are specific to the machine they were made on, and they get rebuilt in the next steps:
- `backend\.venv`
- `frontend\node_modules`
- `frontend\dist`
- `backend\.env`, which holds passwords
- `data\files`, the uploaded files of the old machine

For example, from the old machine to a shared folder or USB drive:

```powershell
robocopy C:\path\to\project D:\knowledge-assistant /E /XD .venv node_modules dist __pycache__ .pytest_cache .git Deprecated files /XF .env
```

### 4. Run the setup

```powershell
cd C:\knowledge-assistant
powershell -ExecutionPolicy Bypass -File .\setup.ps1
```

One command does the whole setup, and it's safe to run again:

1. **Settings:** creates `backend\.env` with the PostgreSQL port it finds on the machine, and a random password for the app's own database login. If `.env` already exists, it's kept.
2. **Python packages:** creates `backend\.venv` and installs the exact package versions the app was tested with (`requirements.lock.txt`). A `.venv` copied from another machine is detected and re-created.
3. **Database:** asks for the **`postgres` password** from step 2, once. It's used only to create the app's login `ka_app`, its database `knowledge_assistant`, the tests' database `knowledge_assistant_test` and the tables, and it isn't saved anywhere. Nothing else on the PostgreSQL server is touched.
4. **Web app:** installs its packages and builds it (1–3 minutes).

If it can't find the PostgreSQL port, give it: `.\setup.ps1 -DbPort 5432`.

After this, the server keeps the database tables up to date by itself at every start (see [Database changes](#database-changes-migrations)). The setup isn't needed again, even after updates.

### 5. Start it

```powershell
powershell -ExecutionPolicy Bypass -File .\run.ps1 -Open
```

1. The server checks PostgreSQL and Ollama first, and tells you plainly if one is missing.
2. The browser opens **http://127.0.0.1:8000**.

The first answer can take up to a minute while the model loads into memory. The server starts loading it straight away, so it's usually ready by the time you ask.

### 6. Optional: sample data

To try it with sample reports, run this with the server running:

```powershell
cd C:\knowledge-assistant\backend
.\.venv\Scripts\python evals\generate_samples.py   # writes sample Excel/PDF/Word/CSV files to samples\
.\.venv\Scripts\python evals\load_samples.py       # uploads them to the Drive
```

This creates the datasets **Exec Sales Report** (3 daily snapshots, 7–9 Dec) and **Daily Orders** (2 daily increments). See [Using it](#using-it) for questions to ask.

---

## Running it day to day

| | |
|---|---|
| **Start** | `powershell -ExecutionPolicy Bypass -File .\run.ps1`, from the project folder |
| **Open** | http://127.0.0.1:8000, in a browser **on the same machine** |
| **Stop** | Ctrl+C in that PowerShell window. Wait for a chat that is still answering to finish first: an answer in progress is lost when the server stops |
| **API docs** | http://127.0.0.1:8000/docs |

- **What keeps running:** PostgreSQL and Ollama start with Windows by themselves. Only the app server needs starting, and it runs while its PowerShell window is open.
- **What survives a restart:** chats, Drive files and settings are saved, so nothing is lost when the server restarts.
- **`run.ps1` options:**
  - `-Open` opens the browser.
  - `-Build` forces a web app rebuild, and `-SkipBuild` uses the existing build.
  - `-Port 8080` uses another port.
- **For development,** `.\dev.ps1` runs the server plus a hot-reloading web app on http://127.0.0.1:5173. Add `-Reload` to also reload the server on code changes.

## Updating to a new version

1. Stop the server.
2. Copy the new project files over the old ones, using the same exclusions as in [step 3](#3-copy-the-project). Your `.env` and `data\files` stay as they are.
3. In `backend`, install any new packages:
   ```powershell
   .\.venv\Scripts\pip install -r requirements.lock.txt
   ```
4. Start with `run.ps1`. It rebuilds the web app when its files have changed. The server applies any database changes the new version needs before it starts serving, and keeps all data.

## Troubleshooting

| Problem | What to do |
|---|---|
| "running scripts is disabled on this system" | Start scripts with `powershell -ExecutionPolicy Bypass -File .\run.ps1` |
| `run.ps1`: PostgreSQL is not reachable | Start the PostgreSQL service (Windows **Services**, `postgresql-x64-…`), and check `DB_PORT` in `backend\.env` |
| The server stops at start with "The database schema couldn't be updated" | Its window shows the reason above that line. Usually PostgreSQL isn't running, or `DB_PASSWORD` in `backend\.env` is wrong. Nothing is half-applied: each update is all or nothing |
| `setup.ps1`: the password for 'postgres' isn't right | Enter the `postgres` password set when installing PostgreSQL, and run `setup.ps1` again |
| `setup.ps1`: couldn't find the port PostgreSQL listens on | Start the PostgreSQL service, or run `.\setup.ps1 -DbPort 5432` with your port |
| `run.ps1`: Ollama is not reachable, or answers say "The local AI model isn't running" | Start Ollama from the Start menu. Check with `ollama list` that `gpt-oss:20b` is there |
| `run.ps1`: port 8000 is already in use | Another program, or a server that is still running, uses it. Stop it, or use `-Port 8080` |
| `npm` not found / the build fails | Install Node.js (see the versions above), then reopen PowerShell |
| Answers are very slow | Usually there's no GPU, or it's too small, so the model runs on the CPU. Check with `check-machine.ps1` and `ollama ps` (the PROCESSOR column shows the CPU/GPU split) |
| Switching model takes 15–25 s | Normal on a GPU that holds one model at a time |

The server's own messages appear in its PowerShell window. They say more than the app shows to users.

---

## Using it

1. **Drive** (in the sidebar), for permanent data:
   1. Click **New dataset** and give it a name and a short description. The assistant reads the description.
   2. Open the dataset and click **Upload**, or drop `.xlsx` files on the page.
   3. The snapshot date comes from the file name (`report_2026-12-09.xlsx`, `09-12-2026`, `20261209`). Otherwise it's today, or you can set it in the upload dialog.
   4. Each file shows **Ready**, **Partial** (with warnings) or **Failed**.
   5. Click a file name (or the eye button) to open it in the side panel: each sheet as the assistant sees it, with **Download** for the original.
2. **Chat:** ask anything, or click one of the suggestions. Data questions use the Drive; other questions are answered directly.
   - **Attach files:** **+** (or drag and drop, or paste) attaches files to your next message, in **this chat only**. They never appear in the Drive.
   - **Preview files:** click any file (on a message, in the input box, or in the Drive) to preview it in a side panel.
     - PDFs open in the browser's viewer; sheets and CSVs show as tables; Word and text files show as their text; images as images.
     - **Download** saves the original, and Esc closes the panel.
     - Only PDF, text and images are shown inside the app. Every other type is downloaded, so an uploaded HTML or SVG file can never run in the app.
   - **Model and settings:** the model pill lists the models installed in Ollama, and the selected model's setting:
     - **reasoning effort** (low / medium / high) for gpt-oss
     - **thinking** (on / off) for other models that can think

     The list comes from Ollama each time, so a model you `ollama pull` shows up by itself. Models that can't use tools are greyed out, because they can't read your data. Ollama's cloud models are never listed.
   - **Each chat keeps its model and setting,** so a reopened chat continues as it was. New chats start with your last pick. Switching model takes 15–25 s on an 8 GB GPU.
   - **Microphone:** puts what you say into the input box for you to check before sending (see [Voice input](#voice-input)).
   - **Answers:** each answer lists its **Sources** (dataset and file names), and the model and setting that wrote it. Answers stream in as they're written. Reloading the page doesn't lose one, and **Stop** keeps what was written so far.
   - **Saved chats:** chats are listed in the sidebar by date; delete one from its **…** menu. The moon/sun button switches dark and light mode.

Example questions on the sample data:
- What's the total revenue in the latest Exec Sales Report?
- How did EMEA revenue change from 7 Dec to 9 Dec? → *And what about LATAM?*
- Show revenue by region for every snapshot, as a table.
- Which pipeline deals moved stage between 8 Dec and 9 Dec?
- What's the forecast for APAC? *(The column only exists in the 9 Dec file, and the assistant says so.)*
- *(with `samples\acme_msa_summary.pdf` attached)* Summarise this file.

### Excel files: what the parser handles

- **Handled:**
  - one table per sheet
  - title rows and blank rows above the header (the header row is detected)
  - merged cells
  - hidden and empty sheets (skipped, with a warning)
  - duplicate or blank column names
  - currency and percent formats
  - formulas (the values Excel last calculated)
  - columns that change between snapshots
- **Not handled yet:**
  - several tables side by side in one sheet
  - headers that span several rows
  - pivot tables
  - scanned PDFs (there's no OCR)
  - total rows, which are kept as ordinary rows

---

## Can it be used over the network or the internet?

**Not yet, on purpose.** The server listens only on `127.0.0.1`, so only a browser on the same machine can open it. It can be served to other people, over the company network or the internet, but that needs more work first:

1. **A login.** The app has no accounts yet. Anyone who could open it would see all the Drive data and every chat. Each user needs to sign in, and needs to see only their own chats. This could use app accounts, or the company's Microsoft sign-in.
2. **HTTPS through a web server.** A web server such as Caddy, nginx or IIS sits in front of the app and handles encryption (HTTPS). It needs a certificate. The microphone also works only over HTTPS. The app server itself stays on `127.0.0.1`, behind the web server.
3. **A way in:**
   - **Company network or VPN only:** the simpler and safer option.
   - **Public internet:** needs a domain name, ports 80/443 opened on the VM, and approval from IT/security, since the app holds company data.
4. **Capacity:** one GPU answers about two chats at a time; more users wait their turn.

What stays the same: the model and the data still stay on that machine. Only the questions and answers travel between the machine and the users' browsers, encrypted.

---

## Configuration (`backend/.env`)

| Setting | Default | Meaning |
|---|---|---|
| `DB_HOST` / `DB_PORT` / `DB_NAME` / `DB_USER` / `DB_PASSWORD` | `127.0.0.1` / `5433` / `knowledge_assistant` / `ka_app` | The app's own database and login |
| `PG_ADMIN_USER` | `postgres` | The PostgreSQL admin login `setup.ps1` uses, once per machine. It asks for the password; don't store it here |
| `OLLAMA_BASE_URL` / `OLLAMA_MODEL` | `http://127.0.0.1:11434` / `gpt-oss:20b` | Local model; `OLLAMA_MODEL` is the default for new chats |
| `OLLAMA_NUM_CTX` | `16384` | Model context window |
| `OLLAMA_KEEP_ALIVE` | `24h` | How long the model stays in memory after a request |
| `OLLAMA_REASONING` | `medium` | Default gpt-oss reasoning effort (each chat can pick its own). `low` was ~25% faster but less accurate (12/13 in the eval) |
| `OLLAMA_THINK_OTHER` | *(empty = on)* | Default thinking for other models that can think: `on` or `off` (each chat can pick its own) |
| `OLLAMA_WARMUP` | `true` | Load the default model when the server starts, so the first message doesn't wait |
| `AGENT_MAX_TOOL_ROUNDS` | `8` | Tool calls per answer before the agent must answer |
| `DATA_DIR` | `data/files` | Uploaded originals (random file names) |
| `MAX_UPLOAD_MB` | `25` | Upload size limit |
| `SERVE_FRONTEND` / `FRONTEND_DIST` | `true` / `frontend/dist` | Whether the server also serves the web app (`run.ps1` mode) |

**Frontend** (`frontend/.env`, read when the web app is built; see `frontend/.env.example`): `VITE_ENABLE_VOICE=false` hides the microphone button. Rebuild afterwards with `.\run.ps1 -Build`.

## Voice input

- The microphone button uses the browser's built-in speech recognition (Web Speech API), in English.
- What you say appears in the input box as you speak. Nothing is sent until you press **Send**. Click the button again, press **Esc**, or stop talking for a few seconds to stop listening.
- **Privacy:** the browser sends the audio to its maker's online speech service (Microsoft for Edge, Google for Chrome) to turn it into text. That's the only thing that leaves the machine; typed text, files and answers don't. The first use shows a notice saying so.
- **Requirements:** an internet connection and microphone permission.
- **When it's hidden:** in browsers without speech recognition (Firefox), and when `VITE_ENABLE_VOICE=false`. To switch it off, create `frontend\.env` with that line and run `.\run.ps1 -Build`.

## Database changes (migrations)

The tables are managed with **Alembic**. Each change to them is a numbered script in `backend\migrations\versions` (`0001_initial_schema.py`, then `0002_...`), and the database records which ones it has had (table `alembic_version`).

- **Every server start** applies the scripts the database hasn't had yet, before it serves requests (`app\migrate.py`). A database lock makes two starts at the same time safe, and each script runs in one transaction, so it's applied completely or not at all.
- **Chat history tables** belong to LangGraph, which keeps them up to date itself at the same moment.
- **Useful commands,** from `backend`:
  ```powershell
  .\.venv\Scripts\alembic current     # the version the database is at
  .\.venv\Scripts\alembic history     # all migrations
  ```
- **To change the schema** (for developers):
  1. Create the next script, and write the SQL in its `upgrade()`:
     ```powershell
     .\.venv\Scripts\alembic revision -m "add note to files" --rev-id 0002
     ```
     The app uses plain SQL instead of ORM models, so scripts are written by hand, for example `op.execute("ALTER TABLE files ADD COLUMN note TEXT")`.
  2. Restart the server, or run `.\.venv\Scripts\alembic upgrade head`.
  3. Never edit a script that has already run on another machine; add a new one instead.

## Tests and evaluation

```powershell
cd backend
.\.venv\Scripts\python -m pytest tests                                         # 132 tests, no model needed
.\.venv\Scripts\python evals\eval_agent.py                                   # Drive questions → docs/eval-results.md
.\.venv\Scripts\python evals\eval_agent.py --attachments --skip-drive        # chat-file questions
.\.venv\Scripts\python evals\demo_run.py --phase a   # 10 demo questions; restart the server, then:
.\.venv\Scripts\python evals\demo_run.py --phase b   # → docs/demo-results.md
```

- **What they need:** the eval and demo scripts need the server running and the sample data loaded.
- **Isolation:** the tests never touch the app's data. They use their own database, `knowledge_assistant_test` (created by `setup.ps1`), and a temporary folder for uploaded files. They create their own data and remove it afterwards.
- **What they don't isolate:** the eval and demo scripts talk to the running server, so their chats go into the real app. `eval_agent.py` deletes the chats it creates; `demo_run.py` keeps its 3 demo chats, so they can be opened afterwards.

## How it works

```
Browser (React + MUI)
   │  /api/...
   ▼
FastAPI  ── ingestion: file → parser (by type) → sheets & rows (JSONB) / text → PostgreSQL
   │
   └─ LangGraph agent (Ollama, local model gpt-oss:20b)
        tools: list_snapshots · describe_dataset · query_data
               list_chat_files · read_chat_file · query_chat_data
        query_data runs read-only SQL in a locked, in-memory DuckDB loaded
        with only that dataset's rows (no file or network access, 10 s limit)
        chat state: LangGraph PostgresSaver (full history, resumable)
        answers: one background run per chat, streamed to the browser as Server-Sent Events
```

- **Drive:** a dataset groups many dated Excel files (snapshots). The assistant decides per question which snapshots to use: the latest, a given date, or a comparison across days. Files can differ from day to day (new or renamed columns, extra or empty sheets).
- **Answers come from the data:** the model doesn't do arithmetic itself. It queries the stored rows with SQL and answers from the results.
- **Chat files:** the content of an attached file goes to the model with the message it was attached to, and later questions re-read the file when needed.

### Project layout

```
setup.ps1               one-time setup of a new machine (settings, packages, database, web app)
run.ps1, dev.ps1        start scripts
check-machine.ps1       read-only check of a machine's hardware and software
backend/app/            FastAPI app
  api/                  routes: health, datasets, files, conversations
  ingestion/            pipeline + parsers (excel, csv, pdf, docx, text)
  agent/                LangGraph graph, tools, prompts, models, DuckDB sandbox
backend/migrations/     Alembic database migrations (applied at server start)
backend/scripts/        init_db: the app's one-time database setup (run by setup.ps1)
backend/evals/          test and demo tools, not part of the app: eval_agent, demo_run, bench_latency,
                        generate_samples and load_samples (sample data)
backend/tests/          pytest suite
frontend/src/           React app: pages/ (Chat, Drive), components/, api/ (RTK Query)
docs/                   plans, and the eval, demo and latency results (local only, not in git)
samples/                generated sample files + answer_key.json
data/files/             uploaded originals
```

## POC shortcuts (to revisit before production)

- **No login:** anyone who can reach the server can use it, and every chat is visible to them. The server listens only on `127.0.0.1`, so only the same computer can (see [Can it be used over the network or the internet?](#can-it-be-used-over-the-network-or-the-internet)).
- **Model-written SQL:** the model writes its own read-only SQL. It runs in an isolated in-memory DuckDB that holds only the selected dataset's rows. The full plan replaces this with typed query tools.
- **No encryption:** uploaded files are stored unencrypted under `data/files`.
- **Voice input uses an online service:** see [Voice input](#voice-input). A local speech model (such as Whisper) would keep audio on the machine too.
- **Running answers live in server memory:** a server restart during an answer loses that answer (the question stays saved).
- **The server runs in a PowerShell window:** it doesn't start with Windows by itself yet.
