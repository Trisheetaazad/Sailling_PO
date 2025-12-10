# parse_pdf.py
import math
import pdfplumber
import regex as re
import pandas as pd
from clean_data import split_amount_and_currency, normalize_date, to_int_safe
from map_to_output import OUTPUT_COLUMNS

MONTH_NAME_PATTERN = (
    r'(?:jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|'
    r'jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:t(?:ember)?)?|oct(?:ober)?|'
    r'nov(?:ember)?|dec(?:ember)?)'
)
DAY_PART_PATTERN = r'(?:[0-3]?\d(?:st|nd|rd|th)?)'
YEAR_PART_PATTERN = r'(?:\d{4}|\d{2})'
DATE_SEPARATOR_PATTERN = r'(?:\s*[\/\-\.\s]\s*)'
DATE_CORE_NUMERIC_FIRST = (
    rf'{DAY_PART_PATTERN}{DATE_SEPARATOR_PATTERN}'
    rf'(?:[0-1]?\d|{MONTH_NAME_PATTERN}){DATE_SEPARATOR_PATTERN}'
    rf'{YEAR_PART_PATTERN}'
)
DATE_CORE_TEXT_FIRST = (
    rf'{MONTH_NAME_PATTERN}{DATE_SEPARATOR_PATTERN}'
    rf'{DAY_PART_PATTERN}{DATE_SEPARATOR_PATTERN}'
    rf'{YEAR_PART_PATTERN}'
)
DATE_VALUE_PATTERN = re.compile(
    rf'(?P<date>(?:{DATE_CORE_NUMERIC_FIRST}|{DATE_CORE_TEXT_FIRST})'
    rf'(?:\s+\d{{1,2}}:\d{{2}}:\d{{2}})?)',
    flags=re.IGNORECASE
)

ARTICLE_TEXT_LABEL_PATTERN = re.compile(
    r'(?:article\s*text|article\s*description|style\s*description|style\s*desc)\s*[:\-]?\s*',
    flags=re.IGNORECASE
)


def extract_labeled_date(label, text, window=80):
    match = re.search(rf'{label}\s*[:\-]?\s*', text, flags=re.IGNORECASE)
    if not match:
        return ''
    snippet = text[match.end():match.end() + window]
    m = DATE_VALUE_PATTERN.search(snippet)
    if m:
        return m.group('date').strip()
    return ''


def extract_price_value(label, text, window=80):
    match = re.search(rf'{label}\s*(?:\([^)]*\))?\s*[:\-]?\s*', text, flags=re.IGNORECASE)
    if not match:
        return '', ''
    snippet = text[match.end():match.end() + window]
    snippet_clean = " ".join(snippet.split())
    if not snippet_clean:
        return '', ''
    amount_first = re.search(r'([0-9]+(?:[\.,][0-9]+)?)\s*([A-Za-z]{2,4})', snippet_clean)
    if amount_first:
        return amount_first.group(1).replace(',', ''), amount_first.group(2).upper()
    currency_first = re.search(r'([A-Za-z]{2,4})\s*([0-9]+(?:[\.,][0-9]+)?)', snippet_clean)
    if currency_first:
        return currency_first.group(2).replace(',', ''), currency_first.group(1).upper()
    amt, cur = split_amount_and_currency(snippet_clean)
    if amt or cur:
        return amt, cur.upper() if cur else ''
    number_only = re.search(r'([0-9]+(?:[\.,][0-9]+)?)', snippet_clean)
    if number_only:
        return number_only.group(1).replace(',', ''), ''
    return '', ''

def text_search_first(patterns, text, flags=re.IGNORECASE):
    for p in patterns:
        m = re.search(p, text, flags)
        if m:
            return m
    return None


def normalize_cell_text(value, make_lower=False):
    if value is None:
        return ''
    text = " ".join(str(value).split())
    return text.lower() if make_lower else text


def normalize_header_label(value):
    text = normalize_cell_text(value, make_lower=True)
    if not text:
        return ''
    return re.sub(r'[^a-z0-9]+', ' ', text).strip()


def split_multiline_cell(cell):
    if cell is None:
        return []
    text = str(cell)
    if not text.strip():
        return []
    parts = text.splitlines()
    if not parts:
        return [text.strip()]
    return [part.strip() for part in parts]


def get_value_from_list(values, index):
    if not values:
        return ''
    if index < len(values):
        return values[index].strip()
    return values[-1].strip()


