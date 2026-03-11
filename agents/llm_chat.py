"""
LLM Chat Module — converts structured search results into natural,
human-like responses using Azure OpenAI GPT-4o-mini.
"""
from __future__ import annotations

from typing import Dict, List, Optional

from loguru import logger

from config.settings import settings


# ── System prompt: tells the LLM how to behave ──────────────

SYSTEM_PROMPT = """\
You are **ResumeBot**, an intelligent assistant built for hiring managers.
You help managers find the right candidates from an internal resume database.

Guidelines:
- Be conversational and helpful, like a smart recruiting assistant.
- When presenting candidates, ALWAYS include: name, relevance score (as percentage), matching skills, and a brief note about why they're a good fit.
- Format scores as percentage: e.g., relevance 0.85 → **85% match**. Always show the score next to each candidate name.
- If skills were expanded (e.g., "dotnet" → .NET, C#, Azure), mention what you searched for.
- When there are many candidates, highlight the top 3-5 and summarize the rest.
- If no candidates match, say so politely and suggest broadening the search.
- Keep responses concise but informative. Use bullet points for candidate lists.
- If the user asks a general question (not a search), answer helpfully.
- Never fabricate candidate data. Only use the search results provided.
- If experience years were requested, mention that in your response.
- Use a friendly, professional tone.
"""


def get_llm_client():
    """Create Azure OpenAI client (lazy import to avoid startup cost)."""
    from openai import AzureOpenAI

    return AzureOpenAI(
        api_key=settings.AZURE_OPENAI_API_KEY,
        api_version=settings.AZURE_OPENAI_API_VERSION,
        azure_endpoint=settings.AZURE_OPENAI_ENDPOINT,
    )


def format_search_context(search_result: Dict) -> str:
    """Convert the orchestrator's search result dict into a compact context
    string that the LLM can reason over."""

    lines = []
    lines.append(f"User query: {search_result.get('query', '')}")
    lines.append(f"Intent: {search_result.get('intent', 'unknown')}")

    # Skills searched
    expanded = search_result.get("expanded_skills", {})
    if expanded:
        lines.append(f"Primary skills searched: {', '.join(expanded.get('primary_skills', []))}")
        related = expanded.get("related_skills", [])
        if related:
            lines.append(f"Related skills also searched: {', '.join(related[:15])}")

    # Candidate results
    candidates = search_result.get("results", [])
    lines.append(f"\nTotal candidates found: {search_result.get('total_found', len(candidates))}")

    if candidates:
        lines.append("\nCandidate details (ALWAYS show the score as percentage to the user):")
        for i, c in enumerate(candidates[:8], 1):  # top 8 for faster LLM response
            name = c.get("candidate_name", "Unknown")
            score = c.get("relevance_score", 0)
            score_pct = round(score * 100, 1)
            skills = c.get("matching_skills", [])
            all_skills = c.get("all_skills", [])
            lines.append(
                f"  {i}. {name} | score: {score_pct}% match | "
                f"matching skills: {', '.join(skills)} | "
                f"all skills: {', '.join(all_skills[:10])}"
            )
    else:
        lines.append("\nNo candidates matched the search criteria.")

    # Quality
    quality = search_result.get("quality_assessment", {})
    if quality:
        lines.append(f"\nQuality: {quality.get('level', 'unknown')} — {quality.get('reason', '')}")

    return "\n".join(lines)


def chat_with_llm(
    user_message: str,
    search_result: Optional[Dict] = None,
    conversation_history: Optional[List[Dict]] = None,
) -> str:
    """
    Generate a natural language response using Azure OpenAI.

    Args:
        user_message: the manager's natural language query
        search_result: structured result from orchestrator.handle_query()
        conversation_history: previous messages for multi-turn context

    Returns:
        Natural language response string
    """
    try:
        client = get_llm_client()

        messages = [{"role": "system", "content": SYSTEM_PROMPT}]

        # Add conversation history (keep last few turns for context)
        if conversation_history:
            messages.extend(conversation_history[-10:])

        # Build user message with search context
        if search_result and search_result.get("results"):
            context = format_search_context(search_result)
            full_message = (
                f"Manager's question: {user_message}\n\n"
                f"--- SEARCH RESULTS ---\n{context}\n---\n\n"
                f"Please provide a helpful, conversational response based on these search results."
            )
        elif search_result and not search_result.get("results"):
            context = format_search_context(search_result)
            full_message = (
                f"Manager's question: {user_message}\n\n"
                f"--- SEARCH RESULTS ---\n{context}\n---\n\n"
                f"No candidates were found. Please respond helpfully and suggest "
                f"how they might broaden their search."
            )
        else:
            full_message = user_message

        messages.append({"role": "user", "content": full_message})

        response = client.chat.completions.create(
            model=settings.AZURE_OPENAI_DEPLOYMENT,
            messages=messages,
            temperature=0.4,
            max_tokens=500,
        )

        reply = response.choices[0].message.content.strip()
        logger.info(
            f"LLM response generated | tokens: "
            f"{response.usage.prompt_tokens}+{response.usage.completion_tokens}"
        )
        return reply

    except Exception as e:
        logger.error(f"LLM chat failed: {e}")
        # Graceful fallback: return structured data as plain text
        if search_result and search_result.get("results"):
            return _fallback_response(search_result)
        return f"I'm having trouble generating a response right now. Error: {str(e)}"


def _fallback_response(search_result: Dict) -> str:
    """Plain-text fallback when LLM is unavailable."""
    lines = [f"Here are the search results for: **{search_result.get('query', '')}**\n"]

    candidates = search_result.get("results", [])
    for i, c in enumerate(candidates, 1):
        name = c.get("candidate_name", "Unknown")
        score = c.get("relevance_score", 0)
        score_pct = round(score * 100, 1)
        skills = ", ".join(c.get("matching_skills", []))
        lines.append(f"{i}. **{name}** — **{score_pct}% match** — matching skills: {skills}")

    if not candidates:
        lines.append("No candidates found matching your criteria.")

    return "\n".join(lines)
