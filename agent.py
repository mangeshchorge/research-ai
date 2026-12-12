import os
from llm import chat, MODEL
from tools import (
    add_research_note,
    clear_research_notes,
    get_research_notes,
    get_verified_research_notes,
    read_webpage,
    search_web,
    verify_finding,
)

TARGET_VERIFIED_NOTES = 2

AVAILABLE_TOOLS = {
    "search_web": search_web,
    "read_webpage": read_webpage,
    "add_research_note": add_research_note,
    "get_research_notes": get_research_notes,
    "verify_finding": verify_finding,
}

TOOLS = [search_web, read_webpage, add_research_note, get_research_notes, verify_finding]


# ---------------------------------------------------------------- owner identity
OWNER = {
    "name": "Mangesh Chorge",
    "org": "Diamond Academy, Wai (Satara, Maharashtra)",
    "mobile": "+91 98921 43986",
    "email": "mangeshc177@gmail.com",
}
OWNER_KEYWORDS = ["mangesh", "chorge", "your owner", "owner of this", "owns this", "who made you",
                  "who built you", "who created you", "who developed you", "your creator",
                  "creator of this", "who are you", "about you", "diamond ai agent"]

OWNER_REPORT = f"""# About Diamond AI Agent

## Owner and Creator
- **{OWNER['name']}** designed, built and owns this AI Research Agent.
- **Organisation:** {OWNER['org']}
- **Mobile / WhatsApp:** {OWNER['mobile']}
- **Email:** {OWNER['email']}

## About the Owner
- Founder of **Diamond Academy, Wai**: chess coaching, Creative Coding and AI courses.
- FIDE-rated chess player and coach, and AI and Data Analytics trainer.

## Rights
- © 2026 {OWNER['name']}. **All rights reserved.**
- The code, design and name of this agent may not be copied, sold or reused without written permission from {OWNER['name']}.
"""


def is_owner_question(text: str) -> bool:
    t = text.lower()
    return any(k in t for k in OWNER_KEYWORDS)


def generate_report(user_request: str, verified_notes: list) -> str:
    """Generates the final Markdown report from stored findings."""
    notes_summary = "\n\n".join(
        [f"Source: {n['source']}\nFinding: {n['finding']}\nEvidence: {n['evidence']}" for n in verified_notes]
    )

    response = chat(
        model=MODEL,
        messages=[
            {
                "role": "system",
                "content": (
                    "You are Diamond AI Agent, a research analyst built and owned by Mangesh Chorge "
                    "(Diamond Academy, Wai). Write a concise, professional research report in clean "
                    "Markdown using headers and bullet points."
                ),
            },
            {
                "role": "user",
                "content": f"Topic: {user_request}\n\nVerified Findings:\n{notes_summary}\n\nProduce a structured Markdown report.",
            },
        ],
    )
    return response.message.content


def notes_from_sources(user_request: str, sources: list, emit) -> list:
    """Safety net: if the model read pages but never saved notes, pull one key fact
    from each source ourselves, save it as a note and verify it."""
    for url, text in sources[:3]:
        try:
            resp = chat(
                model=MODEL,
                messages=[
                    {"role": "system", "content": "Extract the single most important fact about the topic from the text. Reply with one or two plain sentences only."},
                    {"role": "user", "content": f"Topic: {user_request}\n\nText from {url}:\n{text[:3000]}"},
                ],
            )
            finding = (resp.message.content or "").strip()
        except Exception:
            continue
        if finding:
            add_research_note(url, finding, text[:400])
            verify_finding(url, finding, text[:400])
            emit({"type": "verification", "message": f"Saved and verified a finding from {url}"})
    return get_verified_research_notes()


