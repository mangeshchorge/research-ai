import asyncio
import os
import json
from contextlib import asynccontextmanager

import uuid
from collections import OrderedDict

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, Response, StreamingResponse
from pydantic import BaseModel

from agent import generate_report, research_agent, run_agent
from schemas import ChatRequest, ChatResponse
from tools import get_verified_research_notes
from docs import extract_text, markdown_to_pdf
from media import make_audio, make_video
from llm import chat, MODEL

DOCS = OrderedDict()   # uploaded documents: doc_id -> {"name", "text"}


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
async def chat_endpoint(request: ChatRequest):
    if not request.message.strip():
        raise HTTPException(status_code=400, detail="Message cannot be empty.")

    try:
        result = await run_in_threadpool(run_agent, request.message)
        return ChatResponse(response=result)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------- NEW: upload a document
@app.post("/upload")
async def upload(file: UploadFile = File(...)):
    data = await file.read()
    if len(data) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="File is larger than 10 MB.")
    try:
        text = await run_in_threadpool(extract_text, file.filename, data)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    doc_id = uuid.uuid4().hex[:12]
    DOCS[doc_id] = {"name": file.filename, "text": text}
    while len(DOCS) > 30:
        DOCS.popitem(last=False)
    return {"doc_id": doc_id, "name": file.filename, "chars": len(text)}


def document_report(topic: str, doc: dict) -> str:
    """Write the report straight from the uploaded document (no web search needed)."""
    text = doc["text"][:14000]
    response = chat(
        model=MODEL,
        messages=[
            {"role": "system", "content": (
                "You are Diamond AI Agent, a research analyst built and owned by Mangesh Chorge "
                "(Diamond Academy, Wai). Read the user's document and write a clear, professional report in "
                "Markdown with headings, bullet points and tables where useful. Use only facts from the document; "
                "say when something is not in it.")},
            {"role": "user", "content": f"Task: {topic}\n\nDocument: {doc['name']}\n---\n{text}\n---"},
        ],
    )
    return response.message.content


class PdfRequest(BaseModel):
    title: str = "Diamond AI Agent Report"
    markdown: str


# ---------------------------------------------------------------- NEW: download any report as PDF
@app.post("/pdf")
async def pdf(req: PdfRequest):
    if not req.markdown.strip():
        raise HTTPException(status_code=400, detail="Nothing to download yet.")
    data = await run_in_threadpool(markdown_to_pdf, req.title, req.markdown)
    return Response(content=data, media_type="application/pdf",
                    headers={"Content-Disposition": 'attachment; filename="Diamond_AI_Report.pdf"'})


class MediaRequest(BaseModel):
    title: str = "Diamond AI Agent Report"
    markdown: str
    lang: str = "en"   # en, en-f, hi, mr


# ---------------------------------------------------------------- NEW: report as MP3 audio
@app.post("/audio")
async def audio(req: MediaRequest):
    if not req.markdown.strip():
        raise HTTPException(status_code=400, detail="Nothing to read yet.")
    try:
        data = await run_in_threadpool(make_audio, req.title, req.markdown, req.lang)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Audio failed: {exc}")
    return Response(content=data, media_type="audio/mpeg",
                    headers={"Content-Disposition": 'attachment; filename="Diamond_AI_Audio.mp3"'})


# ---------------------------------------------------------------- NEW: report as MP4 explainer video
@app.post("/video")
async def video(req: MediaRequest):
    if not req.markdown.strip():
        raise HTTPException(status_code=400, detail="Nothing to turn into a video yet.")
    try:
        data = await run_in_threadpool(make_video, req.title, req.markdown, req.lang)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Video failed: {exc}")
    return Response(content=data, media_type="video/mp4",
                    headers={"Content-Disposition": 'attachment; filename="Diamond_AI_Video.mp4"'})


@app.get("/research")
async def research(topic: str, doc_id: str = ""):
    if not topic.strip():
        raise HTTPException(status_code=400, detail="Topic parameter is required.")
    doc = DOCS.get(doc_id) if doc_id else None

    loop = asyncio.get_running_loop()
    queue = asyncio.Queue()

    def progress_callback(event):
        loop.call_soon_threadsafe(queue.put_nowait, event)

    def run_pipeline():
        if doc:
            progress_callback({"type": "plan", "message": "Reading your document", "plan": "Read document, write report"})
            progress_callback({"type": "step", "message": f"Reading {doc['name']}"})
            report = document_report(topic, doc)
            progress_callback({"type": "complete", "report": report})
            return report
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

    return StreamingResponse(event_stream(), media_type="text/event-stream")