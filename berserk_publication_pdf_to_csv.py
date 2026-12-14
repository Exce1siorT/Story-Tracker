"""Convert "Berserk Publication.pdf" into a two column CSV of chapter and publication date.

The source file is a Google Sheets print export, so every table cell is drawn as its own
short text run at an absolute position and the font uses Identity-H encoding, which means
the bytes inside a run are glyph ids rather than characters. Translating those glyph ids
through the document's own ToUnicode CMap gives exact cell text without a third party PDF
library, without OCR, and without guessing at column boundaries from whitespace.
"""

import csv
import datetime
import re
import zlib
from collections import Counter
from operator import itemgetter
from pathlib import Path

PDF_PATH = Path(__file__).with_name("Berserk Publication.pdf")
CSV_PATH = Path(__file__).with_name("Berserk Publication.csv")

# Bands measured from the export: dates are left aligned at x=3 and chapter cells start at
# x=146, but magazine labels are right aligned and land at x=235. Capping the chapter band
# below 200 is what stops those magazine labels from being read as chapter numbers.
DATE_COLUMN_RIGHT_EDGE = 100.0
CHAPTER_COLUMN_LEFT_EDGE = 100.0
CHAPTER_COLUMN_RIGHT_EDGE = 200.0

# The per page header ("Publication Date" / "Chapter") repeats at y=14-15 while the first
# data row of page 1 begins at y=42, so anything above y=30 is table furniture not data.
HEADER_BOTTOM_EDGE = 30.0

# Rows sit 21 units apart and the date and chapter cells of one row share a baseline, so a
# 5 unit tolerance reunites a row's cells without merging it into its neighbours.
ROW_BASELINE_TOLERANCE = 5.0

# The export spells out ordinals ("1st October 1989") but is inconsistent and even contains
# "Janurary", so matching on the first three letters of the month name tolerates both.
MONTH_NUMBERS = {
    "jan": 1,
    "feb": 2,
    "mar": 3,
    "apr": 4,
    "may": 5,
    "jun": 6,
    "jul": 7,
    "aug": 8,
    "sep": 9,
    "oct": 10,
    "nov": 11,
    "dec": 12,
}

DATE_PATTERN = re.compile(
    r"^(?P<day>\d{1,2})(?:st|nd|rd|th)?\s+(?P<month>[A-Za-z]+)\s+(?P<year>\d{4})$"
)

# Every cell is emitted as "1.0 0 0 -1.0 <x> <y> Tm 0 0 Td (<glyph ids>) Tj", where the
# leading matrix is the vertical flip the exporter applies to each page.
TEXT_RUN_PATTERN = re.compile(
    r"-1\.0\s+([\d.]+)\s+([\d.]+)\s+Tm\s+0\s+0\s+Td\s+\(((?:[^()\\]|\\.)*)\)\s+Tj"
)

# Escapes allowed inside a PDF literal string, per the PDF specification.
PDF_STRING_ESCAPES = {
    "n": "\n",
    "r": "\r",
    "t": "\t",
    "b": "\b",
    "f": "\f",
    "(": "(",
    ")": ")",
    "\\": "\\",
}

OBJECT_PATTERN = re.compile(rb"(\d+)\s+0\s+obj\b(.*?)\bendobj", re.S)


def load_pdf_objects(pdf_bytes):
    """Index every indirect object in the file by its object number."""
    return {int(number): body for number, body in OBJECT_PATTERN.findall(pdf_bytes)}


def find_object_matching(objects, pattern):
    """Return the first object body that matches pattern.

    The exporter writes one token per line, so patterns must tolerate newlines between
    names and values rather than assuming spaces.
    """
    for body in objects.values():
        if re.search(pattern, body):
            return body
    raise ValueError(f"no object in the PDF matches {pattern!r}")


def decompress_stream(object_body):
    """Inflate the FlateDecode stream inside an object body."""
    stream_start = object_body.index(b"stream") + len(b"stream")
    payload = object_body[stream_start:].lstrip(b"\r\n")
    payload = payload[: payload.rindex(b"endstream")]
    return zlib.decompress(payload)


def read_page_contents(objects):
    """Return the page content streams in reading order.

    Page order comes from the page tree's /Kids array because object order in the file is
    not guaranteed to match page order; reading it any other way risks swapping pages.
    """
    page_tree = find_object_matching(objects, rb"/Type\s*/Pages\b")
    kids_match = re.search(rb"/Kids\s*\[(.*?)\]", page_tree, re.S)
    if kids_match is None:
        raise ValueError("page tree has no /Kids array")
    contents = []
    for kid_number in re.findall(rb"(\d+)\s+0\s+R", kids_match.group(1)):
        page_body = objects[int(kid_number)]
        content_match = re.search(rb"/Contents\s+(\d+)\s+0\s+R", page_body)
        if content_match is None:
            raise ValueError(f"page object {kid_number.decode()} has no /Contents reference")
        contents.append(decompress_stream(objects[int(content_match.group(1))]))
    return contents


