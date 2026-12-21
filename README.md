# Multimodal Receipt & Expense Assistant

Generative AI course project (羅宏鈞, 1123506). Upload photos of Taiwanese e-invoice receipts; the app decodes the e-invoice QR code, uses Gemini (multimodal LLM) to extract store, date, total, items and category, saves them to SQLite, draws charts, writes a monthly summary and answers questions in Chinese with Text-to-SQL.

## Run on Streamlit Community Cloud
1. share.streamlit.io → Create app → this repo, branch `main`, main file `app.py`.
2. Advanced settings → Python 3.12 → Secrets:
   ```toml
   GEMINI_API_KEY = "your key"
   GEMINI_MODEL = "gemini-3.5-flash-lite"
   APP_PASSWORD = "a password for the demo"
   ```
3. Deploy.

## Run locally
```bash
pip install -r requirements.txt
export GEMINI_API_KEY="your key"   # PowerShell: $env:GEMINI_API_KEY="your key"
streamlit run app.py
```

The database starts with demo records (the model's own results on 71 test receipts) so the dashboard has data. Hide personal information before uploading photos.
