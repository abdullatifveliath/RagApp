# Start here: run DocChat on your computer (beginner version)

You do **not** need to install PostgreSQL, Python, or Node.js.
**Docker** downloads and runs all of them for you. You install 1 program, get 1 key, and run
1 command.

## What is Docker, in one paragraph?

Normally, to run this app you'd have to install a database (PostgreSQL with the pgvector
extension), Python, and Node.js, and configure them all. Docker skips that. It
runs each program in its own sealed box (a *container*) that already has everything that
program needs. The file `docker-compose.yml` is the list of boxes this app needs: Docker
reads it and starts all three of them with one command.

---

## Step 1: Install Docker Desktop (about 10 minutes, one time only)

1. Go to <https://www.docker.com/products/docker-desktop/> and download the version for your
   computer (Windows, Mac with Apple chip, Mac with Intel chip, or Linux).
2. Run the installer and accept the defaults.
   - **Windows:** if it asks about **WSL 2**, say yes. Restart your computer if it asks.
3. Open **Docker Desktop** from your Start menu or Applications folder, accept the terms, and
   wait until the bottom-left corner says **"Engine running"** (green). You can skip the
   sign-in.

**Leave Docker Desktop open** whenever you use the app.

## Step 2: Get a Claude API key (about 5 minutes)

1. Go to <https://platform.claude.com> and create an account.
2. Add a small amount of credit under **Billing**. Each question costs a fraction of a cent to
   a few cents.
3. Go to **API Keys → Create Key**, and copy the key. It starts with `sk-ant-`.
   Don't share it or put it in screenshots.

## Step 3: Put the project folder somewhere easy

Unzip `rag-app.zip` into a simple location, for example:

- Windows: `C:\Users\<you>\Documents\rag-app`
- Mac: `/Users/<you>/Documents/rag-app`

## Step 4: Add your API key

1. In the `rag-app` folder, find the file **`.env.example`**.
   (On a Mac, press **Cmd + Shift + .** in Finder to show files starting with a dot.
   In Windows File Explorer, turn on **View → Show → File name extensions** and **Hidden items**.)
2. Make a copy of it and name the copy exactly **`.env`** (nothing before the dot, no `.txt`
   at the end).
3. Open `.env` in Notepad (Windows) or TextEdit (Mac), and replace `sk-ant-...` with your
   real key:
   ```
   ANTHROPIC_API_KEY=sk-ant-api03-your-real-key-here
   ```
4. Save and close.

## Step 5: Open a terminal in the project folder

A *terminal* is a window where you type commands.

- **Windows:** open the `rag-app` folder in File Explorer, click the address bar, type
  `powershell`, and press Enter.
- **Mac:** open the **Terminal** app, type `cd ` (with a space after it), drag the `rag-app`
  folder into the Terminal window, and press Enter.

Check you're in the right place by typing `ls` and pressing Enter. You should see
`docker-compose.yml` in the list.

## Step 6: Start everything

Type this and press Enter:

```
docker compose up --build
```

- **The first time takes 5–15 minutes**, because Docker downloads PostgreSQL,
  Python and Node.js and builds the app. Later starts take seconds.
- Lots of text will scroll by. That's normal: it's the three programs' logs.
- It's ready when the scrolling slows down and you see lines like
  `Uvicorn running on http://0.0.0.0:8000` and `Ready in ...`.

**Keep this terminal window open.** Closing it stops the app.

## Step 7: Use the app

1. Open your browser at **<http://localhost:3000>**. It takes you to the login page.
2. The first time, click **Create an account** and sign up with an email and a password
   (at least 8 characters). Next time, just log in.
3. Drag a PDF into the box on the left.
4. Wait until its badge turns green and says **ready**. A long PDF can take a minute.
5. Type a question at the bottom and press **Send**.

Each account is private: you only see your own documents and chats, and your questions only
search your own documents. Click **Log out** at the bottom left to switch accounts.

## Stopping and starting again

- **Stop:** click the terminal window and press **Ctrl + C**. Wait for it to finish.
- **Start again later:** open Docker Desktop, open a terminal in the folder (Step 5), and run:
  ```
  docker compose up
  ```
  (`--build` is only needed after you change the code.)
- Your uploaded documents and chats are kept between restarts.
- **Wipe everything and start fresh:** `docker compose down -v`

---

## If something goes wrong

| What you see | What to do |
|---|---|
| `docker: command not found` or `'docker' is not recognized` | Docker Desktop isn't installed or isn't open. Open it, wait for "Engine running", then open a **new** terminal window. |
| `Cannot connect to the Docker daemon` / `error during connect` | Docker Desktop isn't running. Open it and wait for the green status. |
| `no configuration file provided: not found` | Your terminal isn't in the `rag-app` folder. Redo Step 5. |
| `port is already allocated` / `address already in use` | Another program uses port 3000, 8000 or 5432. Close it, or restart your computer, and try again. |
| Chat says **"The model request failed"** | The API key in `.env` is wrong or missing, or your account has no credit. Fix `.env`, press Ctrl + C, and run `docker compose up` again. |
| Document stays on **queued** | Look in the terminal for lines starting with `backend-1` to see what's wrong. |
| Document shows **failed: No text could be extracted** | The PDF is a scanned image with no real text. Try a different PDF. |
| Anything else | Copy the last ~30 lines of the terminal and ask for help. |

---

## What's actually running (once it works)

| Box (container) | What it does | You can visit |
|---|---|---|
| `frontend` | The website you see | <http://localhost:3000> |
| `backend` | The API the website talks to. Also reads uploaded PDFs and creates their embeddings, in the background | <http://localhost:8000/docs> (try it out) |
| `postgres` | Database: accounts, documents, chat history, and the searchable chunks (pgvector) | — |

Once it runs, **GUIDE.md** explains how each part works and how to put it on GitHub with
automatic testing (CI/CD). Read it one section at a time, with the app running, so you can
see each piece.