def read_char_map(objects):
    """Return the glyph id to character table from the font's ToUnicode CMap.

    The CMap lives in its own compressed stream, so it has to be located through the font
    object's /ToUnicode reference and inflated before it can be parsed.
    """
    font_body = find_object_matching(objects, rb"/ToUnicode\s+\d+\s+0\s+R")
    cmap_reference = re.search(rb"/ToUnicode\s+(\d+)\s+0\s+R", font_body)
    cmap_text = decompress_stream(objects[int(cmap_reference.group(1))]).decode("latin-1")
    char_map = {}
    for block in re.findall(r"beginbfchar(.*?)endbfchar", cmap_text, re.S):
        for source, target in re.findall(r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block):
            char_map[int(source, 16)] = chr(int(target, 16))
    for block in re.findall(r"beginbfrange(.*?)endbfrange", cmap_text, re.S):
        for first, last, target in re.findall(
            r"<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>", block
        ):
            first_code = int(first, 16)
            target_code = int(target, 16)
            for offset in range(int(last, 16) - first_code + 1):
                char_map[first_code + offset] = chr(target_code + offset)
    return char_map


def unescape_pdf_string(raw_text):
    """Resolve the backslash escapes the exporter may have used inside a literal string."""
    characters = []
    index = 0
    while index < len(raw_text):
        character = raw_text[index]
        if character != "\\":
            characters.append(character)
            index += 1
            continue
        index += 1
        escaped = raw_text[index]
        if escaped in PDF_STRING_ESCAPES:
            characters.append(PDF_STRING_ESCAPES[escaped])
            index += 1
        elif escaped.isdigit():
            # Octal escapes are written as up to three digits, so take only what is there.
            digits = escaped
            index += 1
            while index < len(raw_text) and len(digits) < 3 and raw_text[index].isdigit():
                digits += raw_text[index]
                index += 1
            characters.append(chr(int(digits, 8)))
        else:
            # An unknown escape stands for the escaped character itself.
            characters.append(escaped)
            index += 1
    return "".join(characters)


def decode_glyphs(raw_text, char_map):
    """Turn a run's two byte glyph ids into readable text."""
    buffer = unescape_pdf_string(raw_text).encode("latin-1")
    characters = []
    for offset in range(0, len(buffer) - 1, 2):
        glyph_id = int.from_bytes(buffer[offset : offset + 2], "big")
        # The replacement character surfaces unmapped glyphs instead of hiding them behind
        # a plausible looking character, which keeps silent data loss detectable.
        characters.append(char_map.get(glyph_id, "\ufffd"))
    return "".join(characters)


def extract_cells(page_content, char_map, page_number):
    """Collect the date and chapter cells of one page with their positions."""
    cells = []
    for x_text, y_text, raw_text in TEXT_RUN_PATTERN.findall(page_content.decode("latin-1")):
        text = decode_glyphs(raw_text, char_map).strip()
        if not text:
            continue
        x_position = float(x_text)
        y_position = float(y_text)
        if y_position < HEADER_BOTTOM_EDGE:
            continue
        if x_position < DATE_COLUMN_RIGHT_EDGE:
            cells.append({"page": page_number, "y": y_position, "x": x_position, "column": "date", "text": text})
        elif CHAPTER_COLUMN_LEFT_EDGE <= x_position < CHAPTER_COLUMN_RIGHT_EDGE:
            cells.append({"page": page_number, "y": y_position, "x": x_position, "column": "chapter", "text": text})
    return cells


def group_into_rows(cells):
    """Cluster cells into table rows by shared baseline."""
    rows = []
    current_row = None
    for cell in sorted(cells, key=itemgetter("y", "x")):
        if current_row is None or abs(cell["y"] - current_row["baseline"]) > ROW_BASELINE_TOLERANCE:
            current_row = {"page": cell["page"], "baseline": cell["y"], "chapter": [], "date": []}
            rows.append(current_row)
        current_row[cell["column"]].append(cell["text"])
    return rows


def normalise_date(printed_date):
    """Convert a printed date such as "13th September 1996" into ISO form.

    Returns the ISO string plus a problem description, because the source has typos and
    blank cells that must be reported rather than silently dropped.
    """
    if not printed_date:
        return "", ""
    match = DATE_PATTERN.match(printed_date)
    if match is None:
        return "", f"unrecognised date text {printed_date!r}"
    month = MONTH_NUMBERS.get(match.group("month").lower()[:3])
    if month is None:
        return "", f"unknown month name in {printed_date!r}"
    try:
        parsed_date = datetime.date(int(match.group("year")), month, int(match.group("day")))
    except ValueError as error:
        return "", f"invalid calendar date {printed_date!r}: {error}"
    return parsed_date.isoformat(), ""


