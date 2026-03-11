"""
PostgreSQL Metadata Store
===========================
Stores all metadata, sync state, and candidate index in PostgreSQL.
NOTHING stored on local disk — fully cloud-based.

Tables:
- candidates:       Master candidate record (name, email, skills, etc.)
- processing_log:   Track which resumes have been processed
- sync_state:       Last blob storage sync timestamp
"""

import json
from datetime import datetime
from typing import Dict, List, Optional
from loguru import logger

from config.settings import settings


class PostgresStore:
    """
    PostgreSQL-based metadata store.
    Replaces all local JSON/disk-based state with proper cloud DB.
    """

    def __init__(self):
        import psycopg2
        from psycopg2.extras import RealDictCursor

        self.conn = psycopg2.connect(settings.POSTGRES_URL)
        self.conn.autocommit = True
        logger.info(f"PostgreSQL connected: {settings.POSTGRES_HOST}:{settings.POSTGRES_PORT}/{settings.POSTGRES_DB}")
        self._create_tables()

    def _create_tables(self):
        """Create tables if they don't exist"""
        with self.conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS candidates (
                    id              SERIAL PRIMARY KEY,
                    file_name       TEXT UNIQUE NOT NULL,
                    candidate_name  TEXT,
                    email           TEXT,
                    phone           TEXT,
                    skills          JSONB DEFAULT '[]',
                    skill_categories JSONB DEFAULT '{}',
                    education       JSONB DEFAULT '[]',
                    certifications  JSONB DEFAULT '[]',
                    experience_years JSONB DEFAULT '{}',
                    soft_skills     JSONB DEFAULT '[]',
                    total_skills    INTEGER DEFAULT 0,
                    raw_text_hash   TEXT,
                    chunk_count     INTEGER DEFAULT 0,
                    indexed_at      TIMESTAMPTZ DEFAULT NOW(),
                    updated_at      TIMESTAMPTZ DEFAULT NOW()
                );

                CREATE TABLE IF NOT EXISTS processing_log (
                    id              SERIAL PRIMARY KEY,
                    file_name       TEXT NOT NULL,
                    file_path       TEXT,
                    status          TEXT NOT NULL DEFAULT 'pending',
                    error_message   TEXT,
                    skills_found    INTEGER DEFAULT 0,
                    chunks_created  INTEGER DEFAULT 0,
                    processed_at    TIMESTAMPTZ DEFAULT NOW()
                );

                CREATE TABLE IF NOT EXISTS sync_state (
                    id              SERIAL PRIMARY KEY,
                    source          TEXT UNIQUE NOT NULL DEFAULT 'blob_storage',
                    last_sync       TIMESTAMPTZ,
                    files_synced    INTEGER DEFAULT 0,
                    updated_at      TIMESTAMPTZ DEFAULT NOW()
                );

                -- Index for fast skill-based lookups
                CREATE INDEX IF NOT EXISTS idx_candidates_skills
                    ON candidates USING GIN (skills);
                CREATE INDEX IF NOT EXISTS idx_candidates_name
                    ON candidates (candidate_name);
                CREATE INDEX IF NOT EXISTS idx_processing_log_status
                    ON processing_log (status);
            """)
        logger.info("PostgreSQL tables ensured")

    # ── Candidate Operations ─────────────────────────────────────────

    def upsert_candidate(self, metadata: Dict):
        """Insert or update a candidate record"""
        import psycopg2.extras

        with self.conn.cursor() as cur:
            cur.execute("""
                INSERT INTO candidates
                    (file_name, candidate_name, email, phone, skills,
                     skill_categories, education, certifications,
                     experience_years, soft_skills, total_skills,
                     raw_text_hash, chunk_count, updated_at)
                VALUES
                    (%(file_name)s, %(candidate_name)s, %(email)s, %(phone)s,
                     %(skills)s::jsonb, %(skill_categories)s::jsonb,
                     %(education)s::jsonb, %(certifications)s::jsonb,
                     %(experience_years)s::jsonb, %(soft_skills)s::jsonb,
                     %(total_skills)s, %(raw_text_hash)s, %(chunk_count)s, NOW())
                ON CONFLICT (file_name)
                DO UPDATE SET
                    candidate_name = EXCLUDED.candidate_name,
                    email = EXCLUDED.email,
                    phone = EXCLUDED.phone,
                    skills = EXCLUDED.skills,
                    skill_categories = EXCLUDED.skill_categories,
                    education = EXCLUDED.education,
                    certifications = EXCLUDED.certifications,
                    experience_years = EXCLUDED.experience_years,
                    soft_skills = EXCLUDED.soft_skills,
                    total_skills = EXCLUDED.total_skills,
                    raw_text_hash = EXCLUDED.raw_text_hash,
                    chunk_count = EXCLUDED.chunk_count,
                    updated_at = NOW()
            """, {
                "file_name": metadata.get("file_name", ""),
                "candidate_name": metadata.get("candidate_name", ""),
                "email": metadata.get("email", ""),
                "phone": metadata.get("phone", ""),
                "skills": json.dumps(metadata.get("skills", [])),
                "skill_categories": json.dumps(metadata.get("skill_categories", {})),
                "education": json.dumps(metadata.get("education", [])),
                "certifications": json.dumps(metadata.get("certifications", [])),
                "experience_years": json.dumps(metadata.get("experience_years", {})),
                "soft_skills": json.dumps(metadata.get("soft_skills", [])),
                "total_skills": metadata.get("total_skills", 0),
                "raw_text_hash": metadata.get("raw_text_hash", ""),
                "chunk_count": metadata.get("chunk_count", 0),
            })

    def get_all_candidates(self) -> List[Dict]:
        """Get all candidates from PostgreSQL"""
        from psycopg2.extras import RealDictCursor

        with self.conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute("""
                SELECT candidate_name, email, phone, skills, education,
                       certifications, experience_years, total_skills,
                       file_name, indexed_at
                FROM candidates
                ORDER BY updated_at DESC
            """)
            rows = cur.fetchall()

        return [dict(r) for r in rows]

    def search_candidates_by_skill(self, skills: List[str]) -> List[Dict]:
        """Search candidates whose skills overlap with the given list"""
        from psycopg2.extras import RealDictCursor

        # Use JSONB containment to find candidates with any of the skills
        with self.conn.cursor(cursor_factory=RealDictCursor) as cur:
            # Build a query that checks if any skill matches
            skill_conditions = " OR ".join(
                [f"skills @> %s::jsonb" for _ in skills]
            )
            params = [json.dumps([s]) for s in skills]

            cur.execute(f"""
                SELECT candidate_name, email, phone, skills, education,
                       certifications, experience_years, total_skills, file_name
                FROM candidates
                WHERE {skill_conditions}
                ORDER BY total_skills DESC
            """, params)
            rows = cur.fetchall()

        return [dict(r) for r in rows]

    def get_candidate_count(self) -> int:
        """Get total number of indexed candidates"""
        with self.conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM candidates")
            return cur.fetchone()[0]

    def delete_candidate(self, file_name: str):
        """Delete a candidate record"""
        with self.conn.cursor() as cur:
            cur.execute("DELETE FROM candidates WHERE file_name = %s", (file_name,))

    def find_candidate_by_email(self, email: str) -> Optional[Dict]:
        """Find an existing candidate record by email (for duplicate detection).
        Returns the candidate dict if found, else None."""
        if not email or not email.strip():
            return None
        with self.conn.cursor() as cur:
            cur.execute("""
                SELECT file_name, candidate_name, email
                FROM candidates
                WHERE LOWER(email) = LOWER(%s)
            """, (email.strip(),))
            row = cur.fetchone()
            if row:
                return {"file_name": row[0], "candidate_name": row[1], "email": row[2]}
        return None

    # ── Processing Log ───────────────────────────────────────────────

    def log_processing(self, file_name: str, file_path: str, status: str,
                       error_message: str = None, skills_found: int = 0,
                       chunks_created: int = 0):
        """Log a resume processing event"""
        with self.conn.cursor() as cur:
            cur.execute("""
                INSERT INTO processing_log
                    (file_name, file_path, status, error_message,
                     skills_found, chunks_created)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (file_name, file_path, status, error_message,
                  skills_found, chunks_created))

    def is_already_processed(self, file_name: str, text_hash: str) -> bool:
        """Check if a resume has already been processed (by content hash)"""
        with self.conn.cursor() as cur:
            cur.execute("""
                SELECT raw_text_hash FROM candidates
                WHERE file_name = %s
            """, (file_name,))
            row = cur.fetchone()
            if row and row[0] == text_hash:
                return True
        return False

    # ── Sync State ───────────────────────────────────────────────────

    def get_last_sync_time(self, source: str = "blob_storage") -> Optional[datetime]:
        """Get the last sync timestamp"""
        with self.conn.cursor() as cur:
            cur.execute(
                "SELECT last_sync FROM sync_state WHERE source = %s",
                (source,)
            )
            row = cur.fetchone()
            return row[0] if row else None

    def update_sync_time(self, source: str = "blob_storage", files_synced: int = 0):
        """Update the last sync timestamp"""
        with self.conn.cursor() as cur:
            cur.execute("""
                INSERT INTO sync_state (source, last_sync, files_synced, updated_at)
                VALUES (%s, NOW(), %s, NOW())
                ON CONFLICT (source)
                DO UPDATE SET last_sync = NOW(), files_synced = %s, updated_at = NOW()
            """, (source, files_synced, files_synced))

    # ── Stats ────────────────────────────────────────────────────────

    def get_stats(self) -> Dict:
        """Get database statistics"""
        with self.conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM candidates")
            candidate_count = cur.fetchone()[0]

            cur.execute("SELECT COUNT(*) FROM processing_log WHERE status = 'success'")
            success_count = cur.fetchone()[0]

            cur.execute("SELECT COUNT(*) FROM processing_log WHERE status = 'failed'")
            failed_count = cur.fetchone()[0]

            cur.execute("SELECT last_sync FROM sync_state WHERE source = 'blob_storage'")
            row = cur.fetchone()
            last_sync = row[0].isoformat() if row and row[0] else None

        return {
            "total_candidates": candidate_count,
            "processing_success": success_count,
            "processing_failed": failed_count,
            "last_blob_sync": last_sync,
        }

    def clear_all(self):
        """Clear all data (for testing)"""
        with self.conn.cursor() as cur:
            cur.execute("TRUNCATE candidates, processing_log, sync_state")
        logger.info("PostgreSQL tables cleared")

    def close(self):
        """Close the connection"""
        if self.conn:
            self.conn.close()


# Singleton
_store = None

def get_postgres_store() -> PostgresStore:
    global _store
    if _store is None:
        _store = PostgresStore()
    return _store
