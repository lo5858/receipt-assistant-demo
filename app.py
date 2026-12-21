"""Streamlit UI. Run: streamlit run app.py"""
import os

import altair as alt
import pandas as pd
import streamlit as st

import db
import insights
import nlq
from extractor import CATEGORIES, PROMPTS, extract_receipt

st.set_page_config(page_title="Receipt Assistant", layout="wide")


def hbar(series: pd.Series, value_title: str = "TWD"):
    """Horizontal bar chart so long labels (store names) read left to right."""
    d = series.reset_index()
    d.columns = ["label", "value"]
    chart = alt.Chart(d).mark_bar().encode(
        y=alt.Y("label:N", sort="-x", title=None, axis=alt.Axis(labelLimit=260, labelOverlap=False, labelFontSize=13)),
        x=alt.X("value:Q", title=value_title),
        tooltip=["label", alt.Tooltip("value:Q", format=",.0f")],
    ).properties(height=40 * len(d) + 30)
    st.altair_chart(chart, use_container_width=True)


def month_line(series: pd.Series):
    d = series.reset_index()
    d.columns = ["month", "value"]
    chart = alt.Chart(d).mark_line(point=True).encode(
        x=alt.X("month:N", title=None, axis=alt.Axis(labelAngle=0)),
        y=alt.Y("value:Q", title="TWD"),
        tooltip=["month", alt.Tooltip("value:Q", format=",.0f")],
    )
    st.altair_chart(chart, use_container_width=True)


# On Streamlit Community Cloud the key comes from the app's Secrets settings
for _k in ("GEMINI_API_KEY", "GEMINI_MODEL", "APP_PASSWORD"):
    try:
        if _k in st.secrets and not os.environ.get(_k):
            os.environ[_k] = str(st.secrets[_k])
    except Exception:
        pass

st.title("Multimodal Receipt & Expense Assistant")

# Optional password so strangers cannot spend the API quota
_pw = os.environ.get("APP_PASSWORD")
if _pw and not st.session_state.get("auth"):
    entered = st.text_input("Password", type="password")
    if entered == _pw:
        st.session_state.auth = True
        st.rerun()
    if entered:
        st.error("Wrong password.")
    st.stop()

if not os.environ.get("GEMINI_API_KEY"):
    st.error("GEMINI_API_KEY is not set. Add it in the app's Secrets settings.")
    st.stop()

db.init()
if db.seed_if_empty(categories=CATEGORIES):
    st.toast("Loaded demo records from 71 test receipts.")

st.session_state.setdefault("drafts", {})

# Demo mode: open http://localhost:8501/?demo=<image name in data/images> to preload one receipt
demo = st.query_params.get("demo")
if demo and not st.session_state.get("demo_done"):
    st.session_state.demo_done = True
    p = os.path.join("data", "images", os.path.basename(demo))
    if os.path.exists(p):
        raw = open(p, "rb").read()
        with st.spinner(f"Reading {demo}..."):
            st.session_state.drafts[os.path.basename(demo)] = {
                "data": extract_receipt(raw, "image/jpeg", "tw_einvoice", use_qr=True),
                "bytes": raw}
tab_up, tab_rec, tab_dash, tab_ask = st.tabs(
    ["Upload", "Records", "Dashboard", "Ask (Text-to-SQL)"])

