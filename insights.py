"""Monthly spending summary and saving tips (numbers computed in code, text by LLM)."""
from google.genai import types

import db
from extractor import MODEL, get_client


def month_stats(month: str) -> dict:
    df = db.query_df("SELECT store, total, category, date FROM receipts "
                     "WHERE substr(date,1,7)=?", params=(month,))
    if df.empty:
        return {}
    y, m = map(int, month.split("-"))
    prev = f"{y - 1}-12" if m == 1 else f"{y}-{m - 1:02d}"
    prev_total = db.query_df("SELECT SUM(total) AS t FROM receipts WHERE substr(date,1,7)=?",
                             params=(prev,))["t"].iloc[0]
    return {
        "month": month,
        "total": float(df["total"].sum()),
        "receipts": int(len(df)),
        "average_per_receipt": round(float(df["total"].mean()), 1),
        "by_category": {k: float(v) for k, v in
                        df.groupby("category")["total"].sum().sort_values(ascending=False).items()},
        "top_stores": {k: float(v) for k, v in
                       df.groupby("store")["total"].sum().sort_values(ascending=False).head(3).items()},
        "previous_month_total": None if prev_total is None or prev_total != prev_total
        else float(prev_total),
    }


def monthly_summary(month: str) -> str:
    stats = month_stats(month)
    if not stats:
        return "No data for this month."
    prompt = (
        "You are a personal finance assistant. Using ONLY the numbers below (currency TWD), "
        "write in Traditional Chinese: (1) a summary of at most 3 sentences, then "
        "(2) exactly 3 practical saving suggestions. Never invent numbers or purchases; "
        "do not guess what was bought.\n" + str(stats))
    resp = get_client().models.generate_content(
        model=MODEL, contents=prompt, config=types.GenerateContentConfig(temperature=0.3))
    return resp.text
