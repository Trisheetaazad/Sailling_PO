# main.py
import sys
import os
from pathlib import Path
from parse_pdf import parse_po_pdf
import pandas as pd
from tqdm import tqdm

def ensure_dir(p):
    Path(p).mkdir(parents=True, exist_ok=True)

def output_filename_for(input_path: Path, out_dir: Path):
    base = input_path.stem  # filename without extension
    out_name = f"output_{base}.xlsx"
    return out_dir / out_name

def process_all(input_folder, output_folder):
    input_folder = Path(input_folder)
    output_folder = Path(output_folder)
    ensure_dir(output_folder)

    pdfs = sorted([p for p in input_folder.iterdir() if p.suffix.lower() == '.pdf'])
    if not pdfs:
        print("No PDF files found in", input_folder)
        return

    for pdf in tqdm(pdfs, desc="Processing PDFs"):
        try:
            df = parse_po_pdf(str(pdf))  # returns DataFrame
            outpath = output_filename_for(pdf, output_folder)
            # write to excel
            df.to_excel(outpath, index=False, engine="openpyxl")
            print(f"Wrote {outpath}")
        except Exception as e:
            print(f"Failed to process {pdf}: {e}")

if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("Usage: python main.py <input_pdf_folder> <output_excel_folder>")
        sys.exit(1)

    input_folder = sys.argv[1]
    output_folder = sys.argv[2]
    process_all(input_folder, output_folder)
