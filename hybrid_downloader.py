import requests
import os
import time
import json
import random
import arxiv
import ssl
import certifi
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

# ================= SSL FIX (for arXiv) =================

ssl._create_default_https_context = lambda: ssl.create_default_context(cafile=certifi.where())

# ================= CONFIG =================

SS_API_KEY = "s2k-IXZrE5zF83eCAvUfgDQA8UeXFzsxq8Ya4pTO3pKe"
OPENALEX_MAILTO = "112315089@cse.iiitp.ac.in"

DOWNLOAD_DIR = "hybrid_papers"
META_FILE = "hybrid_metadata.json"
STATE_FILE = "hybrid_state.json"  # 🔥 Resume state tracking
MAX_WORKERS = 12  # 🔥 Parallel download threads

os.makedirs(DOWNLOAD_DIR, exist_ok=True)

SS_HEADERS = {
    "User-Agent": "PaperDownloader/1.0",
}

if SS_API_KEY:
    SS_HEADERS["x-api-key"] = SS_API_KEY

OA_HEADERS = {
    "User-Agent": "PaperDownloader/1.0",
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
    "large language models",

    # 🖼 COMPUTER VISION
    "computer vision",
    "image processing",
    "pattern recognition",
    "object detection",
    "image segmentation",
    "image classification",
    "face recognition",
    "image generation",
    "diffusion models",

    # ⚙️ SYSTEMS
    "distributed systems",
    "cloud computing",
    "operating systems",
    "computer networks",
    "database systems",
    "parallel computing",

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

    # ⚡ ELECTRONICS & COMMUNICATION
    "digital signal processing",
    "communication systems",
    "wireless communication",
    "embedded systems",
    "control systems",

    # 🔌 HARDWARE
    "fpga",
    "vlsi",
    "hardware acceleration",
    "microelectronics",
    "neuromorphic computing",

    # 🌐 IoT / EDGE
    "internet of things",
    "edge computing",
    "sensor networks",
    "cyber physical systems",
    "autonomous vehicles",
    "robotics",

    # 🧮 APPLIED MATH
    "applied mathematics",
    "numerical methods",
    "optimization",
    "linear algebra",
    "differential equations",

    # 📊 STATISTICS / DATA SCIENCE
    "statistical learning",
    "data science",
    "time series analysis",
    "bayesian methods",
    "causal inference",

    # 🧠 CROSS-DOMAIN
    "machine learning signal processing",
    "deep learning image processing",
    "ai cyber security",
    "machine learning iot",
    "machine learning healthcare",

    # 📚 SURVEYS
    "machine learning survey",
    "computer vision survey",
    "deep learning benchmark",
]

# Year expansion
years = ["2025", "2024", "2023", "2022", "2021"]

queries = []
for q in base_queries:
    for y in years:
        queries.append(f"{q} {y}")
    queries.append(q)

# ================= STATE =================

if os.path.exists(META_FILE):
    with open(META_FILE, "r", encoding="utf-8") as f:
        metadata_store = json.load(f)
else:
    metadata_store = []

downloaded_titles = set(m["title"].lower().strip() for m in metadata_store if "title" in m)

# 🔥 Resume state: tracks completed queries and position
if os.path.exists(STATE_FILE):
    with open(STATE_FILE, "r", encoding="utf-8") as f:
        resume_state = json.load(f)
else:
    resume_state = {
        "completed_queries": [],
        "current_query_index": 0,
        "cycle": 0,
        "total_downloaded": 0,
        "total_skipped": 0
    }

completed_queries = set(resume_state.get("completed_queries", []))
resume_query_index = resume_state.get("current_query_index", 0)
resume_cycle = resume_state.get("cycle", 0)

# Thread lock for shared state
lock = threading.Lock()


def save_state(query_index, cycle_num):
    """Save resume state to disk."""
    resume_state["completed_queries"] = list(completed_queries)
    resume_state["current_query_index"] = query_index
    resume_state["cycle"] = cycle_num
    resume_state["total_downloaded"] = total_downloaded
    resume_state["total_skipped"] = total_skipped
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
    """Check if content bytes are a real PDF."""
    if len(content) < 10_000:
        return False
    if content[:5] != b"%PDF-":
        return False
    return True


def download_pdf_from_url(url):
    """Download PDF content from URL. Returns bytes or None."""
    try:
        if not url or not url.startswith("http"):
            return None

        r = requests.get(url, timeout=30, stream=True, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        })

        if r.status_code != 200:
            return None

        content = b""
        for chunk in r.iter_content(chunk_size=8192):
            if chunk:
                content += chunk
            if len(content) > 100_000_000:
                return None

        if is_valid_pdf_content(content):
            return content

        return None

    except Exception:
        return None


