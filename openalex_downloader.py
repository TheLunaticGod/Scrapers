import requests
import os
import time
import json
import random
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

# ================= CONFIG =================

DOWNLOAD_DIR = "openalex_papers"
META_FILE = "openalex_metadata.json"
STATE_FILE = "openalex_state.json"  # 🔥 Resume state tracking
MAX_WORKERS = 15  # 🔥 Parallel download threads (OA is generous with rate limits)

# 🔥 Set your email for polite pool (10 req/s instead of 1 req/s)
MAILTO = "112315089@cse.iiitp.ac.in"

os.makedirs(DOWNLOAD_DIR, exist_ok=True)

HEADERS = {
    "User-Agent": "PaperDownloader/1.0 (mailto:{})".format(MAILTO),
    "Accept": "application/json"
}

# ================= DESCRIPTIVE QUERY SYSTEM =================

base_queries = [

    # 🔥 AI / ML CORE
    "machine learning",
    "deep learning",
    "artificial intelligence",
    "neural networks",
    "reinforcement learning",
    "transformer models",
    "generative adversarial networks",
    "convolutional neural networks",
    "recurrent neural networks",
    "transfer learning",
    "federated learning",
    "graph neural networks",
    "attention mechanism",
    "self-supervised learning",
    "few-shot learning",
    "meta-learning",

    # 🧠 NLP
    "natural language processing",
    "language models",
    "text mining",
    "information retrieval",
    "sentiment analysis",
    "machine translation",
    "question answering",
    "text classification",
    "named entity recognition",
    "text generation",
    "large language models",

    # 🖼 COMPUTER VISION / IMAGE PROCESSING
    "computer vision",
    "image processing",
    "pattern recognition",
    "object detection",
    "image segmentation",
    "image classification",
    "face recognition",
    "video analysis",
    "optical character recognition",
    "image generation",
    "diffusion models",

    # ⚙️ SYSTEMS
    "distributed systems",
    "cloud computing",
    "operating systems",
    "computer networks",
    "database systems",
    "parallel computing",
    "high performance computing",
    "microservices architecture",
    "serverless computing",

    # 🔐 CYBER SECURITY
    "cyber security",
    "cryptography",
    "network security",
    "information security",
    "malware analysis",
    "intrusion detection",
    "anomaly detection",
    "adversarial attacks",
    "privacy preserving",
    "blockchain",
    "zero trust",

    # ⚡ ELECTRONICS & COMMUNICATION
    "digital signal processing",
    "communication systems",
    "wireless communication",
    "embedded systems",
    "control systems",
    "5G networks",
    "antenna design",
    "radar systems",

    # 🔌 HARDWARE (ECE CORE)
    "fpga design",
    "asic design",
    "vlsi design",
    "hardware acceleration",
    "microelectronics",
    "semiconductor devices",
    "neuromorphic computing",

    # 🌐 IoT / EDGE
    "internet of things",
    "edge computing",
    "sensor networks",
    "cyber physical systems",
    "smart grid",
    "autonomous vehicles",
    "robotics",

    # 🧮 APPLIED MATH
    "applied mathematics",
    "numerical methods",
    "optimization algorithms",
    "linear algebra",
    "differential equations",
    "convex optimization",
    "combinatorial optimization",

    # 📊 STATISTICS / DATA SCIENCE
    "statistical learning",
    "data science",
    "regression analysis",
    "time series analysis",
    "bayesian methods",
    "causal inference",
    "dimensionality reduction",

    # 🧠 CROSS-DOMAIN
    "machine learning signal processing",
    "deep learning image processing",
    "artificial intelligence cyber security",
    "machine learning healthcare",
    "ai drug discovery",
    "ai climate change",

    # 📚 SURVEYS
    "machine learning survey",
    "computer vision survey",
    "deep learning benchmark",
    "natural language processing survey",
]

# Year expansion
years = [2025, 2024, 2023, 2022, 2021, 2020, 2019]

# ================= STATE =================

if os.path.exists(META_FILE):
    with open(META_FILE, "r", encoding="utf-8") as f:
        metadata_store = json.load(f)
else:
    metadata_store = []

downloaded_titles = set(m["title"].lower().strip() for m in metadata_store if "title" in m)

# 🔥 Resume state: tracks completed (query, year) pairs and position
if os.path.exists(STATE_FILE):
    with open(STATE_FILE, "r", encoding="utf-8") as f:
        resume_state = json.load(f)
else:
    resume_state = {
        "completed_pairs": [],   # list of [query, year] pairs
        "current_query_index": 0,
        "current_year_index": 0,
        "cycle": 0,
        "total_downloaded": 0
    }