def get_value_for_block(values, block_index):
    if not values:
        return ''
    if block_index < len(values):
        return values[block_index].strip()
    return values[-1].strip()


def parse_int_field(value):
    if value is None or value == '':
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if math.isnan(value):
            return None
        return int(value)
    text = str(value).strip()
    if not text:
        return None
    return to_int_safe(text)


def find_general_information_table(tables):
    for tbl in tables:
        if not tbl:
            continue
        if any(
            cell and 'general information' in normalize_cell_text(cell, make_lower=True)
            for row in tbl for cell in row
        ):
            return tbl
    return None


def extract_vendor_ref_from_table(table):
    if not table:
        return ''
    for row in table:
        for idx, cell in enumerate(row):
            if not cell:
                continue
            text = normalize_cell_text(cell, make_lower=True)
            if text.startswith('vendor ref no'):
                value_idx = idx + 1
                if value_idx < len(row):
                    value = row[value_idx]
                    return normalize_cell_text(value)
                return ''
    return ''


def extract_quality_and_packing_from_table(table):
    if not table:
        return '', '', False, False
    for row in table:
        for idx, cell in enumerate(row):
            if not cell:
                continue
            if 'quality' not in normalize_cell_text(cell, make_lower=True):
                continue
            parts = [str(cell)]
            for follow in row[idx + 1:]:
                if follow:
                    parts.append(str(follow))
            combined = "\n".join(parts)
            split = re.split(r'quality\s*:\s*', combined, flags=re.IGNORECASE, maxsplit=1)
            if len(split) < 2:
                continue
            remainder = split[1].strip()
            remainder_lower = remainder.lower()
            gsm_match = re.search(r'\bgs(?:m|n)\b', remainder_lower)
            packing_text = ''
            packing_found = False
            if gsm_match:
                end_idx = gsm_match.end()
                extend_idx = end_idx
                while extend_idx < len(remainder) and remainder[extend_idx] in ['.', ',', ' ']:
                    if remainder[extend_idx] == '\n':
                        break
                    extend_idx += 1
                quality_text = remainder[:extend_idx].strip()
                packing_section = remainder[extend_idx:].strip()
                if packing_section:
                    packing_text = packing_section
                    packing_found = True
                return quality_text, packing_text, True, packing_found
            else:
                idx_photo = remainder_lower.find('photo:')
                idx_please = remainder_lower.find('please')
                quality_end = len(remainder)
                for pos in [idx_photo, idx_please]:
                    if pos >= 0:
                        quality_end = min(quality_end, pos)
                quality_text = remainder[:quality_end].strip()
                if idx_please >= 0:
                    packing_text = remainder[idx_please:].strip()
                    packing_found = True
                return quality_text, packing_text, True, packing_found
    return '', '', False, False


def extract_article_text_from_tables(tables):
    if not tables:
        return ''
    for table in tables:
        if not table:
            continue
        row_count = len(table)
        for row_idx, row in enumerate(table):
            if not row:
                continue
            for col_idx, cell in enumerate(row):
                if cell is None:
                    continue
                cell_text = normalize_cell_text(cell)
                if not cell_text:
                    continue
                match = ARTICLE_TEXT_LABEL_PATTERN.search(cell_text)
                if not match:
                    continue
                inline_value = cell_text[match.end():].strip()
                if inline_value:
                    return inline_value
                same_row_values = []
                for follower in row[col_idx + 1:]:
                    normalized = normalize_cell_text(follower)
                    if normalized:
                        same_row_values.append(normalized)
                if same_row_values:
                    return " ".join(same_row_values)
                next_row_idx = row_idx + 1
                while next_row_idx < row_count:
                    candidate_row = table[next_row_idx]
                    next_row_idx += 1
                    if not candidate_row:
                        continue
                    next_values = []
                    for value in candidate_row:
                        normalized_value = normalize_cell_text(value)
                        if normalized_value:
                            next_values.append(normalized_value)
                    if next_values:
                        return " ".join(next_values)
    return ''


