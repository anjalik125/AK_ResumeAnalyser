"""
Setup Helper — Qdrant Cloud + PostgreSQL
==========================================
Run this ONCE to:
1. Create the PostgreSQL database and tables
2. Verify Qdrant Cloud connection
3. Verify Azure Blob Storage connection

Usage:
    python setup.py
"""

import sys
import os

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def setup_postgres():
    """Create database and tables in PostgreSQL"""
    print("\n── PostgreSQL Setup ──────────────────────────────────")
    from config.settings import settings

    # First try connecting to the target database
    try:
        from indexing.postgres_store import get_postgres_store
        pg = get_postgres_store()
        stats = pg.get_stats()
        print(f"  ✓ Connected to PostgreSQL: {settings.POSTGRES_HOST}:{settings.POSTGRES_PORT}")
        print(f"  ✓ Database: {settings.POSTGRES_DB}")
        print(f"  ✓ Tables created. Candidates: {stats['total_candidates']}")
        return True
    except Exception as e:
        error_msg = str(e)
        if "does not exist" in error_msg:
            # Database doesn't exist — create it
            print(f"  Database '{settings.POSTGRES_DB}' not found. Creating...")
            return _create_database()
        else:
            print(f"  ✗ PostgreSQL error: {e}")
            print(f"\n  Troubleshooting:")
            print(f"  1. Make sure PostgreSQL is running on port {settings.POSTGRES_PORT}")
            print(f"  2. Check credentials in .env file")
            print(f"  3. If certificate error, ensure POSTGRES_SSLMODE=disable in .env")
            return False


def _create_database():
    """Create the database if it doesn't exist"""
    from config.settings import settings
    import psycopg2

    try:
        # Connect to default 'postgres' database to create our database
        conn = psycopg2.connect(
            host=settings.POSTGRES_HOST,
            port=settings.POSTGRES_PORT,
            user=settings.POSTGRES_USER,
            password=settings.POSTGRES_PASSWORD,
            dbname="postgres",
            sslmode=settings.POSTGRES_SSLMODE,
        )
        conn.autocommit = True
        cur = conn.cursor()
        cur.execute(f"CREATE DATABASE {settings.POSTGRES_DB}")
        cur.close()
        conn.close()
        print(f"  ✓ Created database: {settings.POSTGRES_DB}")

        # Now create tables
        from indexing.postgres_store import get_postgres_store
        pg = get_postgres_store()
        print(f"  ✓ Tables created successfully")
        return True
    except Exception as e:
        print(f"  ✗ Failed to create database: {e}")
        return False


def setup_qdrant():
    """Verify Qdrant Cloud connection"""
    print("\n── Qdrant Cloud Setup ───────────────────────────────")
    from config.settings import settings

    if not settings.QDRANT_CLOUD_URL or not settings.QDRANT_CLOUD_API_KEY:
        print("  ✗ Qdrant Cloud credentials not set!")
        print()
        print("  To set up Qdrant Cloud (FREE — 1GB):")
        print("  1. Go to https://cloud.qdrant.io")
        print("  2. Sign up with Google/GitHub/Email")
        print("  3. Click 'Create Cluster' → choose Free tier")
        print("  4. Copy the cluster URL and API key")
        print("  5. Paste them in your .env file:")
        print(f"     QDRANT_CLOUD_URL=https://your-cluster.cloud.qdrant.io:6333")
        print(f"     QDRANT_CLOUD_API_KEY=your-api-key-here")
        print()
        return False

    try:
        from indexing.vector_store import get_vector_store
        store = get_vector_store()
        stats = store.get_collection_stats()
        print(f"  ✓ Connected to Qdrant Cloud: {settings.QDRANT_CLOUD_URL}")
        print(f"  ✓ Collection '{settings.QDRANT_COLLECTION}': {stats['total_points']} vectors")
        return True
    except Exception as e:
        print(f"  ✗ Qdrant Cloud error: {e}")
        return False


def setup_blob():
    """Verify Azure Blob Storage connection"""
    print("\n── Azure Blob Storage ───────────────────────────────")
    from config.settings import settings

    if not settings.USE_BLOB_STORAGE:
        print("  ⊘ Blob storage disabled (using local files)")
        return True

    try:
        from parsers.blob_reader import get_blob_reader
        reader = get_blob_reader()
        count = reader.get_blob_count()
        print(f"  ✓ Connected to Azure Blob Storage")
        print(f"  ✓ Account: resumesearchstore")
        print(f"  ✓ Container: {settings.AZURE_BLOB_CONTAINER}")
        print(f"  ✓ Resume files found: {count}")
        return True
    except Exception as e:
        print(f"  ✗ Blob Storage error: {e}")
        return False


def main():
    print("=" * 55)
    print("  Resume Analyser POC — Setup")
    print("  All storage: Qdrant Cloud + PostgreSQL (no local)")
    print("=" * 55)

    pg_ok = setup_postgres()
    qdrant_ok = setup_qdrant()
    blob_ok = setup_blob()

    print("\n── Summary ──────────────────────────────────────────")
    print(f"  PostgreSQL:    {'✓ Ready' if pg_ok else '✗ Fix needed'}")
    print(f"  Qdrant Cloud:  {'✓ Ready' if qdrant_ok else '✗ Fix needed'}")
    print(f"  Blob Storage:  {'✓ Ready' if blob_ok else '✗ Fix needed'}")

    if pg_ok and qdrant_ok and blob_ok:
        print("\n  All systems ready! Run:")
        print("    python main.py              # Start API server")
        print("    python main.py index full   # Index all resumes")
    elif pg_ok and blob_ok and not qdrant_ok:
        print("\n  Set up Qdrant Cloud first (see instructions above)")
    else:
        print("\n  Fix the issues above, then run setup.py again")

    print("=" * 55)


if __name__ == "__main__":
    main()
