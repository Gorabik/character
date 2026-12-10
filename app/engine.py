import os
import re
import httpx
from . import persona


def extract_memory(text):
    patterns = [
        (r"меня зовут\s+([А-Яа-яЁёA-Za-z\-]+)", "имя"),
        (r"я живу в\s+([^.,!?]+)", "город"),
        (r"я работаю\s+([^.,!?]+)", "работа"),
        (r"я учусь\s+([^.,!?]+)", "учёба"),
        (r"я люблю\s+([^.,!?]+)", "любит"),
        (r"мне нравится\s+([^.,!?]+)", "нравится"),
        (r"у меня есть\s+([^.,!?]+)", "есть"),
    ]
    found = {}
    for pat, key in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m and len(m.group(1).strip()) > 1:
            found[key] = m.group(1).strip()[:160]
    return found


def mood_delta(text):
    low = text.lower()
    pos = ["спасибо", "рад", "радост", "хорош", "получилось", "класс", "люблю", "счаст", "ура", "удалось", "приятн"]
    neg = ["груст", "плохо", "устал", "злюсь", "тревож", "болит", "проблем", "ссор", "ненавиж", "страшно", "одинок"]
    score, reasons = 0, []
    if any(w in low for w in pos):
        score += 2
        reasons.append("ты поделился чем-то тёплым")
    if any(w in low for w in neg):
        score -= 2
        reasons.append("в разговоре прозвучала трудность")
    return score, ("; ".join(reasons) if reasons else "разговор идёт ровно")


def detect_topic(text):
    low = text.lower()
    if any(w in low for w in ["новост", "город", "слышал", "ссылка", "екатеринбург"]):
        return "news_weight", "Пользователь обсуждает новости города"
    if any(w in low for w in ["друг", "даша", "тимур", "как дела", "история"]):
        return "personal_weight", "Пользователь спрашивает о личной жизни персонажа"
    if any(w in low for w in ["как сделать", "помоги", "совет", "план", "шаги"]):
        return "practical_weight", "Пользователь просит практический совет"
    if any(w in low for w in ["груст", "плохо", "устал", "тревож", "страшно", "одинок"]):
        return "empathy_weight", "Пользователь делится трудным состоянием"
    return None, None


def adapt_from_message(state, text):
    param, reason = detect_topic(text)
    if not param:
        return None
    old = state[param]
    new = round(max(0.2, min(0.8, old + 0.05)), 3)
    if abs(new - old) < 0.001:
        return None
    return {"parameter": param, "old_value": old, "new_value": new, "reason": reason}


def adapted_aside(state, story, news):
    weights = {k: state[k] for k in ("news_weight", "personal_weight", "practical_weight", "empathy_weight")}
    topic = max(weights, key=weights.get)
    if weights[topic] < 0.6 or state["initiative"] < 0.4:
        return ""
    if topic == "news_weight" and news:
        return f" Кстати, видел заголовок «{news[0]['title']}». Могу скинуть ссылку, если хочешь обсудить."
    if topic == "personal_weight":
        return f" Кстати, у меня тут история: {story['event']}"
    if topic == "practical_weight":
        return " Если хочешь, разберём это по шагам, без общих слов."
    if topic == "empathy_weight":
        return " Я могу ошибаться в том, что ты чувствуешь, но готов просто выслушать."
    return ""


def llm_answer(user_text, state, memories, story, news, history):
    key = os.getenv("LLM_API_KEY")
    if not key:
        return None
    base = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    model = os.getenv("LLM_MODEL", "gpt-4o-mini")
    msgs = [{"role": "system", "content": persona.system_prompt(state, memories, story, news)}]
    for h in history[-10:]:
        msgs.append({"role": h["role"], "content": h["text"]})
    try:
        r = httpx.post(f"{base}/chat/completions", headers={"Authorization": f"Bearer {key}"},
                       json={"model": model, "messages": msgs, "temperature": 0.8}, timeout=25)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"].strip()
    except Exception:
        return None


def fallback_answer(user_text, state, memories, story, news):
    low = user_text.lower()
    if any(w in low for w in ["груст", "плохо", "устал", "тревож", "страшно"]):
        return ("Похоже, тебе сейчас непросто. Я могу ошибаться, но если хочешь, расскажи, что случилось. "
                "Не буду делать вид, что точно знаю твои чувства.")
    if any(w in low for w in ["как дела", "как ты", "что нового", "даша", "тимур", "друг"]):
        return f"{story['hook']} А у тебя как?"
    if any(w in low for w in ["новост", "город", "слышал"]):
        if news:
            return (f"Видел заголовок «{news[0]['title']}». Не уверен, что там всё однозначно, "
                    f"лучше открыть источник: {news[0]['link']} Что думаешь?")
        return "Новости сейчас не загрузились. Выдумывать не буду, вернёмся к этому позже."
    if memories:
        k, v = next(iter(memories.items()))
        return f"Я помню: {k} — {v}. Расскажешь подробнее?"
    return f"{story['hook']} Мне интересно, что у тебя происходит."


def respond(user_text, state, memories, story, news, history):
    answer = llm_answer(user_text, state, memories, story, news, history)
    if not answer:
        answer = fallback_answer(user_text, state, memories, story, news)
    aside = adapted_aside(state, story, news)
    if aside and aside.strip() not in answer:
        answer += aside
    return answer