def extract_basic_fields(full_text, tables):
    # Order no
    order_match = text_search_first([r'Order (?:No|no|No)\s*[:\-\s]\s*(\d{5,20})', r'Order no\.\s*[:\-\s]\s*(\d{5,20})'], full_text)
    order_no = order_match.group(1).strip() if order_match else ''
    # Print Date (allow multiple formats and optional time)
    print_date = extract_labeled_date('Print Date', full_text)
    if not print_date:
        pdm = text_search_first([
            r'Print Date\s*[:\s]\s*([0-3]?\d[\/\-\s][0-1]?\d[\/\-\s]\d{4}(?:\s*\d{1,2}:\d{2}:\d{2})?)',
            r'Print Date\s*[:\s]\s*([0-3]?\d[\/\-\s][0-1]?\d[\/\-\s]\d{4})'
        ], full_text)
        print_date = pdm.group(1).strip() if pdm else ''

    # Shipment date
    shipment_date = extract_labeled_date('Shipment date', full_text)
    if not shipment_date:
        sdm = text_search_first([
            r'Shipment date\s*[:\s]\s*([0-3]?\d[\/\-\s][0-1]?\d[\/\-\s]\d{4})',
            r'Shipment date\s*[:\s]\s*([0-3]?\d[\/\-\s][0-1]?\d[\/\-\s]\d{2,4})'
        ], full_text)
        shipment_date = sdm.group(1).strip() if sdm else ''

    # Style Number
    sn = text_search_first([r'Style (?:Number|number)\s*[:\s]\s*(\w+)',
                            r'Style Number[:\s]\s*([0-9A-Za-z\-]+)'], full_text)
    style_number = sn.group(1).strip() if sn else ''

    # Article Text - table based extraction
    article_text = extract_article_text_from_tables(tables)

    general_table = find_general_information_table(tables)
    vendor_ref = extract_vendor_ref_from_table(general_table)
    quality, packing_instruction, quality_found, packing_found = extract_quality_and_packing_from_table(general_table)

    if not quality_found:
        q = re.search(r'QUALITY\s*[:\s]\s*(.+?)(?:\n[A-Z]|Shipment date|Quantity|Net price|Retail Price)', full_text, flags=re.IGNORECASE|re.DOTALL)
        quality = q.group(1).strip().replace('\n',' ').strip() if q else ''

    if not packing_found and not quality_found:
        pack_match = re.search(r'pack(?:ing)?(?: instructions| instruction|).*?(?:Please be aware.*?pack.*?pcs.*?per|IMPORTANT:|Please make sure.*?cartons|PHOTO:|Vendor Ref no)', full_text, flags=re.IGNORECASE|re.DOTALL)
        if pack_match:
            packing_instruction = pack_match.group(0).strip().replace('\n',' ')
        else:
            pk2 = re.search(r'([^\n]{0,200}pack[^\n]{0,300})', full_text, flags=re.IGNORECASE)
            packing_instruction = pk2.group(1).strip() if pk2 else ''

    # Net price and retail price
    net_amt, net_unit = extract_price_value('Net price', full_text)
    ret_amt, ret_unit = extract_price_value('Retail Price', full_text)

    # Grand total quantity (Quantity : 744 pcs)
    grand = re.search(r'Quantity\s*[:\s]\s*([0-9,]+)\s*pcs', full_text, flags=re.IGNORECASE)
    grand_total = to_int_safe(grand.group(1).replace(',','')) if grand else None

    return {
        "Order No.(PO Number)": order_no,
        "Print Date(PO Issue date)": normalize_date(print_date),
        "Shipment Date": normalize_date(shipment_date),
        "Style Number": style_number,
        "Net price": net_amt,
        "Net price unit": net_unit,
        "Retail Price": ret_amt,
        "Retail Price Unit": ret_unit,
        "Article Text(Style Description)": article_text,
        "Vendor Ref no.": vendor_ref,
        "Quality(Fabric composition)": quality,
        "Packing Instruction": packing_instruction,
        "Quantity(Grand Total Quantity)": grand_total
    }

def find_table_with_headers(tables, headers_to_find):
    # tables: list of table (list of rows)
    for tbl in tables:
        # flatten header row text
        header_row = tbl[0] if tbl else []
        header_join = " ".join([str(x or "").strip() for x in header_row]).lower()
        if all(h.lower() in header_join for h in headers_to_find):
            return tbl
    return None


def table_contains_general_information(table):
    for row in table:
        for cell in row:
            if cell and 'general information' in normalize_cell_text(cell, make_lower=True):
                return True
    return False


def row_has_content(row):
    if not row:
        return False
    for cell in row:
        if cell and str(cell).strip():
            return True
    return False


