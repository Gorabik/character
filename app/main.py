from datetime import datetime, timezone
from pathlib import Path
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import db, engine, news, persona

app = FastAPI(title="Марк — AI-персонаж")
BASE_DIR = Path(__file__).resolve().parent.parent


@app.on_event("startup")
def startup():
    db.init_db()


class ChatIn(BaseModel):
    text: str


class FeedbackIn(BaseModel):
    signal: str


@app.get("/")
def index():
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/api/profile")
def profile():
    state = db.get_state()
    mood = persona.mood_label(state["mood_valence"], state["mood_energy"])
    story = persona.STORY_BEATS[state["story_index"] % len(persona.STORY_BEATS)]

    last = db.last_message_time()
    if last:
        last_dt = datetime.fromisoformat(last)
        idle_hours = (
            datetime.now(timezone.utc) - last_dt
        ).total_seconds() / 3600
        if idle_hours > 4:
            text = persona.proactive_line(state)
            db.add_message("assistant", text, mood)

    return {
        "persona": persona.PERSONA,
        "friends": persona.FRIENDS,
        "state": state,
        "mood": mood,
        "story": story,
        "memories": db.list_memories(),
        "feedback": db.recent_feedback()
    }

@app.get("/api/adaptation")
def get_adaptation():
    return {
        "state": db.get_state(),
        "history": db.adaptation_history()
    }

@app.get("/api/messages")
def messages():
    return db.get_messages(100)


@app.post("/api/chat")
def chat(body: ChatIn):
    text = body.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Пустое сообщение")

    state = db.get_state()
    mood = persona.mood_label(state["mood_valence"], state["mood_energy"])
    db.add_message("user", text, mood)

    found = engine.extract_memory(text)
    for key, value in found.items():
        db.add_memory(key, value)

    delta, reason = engine.mood_delta(text)
    db.update_state(
        mood_valence=max(-100, min(100, state["mood_valence"] + delta)),
        mood_energy=max(0, min(100, state["mood_energy"] + (2 if delta > 0 else -2))),
        mood_reason=reason
    )

    adaptation = engine.adapt_from_message(db.get_state(), text)
    if adaptation:
        db.update_state(**{
            adaptation["parameter"]: adaptation["new_value"]
        })
        db.record_adaptation(
            adaptation["parameter"],
            adaptation["old_value"],
            adaptation["new_value"],
            adaptation["reason"],
            source="behavior"
        )

    state = db.get_state()
    memories = {item["key"]: item["value"] for item in db.list_memories()}
    story = persona.STORY_BEATS[state["story_index"] % len(persona.STORY_BEATS)]
    news_items = news.fetch_news(3)
    history = db.get_messages(12)

    answer = engine.respond(text, state, memories, story, news_items, history)
    mood = persona.mood_label(state["mood_valence"], state["mood_energy"])
    db.add_message("assistant", answer, mood)

    return {
        "answer": answer,
        "state": state,
        "mood": mood,
        "memory_added": found,
        "story": story,
        "adaptation": adaptation
    }


@app.get("/api/news")
def get_news():
    return news.fetch_news(6)

@app.post("/api/feedback")
def feedback(body: FeedbackIn):
    mapping = {
        "more_initiative": ("initiative", 0.1),
        "less_initiative": ("initiative", -0.1),
        "more_humor": ("humor", 0.1),
        "less_humor": ("humor", -0.1),
        "more_direct": ("directness", 0.1),
        "less_direct": ("directness", -0.1),
        "more_news": ("news_weight", 0.1),
        "less_news": ("news_weight", -0.1),
        "more_personal": ("personal_weight", 0.1),
        "less_personal": ("personal_weight", -0.1),
    }

    if body.signal not in mapping:
        raise HTTPException(status_code=400, detail="Неизвестный сигнал")

    field, delta = mapping[body.signal]
    state = db.get_state()
    old_value = state[field]
    new_value = max(0.2, min(0.8, old_value + delta))

    db.update_state(**{field: new_value})
    db.record_adaptation(
        field, old_value, new_value,
        f"Пользователь нажал «{body.signal}»",
        source="feedback"
    )
    db.add_feedback(body.signal)

    return db.get_state()

@app.post("/api/reset-adaptation")
def reset_adaptation():
    return db.reset_adaptation()


@app.post("/api/reset-all")
def reset_all():
    db.reset_all()
    return {"ok": True}