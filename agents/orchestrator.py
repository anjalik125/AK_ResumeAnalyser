"""
Agentic Orchestrator
=====================
The "brain" of the resume analyser. Interprets manager queries,
decides the search strategy, executes it, and returns formatted results.

This is an AGENTIC AI because it:
1. Understands intent (what the manager really wants)
2. Plans a strategy (which search pipeline to use)
3. Executes multi-step actions (expand → search → filter → rank)
4. Reflects on results (checks quality, retries if needed)
5. Provides explanations (why these candidates were chosen)

All WITHOUT requiring an LLM (uses rule-based reasoning = FREE).
Can optionally use LLM for complex natural-language queries.
"""

import re
import time
from typing import Dict, List
from loguru import logger

from config.settings import settings
from extractors.skill_taxonomy import get_taxonomy_engine
from search.hybrid_search import get_search_engine


class QueryAnalyzer:
    """
    Analyzes the manager's query to extract structured intent.
    Works WITHOUT an LLM — uses pattern matching + taxonomy.
    """

    # Pattern: "X years of Y" or "X+ years Y"
    EXPERIENCE_PATTERN = re.compile(
        r'(\d+)\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:experience\s+)?(?:in\s+)?',
        re.IGNORECASE,
    )

    # Pattern: minimum experience
    MIN_EXP_PATTERN = re.compile(
        r'(?:minimum|min|at\s*least)\s+(\d+)\s*(?:years?|yrs?)',
        re.IGNORECASE,
    )

    def analyze(self, query: str) -> Dict:
        """
        Parse a natural language query into structured search parameters.

        Examples:
            "dotnet developer" → {role: "dotnet developer", skills: [...]}
            "python developer with 5 years experience" → {role: ..., min_experience: 5}
            "find candidates who know C# and Azure" → {skills: ["C#", "Azure"]}
            "top 20 java developers" → {role: ..., top_k: 20}
        """
        q = query.strip()

        intent = {
            "original_query": query,
            "search_query": q,
            "intent_type": "skill_search",  # skill_search | role_search | experience_search
            "skills_requested": [],
            "min_experience": 0,
            "top_k": settings.TOP_K_RERANK,
            "filters": {},
        }

        # Extract experience requirement
        exp_match = self.EXPERIENCE_PATTERN.search(q)
        if exp_match:
            intent["min_experience"] = int(exp_match.group(1))
            intent["intent_type"] = "experience_search"

        min_exp_match = self.MIN_EXP_PATTERN.search(q)
        if min_exp_match:
            intent["min_experience"] = int(min_exp_match.group(1))

        # Extract top_k
        top_k_match = re.search(r'top\s+(\d+)', q, re.IGNORECASE)
        if top_k_match:
            intent["top_k"] = min(int(top_k_match.group(1)), 100)

        # Use taxonomy to identify skills
        taxonomy = get_taxonomy_engine()
        expanded = taxonomy.expand_query(q)
        intent["skills_requested"] = expanded["primary_skills"]

        # Determine intent type
        if expanded["primary_skills"]:
            intent["intent_type"] = "role_search" if len(expanded["primary_skills"]) > 1 else "skill_search"

        return intent


