---
title: Diamond Academy Research AI
emoji: 🔎
colorFrom: indigo
colorTo: yellow
sdk: docker
app_port: 7860
pinned: false
---

# Research AI Agent (Day 21)

FastAPI + Ollama research agent: search, read, take notes, verify, write report.

Run locally: `pip install -r requirements.txt` then `uvicorn main:app --reload` (Ollama running with qwen3:4b).

Online (Hugging Face Space): add Secrets OLLAMA_API_KEY=<key>, MODEL=gemma4:31b