with tab_up:
    st.caption("Tip: hide names, phone numbers and card numbers before uploading.")
    names = list(PROMPTS)
    prompt_name = st.selectbox("Prompt variant", names, index=names.index("tw_einvoice"))
    use_qr = st.checkbox("Scan e-invoice QR code first (exact items, date, total)", value=True)
    files = st.file_uploader("Receipt photos", type=["jpg", "jpeg", "png", "webp"],
                             accept_multiple_files=True)
    if files and st.button("Extract all"):
        bar = st.progress(0.0)
        for n, f in enumerate(files, 1):
            with st.spinner(f"Reading {f.name}..."):
                try:
                    st.session_state.drafts[f.name] = {
                        "data": extract_receipt(f.getvalue(), f.type or "image/jpeg",
                                                prompt_name, use_qr=use_qr),
                        "bytes": f.getvalue()}
                except Exception as e:
                    st.error(f"{f.name}: {e}")
            bar.progress(n / len(files))

    for name, d in list(st.session_state.drafts.items()):
        data = d["data"]
        c1, c2 = st.columns([1, 2])
        c1.image(d["bytes"], caption=name, use_container_width=True)
        with c2:
            st.caption("Source: " + ("QR code + LLM" if data.get("source") == "qr+llm"
                                     else "LLM only (QR not readable)"))
            inv = st.text_input("Invoice no.", data.get("invoice_no", ""), key=f"n_{name}")
            if db.invoice_exists(inv):
                st.warning("This invoice number is already in the database (duplicate?).")
            store = st.text_input("Store", data["store"], key=f"s_{name}")
            dt = st.text_input("Date (YYYY-MM-DD)", data["date"], key=f"d_{name}")
            total = st.number_input("Total", value=float(data["total"]), key=f"t_{name}")
            cat = st.selectbox("Category", CATEGORIES,
                               index=CATEGORIES.index(data["category"]), key=f"c_{name}")
            items = st.data_editor(pd.DataFrame(data["items"],
                                                columns=["name", "quantity", "price"]),
                                   num_rows="dynamic", key=f"i_{name}")
            b1, b2 = st.columns(2)
            if b1.button("Save to database", key=f"b_{name}"):
                db.insert_receipt({"store": store, "date": dt, "total": total,
                                   "currency": data["currency"], "category": cat,
                                   "invoice_no": inv,
                                   "items": items.to_dict("records")}, name)
                del st.session_state.drafts[name]
                st.rerun()
            if b2.button("Discard", key=f"x_{name}"):
                del st.session_state.drafts[name]
                st.rerun()

with tab_rec:
    rec = db.query_df("SELECT * FROM receipts ORDER BY date DESC")
    st.dataframe(rec, use_container_width=True)
    if not rec.empty:
        st.download_button("Download CSV", rec.to_csv(index=False).encode("utf-8-sig"),
                           "receipts.csv", "text/csv")
        c1, c2 = st.columns([1, 4])
        rid = c1.number_input("Delete record id", min_value=1, step=1)
        if c2.button("Delete"):
            db.delete_receipt(int(rid))
            st.rerun()

with tab_dash:
    df = db.query_df("SELECT date, total, category, store FROM receipts")
    if df.empty:
        st.info("No data yet. Save some receipts first.")
    else:
        df["month"] = df["date"].str[:7]
        months = ["All"] + sorted(df["month"].unique(), reverse=True)
        sel = st.selectbox("Month", months, index=1 if len(months) > 1 else 0)
        view = df if sel == "All" else df[df["month"] == sel]
        a, b, c = st.columns(3)
        a.metric("Total spent", f"{view['total'].sum():,.0f}")
        b.metric("Receipts", len(view))
        c.metric("Average per receipt", f"{view['total'].mean():,.0f}")
        st.subheader("Spending by category")
        hbar(view.groupby("category")["total"].sum())
        st.subheader("Top stores")
        hbar(view.groupby("store")["total"].sum().sort_values(ascending=False).head(8))
        st.subheader("Spending by month")
        month_line(df.groupby("month")["total"].sum())
        if sel != "All" and st.button("Generate monthly summary and saving tips"):
            with st.spinner("Writing summary..."):
                try:
                    st.write(insights.monthly_summary(sel))
                except Exception as e:
                    st.error(str(e))

with tab_ask:
    st.caption("Examples: How much did I spend on food this month? / Which store did I spend the most at? / What did I buy at 燦坤? (Chinese questions work too.)")
    q = st.text_input("Ask a question")
    if q and st.button("Run"):
        try:
            sql, res = nlq.ask(q)
            st.code(sql, language="sql")
            st.dataframe(res)
            if res.shape[1] == 2 and pd.api.types.is_numeric_dtype(res.iloc[:, 1]) \
                    and len(res) > 1:
                hbar(res.set_index(res.columns[0]).iloc[:, 0], str(res.columns[1]))
        except Exception as e:
            st.error(str(e))
