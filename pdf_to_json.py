"""
PDF to JSON Converter — Extracts metadata and full text from research papers.

For each PDF, creates a JSON file with:
  - Title: Name of the paper
  - DOI: Digital Object Identifier
  - Text: Full body text of the paper
  - Abstract: Abstract section
  - URL: URL of the paper (if found)

Usage:
  python pdf_to_json.py

Dependencies:
  pip install PyMuPDF
"""

import fitz  # PyMuPDF
import os
import json
import re
import time
import sys
import multiprocessing

# ================= CONFIG =================

# 🔥 Add ALL directories where your PDFs are stored
PDF_DIRS = [
    "openalex_papers",
    # Add more paths if you have PDFs elsewhere, e.g.:
    # r"C:\Users\krish\Downloads\papers",
    # r"D:\Research\PDFs",
]

# Output directory for JSON files
OUTPUT_DIR = "papers_json"

# Timeout per file in seconds — if a PDF takes longer than this, skip it
PER_FILE_TIMEOUT = 30

# Log file for tracking progress
LOG_FILE = "pdf_to_json_log.json"

os.makedirs(OUTPUT_DIR, exist_ok=True)

# ================= STATE =================
# State is initialized in __main__ to avoid re-running in multiprocessing child processes
conversion_log = {}
converted_files = set()
failed_files = set()


def load_log():
    """Load conversion progress from log file."""
    global conversion_log, converted_files, failed_files
    if os.path.exists(LOG_FILE):
        with open(LOG_FILE, "r", encoding="utf-8") as f:
            conversion_log = json.load(f)
    else:
        conversion_log = {"converted": [], "failed": [], "total_converted": 0}
    converted_files = set(conversion_log.get("converted", []))
    failed_files = set(conversion_log.get("failed", []))


def save_log():
    """Save conversion progress after every file."""
    conversion_log["converted"] = list(converted_files)
    conversion_log["failed"] = list(failed_files)
    with open(LOG_FILE, "w", encoding="utf-8") as f:
        json.dump(conversion_log, f, indent=2, ensure_ascii=False)


# ================= EXTRACTION HELPERS =================

def extract_full_text(doc):
    """Extract all text from every page of the PDF."""
    full_text = []
    for page_num in range(len(doc)):
        page = doc[page_num]
        text = page.get_text("text")
        if text:
            full_text.append(text)
    return "\n\n".join(full_text)


def extract_title(doc, full_text):
    """
    Extract paper title using multiple strategies:
    1. PDF metadata 'title' field
    2. First large-font text on page 1
    3. First non-empty line of text
    """

    # Strategy 1: PDF metadata
    metadata = doc.metadata
    if metadata and metadata.get("title"):
        title = metadata["title"].strip()
        # Some PDFs have filename as title — skip those
        if len(title) > 5 and not title.endswith(".pdf") and not title.startswith("Microsoft"):
            return title

    # Strategy 2: Find largest font text on first page
    try:
        first_page = doc[0]
        blocks = first_page.get_text("dict")["blocks"]

        candidates = []
        for block in blocks:
            if "lines" not in block:
                continue
            for line in block["lines"]:
                for span in line["spans"]:
                    text = span["text"].strip()
                    size = span["size"]
                    if text and len(text) > 3:
                        candidates.append((size, text))

        if candidates:
            # Sort by font size (largest first)
            candidates.sort(key=lambda x: x[0], reverse=True)
            # Get the largest font text — likely the title
            max_size = candidates[0][0]

            # Collect all spans with the largest font size (title may span multiple lines)
            title_parts = []
            for size, text in candidates:
                if size >= max_size - 1:  # Allow 1pt tolerance
                    title_parts.append(text)
                else:
                    break

            title = " ".join(title_parts).strip()
            if len(title) > 5:
                return title
    except Exception:
        pass

    # Strategy 3: First non-empty line
    lines = full_text.split("\n")
    for line in lines[:10]:
        line = line.strip()
        if len(line) > 10 and not line.lower().startswith(("http", "arxiv", "doi")):
            return line[:200]

    return "Unknown Title"


def extract_doi(full_text, metadata):
    """
    Extract DOI from text or metadata.
    DOI format: 10.XXXX/XXXXX
    """

    # Strategy 1: PDF metadata
    if metadata:
        # Check 'subject' and other fields
        for key in ["doi", "subject", "keywords"]:
            val = metadata.get(key, "")
            if val:
                doi_match = re.search(r'(10\.\d{4,9}/[^\s,;]+)', val)
                if doi_match:
                    return doi_match.group(1).rstrip(".")

    # Strategy 2: Search in text (first 3 pages usually have DOI)
    # Look for common DOI patterns
    doi_patterns = [
        r'(?:DOI|doi)[:\s]+\s*(10\.\d{4,9}/[^\s,;]+)',
        r'(?:https?://)?(?:dx\.)?doi\.org/(10\.\d{4,9}/[^\s,;]+)',
        r'(10\.\d{4,9}/[^\s,;]{3,})',
    ]

    # Search in first ~5000 chars (DOI is usually near the top)
    search_text = full_text[:5000]

    for pattern in doi_patterns:
        match = re.search(pattern, search_text)
        if match:
            doi = match.group(1).rstrip(".)")
            return doi

    # Also check last page (some journals put DOI at the end)
    search_text_end = full_text[-3000:]
    for pattern in doi_patterns:
        match = re.search(pattern, search_text_end)
        if match:
            doi = match.group(1).rstrip(".)")
            return doi

    return None


