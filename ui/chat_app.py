"""
Resume Analyser — Chat UI for Hiring Managers
Streamlit-based conversational interface.

Run:  streamlit run ui/chat_app.py
"""
from __future__ import annotations

import sys
import os

# Ensure project root is on path
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import streamlit as st
from loguru import logger

# ── Page config ──────────────────────────────────────────────
st.set_page_config(
    page_title="Resume Analyser — AI Recruiting Assistant",
    page_icon="🔍",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── Custom CSS ───────────────────────────────────────────────
st.markdown("""
<style>
    /* Clean modern appearance */
    .stApp { background-color: #f8f9fa; }
    .main .block-container { max-width: 900px; padding-top: 2rem; }

    /* Chat message styling */
    .stChatMessage { border-radius: 12px; margin-bottom: 0.5rem; }

    /* Sidebar styling */
    [data-testid="stSidebar"] {
        background: linear-gradient(180deg, #1a1a2e 0%, #16213e 100%);
        color: white;
    }
    [data-testid="stSidebar"] .stMarkdown { color: #e0e0e0; }
    [data-testid="stSidebar"] h1,
    [data-testid="stSidebar"] h2,
    [data-testid="stSidebar"] h3 { color: #ffffff; }
</style>
""", unsafe_allow_html=True)


# ── Lazy-load heavy modules (cached) ────────────────────────
@st.cache_resource(show_spinner="Loading AI models (first time only)...")
def load_agent():
    """Load the orchestrator once, cache across sessions.
    Models are preloaded here so the first query is fast."""
    from agents.orchestrator import ResumeAgent
    agent = ResumeAgent()
    # Eagerly load all ML models + DB connections during startup
    agent.search_engine.warmup()
    return agent


# ── Sidebar ──────────────────────────────────────────────────
with st.sidebar:
    st.markdown("## 🔍 Resume Analyser")
    st.markdown("*AI-powered recruiting assistant*")
    st.markdown("---")

    # Skill taxonomy info
    st.markdown("### 🧠 Skill Taxonomy")
    st.markdown(
        "The system automatically expands your queries. "
        'For example, searching **"dotnet"** also finds candidates '
        "with **C#, ASP.NET, Azure, Entity Framework, LINQ** skills."
    )


# ── Main chat area ───────────────────────────────────────────
st.markdown("# 💼 Resume Analyser Chat")
st.markdown(
    "Ask me anything about candidates — I'll search the resume database "
    "and give you a human-friendly summary."
)

# Initialize chat history
if "messages" not in st.session_state:
    st.session_state.messages = [
        {
            "role": "assistant",
            "content": (
                "👋 Hi! I'm your AI recruiting assistant. "
                "I can search through our indexed resumes and "
                "help you find the right candidates.\n\n"
                "What are you looking for?"
            ),
        }
    ]

if "llm_history" not in st.session_state:
    st.session_state.llm_history = []

# Display existing messages
for msg in st.session_state.messages:
    with st.chat_message(msg["role"], avatar="🤖" if msg["role"] == "assistant" else "👤"):
        st.markdown(msg["content"])

# Chat input
query = st.chat_input("Ask about candidates...", key="chat_input")

if query:
    # Display user message
    with st.chat_message("user", avatar="👤"):
        st.markdown(query)
    st.session_state.messages.append({"role": "user", "content": query})

    # Display assistant response with streaming feel
    with st.chat_message("assistant", avatar="🤖"):
        status_placeholder = st.empty()
        response_placeholder = st.empty()

        # Step 1: Search
        status_placeholder.markdown(
            "🔍 *Searching resume database...*"
        )

        try:
            agent = load_agent()
            search_result = agent.handle_query(query)
        except Exception as e:
            logger.error(f"Search failed: {e}")
            search_result = None

        # Step 2: Generate response with LLM
        status_placeholder.markdown(
            "✨ *Generating response...*"
        )

        try:
            from agents.llm_chat import chat_with_llm

            reply = chat_with_llm(
                user_message=query,
                search_result=search_result,
                conversation_history=st.session_state.llm_history,
            )
        except Exception as e:
            logger.error(f"LLM response failed: {e}")
            # Fallback to structured response
            if search_result and search_result.get("results"):
                candidates = search_result["results"]
                lines = [f"I found **{len(candidates)}** candidates:\n"]
                for i, c in enumerate(candidates, 1):
                    name = c.get("candidate_name", "Unknown")
                    score = c.get("relevance_score", 0)
                    score_pct = round(score * 100, 1)
                    skills = ", ".join(c.get("matching_skills", []))
                    lines.append(f"{i}. **{name}** — **{score_pct}% match** — {skills}")
                reply = "\n".join(lines)
            else:
                reply = f"Sorry, I encountered an error: {str(e)}"

        status_placeholder.empty()
        response_placeholder.markdown(reply)

    # Save to chat history
    st.session_state.messages.append({"role": "assistant", "content": reply})
    st.session_state.llm_history.append({"role": "user", "content": query})
    st.session_state.llm_history.append({"role": "assistant", "content": reply})

    # Keep LLM history bounded
    if len(st.session_state.llm_history) > 10:
        st.session_state.llm_history = st.session_state.llm_history[-10:]
