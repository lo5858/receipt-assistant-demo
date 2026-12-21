"""Natural language (Chinese/English) -> SQL with self-correction."""
import re
from datetime import date

from google.genai import types

import db
from extractor import MODEL, get_client

PROMPT = """You write SQLite queries for an expense database.
{schema}
Today is {today}. Dates are stored as YYYY-MM-DD; use strftime for months/years.
Rules: use strftime('%Y-%m', date) for months; "this month" means the month of today;
category values are English words (Food, Transport, ...); store names are usually Chinese; amounts are in the total column.
Store names may include a branch or English name, so match them with LIKE '%name%', never =.
What was bought is in the items table (join items.receipt_id = receipts.id); some receipts have no items.
Return ONLY one SELECT statement, no explanation, no markdown.
Question: {q}"""


def _clean(text: str) -> str:
    text = re.sub(r"```(?:sql)?", "", text).strip().rstrip(";").strip()
    return text


def _generate(prompt: str) -> str:
    resp = get_client().models.generate_content(
        model=MODEL, contents=prompt,
        config=types.GenerateContentConfig(temperature=0))
    return _clean(resp.text)


def ask(question: str, max_retries: int = 2):
    """Return (sql, DataFrame). Feeds SQL errors back to the model to self-correct."""
    prompt = PROMPT.format(schema=db.SCHEMA_TEXT, today=date.today(), q=question)
    sql, err = "", None
    for _ in range(max_retries + 1):
        sql = _generate(prompt if err is None else
                        f"{prompt}\nPrevious SQL:\n{sql}\nError: {err}\nFix the SQL.")
        if not sql.lower().startswith("select") or ";" in sql:
            err = "Must be a single SELECT statement."
            continue
        try:
            return sql, db.query_df(sql, readonly=True)
        except Exception as e:
            err = str(e)
    raise RuntimeError(f"Could not produce a valid query. Last error: {err}")