def extract_abstract(full_text):
    """
    Extract the abstract section from paper text.
    Uses multiple patterns to handle different paper formats.
    """

    # Pattern 1: Explicit "Abstract" header followed by text
    patterns = [
        # "Abstract" followed by text until next section
        r'(?i)\bAbstract\b[.\s:—\-]*\n?(.*?)(?=\n\s*(?:1[\.\s]|I[\.\s]|Introduction|Keywords|Key\s*words|Index\s*Terms|CCS\s*Concepts|Categories))',
        # "ABSTRACT" in uppercase
        r'(?:ABSTRACT)[.\s:—\-]*\n?(.*?)(?=\n\s*(?:1[\.\s]|I[\.\s]|INTRODUCTION|Keywords|KEY\s*WORDS|INDEX\s*TERMS))',
        # Abstract with just paragraph break
        r'(?i)\bAbstract\b[.\s:—\-]*\n?((?:.|\n){50,2000}?)(?=\n\s*\n)',
    ]

    for pattern in patterns:
        match = re.search(pattern, full_text, re.DOTALL)
        if match:
            abstract = match.group(1).strip()
            # Clean up
            abstract = re.sub(r'\s+', ' ', abstract)
            abstract = abstract.strip()
            if len(abstract) > 30:  # Valid abstract should be at least 30 chars
                return abstract[:5000]  # Cap at 5000 chars

    # Fallback: Try to find anything between "Abstract" and the next major heading
    fallback = re.search(
        r'(?i)\bAbstract\b[.\s:—\-]*([\s\S]{50,3000}?)(?:\n[A-Z][A-Z\s]{3,}\n|\n\d+[\.\s])',
        full_text
    )
    if fallback:
        abstract = re.sub(r'\s+', ' ', fallback.group(1).strip())
        if len(abstract) > 30:
            return abstract[:5000]

    return None


def extract_url(full_text, metadata, doi):
    """
    Extract paper URL from text or metadata.
    Priority: arXiv URL > DOI URL > other URLs
    """

    # Strategy 1: PDF metadata
    if metadata:
        for key in ["subject", "keywords"]:
            val = metadata.get(key, "")
            if val:
                url_match = re.search(r'(https?://\S+)', val)
                if url_match:
                    return url_match.group(1).rstrip(".")

    # Strategy 2: arXiv URL in text
    arxiv_match = re.search(r'(https?://arxiv\.org/(?:abs|pdf)/[\d.]+(?:v\d+)?)', full_text[:5000])
    if arxiv_match:
        return arxiv_match.group(1)

    # Strategy 3: arXiv ID → construct URL
    arxiv_id = re.search(r'arXiv[:\s]*([\d.]+(?:v\d+)?)', full_text[:5000])
    if arxiv_id:
        return f"https://arxiv.org/abs/{arxiv_id.group(1)}"

    # Strategy 4: DOI → construct URL
    if doi:
        return f"https://doi.org/{doi}"

    # Strategy 5: Any scholarly URL in the first few pages
    url_patterns = [
        r'(https?://(?:www\.)?(?:sciencedirect|springer|ieee|acm|nature|wiley|mdpi|plos|frontiersin)\.\S+)',
        r'(https?://(?:dl\.acm|ieeexplore\.ieee|link\.springer)\.\S+)',
    ]

    for pattern in url_patterns:
        match = re.search(pattern, full_text[:8000])
        if match:
            return match.group(1).rstrip(".)")

    return None


# ================= MAIN CONVERTER =================

def _convert_pdf_to_json_inner(pdf_path, output_dir):
    """Convert a single PDF to a JSON file (inner, no timeout)."""

    try:
        doc = fitz.open(pdf_path)
    except Exception as e:
        print(f"  ⚠️ Cannot open PDF: {e}")
        return None

    try:
        # Extract full text
        full_text = extract_full_text(doc)

        if not full_text or len(full_text.strip()) < 50:
            print(f"  ⚠️ PDF has no extractable text (might be scanned/image-based)")
            doc.close()
            return None

        # Get PDF metadata
        metadata = doc.metadata or {}

        # Extract fields
        title = extract_title(doc, full_text)
        doi = extract_doi(full_text, metadata)
        abstract = extract_abstract(full_text)
        url = extract_url(full_text, metadata, doi)

        doc.close()

        # Build JSON object
        paper_data = {
            "Title": title,
            "DOI": doi,
            "Text": full_text,
            "Abstract": abstract,
            "URL": url,
        }

        # Create output filename
        base_name = os.path.splitext(os.path.basename(pdf_path))[0]
        safe_name = re.sub(r'[<>:"/\\|?*]', '_', base_name)[:150]
        json_filename = f"{safe_name}.json"
        json_path = os.path.join(output_dir, json_filename)

        # Handle filename collisions
        counter = 1
        while os.path.exists(json_path):
            json_filename = f"{safe_name}_{counter}.json"
            json_path = os.path.join(output_dir, json_filename)
            counter += 1

        # Write JSON
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(paper_data, f, indent=2, ensure_ascii=False)

        return json_path

    except Exception as e:
        print(f"  ⚠️ Extraction error: {e}")
        try:
            doc.close()
        except Exception:
            pass
        return None


