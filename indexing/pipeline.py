"""
Chunking & Embedding Pipeline
===============================
Processes resumes: parse → extract skills → chunk → embed → store.
Optimized for batch processing (500 → 2,00,000 resumes).

Cost: $0 — uses open-source sentence-transformers locally.
"""

import hashlib
from typing import Dict, List, Tuple
from loguru import logger
from tqdm import tqdm

from config.settings import settings


class ResumeChunker:
    """
    Smart chunking that preserves semantic boundaries.
    Unlike simple token-window chunking, this preserves sections
    (Skills, Experience, Education) as coherent chunks.
    """

    SECTION_HEADERS = [
        "skills", "technical skills", "core competencies", "proficiency",
        "experience", "work experience", "professional experience", "employment",
        "education", "academic", "qualifications",
        "certifications", "certificates", "licenses",
        "projects", "key projects", "notable projects",
        "summary", "objective", "profile", "about",
        "achievements", "awards", "honors",
        "publications", "patents",
        "languages", "interests", "hobbies",
    ]

    def __init__(self):
        self.chunk_size = settings.CHUNK_SIZE
        self.chunk_overlap = settings.CHUNK_OVERLAP
        self.max_chunks = settings.MAX_CHUNKS_PER_RESUME

    def chunk_resume(self, text: str, metadata: Dict = None) -> List[Dict]:
        """
        Chunk a resume into semantically meaningful pieces.

        Strategy:
        1. Try section-based chunking first (preserves context)
        2. Fall back to sliding-window if sections can't be detected

        Each chunk includes:
        - text: the chunk content
        - chunk_type: "section" | "window"
        - section_name: detected section (if any)
        - position: chunk index within this resume
        - metadata: inherited from resume
        """
        if not text or len(text.strip()) < 20:
            return []

        # Try section-based chunking
        sections = self._detect_sections(text)

        if len(sections) >= 2:
            chunks = self._section_based_chunking(sections, metadata)
        else:
            chunks = self._sliding_window_chunking(text, metadata)

        # Also create a "full summary" chunk (first ~500 chars)
        summary_chunk = {
            "text": text[:800].strip(),
            "chunk_type": "summary",
            "section_name": "full_summary",
            "position": 0,
            "metadata": metadata or {},
        }
        chunks.insert(0, summary_chunk)

        # Cap at max chunks
        chunks = chunks[:self.max_chunks]

        # Assign unique IDs
        for i, chunk in enumerate(chunks):
            chunk["position"] = i
            chunk["chunk_id"] = self._make_chunk_id(chunk, metadata)

        return chunks

    def _detect_sections(self, text: str) -> List[Tuple[str, str]]:
        """Detect resume sections by header patterns"""
        import re

        sections = []
        lines = text.split('\n') if '\n' in text else text.split('. ')

        current_section = "header"
        current_text = []

        for line in lines:
            line_clean = line.strip().lower()
            # Remove common delimiters
            line_clean = line_clean.strip(':').strip('-').strip('|').strip()

            matched_section = None
            for header in self.SECTION_HEADERS:
                if line_clean == header or line_clean.startswith(header + " ") or line_clean.startswith(header + ":"):
                    matched_section = header
                    break
                # Also match "TECHNICAL SKILLS", "WORK EXPERIENCE", etc.
                words = line_clean.split()
                if len(words) <= 4:
                    for h in self.SECTION_HEADERS:
                        if h in line_clean:
                            matched_section = h
                            break
                if matched_section:
                    break

            if matched_section:
                # Save previous section
                if current_text:
                    sections.append((current_section, " ".join(current_text)))
                current_section = matched_section
                current_text = []
            else:
                if line.strip():
                    current_text.append(line.strip())

        # Save last section
        if current_text:
            sections.append((current_section, " ".join(current_text)))

        return sections

    def _section_based_chunking(self, sections: List[Tuple[str, str]], metadata: Dict) -> List[Dict]:
        """Create chunks from detected sections"""
        chunks = []

        for section_name, section_text in sections:
            if not section_text.strip():
                continue

            # If section is too long, split it further
            if len(section_text) > self.chunk_size * 4:  # rough char estimate
                sub_chunks = self._split_long_section(section_text)
                for i, sub_text in enumerate(sub_chunks):
                    chunks.append({
                        "text": sub_text,
                        "chunk_type": "section",
                        "section_name": section_name,
                        "position": len(chunks),
                        "metadata": metadata or {},
                    })
            else:
                chunks.append({
                    "text": section_text,
                    "chunk_type": "section",
                    "section_name": section_name,
                    "position": len(chunks),
                    "metadata": metadata or {},
                })

        return chunks

    def _sliding_window_chunking(self, text: str, metadata: Dict) -> List[Dict]:
        """Fallback: simple sliding window chunking"""
        words = text.split()
        chunks = []
        start = 0

        while start < len(words):
            end = min(start + self.chunk_size, len(words))
            chunk_text = " ".join(words[start:end])

            chunks.append({
                "text": chunk_text,
                "chunk_type": "window",
                "section_name": "unknown",
                "position": len(chunks),
                "metadata": metadata or {},
            })

            start += self.chunk_size - self.chunk_overlap

        return chunks

    def _split_long_section(self, text: str) -> List[str]:
        """Split a long section into sub-chunks"""
        words = text.split()
        sub_chunks = []
        start = 0

        while start < len(words):
            end = min(start + self.chunk_size, len(words))
            sub_chunks.append(" ".join(words[start:end]))
            start += self.chunk_size - self.chunk_overlap

        return sub_chunks

    def _make_chunk_id(self, chunk: Dict, metadata: Dict) -> str:
        """Generate a deterministic chunk ID"""
        source = f"{metadata.get('file_name', 'unknown')}_{chunk['position']}_{chunk['section_name']}"
        return hashlib.md5(source.encode()).hexdigest()