def _title_similarity(a, b):
    """Simple word overlap similarity between two titles."""
    words_a = set(a.lower().split())
    words_b = set(b.lower().split())
    if not words_a or not words_b:
        return 0
    intersection = words_a & words_b
    union = words_a | words_b
    return len(intersection) / len(union)


def save_metadata():
    """Save metadata to disk (call under lock)."""
    with open(META_FILE, "w", encoding="utf-8") as f:
        json.dump(metadata_store, f, indent=2, ensure_ascii=False)


# ================= MULTI-SOURCE DOWNLOAD TASK =================

def download_paper_task(paper_info):
    """
    Try to download a paper from multiple sources in priority order.
    This runs inside a thread for parallelism.

    Priority: Semantic Scholar PDF → arXiv → OpenAlex

    Returns (success, source_used, paper_info).
    """
    title = paper_info["title"]
    filepath = paper_info["filepath"]
    pdf_info = paper_info.get("openAccessPdf")

    content = None
    source_used = None

    # ===== SOURCE 1: Semantic Scholar openAccessPdf =====
    if pdf_info and pdf_info.get("url"):
        content = download_pdf_from_url(pdf_info["url"])
        if content:
            source_used = "semantic_scholar"

    # ===== SOURCE 2: arXiv search by title =====
    if not content:
        try:
            arxiv_client = arxiv.Client(page_size=3, delay_seconds=3, num_retries=2)
            search = arxiv.Search(
                query=f"ti:\"{title}\"",
                max_results=3,
                sort_by=arxiv.SortCriterion.Relevance
            )

            for result in arxiv_client.results(search):
                result_title = result.title.strip().lower()
                search_title = title.strip().lower()

                if (search_title[:50] in result_title or
                    result_title[:50] in search_title or
                    _title_similarity(search_title, result_title) > 0.6):

                    if result.pdf_url:
                        content = download_pdf_from_url(result.pdf_url)
                        if content:
                            source_used = "arxiv"
                            break
        except Exception:
            pass

    # ===== SOURCE 3: OpenAlex search by title =====
    if not content:
        try:
            api_url = "https://api.openalex.org/works"
            params = {
                "search": title,
                "filter": "is_oa:true,has_pdf_url:true",
                "per-page": 3,
                "mailto": OPENALEX_MAILTO,
                "select": "title,open_access,primary_location"
            }

            r = requests.get(api_url, params=params, headers=OA_HEADERS, timeout=15)
            if r.status_code == 200:
                data = r.json()
                for work in data.get("results", []):
                    work_title = (work.get("title") or "").strip().lower()
                    search_title = title.strip().lower()

                    if (search_title[:50] in work_title or
                        work_title[:50] in search_title or
                        _title_similarity(search_title, work_title) > 0.6):

                        pdf_url = None
                        loc = work.get("primary_location", {}) or {}
                        if loc.get("pdf_url"):
                            pdf_url = loc["pdf_url"]
                        if not pdf_url:
                            oa = work.get("open_access", {}) or {}
                            if oa.get("oa_url"):
                                pdf_url = oa["oa_url"]

                        if pdf_url:
                            content = download_pdf_from_url(pdf_url)
                            if content:
                                source_used = "openalex"
                                break
        except Exception:
            pass

    # ===== WRITE RESULT =====
    if content and source_used:
        try:
            with open(filepath, "wb") as f:
                f.write(content)
            return True, source_used, paper_info
        except Exception:
            if os.path.exists(filepath):
                try:
                    os.remove(filepath)
                except Exception:
                    pass

    return False, None, paper_info


# ================= MAIN LOOP =================

total_downloaded = resume_state.get("total_downloaded", 0)
total_skipped = resume_state.get("total_skipped", 0)
cycle = resume_cycle

BATCH_SIZE = 100

print("=" * 60)
print(f"  Hybrid Paper Downloader — PARALLEL Mode ({MAX_WORKERS} threads)")
print("  Semantic Scholar → arXiv → OpenAlex")
if resume_query_index > 0 or cycle > 0:
    print(f"  ▶️ RESUMING from cycle {cycle + 1}, query #{resume_query_index + 1}/{len(queries)}")
    print(f"  📊 Already downloaded: {total_downloaded} | Skipped: {total_skipped} | Completed queries: {len(completed_queries)}")
print("=" * 60)

