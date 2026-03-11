"""
Resume Analyser POC — Main Entry Point
========================================
CLI commands:
    python main.py                  # Start API server (default)
    python main.py serve            # Start API server
    python main.py index full       # Full indexing from Blob Storage
    python main.py index incremental # Index only new/modified resumes
    python main.py search "query"   # Quick search from CLI
    python main.py stats            # Show system stats

All storage is cloud-based:
- Vectors  → Qdrant Cloud
- Metadata → PostgreSQL
- Resumes  → Azure Blob Storage
"""

import sys
import os
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def cmd_serve():
    """Start the FastAPI server"""
    import uvicorn
    from config.settings import settings

    print(f"Starting Resume Analyser API on port {settings.API_PORT}...")
    print(f"Docs: http://localhost:{settings.API_PORT}/docs")
    uvicorn.run(
        "api.endpoints:app",
        host=settings.API_HOST,
        port=settings.API_PORT,
        reload=True,
    )


def cmd_index(mode: str = "full"):
    """Run the indexing pipeline"""
    from parsers.blob_reader import get_blob_reader
    from indexing.pipeline import IndexingPipeline

    print(f"\n── Indexing ({mode}) ────────────────────────────────")
    start = time.time()

    # 1. Download resumes from Blob Storage
    reader = get_blob_reader()
    if mode == "full":
        files = reader.download_all()
    else:
        files = reader.download_new_and_modified()

    if not files:
        print("  No resume files to process.")
        return

    print(f"  Downloaded {len(files)} resume(s) from Blob Storage")

    # 2. Index via pipeline (parse → extract skills → chunk → embed → store)
    pipeline = IndexingPipeline()
    results = pipeline.process_batch(files)

    # 3. Cleanup temp files
    reader.cleanup_temp_files()

    elapsed = time.time() - start
    print(f"\n  ✓ Indexed {results['success']} resumes in {elapsed:.1f}s "
          f"({results['failed']} failed out of {len(files)})")

    # Show per-file summary
    for d in results["details"]:
        status = d.get("status", "unknown")
        fname = os.path.basename(d.get("file", ""))
        if status == "success":
            name = d.get("candidate_name", fname)
            print(f"    ✓ {name} — {d.get('chunks', 0)} chunks, {d.get('skills_found', 0)} skills")
        elif status == "skipped":
            print(f"    ⊘ {fname} — {d.get('reason', 'skipped')}")
        else:
            print(f"    ✗ {fname} — {d.get('reason', d.get('error', 'failed'))}")


def cmd_search(query: str):
    """Quick CLI search"""
    from agents.orchestrator import ResumeAgent

    print(f"\n── Search: '{query}' ─────────────────────────────────")
    agent = ResumeAgent()
    result = agent.handle_query(query)

    expanded = result.get("expanded_skills", {})
    primary = expanded.get("primary_skills", [])
    related = expanded.get("related_skills", [])[:5]
    print(f"\n  Strategy: {result.get('intent', {}).get('intent_type', 'N/A')}")
    print(f"  Primary skills: {', '.join(primary)}")
    if related:
        print(f"  Related skills: {', '.join(related)}")

    candidates = result.get("results", [])
    if not candidates:
        print("  No candidates found.")
        return

    print(f"\n  Top {len(candidates)} candidates:")
    print(f"  {'#':<4} {'Name':<25} {'Score':<8} {'Matched Skills'}")
    print(f"  {'─'*4} {'─'*25} {'─'*8} {'─'*35}")

    for i, c in enumerate(candidates, 1):
        name = (c.get("candidate_name") or c.get("file_name", "Unknown"))[:24]
        score = c.get("relevance_score", 0)
        skills = ", ".join(c.get("matching_skills", [])[:5])
        print(f"  {i:<4} {name:<25} {score:<8.3f} {skills}")

    quality = result.get("quality_assessment", {})
    if quality:
        print(f"\n  Quality: {quality.get('quality', 'N/A')} — {quality.get('reason', '')}")

    explanation = result.get("explanation", "")
    if explanation:
        print(f"\n  {explanation}")
    print()


def cmd_stats():
    """Show system statistics"""
    from agents.orchestrator import ResumeAgent

    print("\n── System Stats ──────────────────────────────────────")
    agent = ResumeAgent()
    stats = agent.get_stats()

    qdrant = stats.get("qdrant_cloud_stats", {})
    pg = stats.get("postgres_stats", {})
    taxonomy = stats.get("taxonomy_stats", {})

    print(f"\n  Qdrant Cloud:")
    print(f"    Vectors:     {qdrant.get('total_points', 'N/A')}")
    print(f"    Collection:  {qdrant.get('collection', 'N/A')}")

    print(f"\n  PostgreSQL:")
    print(f"    Candidates:  {pg.get('total_candidates', 'N/A')}")
    print(f"    Processed:   {pg.get('total_processed', 'N/A')}")

    print(f"\n  Skill Taxonomy:")
    print(f"    Groups:      {taxonomy.get('total_groups', 'N/A')}")
    print(f"    Skills:      {taxonomy.get('total_skills', 'N/A')}")
    print(f"    Roles:       {taxonomy.get('total_roles', 'N/A')}")
    print()


def main():
    if len(sys.argv) < 2 or sys.argv[1] == "serve":
        cmd_serve()
    elif sys.argv[1] == "index":
        mode = sys.argv[2] if len(sys.argv) > 2 else "full"
        cmd_index(mode)
    elif sys.argv[1] == "search":
        query = " ".join(sys.argv[2:]) if len(sys.argv) > 2 else ""
        if not query:
            print("Usage: python main.py search \"dotnet developer\"")
            sys.exit(1)
        cmd_search(query)
    elif sys.argv[1] == "stats":
        cmd_stats()
    else:
        print("Usage:")
        print("  python main.py                    # Start API server")
        print("  python main.py serve              # Start API server")
        print("  python main.py index full         # Full index")
        print("  python main.py index incremental  # Incremental index")
        print('  python main.py search "query"     # Quick search')
        print("  python main.py stats              # System stats")
        sys.exit(1)


if __name__ == "__main__":
    main()
