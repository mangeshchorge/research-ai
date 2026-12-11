import asyncio
import os
import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, StreamingResponse

from agent import generate_report, research_agent, run_agent
from schemas import ChatRequest, ChatResponse
from tools import get_verified_research_notes


@asynccontextmanager
async def lifespan(app: FastAPI):
    print("Starting Research AI server")
    yield
    print("Shutting down Research AI server")


app = FastAPI(
    title="Research AI Agent",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Frontend files can sit in a "frontend" folder or next to main.py
FRONTEND_DIR = "frontend" if os.path.isdir("frontend") else "."
FRONTEND_FILES = {"index.html", "app.js", "style.css"}


@app.get("/static/{name}")
async def static_file(name: str):
    if name not in FRONTEND_FILES:
        raise HTTPException(status_code=404, detail="Not found")
    return FileResponse(os.path.join(FRONTEND_DIR, name))


@app.get("/")
async def home():
    return FileResponse(os.path.join(FRONTEND_DIR, "index.html"))


@app.get("/health")
async def health():
    return {"status": "healthy"}


@app.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    if not request.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    try:
        result = await run_in_threadpool(run_agent, request.message)
        return ChatResponse(response=result)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@app.get("/research")
async def research(topic: str):
    if not topic.strip():
        raise HTTPException(status_code=400, detail="Topic parameter is required.")

    loop = asyncio.get_running_loop()
    queue = asyncio.Queue()

    def progress_callback(event):
        loop.call_soon_threadsafe(queue.put_nowait, event)

    def run_pipeline():
        # research_agent already writes the report and streams it; reuse it
        report = research_agent(user_request=topic, max_steps=15, progress_callback=progress_callback)
        if not report:
            raise ValueError("No verified findings collected during research.")
        return report

    async def event_stream():
        task = asyncio.create_task(asyncio.to_thread(run_pipeline))

        while True:
            if task.done() and queue.empty():
                break

            try:
                event = await asyncio.wait_for(queue.get(), timeout=0.5)
                yield f"data: {json.dumps(event)}\n\n"
            except asyncio.TimeoutError:
                continue

        try:
            await task  # the 'complete' event was already streamed by the agent
        except Exception as err:
            yield f"data: {json.dumps({'type': 'error', 'message': str(err)})}\n\n"

    return StreamingResponse(event_stream(), media_type="text/event-stream")a_type="text/event-stream")