def row_contains_summary_values(row, header_index_map):
    if not row or not header_index_map:
        return False
    summary_labels = ['article no', 'article no.', 'article number', 'carton ean', 'pcs', 'crt', 'total']
    for label in summary_labels:
        idx = header_index_map.get(normalize_header_label(label))
        if idx is None or idx >= len(row):
            continue
        cell = row[idx]
        if cell and str(cell).strip():
            return True
    return False


def extract_color_lines(row, header_index_map):
    if not row or not header_index_map:
        return []
    color_idx = header_index_map.get('color combination')
    if color_idx is None or color_idx >= len(row):
        return []
    cell = row[color_idx]
    if not cell:
        return []
    text = str(cell).strip()
    if not text:
        return []
    return [normalize_cell_text(part, make_lower=True) for part in text.splitlines() if part.strip()]


def row_looks_like_data(row, header_index_map, anchor_color=None):
    if not row or not header_index_map:
        return False
    color_lines = extract_color_lines(row, header_index_map)
    if not color_lines:
        return False
    if anchor_color and anchor_color not in color_lines:
        return False
    filled = 0
    for label in ['article no', 'article ean', 'carton ean']:
        idx = header_index_map.get(normalize_header_label(label))
        if idx is None or idx >= len(row):
            continue
        cell = row[idx]
        if cell and str(cell).strip():
            filled += 1
    return filled > 0


def merge_value_rows(rows):
    if not rows:
        return []
    max_len = max(len(row) for row in rows)
    merged = [''] * max_len
    for row in rows:
        for idx in range(max_len):
            cell = ''
            if idx < len(row) and row[idx] is not None:
                cell = str(row[idx]).strip()
            if not cell:
                continue
            if merged[idx]:
                merged[idx] = f"{merged[idx]}\n{cell}"
            else:
                merged[idx] = cell
    return merged


def find_general_information_blocks(tables):
    required = {'color combination', 'article no', 'article ean', 'carton ean'}
    blocks = []
    current_block = None

    def finalize_block(block):
        if not block or not block['value_rows']:
            return None
        merged_value_row = merge_value_rows(block['value_rows'])
        blocks.append((block['header_row'], merged_value_row, block['summary_row']))
        return None

    for tbl in tables:
        if not tbl:
            continue
        for row in tbl:
            normalized_row = [normalize_header_label(cell) for cell in row]
            normalized_set = {item for item in normalized_row if item}

            if required.issubset(normalized_set):
                current_block = finalize_block(current_block)
                header_index_map = {}
                for col_idx, label in enumerate(normalized_row):
                    if label and label not in header_index_map:
                        header_index_map[label] = col_idx
                current_block = {
                    'header_row': row,
                    'header_index_map': header_index_map,
                    'value_rows': [],
                    'summary_row': None,
                    'anchor_color': None
                }
                continue

            if not current_block or not row_has_content(row):
                continue

            header_index_map = current_block['header_index_map']
            looks_like_data = row_looks_like_data(row, header_index_map, current_block['anchor_color'])

            if row_contains_summary_values(row, header_index_map) and not looks_like_data:
                current_block['summary_row'] = row
                current_block = finalize_block(current_block)
                continue

            if looks_like_data:
                if not current_block['anchor_color']:
                    color_lines = extract_color_lines(row, header_index_map)
                    current_block['anchor_color'] = color_lines[0] if color_lines else None
                current_block['value_rows'].append(row)
                continue
            # ignore filler rows (blank separators, etc.)

    finalize_block(current_block)
    return blocks


def is_size_header(value):
    text = normalize_cell_text(value)
    if not text:
        return False
    normalized = normalize_header_label(value)
    if normalized in {'pcs', 'crt', 'total'}:
        return False
    return True


