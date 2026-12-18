# Story-Tracker

Turns `Berserk Publication.pdf` into `Berserk Publication.csv`, a two column table of
chapter and publication date.

## Setup

The PDF conversion script uses the Python standard library. The Streamlit dashboard
uses the dependencies in `requirements.txt`. Set up the virtual environment:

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

## Publication dashboard

```powershell
.\.venv\Scripts\python.exe -m streamlit run app.py
```

Open the local URL printed by Streamlit. The dashboard reads `Berserk Publication.csv`
and visualises annual and monthly release counts, cumulative releases, intervals,
the longest gaps and missing or out-of-order dates. Filter by year, search chapter
records and download a filtered CSV.

Each CSV row represents a publication record, including separately listed chapter
parts. Release counts include only records with a known date. Intervals between
known dates may contain releases with unknown dates. The data quality tab shows
incomplete and out-of-order records across the full source file.

