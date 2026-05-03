import arxiv
import os
import time
import ssl
import certifi
import json
import random
import requests
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed

# ================= SSL FIX =================

ssl._create_default_https_context = lambda: ssl.create_default_context(cafile=certifi.where())

# ================= CONFIG =================

DOWNLOAD_DIR = "arxiv_papers"
META_FILE = "arxiv_metadata.json"
STATE_FILE = "arxiv_state.json"  # 🔥 Resume state tracking
MAX_WORKERS = 10  # 🔥 Parallel download threads

os.makedirs(DOWNLOAD_DIR, exist_ok=True)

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
    "fpga",
    "asic",
    "vlsi",
    "digital design",
    "hardware acceleration",
    "microelectronics",
    "semiconductor circuits",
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
    "optimization",
    "linear algebra",
    "differential equations",
    "convex optimization",
    "combinatorial optimization",

    # 📊 STATISTICS / DATA SCIENCE
    "statistics",
    "statistical learning",
    "data science",
    "regression analysis",
    "time series analysis",
    "bayesian methods",
    "causal inference",
    "dimensionality reduction",

    # 🧠 CROSS-DOMAIN
    "machine learning for signal processing",
    "deep learning for image processing",
    "ai in cyber security",
    "machine learning for iot",
    "deep learning for communication systems",
    "ai for drug discovery",
    "machine learning for healthcare",
    "ai for climate",

    # 📚 SURVEYS & BENCHMARKS
    "machine learning survey",
    "computer vision survey",
    "cyber security survey",
    "deep learning benchmark",
    "natural language processing survey",
]

# 🔥 Year expansion
years = ["2025", "2024", "2023", "2022", "2021", "2020", "2019"]

queries = []
for q in base_queries:
    for y in years:
        queries.append(f"{q} {y}")
    queries.append(q)  # Also search without year

# ================= STATE =================

if os.path.exists(META_FILE):
    with open(META_FILE, "r", encoding="utf-8") as f:
        metadata_store = json.load(f)
else:
    metadata_store = []

downloaded_titles = set(m["title"].lower().strip() for m in metadata_store if "title" in m)

# 🔥 Resume state: tracks which queries are done and where we left off
if os.path.exists(STATE_FILE):
    with open(STATE_FILE, "r", encoding="utf-8") as f:
        resume_state = json.load(f)
