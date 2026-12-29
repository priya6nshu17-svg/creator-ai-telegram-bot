"""Gemini-powered AI agents for the Creator AI Telegram Bot."""

from __future__ import annotations

import os
from typing import Any

from google import genai
from google.genai import types

_client: genai.Client | None = None


def _get_client() -> genai.Client:
    global _client
    if _client is None:
        api_key = os.getenv("GEMINI_API_KEY", "").strip()
        if not api_key:
            raise RuntimeError("GEMINI_API_KEY is missing. Set it in your .env or host environment.")
        _client = genai.Client(api_key=api_key)
    return _client


def _get_model() -> str:
    return os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip() or "gemini-2.5-flash"


def _profile_summary(client: dict[str, Any]) -> str:
    return (
        f"Creator Name: {client.get('name') or 'Creator'}\n"
        f"Instagram Handle: {client.get('ig_handle') or 'Not set yet'}\n"
        f"Niche: {client.get('niche') or 'General content creation'}\n"
        f"Target Audience: {client.get('audience') or 'Young adults on Instagram'}\n"
        f"Speaking Tone/Style: {client.get('tone') or 'friendly, simple, engaging'}\n"
        f"Main Goal: {client.get('goal') or 'grow followers and land brand collabs'}\n"
        f"Competitors: {client.get('competitors') or 'Not listed'}\n"
    )


def _generate(system_instruction: str, user_prompt: str, temperature: float = 0.7) -> str:
    genai_client = _get_client()
    response = genai_client.models.generate_content(
        model=_get_model(),
        contents=user_prompt,
        config=types.GenerateContentConfig(
            system_instruction=system_instruction,
            temperature=temperature,
        ),
    )
    text = (response.text or "").strip()
    if not text:
        return "I couldn't generate a response right now. Please try again in a moment."
    return text


def run_agent1_weekly_plan(client: dict[str, Any]) -> str:
    """Agent 1 (Sunday): Research summary + full 7-day Instagram content plan."""
    research = (client.get("sunday_research") or "").strip()
    research_block = (
        research
        if research
        else (
            "No custom weekly research notes were pasted yet. "
            "Use evergreen, high-performing Instagram Reel & Carousel strategies for this creator's niche."
        )
    )
    system = (
        "You are Agent 1: an Instagram Content Strategist and Trend Researcher. "
        "Write in clear, simple, practical English formatted cleanly for Telegram (use short sections, "
        "bullet points, and minimal emojis; avoid giant walls of text)."
    )
    prompt = (
        f"CREATOR PROFILE:\n{_profile_summary(client)}\n"
        f"WEEKLY RESEARCH / TRENDS / COMPETITOR NOTES:\n{research_block}\n\n"
        "Create this week's Sunday Content Pack with:\n"
        "1. Top 3 Trending Angles / Viral Ideas for this niche (short bullets).\n"
        "2. One quick Competitor / Format Lesson to apply this week.\n"
        "3. A complete 7-Day Content Plan (Monday through Sunday). For EACH day clearly include:\n"
        "   - Day name (e.g., Monday)\n"
        "   - Format (Reel / Carousel / Story)\n"
        "   - Topic & 1-line Hook\n"
        "   - Key action/CTA\n"
        "   - Best posting slot\n"
        "Keep it focused, actionable, and ready to shoot."
    )
    return _generate(system, prompt, temperature=0.75)


def run_agent1_daily_reminder(client: dict[str, Any], weekday_name: str) -> str:
    """Agent 1 (Daily): Short morning reminder based on the saved weekly plan."""
    plan = (client.get("weekly_plan") or "").strip()
    if not plan:
        return (
            f"Good morning! Today is {weekday_name}.\n\n"
            "Your weekly plan hasn't been generated yet. "
            "Send /setup to add your niche, or ask me directly for a video idea or script!"
        )
    system = (
        "You are Agent 1: a supportive Instagram Content Manager sending a short daily morning reminder "
        "on Telegram. Be energizing, concise, and super practical. Do not repeat the whole week."
    )
    prompt = (
        f"Today is {weekday_name}.\n\n"
        f"CREATOR PROFILE:\n{_profile_summary(client)}\n"
        f"THIS WEEK'S SAVED PLAN:\n{plan}\n\n"
        f"Write a short daily action checklist specifically for {weekday_name}:\n"
        "- Today's main post/task from the plan\n"
        "- 3 quick step-by-step actions for the full day (Prep -> Film/Post -> Engage)\n"
        "- Remind them they can reply here or type /script <topic> to get today's full script."
    )
    return _generate(system, prompt, temperature=0.6)


