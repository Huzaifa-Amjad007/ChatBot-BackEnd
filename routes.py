# backend/routes.py
import json, httpx, os
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from database import get_db
from models import ChatSession, Message
from fastapi import HTTPException


router = APIRouter()
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434") + "/api/chat"
MODEL_NAME = "llama3.2:3b"

# ---------- Sessions ----------

@router.post("/api/sessions")
def create_session(db: Session = Depends(get_db)):
    session = ChatSession(title="New Chat")
    db.add(session)
    db.commit()
    db.refresh(session)
    return {"id": str(session.id), "title": session.title}

@router.get("/api/sessions")
def list_sessions(db: Session = Depends(get_db)):
    sessions = db.query(ChatSession).order_by(ChatSession.created_at.desc()).all()
    return [{"id": str(s.id), "title": s.title} for s in sessions]

@router.get("/api/sessions/{session_id}/messages")
def get_messages(session_id: str, db: Session = Depends(get_db)):
    msgs = db.query(Message).filter(Message.session_id == session_id).order_by(Message.created_at).all()
    return [{"role": m.role, "content": m.content} for m in msgs]

@router.delete("/api/sessions/{session_id}")
def delete_session(session_id: str, db: Session = Depends(get_db)):
    session = db.query(ChatSession).filter(ChatSession.id == session_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    db.delete(session)   # triggers cascade, deletes messages first
    db.commit()
    return {"ok": True}

# ---------- Chat streaming ----------

@router.post("/api/chat/stream")
async def chat_stream(payload: dict, db: Session = Depends(get_db)):
    session_id = payload["session_id"]
    user_message = payload["message"]

    db.add(Message(session_id=session_id, role="user", content=user_message))
    db.commit()

    history = db.query(Message).filter(Message.session_id == session_id).order_by(Message.created_at).all()
    ollama_messages = [{"role": m.role, "content": m.content} for m in history]

    async def event_generator():
        full_response = ""
        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream(
                "POST", OLLAMA_URL,
                json={"model": MODEL_NAME, "messages": ollama_messages, "stream": True},
            ) as response:
                async for line in response.aiter_lines():
                    if not line:
                        continue
                    chunk = json.loads(line)
                    token = chunk.get("message", {}).get("content", "")
                    if token:
                        full_response += token
                        yield f"data: {json.dumps({'token': token})}\n\n"
                    if chunk.get("done"):
                        break

        db.add(Message(session_id=session_id, role="assistant", content=full_response))
        db.commit()
        yield f"data: {json.dumps({'done': True})}\n\n"

    return StreamingResponse(event_generator(), media_type="text/event-stream")

# ---------- Title generation ----------

@router.post("/api/sessions/{session_id}/generate-title")
async def generate_title(session_id: str, db: Session = Depends(get_db)):
    first_msg = db.query(Message).filter(Message.session_id == session_id).order_by(Message.created_at).first()
    if not first_msg:
        return {"title": "New Chat"}

    async with httpx.AsyncClient() as client:
        resp = await client.post(OLLAMA_URL, json={
            "model": MODEL_NAME,
            "messages": [{
                "role": "user",
                "content": f"Reply with ONLY a 3-5 word title (no quotes, no punctuation) summarizing this message: {first_msg.content}"
            }],
            "stream": False
        })
    title = resp.json()["message"]["content"].strip().strip('"').strip("'")

    session = db.query(ChatSession).filter(ChatSession.id == session_id).first()
    session.title = title
    db.commit()
    return {"title": title}