while True:
    cycle += 1
    start_idx = resume_query_index if cycle == resume_cycle + 1 else 0

    print(f"\n{'=' * 60}")
    print(f"  CYCLE {cycle}")
    print(f"  Downloaded: {total_downloaded} | Skipped: {total_skipped}")
    print(f"  Total in metadata: {len(metadata_store)}")
    if start_idx > 0:
        print(f"  ▶️ Resuming from query #{start_idx + 1}")
    print(f"{'=' * 60}")

    for q_idx in range(start_idx, len(queries)):
        QUERY = queries[q_idx]

        # Skip already completed queries
        if QUERY in completed_queries:
            continue

        print(f"\n{'=' * 40}")
        print(f"[{q_idx + 1}/{len(queries)}] Query: \"{QUERY}\"")
        print(f"{'=' * 40}")

        # Save current position for resume
        save_state(q_idx, cycle)

        offset = 0

        while True:

            # ===== Fetch paper list from Semantic Scholar =====
            ss_url = "https://api.semanticscholar.org/graph/v1/paper/search"
            params = {
                "query": QUERY,
                "limit": BATCH_SIZE,
                "offset": offset,
                "fields": "paperId,title,authors,year,openAccessPdf,url,externalIds"
            }

            try:
                res = requests.get(ss_url, headers=SS_HEADERS, params=params, timeout=15)

                if res.status_code == 429:
                    print("  ⚠️ Rate limited → cooling 30s")
                    time.sleep(30)
                    continue

                if res.status_code != 200:
                    print(f"  ⚠️ SS API error {res.status_code}")
                    time.sleep(10)
                    break

                data = res.json()

            except Exception as e:
                print(f"  ⚠️ SS API exception: {e}")
                time.sleep(15)
                break

            papers = data.get("data", [])
            if not papers:
                print("  No more papers for this query")
                break

            print(f"\n  📦 Batch at offset {offset}: {len(papers)} papers")

            # 🔥 Collect papers for parallel download
            batch = []

            for paper in papers:
                title = (paper.get("title") or "unknown").strip()
                title_key = title.lower()

                if title_key == "unknown":
                    continue

                with lock:
                    if title_key in downloaded_titles:
                        continue

                filename = f"{safe_filename(title)}.pdf"
                filepath = os.path.join(DOWNLOAD_DIR, filename)

                if os.path.exists(filepath):
                    with lock:
                        downloaded_titles.add(title_key)
                    continue

                # Extract metadata
                authors = []
                for a in paper.get("authors", []):
                    if a and a.get("name"):
                        authors.append(a["name"])

                external_ids = paper.get("externalIds", {}) or {}

                batch.append({
                    "title": title,
                    "title_key": title_key,
                    "filepath": filepath,
                    "openAccessPdf": paper.get("openAccessPdf"),
                    "authors": authors[:10],
                    "year": paper.get("year"),
                    "paperId": paper.get("paperId"),
                    "doi": external_ids.get("DOI"),
                    "arxiv_id": external_ids.get("ArXiv"),
                    "url": paper.get("url"),
                    "query": QUERY,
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
                    batch_fail = 0

                    for future in as_completed(futures):
                        success, source_used, paper_info = future.result()

                        if success:
                            with lock:
                                total_downloaded += 1
                                batch_success += 1
                                downloaded_titles.add(paper_info["title_key"])

                                metadata_store.append({
                                    "title": paper_info["title"],
                                    "authors": paper_info["authors"],
                                    "year": paper_info["year"],
                                    "paperId": paper_info["paperId"],
                                    "doi": paper_info["doi"],
                                    "arxiv_id": paper_info["arxiv_id"],
                                    "url": paper_info["url"],
                                    "source_downloaded_from": source_used,
                                    "query": paper_info["query"],
                                })

                            print(f"  ✅ [{total_downloaded}] via {source_used}: {paper_info['title'][:60]}")
                        else:
                            batch_fail += 1
                            with lock:
                                total_skipped += 1

                # Save after each batch
                with lock:
                    save_metadata()

                print(f"  → Batch: {batch_success} downloaded, {batch_fail} skipped")

            offset += BATCH_SIZE

            # Brief batch cooldown
            time.sleep(random.uniform(3, 8))

        # Mark query as completed
        completed_queries.add(QUERY)
        save_state(q_idx + 1, cycle)

        # Query cooldown
        time.sleep(random.uniform(2, 5))

    # Cycle complete — reset for next cycle
    completed_queries.clear()
    resume_query_index = 0
    save_state(0, cycle)

    print(f"\n🔁 Cycle {cycle} complete.")
    print(f"   Downloaded: {total_downloaded} | Skipped: {total_skipped}")
    print("   Cooling down 60s before next cycle...\n")
    time.sleep(60)