completed_pairs = set(tuple(p) for p in resume_state.get("completed_pairs", []))
resume_q_idx = resume_state.get("current_query_index", 0)
resume_y_idx = resume_state.get("current_year_index", 0)
resume_cycle = resume_state.get("cycle", 0)

# Thread lock for shared state
lock = threading.Lock()


def save_state(q_idx, y_idx, cycle_num):
    """Save resume state to disk."""
    resume_state["completed_pairs"] = [list(p) for p in completed_pairs]
    resume_state["current_query_index"] = q_idx
    resume_state["current_year_index"] = y_idx
    resume_state["cycle"] = cycle_num
    resume_state["total_downloaded"] = total_downloaded
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(resume_state, f, indent=2)

# ================= HELPERS =================

def safe_filename(title):
    """Create safe filename from paper title."""
    name = title.replace("/", "_").replace("\\", "_").replace(":", "_")
    name = name.replace("\"", "").replace("?", "").replace("*", "")
    name = name.replace("<", "").replace(">", "").replace("|", "")
    name = name.replace(" ", "_")
    return name[:150]


def is_valid_pdf_content(content):
    """Check if content bytes are a real PDF with reasonable size."""
    if len(content) < 10_000:
        return False
    if content[:5] != b"%PDF-":
        return False
    return True


def download_paper_task(paper_info):
    """
    Download a single paper PDF. Runs inside a thread.
    Returns (success, paper_info).
    """
    filepath = paper_info["filepath"]
    pdf_url = paper_info["pdf_url"]

    try:
        r = requests.get(pdf_url, timeout=30, stream=True, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"
        })

        if r.status_code != 200:
            return False, paper_info

        content = b""
        for chunk in r.iter_content(chunk_size=8192):
            if chunk:
                content += chunk
            if len(content) > 100_000_000:
                return False, paper_info

        if not is_valid_pdf_content(content):
            return False, paper_info

        with open(filepath, "wb") as f:
            f.write(content)

        return True, paper_info

    except Exception:
        if os.path.exists(filepath):
            try:
                os.remove(filepath)
            except Exception:
                pass
        return False, paper_info


def save_metadata():
    """Save metadata to disk (call under lock)."""
    with open(META_FILE, "w", encoding="utf-8") as f:
        json.dump(metadata_store, f, indent=2, ensure_ascii=False)


def request_with_retry(url, params=None, retries=3):
    """Make HTTP request with retry logic."""
    delay = 2
    for attempt in range(retries):
        try:
            r = requests.get(url, headers=HEADERS, params=params, timeout=20)
            if r.status_code == 200:
                return r
            if r.status_code == 429:
                print(f"  ⚠️ Rate limited → waiting {delay}s")
                time.sleep(delay)
                delay *= 2
                continue
            if r.status_code == 403:
                print("  ⚠️ 403 Forbidden")
                return None
            print(f"  ⚠️ HTTP {r.status_code}")
            return None
        except Exception as e:
            print(f"  ⚠️ Request error (attempt {attempt + 1}): {e}")
            time.sleep(delay)
            delay *= 2
    return None


def get_pdf_url(work):
    """Extract best PDF URL from an OpenAlex work object."""
    oa = work.get("open_access", {}) or {}
    loc = work.get("primary_location", {}) or {}

    # Priority 1: oa_url ending in .pdf
    if oa.get("oa_url", "").endswith(".pdf"):
        return oa["oa_url"]

    # Priority 2: primary_location.pdf_url
    if loc.get("pdf_url"):
        return loc["pdf_url"]

    # Priority 3: oa_url (might redirect to PDF)
    if oa.get("oa_url"):
        return oa["oa_url"]

    return None


# ================= MAIN LOOP =================

total_downloaded = resume_state.get("total_downloaded", 0)
cycle = resume_cycle

BATCH_SIZE = 50  # Papers to collect before parallel download

print("=" * 60)
print(f"  OpenAlex Paper Downloader — PARALLEL Mode ({MAX_WORKERS} threads)")
if resume_q_idx > 0 or resume_y_idx > 0 or cycle > 0:
    print(f"  ▶️ RESUMING from cycle {cycle + 1}, query #{resume_q_idx + 1}, year #{resume_y_idx + 1}")
    print(f"  📊 Already downloaded: {total_downloaded} | Completed pairs: {len(completed_pairs)}")
print("=" * 60)