def _worker(pdf_path, output_dir, queue):
    """Worker function that runs in a separate process."""
    try:
        result = _convert_pdf_to_json_inner(pdf_path, output_dir)
        queue.put(("ok", result))
    except Exception as e:
        queue.put(("error", str(e)))


def convert_pdf_to_json(pdf_path, output_dir, timeout=PER_FILE_TIMEOUT):
    """
    Convert a single PDF to JSON with a timeout.
    If the conversion takes longer than `timeout` seconds, kill the process and treat it as a failure.
    """
    queue = multiprocessing.Queue()
    process = multiprocessing.Process(
        target=_worker, args=(pdf_path, output_dir, queue), daemon=True
    )
    process.start()
    process.join(timeout=timeout)

    if process.is_alive():
        print(f"  ⏰ TIMEOUT: File took longer than {timeout}s — killing process and skipping")
        process.terminate()
        process.join(timeout=5)
        if process.is_alive():
            process.kill()
            process.join(timeout=3)
        return None

    # Process finished — get result from queue
    if not queue.empty():
        status, value = queue.get_nowait()
        if status == "ok":
            return value
        else:
            print(f"  ⚠️ Process error: {value}")
            return None

    return None


# ================= MAIN =================

def find_all_pdfs(directories):
    """Find all PDF files in given directories (recursive)."""
    pdf_files = []
    for dir_path in directories:
        if not os.path.exists(dir_path):
            print(f"  ⏭️ Directory not found: {dir_path}")
            continue
        for root, dirs, files in os.walk(dir_path):
            for f in files:
                if f.lower().endswith(".pdf"):
                    pdf_files.append(os.path.join(root, f))
    return pdf_files


if __name__ == "__main__":
    multiprocessing.freeze_support()
    load_log()

    print("=" * 60)
    print("  PDF to JSON Converter — Research Papers")
    print("  ▶️ Resume-capable: saves progress after every file")
    print(f"  ⏱️ Per-file timeout: {PER_FILE_TIMEOUT}s")
    print(f"  📊 Previously converted: {len(converted_files)} | Failed: {len(failed_files)}")
    print("=" * 60)

    while True:
        # Find all PDFs
        print("\n📂 Scanning directories for PDFs...")
        pdf_files = find_all_pdfs(PDF_DIRS)

        # Filter out already converted AND already failed
        already_processed = converted_files | failed_files
        new_pdfs = [p for p in pdf_files if os.path.abspath(p) not in already_processed]

        print(f"  Found {len(pdf_files)} total PDFs")
        print(f"  Already converted: {len(converted_files)}")
        print(f"  Previously failed: {len(failed_files)}")
        print(f"  To convert: {len(new_pdfs)}")

        if not new_pdfs:
            print("\n✅ Nothing new to convert. Waiting 120s for new PDFs...")
            time.sleep(120)
            continue

        # Convert
        total = len(new_pdfs)
        success_count = 0
        fail_count = 0

        print(f"\n🔄 Starting conversion...\n")

        for idx, pdf_path in enumerate(new_pdfs):
            print(f"[{idx + 1}/{total}] {os.path.basename(pdf_path)[:80]}")

            abs_path = os.path.abspath(pdf_path)

            result = convert_pdf_to_json(pdf_path, OUTPUT_DIR)

            if result:
                success_count += 1
                converted_files.add(abs_path)
                conversion_log["total_converted"] = len(converted_files)
                print(f"  ✅ → {os.path.basename(result)}")
            else:
                fail_count += 1
                failed_files.add(abs_path)
                print(f"  ❌ Failed")

            # 🔥 Save progress after EVERY file (fully resumable)
            save_log()

            # Progress update every 50 files
            if (idx + 1) % 50 == 0:
                print(f"\n  📊 Progress: {success_count} converted, {fail_count} failed, {total - idx - 1} remaining\n")

        print(f"\n{'=' * 60}")
        print(f"  BATCH COMPLETE")
        print(f"  ✅ Converted: {success_count}")
        print(f"  ❌ Failed: {fail_count}")
        print(f"  📚 Total converted overall: {len(converted_files)}")
        print(f"  📁 Output: {os.path.abspath(OUTPUT_DIR)}")
        print(f"{'=' * 60}")

        print("\n⏳ Waiting 120s before scanning for new PDFs...")
        time.sleep(120)