else:
    resume_state = {
        "completed_queries": [],
        "current_query_index": 0,
        "cycle": 0,
        "total_downloaded": 0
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
    """Check if bytes are a real PDF with reasonable size."""
    if len(content) < 10_000:
        return False
    if content[:5] != b"%PDF-":
        return False
    return True


def download_paper_task(paper_info):
    """
    Download a single paper. Designed to run inside a thread.
    Uses direct HTTP to the PDF URL instead of the arxiv library download
    (which is not thread-safe).

    Returns (success, paper_info) or (False, paper_info).
    """
    title = paper_info["title"]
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
            if len(content) > 100_000_000:  # 100MB safety cap
                return False, paper_info

        if not is_valid_pdf_content(content):
            return False, paper_info

        with open(filepath, "wb") as f:
            f.write(content)

        return True, paper_info

    except Exception as e:
        # Clean up partial
        if os.path.exists(filepath):
            try:
                os.remove(filepath)
            except Exception:
                pass
        return False, paper_info


def save_metadata():
    """Save metadata to disk (must be called under lock)."""
    with open(META_FILE, "w", encoding="utf-8") as f:
        json.dump(metadata_store, f, indent=2, ensure_ascii=False)


# ================= ARXIV CLIENT =================

client = arxiv.Client(
    page_size=100,   # 🔥 Larger pages = fewer API calls
    delay_seconds=3,
    num_retries=5
)

# ================= MAIN LOOP =================

total_downloaded = resume_state.get("total_downloaded", 0)
cycle = resume_cycle

BATCH_SIZE = 50  # Collect this many papers before launching parallel downloads

print("=" * 60)
print(f"  arXiv Paper Downloader — PARALLEL Mode ({MAX_WORKERS} threads)")
if resume_query_index > 0 or cycle > 0:
    print(f"  ▶️ RESUMING from cycle {cycle + 1}, query #{resume_query_index + 1}/{len(queries)}")
    print(f"  📊 Already downloaded: {total_downloaded} | Completed queries: {len(completed_queries)}")
print("=" * 60)

while True:
    cycle += 1
    start_idx = resume_query_index if cycle == resume_cycle + 1 else 0

    print(f"\n{'=' * 60}")
    print(f"  CYCLE {cycle}")
    print(f"  Papers downloaded so far: {total_downloaded}")
    print(f"  Total in metadata: {len(metadata_store)}")
    if start_idx > 0:
        print(f"  ▶️ Resuming from query #{start_idx + 1}")
    print(f"{'=' * 60}")

    for idx in range(start_idx, len(queries)):
        query_text = queries[idx]

        # Skip already completed queries
        if query_text in completed_queries:
            continue

        print(f"\n--- [{idx + 1}/{len(queries)}] Query: \"{query_text}\" ---")

        # Save current position for resume
        save_state(idx, cycle)

        # Build arXiv search
        search = arxiv.Search(
            query=f"all:{query_text}",
            max_results=float('inf'),
            sort_by=arxiv.SortCriterion.Relevance
        )

        batch = []
        batch_count = 0

        try:
            for result in client.results(search):
                title = result.title.strip()
                title_key = title.lower()

                # Skip duplicates
                with lock:
                    if title_key in downloaded_titles:
                        continue

                filename = f"{safe_filename(title)}.pdf"
                filepath = os.path.join(DOWNLOAD_DIR, filename)

                # Skip if file already exists
                if os.path.exists(filepath):
                    with lock:
                        downloaded_titles.add(title_key)
                    continue

                # Collect paper info for batch download
                batch.append({
                    "title": title,
                    "title_key": title_key,
                    "filepath": filepath,
                    "pdf_url": result.pdf_url,
                    "authors": [a.name for a in result.authors],
                    "year": result.published.year if result.published else None,
                    "categories": list(result.categories),
                    "arxiv_id": result.entry_id,
                    "abstract": result.summary[:300] if result.summary else None,
                    "query": query_text,
                })

                # 🔥 When batch is full, download in parallel
                if len(batch) >= BATCH_SIZE:
                    print(f"\n  🚀 Launching parallel download of {len(batch)} papers...")

                    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
                        futures = {
                            executor.submit(download_paper_task, p): p
                            for p in batch
                        }

                        for future in as_completed(futures):
                            success, paper_info = future.result()

                            if success:
                                with lock:
                                    total_downloaded += 1
                                    batch_count += 1
                                    downloaded_titles.add(paper_info["title_key"])

                                    metadata_store.append({
                                        "title": paper_info["title"],
                                        "authors": paper_info["authors"],
                                        "year": paper_info["year"],
                                        "categories": paper_info["categories"],
                                        "arxiv_id": paper_info["arxiv_id"],
                                        "pdf_url": paper_info["pdf_url"],
                                        "abstract": paper_info["abstract"],
                                        "query": paper_info["query"],
                                        "source": "arxiv"
                                    })

                                print(f"  ✅ [{total_downloaded}] {paper_info['title'][:70]}")
                            else:
                                print(f"  ❌ {paper_info['title'][:70]}")

                    # Save after each batch
                    with lock:
                        save_metadata()

                    batch = []

                    # Brief pause between batches (respect rate limits)
                    time.sleep(random.uniform(2, 5))

        except Exception as e:
            print(f"  ⚠️ Search error: {e}")
            time.sleep(15)

        # Download remaining papers in final partial batch
        if batch:
            print(f"\n  🚀 Final batch: {len(batch)} papers...")

            with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
                futures = {
                    executor.submit(download_paper_task, p): p
                    for p in batch
                }

                for future in as_completed(futures):
                    success, paper_info = future.result()

                    if success:
                        with lock:
                            total_downloaded += 1
                            batch_count += 1
                            downloaded_titles.add(paper_info["title_key"])

                            metadata_store.append({
                                "title": paper_info["title"],
                                "authors": paper_info["authors"],
                                "year": paper_info["year"],
                                "categories": paper_info["categories"],
                                "arxiv_id": paper_info["arxiv_id"],
                                "pdf_url": paper_info["pdf_url"],
                                "abstract": paper_info["abstract"],
                                "query": paper_info["query"],
                                "source": "arxiv"
                            })

                        print(f"  ✅ [{total_downloaded}] {paper_info['title'][:70]}")
                    else:
                        print(f"  ❌ {paper_info['title'][:70]}")

            with lock:
                save_metadata()

        if batch_count > 0:
            print(f"  → Downloaded {batch_count} papers for this query")

        # Mark query as completed
        completed_queries.add(query_text)
        save_state(idx + 1, cycle)

        # Brief cooldown between queries
        time.sleep(random.uniform(1, 3))

    # Cycle complete — reset completed queries for next cycle
    # (new papers may have been added to arXiv since last cycle)
    completed_queries.clear()
    resume_query_index = 0
    save_state(0, cycle)

    print(f"\n🔁 Cycle {cycle} complete. Total: {total_downloaded} papers.")
    print("Cooling down 60s before next cycle...\n")
    time.sleep(60)