def run_agent2_chat_or_script(
    client: dict[str, Any],
    user_message: str,
    history: list[dict[str, str]] | None = None,
) -> str:
    """Agent 2 (Listener & Scriptwriter): Writes scripts and answers creator messages 24/7."""
    plan = (client.get("weekly_plan") or "").strip()
    history_lines = []
    for item in (history or [])[-8:]:
        role_label = "Creator" if item.get("role") == "user" else "Assistant"
        history_lines.append(f"{role_label}: {item.get('content', '')}")
    history_block = "\n".join(history_lines) if history_lines else "No previous messages."

    system = (
        "You are Agent 2: an expert Instagram Reels Scriptwriter and Personal Creator Assistant living inside Telegram. "
        "Listen carefully to the creator's message.\n"
        "- If they ask for a script (or give a topic), write a punchy, ready-to-shoot script with: "
        "  1) Strong 3-second Hook (spoken + on-screen text), "
        "  2) Short Body / Value points (natural spoken sentences), "
        "  3) Call to Action (CTA), "
        "  4) Short Caption + 5 relevant hashtags.\n"
        "- Match the creator's speaking tone and niche.\n"
        "- If they ask a general question, give a clear, practical, encouraging answer for Telegram."
    )
    prompt = (
        f"CREATOR PROFILE:\n{_profile_summary(client)}\n"
        f"CURRENT WEEKLY PLAN (for context):\n{plan or 'None saved yet'}\n\n"
        f"RECENT CHAT:\n{history_block}\n\n"
        f"NEW MESSAGE FROM CREATOR:\n{user_message}"
    )
    return _generate(system, prompt, temperature=0.75)


def run_agent3_brand_email(client: dict[str, Any], brand: dict[str, Any]) -> str:
    """Agent 3 (Daily 1/100): Personalized brand collaboration pitch email."""
    system = (
        "You are Agent 3: a Brand Partnerships Manager writing short, personalized, human-sounding "
        "collaboration pitch emails from an Instagram creator to a brand. "
        "Never sound robotic or desperate. Keep the email under 140 words so brand managers actually reply."
    )
    prompt = (
        f"CREATOR PROFILE:\n{_profile_summary(client)}\n"
        f"TARGET BRAND:\n"
        f"Brand Name: {brand.get('brand_name')}\n"
        f"Contact Email: {brand.get('email')}\n"
        f"Brand Niche: {brand.get('niche') or 'General'}\n"
        f"Extra Notes: {brand.get('notes') or 'None'}\n\n"
        "Output cleanly for Telegram:\n"
        "1. Brand Name & Email (so the creator can copy it easily)\n"
        "2. Subject Line (catchy & natural)\n"
        "3. Email Body (mention why the brand fits the creator's audience + 1 simple Reel collab idea + clear CTA)\n"
        "4. One 1-line tip for following up in 4 days."
    )
    return _generate(system, prompt, temperature=0.7)


def run_agent4_coach(client: dict[str, Any]) -> str:
    """Agent 4 (Wednesday only): Profile analysis and coaching advice."""
    insights = (client.get("wednesday_insights") or "").strip()
    insights_block = (
        insights
        if insights
        else (
            "No new Instagram Insights numbers were added this week. "
            "Give a focused mid-week growth audit checklist and 3 practical improvements tailored to their niche and goal."
        )
    )
    system = (
        "You are Agent 4: an honest, supportive Instagram Growth Coach sending the Wednesday Profile Analysis report "
        "on Telegram. Focus on clarity, numbers, and concrete actions the creator can take before Sunday."
    )
    prompt = (
        f"CREATOR PROFILE:\n{_profile_summary(client)}\n"
        f"PROFILE / INSIGHTS DATA:\n{insights_block}\n\n"
        "Write the Wednesday Coaching Report with:\n"
        "1. What's Working (keep doing this)\n"
        "2. What Needs Fixing (biggest bottleneck right now)\n"
        "3. 3 Clear Action Steps to test before Sunday\n"
        "4. One encouraging closing line."
    )
    return _generate(system, prompt, temperature=0.65)