class ResumeAgent:
    """
    The main agentic orchestrator.
    Interprets queries, executes search strategies, and returns results.
    """

    def __init__(self):
        self.query_analyzer = QueryAnalyzer()
        self.search_engine = get_search_engine()
        self.taxonomy = get_taxonomy_engine()
        logger.info("ResumeAgent initialized")

    def handle_query(self, query: str) -> Dict:
        """
        Main entry point — handles any manager query.

        Flow:
        1. ANALYZE: Understand what the manager wants
        2. PLAN: Decide search strategy
        3. EXECUTE: Run hybrid search
        4. REFLECT: Check result quality
        5. RESPOND: Format and return results
        """
        start_time = time.time()

        # ── Step 1: ANALYZE ──────────────────────────────────
        intent = self.query_analyzer.analyze(query)
        logger.info(f"Agent analyzed query: {intent['intent_type']} | "
                     f"skills: {intent['skills_requested']} | "
                     f"min_exp: {intent['min_experience']}")

        # ── Step 2: PLAN ─────────────────────────────────────
        strategy = self._plan_strategy(intent)

        # ── Step 3: EXECUTE ──────────────────────────────────
        search_results = self.search_engine.search(
            query=intent["search_query"],
            top_k=intent["top_k"],
            use_reranking=strategy["use_reranking"],
            min_skills_match=strategy.get("min_skills_match", 0),
            experience_min_years=intent["min_experience"],
        )

        # ── Step 4: REFLECT ──────────────────────────────────
        reflection = self._reflect_on_results(search_results, intent)

        # If results are poor, retry with relaxed constraints
        if reflection["quality"] == "poor" and reflection["suggestion"] == "relax_filters":
            logger.info("Agent: Results poor, retrying with relaxed filters...")
            search_results = self.search_engine.search(
                query=intent["search_query"],
                top_k=intent["top_k"] * 2,
                use_reranking=True,
                min_skills_match=0,
                experience_min_years=0,
            )
            reflection = self._reflect_on_results(search_results, intent)

        # ── Step 5: RESPOND ──────────────────────────────────
        elapsed = round(time.time() - start_time, 2)

        response = {
            "query": query,
            "intent": intent,
            "results": search_results["candidates"],
            "total_found": search_results["total_found"],
            "expanded_skills": search_results["expanded_query"],
            "quality_assessment": reflection,
            "search_metadata": {
                **search_results["search_metadata"],
                "time_seconds": elapsed,
                "strategy": strategy,
            },
            "explanation": self._generate_explanation(query, search_results, intent),
        }

        logger.info(f"Agent responded: {search_results['total_found']} candidates in {elapsed}s")
        return response

    def _plan_strategy(self, intent: Dict) -> Dict:
        """Decide search strategy based on query analysis"""
        strategy = {
            "use_reranking": True,
            "min_skills_match": 0,
        }

        # For specific skill searches, require at least 1 skill match
        if intent["intent_type"] == "skill_search" and intent["skills_requested"]:
            strategy["min_skills_match"] = 1

        # For role searches with multiple skills, be lenient
        if intent["intent_type"] == "role_search":
            strategy["min_skills_match"] = 0

        return strategy

    def _reflect_on_results(self, results: Dict, intent: Dict) -> Dict:
        """Evaluate result quality — the 'reflection' step of agentic AI"""
        candidates = results.get("candidates", [])

        if not candidates:
            return {
                "quality": "poor",
                "reason": "No candidates found",
                "suggestion": "relax_filters",
            }

        # Check if top candidates have matching skills
        top_candidates = candidates[:5]
        avg_matching = sum(c.get("matching_skills_count", 0) for c in top_candidates) / len(top_candidates)

        if avg_matching == 0 and intent["skills_requested"]:
            return {
                "quality": "poor",
                "reason": "Top candidates have no matching skills",
                "suggestion": "relax_filters",
            }

        if avg_matching < 1:
            return {
                "quality": "fair",
                "reason": f"Low skill overlap (avg {avg_matching:.1f} matching skills)",
                "suggestion": "results_may_be_partial",
            }

        return {
            "quality": "good",
            "reason": f"Strong matches found (avg {avg_matching:.1f} matching skills)",
            "suggestion": None,
        }

    def _generate_explanation(self, query: str, results: Dict, intent: Dict) -> str:
        """Generate a human-readable explanation of the results"""
        total = results["total_found"]
        expanded = results["expanded_query"]
        primary = expanded.get("primary_skills", [])
        related = expanded.get("related_skills", [])[:5]

        explanation = f"Searched for: \"{query}\"\n"

        if primary:
            explanation += f"Primary skills identified: {', '.join(primary)}\n"
        if related:
            explanation += f"Related skills also searched: {', '.join(related)}\n"

        explanation += f"Found {total} matching candidate(s).\n"

        if total > 0:
            top = results["candidates"][0]
            explanation += (
                f"Top match: {top['candidate_name']} "
                f"(score: {top['relevance_score']:.2f}, "
                f"matching skills: {', '.join(top.get('matching_skills', [])[:5])})"
            )

        return explanation

    def get_stats(self) -> Dict:
        """Get system statistics from Qdrant Cloud + PostgreSQL"""
        from indexing.vector_store import get_vector_store
        from indexing.postgres_store import get_postgres_store

        store = get_vector_store()
        pg = get_postgres_store()
        return {
            "qdrant_cloud_stats": store.get_collection_stats(),
            "postgres_stats": pg.get_stats(),
            "taxonomy_skills": len(get_taxonomy_engine().alias_to_canonical),
        }

    def index_resumes(self, full_sync: bool = False) -> Dict:
        """Trigger resume indexing"""
        from indexing.pipeline import IndexingPipeline
        pipeline = IndexingPipeline()
        if full_sync:
            return pipeline.full_index()
        else:
            return pipeline.incremental_index()
