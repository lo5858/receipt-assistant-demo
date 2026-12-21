"""Image -> structured JSON using a multimodal Gemini model."""
import json
import os
import time
from io import BytesIO
from typing import List

from google import genai
from google.genai import types
from PIL import Image
from pydantic import BaseModel

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
CATEGORIES = ["Food", "Transport", "Household", "Shopping", "Entertainment", "Medical", "Other"]


class Item(BaseModel):
    name: str
    quantity: float
    price: float


class Receipt(BaseModel):
    store: str
    date: str  # YYYY-MM-DD, empty string if unreadable
    items: List[Item]
    total: float
    currency: str
    category: str
    invoice_no: str  # e.g. FT-89819569, empty string if absent


PROMPTS = {
    # Variant A: minimal instruction (baseline for the prompt comparison)
    "basic": "Extract the receipt information from this image as JSON.",
    # Variant B: detailed instructions with rules and category list
    "detailed": (
        "You are an expert at reading Taiwanese and international receipts and invoices "
        "(paper, thermal, e-invoice, Chinese/English mixed). Extract:\n"
        "- store: store or merchant name as printed\n"
        "- date: purchase date as YYYY-MM-DD (convert ROC years: 民國 + 1911; "
        "use an empty string if unreadable)\n"
        "- items: every line item with name, quantity (default 1) and unit price\n"
        "- total: the final amount paid (not the subtotal before tax/discount)\n"
        "- currency: ISO code, default TWD\n"
        f"- category: exactly one of {CATEGORIES}\n"
        "Rules: never invent values; if a field is unreadable use an empty string or 0. "
        "Use numbers without currency symbols or thousands separators."
    ),
}

# Variant C: detailed prompt + hints specific to Taiwanese e-invoice receipts
PROMPTS["tw_einvoice"] = PROMPTS["detailed"] + (
    "\nExtra hints for Taiwanese 電子發票證明聯: "
    "(1) the amount paid is the number right after 總計; "
    "(2) the line like 'YYYY-MM-DD hh:mm:ss' is the purchase date, already in "
    "Gregorian years; ignore '115年09-10月' (that is the lottery period); "
    "(3) the store is the logo or title at the top of the receipt; ignore text "
    "printed on the blue side strips, 賣方 tax ID numbers and 隨機碼; "
    "(4) invoice_no is the invoice number printed under the period line, like "
    "FT-89819569 (two letters, a dash, eight digits); empty string if absent; "
    "(5) choose the category from the items bought; convenience-store receipts "
    "often hold food or drinks, so do not assume Shopping; fuel stations are Transport."
)

_client = None


def shrink(image_bytes: bytes, max_side: int = 1600):
    """Downscale phone photos (often 5-10 MB) so uploads and replies are fast."""
    img = Image.open(BytesIO(image_bytes))
    img.thumbnail((max_side, max_side))
    buf = BytesIO()
    img.convert("RGB").save(buf, "JPEG", quality=85)
    return buf.getvalue(), "image/jpeg"


def get_client():
    global _client
    if _client is None:
        _client = genai.Client(api_key=os.environ["GEMINI_API_KEY"],
                              http_options=types.HttpOptions(timeout=120000))
    return _client


def extract_receipt(image_bytes: bytes, mime_type: str = "image/jpeg",
                    prompt_name: str = "detailed", model: str = MODEL,
                    retries: int = 3, use_qr: bool = False) -> dict:
    """Return a dict matching the Receipt schema. Retries on rate limits.

    use_qr=True: decode the e-invoice QR first. Exact fields from the QR
    (invoice no, date, total, items) override the LLM, and the decoded item
    names are given to the LLM so it can choose the category from them.
    """
    qr_data = {}
    if use_qr:
        try:
            import qr
            qr_data = qr.decode(image_bytes)
        except Exception:
            qr_data = {}
    image_bytes, mime_type = shrink(image_bytes)
    config = types.GenerateContentConfig(
        response_mime_type="application/json",
        response_schema=Receipt,
        temperature=0,
    )
    prompt = PROMPTS[prompt_name]
    if qr_data.get("items"):
        names = ", ".join(i["name"] for i in qr_data["items"])
        prompt += ("\nThe receipt QR code lists these purchased items: " + names +
                   ". Choose the category from what was bought.")
    contents = [types.Part.from_bytes(data=image_bytes, mime_type=mime_type), prompt]
    last_err = None
    for attempt in range(retries):
        try:
            resp = get_client().models.generate_content(
                model=model, contents=contents, config=config)
            data = Receipt(**json.loads(resp.text)).model_dump()
            if data["category"] not in CATEGORIES:
                data["category"] = "Other"
            if qr_data:
                for k in ("invoice_no", "date", "total"):
                    data[k] = qr_data[k]
                if qr_data["items"]:
                    data["items"] = qr_data["items"]
            data["source"] = "qr+llm" if qr_data else "llm"
            return data
        except Exception as e:  # rate limit, bad JSON, network...
            last_err = e
            msg = str(e)
            # Only retry temporary problems; fail fast on 404/400/bad key
            if not any(c in msg for c in ("429", "500", "503", "504", "DEADLINE", "UNAVAILABLE", "timed out", "timeout")):
                break
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"Extraction failed: {last_err}")