def build_records(page_contents, char_map):
    """Produce one record per chapter in the order the export prints them."""
    records = []
    for page_number, page_content in enumerate(page_contents, start=1):
        for row in group_into_rows(extract_cells(page_content, char_map, page_number)):
            chapter = " ".join(row["chapter"]).strip()
            printed_date = " ".join(row["date"]).strip()
            if not chapter and not printed_date:
                continue
            publication_date, date_problem = normalise_date(printed_date)
            records.append(
                {
                    "page": page_number,
                    "chapter": chapter,
                    "printed_date": printed_date,
                    "publication_date": publication_date,
                    "date_problem": date_problem,
                }
            )
    return records


def write_csv(records):
    """Write the two column CSV that the story tracker consumes."""
    # utf-8-sig keeps Excel from mangling the file when it is opened directly.
    with CSV_PATH.open("w", encoding="utf-8-sig", newline="") as csv_file:
        writer = csv.writer(csv_file)
        writer.writerow(["chapter", "publication_date"])
        for record in records:
            writer.writerow([record["chapter"], record["publication_date"]])


def describe_top_chapters(records):
    """List chapters that are not plain numbers, so part numbers and prequel tags are visible."""
    unusual = [record["chapter"] for record in records if not record["chapter"].isdigit()]
    return unusual


def report(records, page_count):
    """Print a reconciliation report and return the number of problems found."""
    problems = []
    if page_count != 7:
        problems.append(f"expected 7 pages but the page tree lists {page_count}")

    labels = [record["chapter"] for record in records]
    label_counts = Counter(labels)
    duplicated = sorted(label for label, count in label_counts.items() if count > 1)
    if duplicated:
        problems.append(f"chapter values that appear more than once: {duplicated}")

    numeric_chapters = sorted({int(label) for label in labels if label.isdigit()})
    missing_numbers = sorted(set(range(1, 387)) - set(numeric_chapters))
    if missing_numbers:
        problems.append(f"numeric chapters absent from 1-386: {missing_numbers}")

    broken_glyphs = [record for record in records if "\ufffd" in record["chapter"] + record["printed_date"]]
    if broken_glyphs:
        problems.append(f"rows with undecodable glyphs: {len(broken_glyphs)}")

    undated = [record for record in records if not record["printed_date"]]
    unparsed = [record for record in records if record["date_problem"]]
    for record in unparsed:
        problems.append(f"page {record['page']} chapter {record['chapter']!r}: {record['date_problem']}")

    # Dates must climb, because the sheet lists chapters in release order; a drop means a row
    # was assembled from cells belonging to different rows.
    previous_date = ""
    out_of_order = []
    for record in records:
        if not record["publication_date"]:
            continue
        if previous_date and record["publication_date"] < previous_date:
            out_of_order.append((record["chapter"], previous_date, record["publication_date"]))
        previous_date = record["publication_date"]
    if out_of_order:
        problems.append(f"publication dates that go backwards: {out_of_order[:5]}")

    chapters_without_date = sum(1 for record in records if not record["printed_date"])
    chapters_without_number = [record for record in records if not record["chapter"]]
    dated_records = [record for record in records if record["publication_date"]]

    print(f"pages parsed             : {page_count}")
    print(f"rows written             : {len(records)}")
    print(f"rows with an ISO date    : {len(dated_records)}")
    print(f"rows with a blank date   : {chapters_without_date}")
    print(f"rows with a blank chapter: {len(chapters_without_number)}")
    for record in chapters_without_number:
        print(f"    page {record['page']} dated {record['printed_date']!r}")
    print(f"date range               : {dated_records[0]['publication_date']} .. {dated_records[-1]['publication_date']}")
    print(f"non numeric chapter tags : {describe_top_chapters(records)}")
    print("first five rows          :")
    for record in records[:5]:
        print(f"    {record['chapter']:>6}  {record['publication_date']:<10}  ({record['printed_date']})")
    print("last five rows           :")
    for record in records[-5:]:
        print(f"    {record['chapter']:>6}  {record['publication_date']:<10}  ({record['printed_date']})")

    if problems:
        print(f"\n{len(problems)} problem(s) found:")
        for problem in problems:
            print(f"  - {problem}")
    else:
        print("\nall reconciliation checks passed")
    return len(problems)


def main():
    if not PDF_PATH.exists():
        raise SystemExit(f"source PDF not found: {PDF_PATH}")
    objects = load_pdf_objects(PDF_PATH.read_bytes())
    page_contents = read_page_contents(objects)
    char_map = read_char_map(objects)
    records = build_records(page_contents, char_map)
    write_csv(records)
    print(f"wrote {CSV_PATH}\n")
    problem_count = report(records, len(page_contents))
    if problem_count:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