class EmbeddingEngine:
    """
    Generates embeddings using open-source sentence-transformers.
    Model: BAAI/bge-base-en-v1.5 — FREE, runs locally.
    Quality: ~95% of OpenAI Ada-002 on MTEB benchmark.
    """

    def __init__(self):
        self.model = None
        self._model_name = settings.EMBEDDING_MODEL
        self._dimension = settings.EMBEDDING_DIMENSION

    def _load_model(self):
        """Lazy-load the model (saves memory when not needed)"""
        if self.model is None:
            from sentence_transformers import SentenceTransformer
            logger.info(f"Loading embedding model: {self._model_name}")
            self.model = SentenceTransformer(self._model_name)
            logger.info(f"Embedding model loaded (dim={self._dimension})")

    def embed_text(self, text: str) -> List[float]:
        """Embed a single text string"""
        self._load_model()
        embedding = self.model.encode(text, normalize_embeddings=True)
        return embedding.tolist()

    def embed_batch(self, texts: List[str], batch_size: int = 64) -> List[List[float]]:
        """
        Embed a batch of texts efficiently.
        Uses GPU if available, CPU otherwise.
        batch_size=64 balances speed vs memory for large volumes.
        """
        self._load_model()
        embeddings = self.model.encode(
            texts,
            batch_size=batch_size,
            show_progress_bar=True,
            normalize_embeddings=True,
        )
        return embeddings.tolist()

    @property
    def dimension(self) -> int:
        return self._dimension


