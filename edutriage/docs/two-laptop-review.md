# Reviewing on separate laptops

The two reviewers each run EduTriage on their own laptop, from a copy of the researcher's database. They review there and send the researcher one colour-coded Excel file each. The researcher imports both files on the main laptop, compares the two reviews of every question, and records the final decisions.

```text
 Researcher's laptop (main database)                 Each reviewer's laptop (a copy)
 ───────────────────────────────────                 ───────────────────────────────
 1. make a database copy  ────── .dump file ──────▶  2. install EduTriage, restore the copy
                                                      3. review in the workspace
 4. import both files     ◀───── .xlsx file ───────     "Download my reviews"
 5. compare, accept the agreed questions,
    decide the disagreements
```

The reviewers never see each other's reviews, and nothing they do changes the main database until the researcher imports their file. The file is an Excel workbook (.xlsx), not a CSV: a CSV is plain text and cannot hold colours.

## 1. Researcher: before the review starts

1. **Accounts and assignment.** Each reviewer needs their own annotator account, assigned to the review tasks (tasks 5 and 7 have both reviewers). The researcher who decides must use a separate researcher account that reviews nothing: EduTriage refuses a final decision from someone who reviewed the question.
2. **Holds.** Decide which slices are on hold (`review_queue`) before you make the copy. A reviewer can release a slice later on their own laptop with `manage.py review_queue --task 7 --release S4` when you tell them to; the queue order and holds are outside the hashed campaign, so imports still match.
3. **Make the copy.** Run

   ```powershell
   powershell -ExecutionPolicy Bypass -File edutriage\scripts\backup_db.ps1
   ```

   The newest `edutriage\data\backups\EduTriage_<date>.dump` (about 30 MB) is the copy. It holds the whole database, every account included, so send it only to the reviewers (Google Drive, USB stick).
4. **Tell each reviewer** the code version to install (`git rev-parse --short HEAD`), their login email and password. If they do not know the password, they set one on their own laptop (step 2.6); that changes nothing on yours.

## 2. Reviewer: install EduTriage (once)

1. Install **Git**, **Python 3.11 or newer** (3.13 is used), **Node.js 22 or newer**, and **PostgreSQL 18** (the same major version as the researcher; remember the password you give the `postgres` user).
2. Get the code at the version the researcher named:

   ```powershell
   git clone https://github.com/foysalpranto121/EDUTRIAGE--RAG-system.git
   cd EDUTRIAGE--RAG-system
   git checkout <version>
   ```

   The researcher must add you to the GitHub repository first, or send you the code as a zip file.
3. Set up the backend:

   ```powershell
   cd edutriage\backend
   python -m venv .venv
   .venv\Scripts\python -m pip install -r requirements.txt
   copy .env.example .env
   ```

4. Open `edutriage\backend\.env` in Notepad and set three lines; leave the rest as they are:

   ```text
   DJANGO_SECRET_KEY=<any long random text>
   DB_PASSWORD=<your postgres password>
   PG_BIN=C:/Program Files/PostgreSQL/18/bin
   ```

5. Restore the copy the researcher sent:

   ```powershell
   powershell -ExecutionPolicy Bypass -File ..\scripts\restore_db.ps1 -Dump "$HOME\Downloads\EduTriage_<date>.dump"
   ```