while True:
    cycle += 1
    start_q = resume_q_idx if cycle == resume_cycle + 1 else 0

    print(f"\n{'=' * 60}")
    print(f"  CYCLE {cycle}")
    print(f"  Papers downloaded so far: {total_downloaded}")
    print(f"  Total in metadata: {len(metadata_store)}")
    if start_q > 0:
        print(f"  ▶️ Resuming from query #{start_q + 1}")
    print(f"{'=' * 60}")

    for q_idx in range(start_q, len(base_queries)):
        query_text = base_queries[q_idx]

        start_y = resume_y_idx if (cycle == resume_cycle + 1 and q_idx == start_q) else 0

        for y_idx in range(start_y, len(years)):
            year = years[y_idx]

            pair_key = (query_text, str(year))
            if pair_key in completed_pairs:
                continue

            print(f"\n--- [{q_idx + 1}/{len(base_queries)}] \"{query_text}\" ({year}) ---")

            # Save current position for resume
            save_state(q_idx, y_idx, cycle)

            cursor = "*"
            page = 0

            while cursor:
                page += 1

                api_url = "https://api.openalex.org/works"
                params = {
                    "search": query_text,
                    "filter": f"publication_year:{year},is_oa:true,has_pdf_url:true,type:article",
                    "per-page": 200,  # 🔥 Max per page for fewer API calls
                    "cursor": cursor,
                    "mailto": MAILTO,
                    "select": "id,doi,title,publication_year,open_access,primary_location,authorships,cited_by_count,type"
                }

                res = request_with_retry(api_url, params)

                if not res:
                    print("  ⚠️ API failed, moving to next query")
                    break

                try:
                    data = res.json()
                except Exception:
                    print("  ⚠️ JSON parse error")
                    break

                results = data.get("results", [])
                next_cursor = data.get("meta", {}).get("next_cursor")

                if not results:
                    break

                print(f"  📦 Page {page}: {len(results)} results")

                # 🔥 Collect download tasks from this page
                batch = []

                for work in results:
                    title = work.get("title")
                    if not title:
                        continue

                    title = title.strip()
                    title_key = title.lower()

                    with lock:
                        if title_key in downloaded_titles:
                            continue

                    pdf_url = get_pdf_url(work)
                    if not pdf_url:
                        continue

                    filename = f"{safe_filename(title)}.pdf"
                    filepath = os.path.join(DOWNLOAD_DIR, filename)

                    if os.path.exists(filepath):
                        with lock:
                            downloaded_titles.add(title_key)
                        continue

                    # Extract authors
                    authors = []
                    for authorship in work.get("authorships", []):
                        author = authorship.get("author", {})
                        if author and author.get("display_name"):
                            authors.append(author["display_name"])

                    batch.append({
                        "title": title,
                        "title_key": title_key,
                        "filepath": filepath,
                        "pdf_url": pdf_url,
                        "authors": authors[:10],
                        "year": work.get("publication_year"),
                        "doi": work.get("doi"),
                        "cited_by_count": work.get("cited_by_count", 0),
                        "openalex_id": work.get("id"),
                        "query": query_text,
                    })

                # 🚀 Download batch in parallel
                if batch:
                    print(f"  🚀 Downloading {len(batch)} papers in parallel...")

                    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
                        futures = {
                            executor.submit(download_paper_task, p): p
                            for p in batch
                        }

                        batch_success = 0
                        for future in as_completed(futures):
                            success, paper_info = future.result()

                            if success:
                                with lock:
                                    total_downloaded += 1
                                    batch_success += 1
                                    downloaded_titles.add(paper_info["title_key"])

                                    metadata_store.append({
                                        "title": paper_info["title"],
                                        "authors": paper_info["authors"],
                                        "year": paper_info["year"],
                                        "doi": paper_info["doi"],
                                        "cited_by_count": paper_info["cited_by_count"],
                                        "pdf_url": paper_info["pdf_url"],
                                        "openalex_id": paper_info["openalex_id"],
                                        "query": paper_info["query"],
                                        "source": "openalex"
                                    })

                                print(f"  ✅ [{total_downloaded}] {paper_info['title'][:70]}")
                            else:
                                print(f"  ❌ {paper_info['title'][:50]}")

                    # Save after each batch
                    with lock:
                        save_metadata()

                    print(f"  → Batch: {batch_success}/{len(batch)} succeeded")

                # Move to next page
                if next_cursor and next_cursor != cursor:
                    cursor = next_cursor
                    time.sleep(random.uniform(0.5, 1.5))  # Brief API pause
                else:
                    break

            # Brief cooldown between year queries
            time.sleep(random.uniform(1, 2))

            # Mark this (query, year) pair as completed
            completed_pairs.add(pair_key)
            save_state(q_idx, y_idx + 1, cycle)

        # Cooldown between topic queries
        print(f"  → Finished \"{query_text}\". Cooling 10s...")
        time.sleep(10)

    # Cycle complete — reset for next cycle (new papers may appear)
    completed_pairs.clear()
    resume_q_idx = 0
    resume_y_idx = 0
    save_state(0, 0, cycle)

    print(f"\n🔁 Cycle {cycle} complete. Total: {total_downloaded} papers.")
    print("Cooling down 60s before next cycle...\n")
    time.sleep(60)