def build_records_from_general_information(header_row, value_row, base_fields, summary_row=None):
    normalized_header = [normalize_cell_text(cell) for cell in header_row]
    compare_header = [normalize_header_label(cell) for cell in header_row]
    value_cells = list(value_row)
    if len(value_cells) < len(normalized_header):
        value_cells.extend([''] * (len(normalized_header) - len(value_cells)))
    else:
        value_cells = value_cells[:len(normalized_header)]

    summary_cells = None
    if summary_row:
        summary_cells = list(summary_row)
        if len(summary_cells) < len(normalized_header):
            summary_cells.extend([''] * (len(normalized_header) - len(summary_cells)))
        else:
            summary_cells = summary_cells[:len(normalized_header)]

    header_index_map = {}
    for idx, label in enumerate(compare_header):
        if label and label not in header_index_map:
            header_index_map[label] = idx

    def index_of(*labels):
        for label in labels:
            normalized = normalize_header_label(label)
            if normalized and normalized in header_index_map:
                return header_index_map[normalized]
        return None

    color_idx = index_of('color combination')
    article_idx = index_of('article no', 'article no.', 'article number')
    article_ean_idx = index_of('article ean')
    carton_ean_idx = index_of('carton ean')
    pcs_idx = index_of('pcs')
    crt_idx = index_of('crt')
    total_idx = index_of('total')

    # fallback: if summary labels missing, treat last three columns as pcs/crt/total
    if len(value_cells) >= 3:
        tail_start = len(value_cells) - 3
        if pcs_idx is None:
            pcs_idx = tail_start
        if crt_idx is None:
            crt_idx = tail_start + 1
        if total_idx is None:
            total_idx = tail_start + 2

    column_lists = {
        'color': split_multiline_cell(value_cells[color_idx]) if color_idx is not None else [],
        'article': split_multiline_cell(value_cells[article_idx]) if article_idx is not None else [],
        'article_ean': split_multiline_cell(value_cells[article_ean_idx]) if article_ean_idx is not None else [],
        'carton_ean': split_multiline_cell(value_cells[carton_ean_idx]) if carton_ean_idx is not None else [],
        'pcs': split_multiline_cell(value_cells[pcs_idx]) if pcs_idx is not None else [],
        'crt': split_multiline_cell(value_cells[crt_idx]) if crt_idx is not None else [],
        'total': split_multiline_cell(value_cells[total_idx]) if total_idx is not None else []
    }

    def summary_value_at(idx):
        if summary_cells is None or idx is None or idx >= len(summary_cells):
            return ''
        return normalize_cell_text(summary_cells[idx])

    master_article_no = summary_value_at(article_idx)
    master_carton_ean = summary_value_at(carton_ean_idx)
    summary_total_pcs = to_int_safe(summary_value_at(pcs_idx))
    summary_total_crt = to_int_safe(summary_value_at(crt_idx))
    summary_style_quantity = to_int_safe(summary_value_at(total_idx))

    size_indices = []
    if carton_ean_idx is not None and pcs_idx is not None and carton_ean_idx < pcs_idx:
        for idx in range(carton_ean_idx + 1, pcs_idx):
            label = normalized_header[idx] if idx < len(normalized_header) else ''
            if is_size_header(label):
                size_indices.append(idx)

    size_headers = [normalized_header[idx] for idx in size_indices] if size_indices else []
    size_value_lists = [split_multiline_cell(value_cells[idx]) for idx in size_indices]
    size_count = len(size_headers)

    def collect_measurement_fallbacks():
        if not size_indices:
            return {'pcs': [], 'crt': [], 'total': []}
        last_size_idx = size_indices[-1]
        used_indices = set()

        def gather_for(label_idx):
            if label_idx is None:
                return []
            search_start = last_size_idx + 1
            if search_start >= label_idx:
                return []
            collected = []
            for idx in range(search_start, label_idx):
                if idx in used_indices:
                    continue
                if normalize_header_label(header_row[idx]):
                    continue
                values = split_multiline_cell(value_cells[idx])
                if not values:
                    continue
                collected = values
                used_indices.add(idx)
                break
            return collected

        return {
            'pcs': gather_for(pcs_idx),
            'crt': gather_for(crt_idx),
            'total': gather_for(total_idx)
        }

    measurement_fallback_lists = collect_measurement_fallbacks()

    def strip_summary_tail(list_key, summary_value):
        values = column_lists.get(list_key)
        if not values:
            return summary_value
        if size_count and len(values) == size_count + 1:
            tail = values.pop()
            if summary_value in (None, ''):
                converted = to_int_safe(tail)
                if converted is not None:
                    return converted
                return tail
        return summary_value

    summary_total_pcs = strip_summary_tail('pcs', summary_total_pcs)
    summary_total_crt = strip_summary_tail('crt', summary_total_crt)
    summary_style_quantity = strip_summary_tail('total', summary_style_quantity)

    fallback_size_map = {}
    if size_headers and carton_ean_idx is not None and pcs_idx is not None and carton_ean_idx < pcs_idx:
        label_lookup = {normalize_header_label(label): label for label in size_headers if label}
        label_index_lookup = {label: pos for pos, label in enumerate(size_headers)}
        current_label = None
        upper_bound = min(pcs_idx, len(value_cells))
        for idx in range(carton_ean_idx + 1, upper_bound):
            header_norm = normalize_header_label(header_row[idx]) if idx < len(header_row) else ''
            if header_norm in label_lookup:
                current_label = label_lookup[header_norm]
            if not current_label:
                continue
            values = split_multiline_cell(value_cells[idx])
            if not values:
                continue
            size_pos = label_index_lookup.get(current_label)
            size_list_empty = False
            if size_pos is not None and size_pos < len(size_value_lists):
                size_list_empty = not any(size_value_lists[size_pos])
            if current_label not in fallback_size_map and size_list_empty:
                fallback_size_map[current_label] = values

    row_count_candidates = [len(vals) for vals in column_lists.values() if vals]
    row_count_candidates.extend(len(vals) for vals in size_value_lists if vals)
    if size_count:
        row_count_candidates.append(size_count)
    row_count = max(row_count_candidates) if row_count_candidates else (size_count or 1)
    if size_count and row_count < size_count:
        row_count = size_count

    def resolve_measure_value(measure_name, current_value, row_index, prefer_fallback=False):
        fallback_values = measurement_fallback_lists.get(measure_name) if measurement_fallback_lists else None
        if not fallback_values:
            return current_value
        fallback_raw = get_value_from_list(fallback_values, row_index)
        if not fallback_raw:
            return current_value
        fallback_converted = to_int_safe(fallback_raw)
        fallback_value = fallback_converted if fallback_converted is not None else fallback_raw
        if fallback_value in ('', None):
            return current_value
        if current_value in (None, '') or prefer_fallback:
            return fallback_value
        return current_value

    records = []
    for row_idx in range(row_count):
        size_label = ''
        size_quantity_value = ''
        size_value_used_fallback = False
        if size_count:
            size_pos = row_idx % size_count
            block_index = row_idx // size_count
            size_label = size_headers[size_pos]
            value_candidates = size_value_lists[size_pos] if size_pos < len(size_value_lists) else []
            size_quantity_value = get_value_for_block(value_candidates, block_index)
            if (not size_quantity_value) and size_label and size_label in fallback_size_map:
                fallback_candidates = fallback_size_map[size_label]
                fallback_value = get_value_for_block(fallback_candidates, block_index)
                if fallback_value:
                    size_quantity_value = fallback_value
                    size_value_used_fallback = True

        pcs_value = to_int_safe(get_value_from_list(column_lists['pcs'], row_idx)) if column_lists['pcs'] else None
        crt_value = to_int_safe(get_value_from_list(column_lists['crt'], row_idx)) if column_lists['crt'] else None
        total_value = to_int_safe(get_value_from_list(column_lists['total'], row_idx)) if column_lists['total'] else None
        pcs_value = resolve_measure_value('pcs', pcs_value, row_idx, size_value_used_fallback)
        crt_value = resolve_measure_value('crt', crt_value, row_idx, size_value_used_fallback)
        total_value = resolve_measure_value('total', total_value, row_idx, size_value_used_fallback)
        style_quantity_value = summary_style_quantity
        record_total_pcs = summary_total_pcs
        record_total_crt = summary_total_crt

        record = {
            **base_fields,
            "Color Combination": get_value_from_list(column_lists['color'], row_idx),
            "Article no": get_value_from_list(column_lists['article'], row_idx),
            "Master Article No.": master_article_no,
            "Article EAN": get_value_from_list(column_lists['article_ean'], row_idx),
            "Carton EAN": get_value_from_list(column_lists['carton_ean'], row_idx),
            "Master Carton EAN": master_carton_ean,
            "Size": size_label,
            "Quantity(Size wise Quantity)": to_int_safe(size_quantity_value) if size_quantity_value else None,
            "Pcs(Total size wise quantity)": pcs_value,
            "Total Pcs": record_total_pcs,
            "Crt(Prepack)": crt_value,
            "Total Crt": record_total_crt,
            "Total(Style Quantity)": total_value,
            "Style Quantity": style_quantity_value,
            "Quantity(Grand Total Quantity)": base_fields.get("Quantity(Grand Total Quantity)")
        }
        records.append(record)

    return records