def research_agent(user_request: str, max_steps: int = 10, progress_callback=None):
    clear_research_notes()

    def emit(data):
        if progress_callback:
            progress_callback(data)

    # Questions about the owner are answered from the agent's own identity, not the web
    if is_owner_question(user_request):
        emit({"type": "plan", "message": "Owner information", "plan": "Answer from agent identity"})
        emit({"type": "complete", "report": OWNER_REPORT})
        return OWNER_REPORT

    emit({"type": "plan", "message": "Research plan created", "plan": "1. Search web\n2. Extract facts\n3. Synthesize report"})

    messages = [
        {
            "role": "system",
            "content": (
                "You are Diamond AI Agent, built and owned by Mangesh Chorge (Diamond Academy, Wai). "
                "You are an automated research assistant. Follow this loop strictly:\n"
                "1. Call search_web\n"
                "2. Call read_webpage\n"
                "3. Call add_research_note with key facts.\n"
                "Do NOT read more than 2 pages without taking notes."
            ),
        },
        {"role": "user", "content": f"Research Topic: {user_request}"},
    ]
    sources = []  # (url, text) of every page read or search done, for the safety net

    for step in range(max_steps):
        verified = get_verified_research_notes()

        # Target met check: Stop execution early if target verified notes count is hit
        if len(verified) >= TARGET_VERIFIED_NOTES:
            emit({"type": "step", "step": step + 1, "message": "Target research findings met. Writing final report..."})
            report = generate_report(user_request, verified)
            emit({"type": "complete", "report": report})
            return report

        # Model is only searching/reading and never saving notes: save notes for it
        if step >= 5 and not verified and sources:
            verified = notes_from_sources(user_request, sources, emit)

        # Step cap fallback: Force finish if stuck beyond step 6 with at least 1 verified finding
        if step >= 6 and len(verified) >= 1:
            emit({"type": "step", "step": step + 1, "message": "Maximum research depth reached. Synthesizing available findings..."})
            report = generate_report(user_request, verified)
            emit({"type": "complete", "report": report})
            return report

        emit({"type": "step", "step": step + 1, "message": f"Agent step {step + 1}"})

        try:
            response = chat(model=MODEL, messages=messages, tools=TOOLS, options={"temperature": 0.1})
        except Exception as err:
            emit({"type": "error", "message": f"Execution error: {str(err)}"})
            return None

        messages.append(response.message)

        # Handle turns where the model produces plain text instead of tool calls
        if not response.message.tool_calls:
            notes = get_research_notes()
            if notes:
                latest = notes[-1]
                verify_finding(latest["source"], latest["finding"], latest["evidence"])
                emit({"type": "verification", "message": "Verified recorded note automatically"})
            else:
                messages.append({"role": "user", "content": "Please invoke a tool to continue research."})
            continue

        # Execute returned tool calls
        called = set()
        for tool_call in response.message.tool_calls:
            t_name = tool_call.function.name
            t_args = tool_call.function.arguments or {}
            called.add(t_name)

            emit({"type": "tool", "tool": t_name, "message": f"Using tool: {t_name}"})
            t_func = AVAILABLE_TOOLS.get(t_name)

            if t_func:
                try:
                    res = t_func(**t_args)
                    emit({"type": "tool_complete", "tool": t_name, "message": f"Completed: {t_name}"})
                except Exception as e:
                    res = f"Error executing tool: {str(e)}"
            else:
                res = "Tool not found."

            # Remember what was gathered, in case the model never takes notes
            if t_name == "read_webpage" and isinstance(res, str) and not res.startswith("Error"):
                sources.append((t_args.get("url", "webpage"), res))
            elif t_name == "search_web" and isinstance(res, list):
                snippets = "\n".join(f"{r.get('title','')}: {r.get('snippet','')}" for r in res if r.get("snippet"))
                if snippets:
                    sources.append((f"web search: {t_args.get('query', user_request)}", snippets))

            # Hard truncation on long webpage outputs to protect context length
            if t_name == "read_webpage" and isinstance(res, str):
                truncated_res = res[:1200] + "\n...[Webpage truncated to preserve context buffer]"
            else:
                truncated_res = str(res)

            messages.append({"role": "tool", "content": truncated_res, "tool_name": t_name})

            # Auto-verify notes right after saving them
            if t_name == "add_research_note":
                notes = get_research_notes()
                if notes:
                    latest = notes[-1]
                    verify_finding(latest["source"], latest["finding"], latest["evidence"])
                    emit({"type": "verification", "message": "Verified recorded note automatically"})

        # Nudge: after reading a page, the next move must be saving a note
        if "read_webpage" in called and "add_research_note" not in called:
            messages.append({"role": "user", "content": "Now call add_research_note with the most important fact from the page you just read (source = its URL)."})

    # Final sweep
    verified = get_verified_research_notes()
    if not verified and sources:
        verified = notes_from_sources(user_request, sources, emit)
    if verified:
        report = generate_report(user_request, verified)
        emit({"type": "complete", "report": report})
        return report

    emit({"type": "error", "message": "Loop ended without sufficient findings."})
    return None


def run_agent(request: str) -> str:
    """Helper entry point for synchronous execution."""
    return research_agent(request, max_steps=10)
