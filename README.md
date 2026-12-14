# Story-Tracker

Turns `Berserk Publication.pdf` into `Berserk Publication.csv`, a two column table of
chapter and publication date.

## Setup

The script uses only the Python standard library, so the environment needs no third
party packages, but it is still kept in its own virtual environment:

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

If activation is blocked by the execution policy, run
`Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or skip activation and call
`.\.venv\Scripts\python.exe` directly.

## Usage

```powershell
.\.venv\Scripts\python.exe berserk_publication_pdf_to_csv.py
```

The script writes the CSV, prints a reconciliation report, and exits non-zero if any
check fails, so it can be used as a gate in automation.

