"""Shared model client for the Research AI agent.

Pick ONE way to run the model (set environment variables on Render):

1. Groq (FREE online, no card)      -> set GROQ_API_KEY      (MODEL default: openai/gpt-oss-120b)
2. Ollama Cloud (paid per token)    -> set OLLAMA_API_KEY    (MODEL e.g. gemma4:31b)
3. Local Ollama on your PC          -> set nothing           (MODEL default: qwen3:4b)

agent.py and tools.py call chat(...) exactly like ollama.chat(...), so the
rest of the code is unchanged whichever option you use.
"""
import inspect
import json
import os
from types import SimpleNamespace

GROQ_KEY = os.getenv("GROQ_API_KEY")
OLLAMA_KEY = os.getenv("OLLAMA_API_KEY")

if GROQ_KEY:
    PROVIDER = "groq"
    MODEL = os.getenv("MODEL", "openai/gpt-oss-120b")
else:
    from ollama import Client

    PROVIDER = "ollama"
    MODEL = os.getenv("MODEL", "qwen3:4b")
    _host = os.getenv("OLLAMA_HOST", "https://ollama.com" if OLLAMA_KEY else "http://localhost:11434")
    _client = Client(host=_host, headers={"Authorization": f"Bearer {OLLAMA_KEY}"} if OLLAMA_KEY else None)
    IS_CLOUD = "ollama.com" in _host


# ---------------------------------------------------------------- Groq (OpenAI-compatible)
def _tool_schema(func):
    """Turn a Python function into an OpenAI tool schema (name, docstring, typed args)."""
    from ollama._utils import convert_function_to_tool

    schema = convert_function_to_tool(func).model_dump(exclude_none=True)
    sig = inspect.signature(func)
    schema["function"]["parameters"]["required"] = [
        n for n, p in sig.parameters.items() if p.default is inspect.Parameter.empty
    ]
    return schema


def _to_openai_messages(messages):
    out, pending_ids = [], []
    for m in messages:
        if isinstance(m, dict):
            role = m.get("role")
            if role == "tool":
                call_id = pending_ids.pop(0) if pending_ids else "call_0"
                out.append({"role": "tool", "tool_call_id": call_id, "content": str(m.get("content", ""))})
            else:
                out.append({"role": role, "content": m.get("content", "")})
        else:  # an assistant message object returned by chat()
            entry = {"role": "assistant", "content": m.content or ""}
            if m.tool_calls:
                entry["tool_calls"] = [
                    {
                        "id": tc.id,
                        "type": "function",
                        "function": {"name": tc.function.name, "arguments": json.dumps(tc.function.arguments)},
                    }
                    for tc in m.tool_calls
                ]
                pending_ids = [tc.id for tc in m.tool_calls]
            out.append(entry)
    return out


def _groq_chat(model, messages, tools=None, options=None, **_ignored):
    import requests

    body = {"model": model, "messages": _to_openai_messages(messages)}
    if tools:
        body["tools"] = [_tool_schema(t) for t in tools]
    if options and "temperature" in options:
        body["temperature"] = options["temperature"]

    r = requests.post(
        "https://api.groq.com/openai/v1/chat/completions",
        headers={"Authorization": f"Bearer {GROQ_KEY}"},
        json=body,
        timeout=120,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Groq error {r.status_code}: {r.text[:300]}")
    msg = r.json()["choices"][0]["message"]

    calls = []
    for tc in msg.get("tool_calls") or []:
        try:
            args = json.loads(tc["function"].get("arguments") or "{}")
        except json.JSONDecodeError:
            args = {}
        calls.append(SimpleNamespace(id=tc["id"], function=SimpleNamespace(name=tc["function"]["name"], arguments=args)))

    message = SimpleNamespace(role="assistant", content=msg.get("content") or "", tool_calls=calls or None)
    return SimpleNamespace(message=message)


# ---------------------------------------------------------------- public entry point
def chat(**kwargs):
    kwargs.setdefault("model", MODEL)
    if PROVIDER == "groq":
        return _groq_chat(**kwargs)
    if IS_CLOUD:
        # Ollama Cloud models do not support structured outputs (format=json)
        kwargs.pop("format", None)
    return _client.chat(**kwargs)