6. Only if you do not know your password: `.venv\Scripts\python manage.py changepassword you@example.org`.
7. Start EduTriage: double-click `edutriage\scripts\start_dev.cmd` (the first start installs the app's packages and takes a few minutes). Log in at <http://localhost:5174> with your own account.

## 3. Reviewer: review and send your file

1. Open **My tasks** and start the task. Review as the guidelines say (**G** opens them). In a dataset review, **U** copies the model suggestion, **V** ticks both checks once you have made them, **Enter** saves.
2. Review on your own. Do not discuss questions with the other reviewer: the study needs two independent reviews.
3. Click **Download my reviews** (on the task card, or at the top of the workspace). It saves `EduTriage-task7-reviews-<you>-<date>.xlsx` in your Downloads folder.
4. Send that file to the researcher as it is (email, Google Drive, WhatsApp). Do not edit it: the sheet is read-only, and only the hidden data in it is imported.
5. The file always holds **all** your reviews so far. Send a new one whenever the researcher asks; reviews already imported are skipped.

**Never restore a new database copy before the researcher has imported your newest file.** Restoring replaces the database on your laptop, and with it every review that only lives there. The restore script asks you to type `REPLACE` first.

### The colours in your file

| Colour | Meaning |
| --- | --- |
| Green **Approve** / red **Reject** | your decision |
| Blue S1, purple S2, amber S3, teal S4, grey S5 | the slice you chose |
| Green **Yes** in *Evidence checked* / *Scope checked* | you ticked the check |

Times in the file are in UTC (Bangladesh time is UTC + 6 hours).

## 4. Researcher: import, compare, decide

Log in with your researcher account, open **Research → Annotation tasks → the task**.

1. **Import reviewer file.** Choose a reviewer's .xlsx. EduTriage checks every review against your database first and shows what it would add; **Import N reviews** adds them all, or nothing if any review fails a check. Do the same for the second reviewer's file. A newer file from the same reviewer adds only their new reviews. Each imported file is kept in `edutriage\data\review-imports\task<N>\`.
2. **Comparison (.xlsx)** downloads a workbook to read or keep: the *Summary* sheet counts agreements and disagreements and gives the agreement on each label and Cohen's κ; the *Comparison* sheet has one row per question with each reviewer's labels side by side: green **Agree**, red **Disagree**, and orange cells where the labels differ.
3. In **Dataset-review decisions** (dataset-review tasks):
   - **Accept agreed (N)** records the final decision for every question where both reviews give the same decision and the same labels (each reviewer's own rationale text is not compared; gold answers are compared as the audit compares them). Your rationale is recorded with each one. Look through the **Agree** list first if you want to check any.
   - The **Disagree** list shows each question with the two reviews side by side and the differing labels marked. **Use <reviewer>'s labels** starts your decision from one review; correct it, tick both checks, write your rationale and **Record final researcher decision**. The next question opens by itself.
   - Final decisions cannot be changed. Release building is a separate step (see the [runbook](research-ready-runbook.md)).
4. The far out-of-syllabus check (task 5) imports the same way. It has no researcher decision: a far question enters the release only when both reviewers chose "Out of syllabus". The comparison workbook shows their agreement.

The same export and import also work from the command line:

```powershell
.venv\Scripts\python manage.py export_reviews --task 7 --annotator you@example.org      # on a reviewer's laptop
.venv\Scripts\python manage.py import_reviews --task 7 --file reviews.xlsx --dry-run    # check only
.venv\Scripts\python manage.py import_reviews --task 7 --file reviews.xlsx
```

## When an import is refused

Nothing is added when any review fails; the dialog lists the reason for each.

| Message | Meaning | What to do |
| --- | --- | --- |
| The review file was changed or cut short after export | The file was edited or damaged on the way | Ask the reviewer to download it again and resend it unchanged |
| This is not an Excel workbook (.xlsx) | A different file (a CSV, a PDF, a screenshot) | Ask for the file from **Download my reviews** |
| The file is for task N, not task M | Imported into the wrong task | Open the right task and import there |
| The file comes from a different review campaign | The reviewer's copy holds an older or newer campaign | Send them a fresh database copy before they review again |
| the question differs from the main database's copy | The question changed after the copy was made | As above |
| already reviewed by … with different labels | Your database already holds a different review by this person for that question | Reviews are never overwritten; ask the reviewer which one is right |
| … is not assigned to task N / No active account for … | The account is missing or unassigned on your laptop | Create or assign the account with the same email, then import again |
| the question already has a final decision | You decided it before this review arrived | That review cannot be added any more |

The row hash in the file catches damage and hand edits. It is not a signature, so take files only from your reviewers.
