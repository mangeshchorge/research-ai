"""Shared Ollama client.

Local (your PC):   nothing to set, uses http://localhost:11434 and qwen3:4b.
Online (hosted):   set OLLAMA_API_KEY=<your key> (cloud host is used automatically)
                   and MODEL to an Ollama Cloud model with tools, e.g. gemma4:31b
"""
import os
from ollama import Client

MODEL = os.getenv("MODEL", "qwen3:4b")
_key = os.getenv("OLLAMA_API_KEY")
# With an API key, default to Ollama Cloud; without one, local Ollama
_host = os.getenv("OLLAMA_HOST", "https://ollama.com" if _key else "http://localhost:11434")

_client = Client(host=_host, headers={"Authorization": f"Bearer {_key}"} if _key else None)


IS_CLOUD = "ollama.com" in _host


def chat(**kwargs):
    kwargs.setdefault("model", MODEL)
    if IS_CLOUD:
        # Ollama Cloud models do not support structured outputs (format=json)
        kwargs.pop("format", None)
    return _client.chat(**kwargs)