class IndexingPipeline:
    """
    End-to-end pipeline: Resume Files → Parsed → Skilled → Chunked → Embedded → Stored.
    Stores vectors in Qdrant Cloud, metadata in PostgreSQL. NOTHING on local disk.
    """

    def __init__(self):
        self.chunker = ResumeChunker()
        self.embedder = EmbeddingEngine()
        self._skill_extractor = None
        self._vector_store = None
        self._pg_store = None

    @property
    def skill_extractor(self):
        if self._skill_extractor is None:
            from extractors.skill_extractor import SkillExtractor
            self._skill_extractor = SkillExtractor()
        return self._skill_extractor

    @property
    def vector_store(self):
        if self._vector_store is None:
            from indexing.vector_store import get_vector_store
            self._vector_store = get_vector_store()
        return self._vector_store

    @property
    def pg_store(self):
        if self._pg_store is None:
            from indexing.postgres_store import get_postgres_store
            self._pg_store = get_postgres_store()
        return self._pg_store

    def process_single_resume(self, file_path: str) -> Dict:
        """Process a single resume through the full pipeline"""
        from parsers.resume_parser import parse_resume
        from pathlib import Path

        # 1. Parse
        parsed = parse_resume(file_path)
        if not parsed["parse_success"]:
            logger.warning(f"Skipping unparseable resume: {file_path}")
            self.pg_store.log_processing(
                file_name=parsed["file_name"], file_path=file_path,
                status="failed", error_message="parse_failed"
            )
            return {"status": "failed", "reason": "parse_failed", "file": file_path}

        # 2. Check if already processed (skip duplicates)
        text_hash = hashlib.md5(parsed["raw_text"].encode()).hexdigest()
        if self.pg_store.is_already_processed(parsed["file_name"], text_hash):
            logger.info(f"Skipping (unchanged): {parsed['file_name']}")
            return {"status": "skipped", "reason": "unchanged", "file": file_path}

        # 2b. Email-based duplicate detection
        #     If a candidate re-applies with a NEW filename but the SAME email,
        #     remove the old record so the latest resume replaces it.
        candidate_email = parsed.get("email", "").strip()
        if candidate_email:
            existing = self.pg_store.find_candidate_by_email(candidate_email)
            if existing and existing["file_name"] != parsed["file_name"]:
                old_file = existing["file_name"]
                logger.info(
                    f"Duplicate detected by email ({candidate_email}): "
                    f"replacing old '{old_file}' with new '{parsed['file_name']}'"
                )
                # Remove old vectors + old DB record
                self.vector_store.delete_candidate(old_file)
                self.pg_store.delete_candidate(old_file)

        # 3. Extract skills
        skills_data = self.skill_extractor.extract_skills(parsed["raw_text"])

        # 4. Build metadata
        metadata = {
            "file_name": parsed["file_name"],
            "file_path": parsed["file_path"],
            "candidate_name": parsed["candidate_name"],
            "email": parsed["email"],
            "phone": parsed["phone"],
            "skills": [s["skill"] for s in skills_data["technical_skills"]],
            "skill_categories": skills_data["skill_categories"],
            "experience_years": skills_data["experience_years"],
            "education": [e["degree"] for e in skills_data["education"]],
            "certifications": skills_data["certifications"],
            "soft_skills": skills_data["soft_skills"],
            "total_skills": skills_data["total_skills_found"],
            "raw_text_hash": text_hash,
        }

        # 5. Chunk
        chunks = self.chunker.chunk_resume(parsed["raw_text"], metadata)

        # 6. Embed
        chunk_texts = [c["text"] for c in chunks]
        embeddings = self.embedder.embed_batch(chunk_texts)

        # 7. Prepare for storage
        for chunk, embedding in zip(chunks, embeddings):
            chunk["embedding"] = embedding

        # 8. Store vectors in Qdrant Cloud
        self.vector_store.upsert_resume_chunks(chunks, metadata)

        # 9. Store metadata in PostgreSQL
        metadata["chunk_count"] = len(chunks)
        self.pg_store.upsert_candidate(metadata)
        self.pg_store.log_processing(
            file_name=parsed["file_name"], file_path=file_path,
            status="success", skills_found=skills_data["total_skills_found"],
            chunks_created=len(chunks)
        )

        logger.info(
            f"Indexed: {parsed['candidate_name'] or parsed['file_name']} "
            f"({len(chunks)} chunks, {skills_data['total_skills_found']} skills) "
            f"→ Qdrant Cloud + PostgreSQL"
        )

        return {
            "status": "success",
            "file": file_path,
            "candidate_name": parsed["candidate_name"],
            "chunks": len(chunks),
            "skills_found": skills_data["total_skills_found"],
            "skills": metadata["skills"],
        }

    def process_batch(self, file_paths: List[str]) -> Dict:
        """
        Process a batch of resumes.
        Handles batching for memory efficiency.
        """
        results = {"success": 0, "failed": 0, "details": []}
        batch_size = settings.BATCH_SIZE

        logger.info(f"Processing {len(file_paths)} resumes in batches of {batch_size}")

        for i in range(0, len(file_paths), batch_size):
            batch = file_paths[i:i + batch_size]
            logger.info(f"Batch {i // batch_size + 1}: processing {len(batch)} resumes...")

            for fp in tqdm(batch, desc=f"Batch {i // batch_size + 1}"):
                try:
                    result = self.process_single_resume(fp)
                    results["details"].append(result)
                    if result["status"] == "success":
                        results["success"] += 1
                    else:
                        results["failed"] += 1
                except Exception as e:
                    logger.error(f"Error processing {fp}: {e}")
                    results["failed"] += 1
                    results["details"].append({
                        "status": "error",
                        "file": fp,
                        "error": str(e),
                    })

        logger.info(
            f"Pipeline complete: {results['success']} success, "
            f"{results['failed']} failed out of {len(file_paths)} resumes"
        )
        return results

    def full_index(self) -> Dict:
        """
        Full indexing run — downloads all resumes and indexes them.
        Use for first-time setup.
        """
        from parsers.resume_parser import get_resume_files_full_sync
        files = get_resume_files_full_sync()
        return self.process_batch(files)

    def incremental_index(self) -> Dict:
        """
        Incremental indexing — only processes new/modified resumes.
        Use for weekly runs to keep costs low.
        """
        from parsers.resume_parser import get_resume_files
        files = get_resume_files()
        if not files:
            logger.info("No new/modified resumes to process")
            return {"success": 0, "failed": 0, "details": []}
        return self.process_batch(files)