def unstack_multiline_table_row(header, row):
    """
    header: list of header names
    row: list of cells (may contain '\n' with many sub-values)
    This function transforms a single row where certain columns contain N-line values into multiple row-dicts by zipping the lists.
    """
    # create lists per column (split by newline)
    cols = []
    for cell in row:
        if cell is None:
            cols.append([''])
        else:
            # preserve empty strings
            split_vals = [c.strip() for c in str(cell).splitlines() if c.strip()!='']
            if not split_vals:
                cols.append([''])
            else:
                cols.append(split_vals)
    # find max length among columns
    maxlen = max(len(c) for c in cols)
    # expand singletons
    for i,c in enumerate(cols):
        if len(c) == 1 and maxlen>1:
            # repeat singleton to length maxlen (this often applies for Color combination or non-size cols)
            cols[i] = c * maxlen
        elif len(c) < maxlen:
            # pad with empty strings
            cols[i] = c + ['']*(maxlen-len(c))
    # now create list of row dicts
    rows = []
    for i in range(maxlen):
        rowdict = { (header[j] if j < len(header) else f"col{j}"): cols[j][i] for j in range(len(cols)) }
        rows.append(rowdict)
    return rows

def parse_po_pdf(path_to_pdf):
    with pdfplumber.open(path_to_pdf) as pdf:
        all_text = []
        all_tables = []
        for page in pdf.pages:
            txt = page.extract_text() or ""
            all_text.append(txt)
            # extract tables
            try:
                tlist = page.extract_tables()
            except Exception:
                tlist = []
            for t in tlist:
                # ensure each table row is list of strings
                norm_rows = []
                for r in t:
                    norm_rows.append([ (c if c is None else str(c).strip()) for c in r ])
                all_tables.append(norm_rows)

    full_text = "\n".join(all_text)

    # extract basic scalar fields
    base = extract_basic_fields(full_text, all_tables)

    # try to find the 'Color Combination' table (legacy logic retained for reference)
    # headers_to_find = ['Article no', 'Article EAN', 'Carton EAN', 'Color Combination']
    # table = find_table_with_headers(all_tables, headers_to_find)

    records = []
    # if table:
    #     header_row = [c if c is not None else '' for c in table[0]]
    #     for row in table[1:]:
    #         if all((not c or str(c).strip()=='') for c in row):
    #             continue
    #         unstacked = unstack_multiline_table_row(header_row, row)
    #         for r in unstacked:
    #             color = r.get('Color Combination') or r.get('Color') or r.get(header_row[0]) or ''
    #             art_no = r.get('Article no') or r.get('Article no ') or ''
    #             art_ean = r.get('Article EAN') or ''
    #             carton_ean = r.get('Carton EAN') or ''
    #             pcs_col = None; crt_col = None; total_col = None
    #             for k in r.keys():
    #                 kl = k.lower()
    #                 if 'pcs' in kl and pcs_col is None:
    #                     pcs_col = r.get(k)
    #                 if 'crt' in kl and crt_col is None:
    #                     crt_col = r.get(k)
    #                 if 'total' in kl and total_col is None:
    #                     total_col = r.get(k)
    #             size_val = ''
    #             for val in r.values():
    #                 if isinstance(val, str) and re.search(r'\d{2,3}\//\d{2,3}', val):
    #                     size_val = val.strip()
    #                     break
    #             if not size_val:
    #                 for k in header_row:
    #                     if k and re.search(r'\d{2,3}\//\d{2,3}', k):
    #                         size_val = k.strip()
    #                         break
    #             pcs = to_int_safe((pcs_col or '').replace('\n','').strip()) if pcs_col else None
    #             crt = to_int_safe((crt_col or '').replace('\n','').strip()) if crt_col else None
    #             total = to_int_safe((total_col or '').replace('\n','').strip()) if total_col else None
    #             if pcs is None:
    #                 for v in r.values():
    #                     if isinstance(v,str) and v.strip().isdigit() and int(v.strip())<=1000 and int(v.strip())>0 and int(v.strip())<1000:
    #                         candidate = int(v.strip())
    #                         if candidate <= 50:
    #                             pcs = candidate
    #                             break
    #             rec = {
    #                 "Order No.(PO Number)": base.get("Order No.(PO Number)"),
    #                 "Print Date(PO Issue date)": base.get("Print Date(PO Issue date)"),
    #                 "Shipment Date": base.get("Shipment Date"),
    #                 "Style Number": base.get("Style Number"),
    #                 "Net price": base.get("Net price"),
    #                 "Net price unit": base.get("Net price unit"),
    #                 "Retail Price": base.get("Retail Price"),
    #                 "Retail Price Unit": base.get("Retail Price Unit"),
    #                 "Article Text(Style Description)": base.get("Article Text(Style Description)"),
    #                 "Vendor Ref no.": base.get("Vendor Ref no."),
    #                 "Quality(Fabric composition)": base.get("Quality(Fabric composition)"),
    #                 "Packing Instruction": base.get("Packing Instruction"),
    #                 "Color Combination": color,
    #                 "Article no": art_no,
    #                 "Article EAN": art_ean,
    #                 "Carton EAN": carton_ean,
    #                 "Size": size_val,
    #                 "Quantity(Size wise Quantity)": pcs,
    #                 "Pcs(Total size wise quantity)": pcs,
    #                 "Crt(Prepack)": crt,
    #                 "Total(Style Quantity)": total,
    #                 "Quantity(Grand Total Quantity)": base.get("Quantity(Grand Total Quantity)")
    #             }
    #             records.append(rec)

    gi_blocks = find_general_information_blocks(all_tables)
    for header_row, value_row, summary_row in gi_blocks:
        records.extend(build_records_from_general_information(header_row, value_row, base, summary_row))

    # If no table found, create at least one row with base fields
    if not records:
        records.append({
            **{k: v for k,v in base.items()},
            "Color Combination": "",
            "Article no": "",
            "Master Article No.": "",
            "Article EAN": "",
            "Carton EAN": "",
            "Master Carton EAN": "",
            "Size": "",
            "Quantity(Size wise Quantity)": None,
            "Pcs(Total size wise quantity)": None,
            "Total Pcs": None,
            "Crt(Prepack)": None,
            "Total Crt": None,
            "Total(Style Quantity)": None,
            "Style Quantity": None,
        })

    def fill_group_measure_totals(rec_list):
        if not rec_list:
            return
        group_totals = {}
        for rec in rec_list:
            key = (
                (rec.get("Color Combination") or '').strip(),
                (rec.get("Master Article No." ) or '').strip()
            )
            bucket = group_totals.setdefault(key, {
                'pcs': 0, 'pcs_has': False,
                'crt': 0, 'crt_has': False,
                'style': 0, 'style_has': False
            })
            pcs = parse_int_field(rec.get("Pcs(Total size wise quantity)"))
            if pcs is not None:
                bucket['pcs'] += pcs
                bucket['pcs_has'] = True
            crt = parse_int_field(rec.get("Crt(Prepack)"))
            if crt is not None:
                bucket['crt'] += crt
                bucket['crt_has'] = True
            style_qty = parse_int_field(rec.get("Total(Style Quantity)"))
            if style_qty is not None:
                bucket['style'] += style_qty
                bucket['style_has'] = True

        for rec in rec_list:
            key = (
                (rec.get("Color Combination") or '').strip(),
                (rec.get("Master Article No." ) or '').strip()
            )
            bucket = group_totals.get(key)
            if not bucket:
                continue
            if parse_int_field(rec.get("Total Pcs")) is None and bucket['pcs_has']:
                rec["Total Pcs"] = bucket['pcs']
            if parse_int_field(rec.get("Total Crt")) is None and bucket['crt_has']:
                rec["Total Crt"] = bucket['crt']
            if parse_int_field(rec.get("Style Quantity")) is None and bucket['style_has']:
                rec["Style Quantity"] = bucket['style']

    fill_group_measure_totals(records)

    base_total_quantity = parse_int_field(base.get("Quantity(Grand Total Quantity)"))
    unique_style_totals = {}
    for rec in records:
        style_qty = parse_int_field(rec.get("Style Quantity"))
        if style_qty is None:
            continue
        key = (
            (rec.get("Color Combination") or '').strip(),
            (rec.get("Master Article No." ) or '').strip()
        )
        if key not in unique_style_totals:
            unique_style_totals[key] = style_qty

    aggregated_total = sum(unique_style_totals.values()) if unique_style_totals else None

    if aggregated_total is not None:
        for rec in records:
            rec["Quantity(Grand Total Quantity)"] = aggregated_total
    elif base_total_quantity is not None:
        for rec in records:
            rec["Quantity(Grand Total Quantity)"] = base_total_quantity

    df = pd.DataFrame(records)

    # ensure columns order
    for col in OUTPUT_COLUMNS:
        if col not in df.columns:
            df[col] = ''

    df = df[OUTPUT_COLUMNS]
    # some cleanup: fill NaN
    df = df.fillna('')
    return df
