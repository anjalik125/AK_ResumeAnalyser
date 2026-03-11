"""
Vector Store — Qdrant Cloud
==============================
All vectors stored in Qdrant Cloud (https://cloud.qdrant.io).
NOTHING stored locally — no memory, no disk.

Free tier: 1GB storage, enough for ~50K resume chunks.
Paid: $25/month for 4GB (enough for 2 lakh resumes).
"""

import uuid
from typing import Dict, List, Optional
from loguru import logger

from config.settings import settings


class VectorStore:
    """
    Qdrant Cloud vector store for resume chunks.
    Supports:
    - Upsert (insert or update)
    - Semantic search with filtering
    - Payload-based filtered search (by skills, education, etc.)
    """

    def __init__(self):
        from qdrant_client import QdrantClient

        if not settings.QDRANT_CLOUD_URL or not settings.QDRANT_CLOUD_API_KEY:
            raise ValueError(
                "Qdrant Cloud credentials missing!\n"
                "Set QDRANT_CLOUD_URL and QDRANT_CLOUD_API_KEY in your .env file.\n"
                "Get a free cluster at https://cloud.qdrant.io"
            )

        self.client = QdrantClient(
            url=settings.QDRANT_CLOUD_URL,
            api_key=settings.QDRANT_CLOUD_API_KEY,
        )
        logger.info(f"Connected to Qdrant Cloud: {settings.QDRANT_CLOUD_URL}")

        self._ensure_collection()

    def _ensure_collection(self):
        """Create the collection if it doesn't exist"""
        from qdrant_client.models import Distance, VectorParams

        collections = [c.name for c in self.client.get_collections().collections]
        if settings.QDRANT_COLLECTION not in collections:
            self.client.create_collection(
                collection_name=settings.QDRANT_COLLECTION,
                vectors_config=VectorParams(
                    size=settings.EMBEDDING_DIMENSION,
                    distance=Distance.COSINE,
                ),
            )
            # Create payload indexes for fast filtered search
            self.client.create_payload_index(
                collection_name=settings.QDRANT_COLLECTION,
                field_name="skills",
                field_schema="keyword",
            )
            self.client.create_payload_index(
                collection_name=settings.QDRANT_COLLECTION,
                field_name="candidate_name",
                field_schema="keyword",
            )
            self.client.create_payload_index(
                collection_name=settings.QDRANT_COLLECTION,
                field_name="chunk_type",
                field_schema="keyword",
            )
            self.client.create_payload_index(
                collection_name=settings.QDRANT_COLLECTION,
                field_name="file_name",
                field_schema="keyword",
            )
            logger.info(f"Created Qdrant collection '{settings.QDRANT_COLLECTION}' "
                         f"(dim={settings.EMBEDDING_DIMENSION}, cosine)")

    def upsert_resume_chunks(self, chunks: List[Dict], metadata: Dict):
        """
        Store resume chunks with embeddings and metadata.
        Uses deterministic IDs so re-indexing the same resume updates (not duplicates).
        """
        from qdrant_client.models import PointStruct

        points = []
        for chunk in chunks:
            point_id = str(uuid.uuid5(uuid.NAMESPACE_DNS, chunk.get("chunk_id", str(uuid.uuid4()))))

            payload = {
                "text": chunk["text"],
                "chunk_type": chunk.get("chunk_type", "unknown"),
                "section_name": chunk.get("section_name", "unknown"),
                "position": chunk.get("position", 0),
                # Resume-level metadata (denormalized for fast filtering)
                "candidate_name": metadata.get("candidate_name", ""),
                "file_name": metadata.get("file_name", ""),
                "file_path": metadata.get("file_path", ""),
                "email": metadata.get("email", ""),
                "phone": metadata.get("phone", ""),
                "skills": metadata.get("skills", []),
                "skill_categories": metadata.get("skill_categories", {}),
                "education": metadata.get("education", []),
                "certifications": metadata.get("certifications", []),
                "experience_years": metadata.get("experience_years", {}),
                "total_skills": metadata.get("total_skills", 0),
            }

            points.append(PointStruct(
                id=point_id,
                vector=chunk["embedding"],
                payload=payload,
            ))

        self.client.upsert(
            collection_name=settings.QDRANT_COLLECTION,
            points=points,
        )

    def semantic_search(
        self,
        query_vector: List[float],
        top_k: int = None,
        skill_filter: List[str] = None,
    ) -> List[Dict]:
        """
        Semantic vector search with optional skill-based pre-filtering.

        Args:
            query_vector: Embedding of the search query
            top_k: Number of results
            skill_filter: Only return candidates with ANY of these skills
        """
        from qdrant_client.models import Filter, FieldCondition, MatchAny

        top_k = top_k or settings.TOP_K_RETRIEVAL

        # Build filter
        query_filter = None
        if skill_filter:
            query_filter = Filter(
                should=[
                    FieldCondition(
                        key="skills",
                        match=MatchAny(any=skill_filter),
                    )
                ]
            )

        response = self.client.query_points(
            collection_name=settings.QDRANT_COLLECTION,
            query=query_vector,
            query_filter=query_filter,
            limit=top_k,
            with_payload=True,
        )

        return [
            {
                "id": str(r.id),
                "score": r.score,
                "text": r.payload.get("text", ""),
                "candidate_name": r.payload.get("candidate_name", ""),
                "file_name": r.payload.get("file_name", ""),
                "skills": r.payload.get("skills", []),
                "email": r.payload.get("email", ""),
                "phone": r.payload.get("phone", ""),
                "chunk_type": r.payload.get("chunk_type", ""),
                "section_name": r.payload.get("section_name", ""),
                "education": r.payload.get("education", []),
                "certifications": r.payload.get("certifications", []),
                "experience_years": r.payload.get("experience_years", {}),
                "payload": r.payload,
            }
            for r in response.points
        ]

    def get_collection_stats(self) -> Dict:
        """Get stats about the indexed collection"""
        info = self.client.get_collection(settings.QDRANT_COLLECTION)
        return {
            "collection": settings.QDRANT_COLLECTION,
            "total_points": info.points_count,
            "indexed_vectors": getattr(info, 'indexed_vectors_count', None) or info.points_count,
            "status": info.status.value if hasattr(info.status, 'value') else str(info.status),
        }

    def delete_candidate(self, file_name: str):
        """Delete all chunks for a specific candidate"""
        from qdrant_client.models import Filter, FieldCondition, MatchValue

        self.client.delete(
            collection_name=settings.QDRANT_COLLECTION,
            points_selector=Filter(
                must=[
                    FieldCondition(
                        key="file_name",
                        match=MatchValue(value=file_name),
                    )
                ]
            ),
        )
        logger.info(f"Deleted all chunks for: {file_name}")

    def clear_all(self):
        """Delete the entire collection and recreate it"""
        self.client.delete_collection(settings.QDRANT_COLLECTION)
        self._ensure_collection()
        logger.info("Collection cleared and recreated")


# Singleton
_store = None

def get_vector_store() -> VectorStore:
    global _store
    if _store is None:
        _store = VectorStore()
    return _store
