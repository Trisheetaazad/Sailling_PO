# clean_data.py
import regex as re

def split_amount_and_currency(s: str):
    """
    Split '1.75 USD' -> ('1.75', 'USD')
    """
    if not s:
        return '', ''
    s = s.strip()
    m = re.search(r'([0-9\.,]+)\s*([A-Za-z]{2,4})', s)
    if m:
        amt = m.group(1).replace(',', '')
        cur = m.group(2)
        return amt, cur
    # fallback: try to extract numeric
    m2 = re.search(r'([0-9\.,]+)', s)
    if m2:
        return m2.group(1).replace(',', ''), ''
    return s, ''

def normalize_date(s: str):
    if not s:
        return ''
    text = s.strip()
    m = re.search(r'([0-3]?\d[\/-][0-1]?\d[\/-]\d{2,4})', text)
    if m:
        return m.group(1)
    return text

def to_int_safe(s):
    try:
        return int(s)
    except Exception:
        try:
            return int(float(s))
        except Exception:
            return None

def to_number_safe(s):
    if s is None:
        return None
    try:
        return float(str(s).replace(',', '').strip())
    except Exception:
        return None
