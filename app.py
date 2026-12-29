import os
import re
import json
import logging
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import urlparse

import requests
from flask import Flask, render_template, request, jsonify
from dotenv import load_dotenv
from google import genai

# =========================================================
# CONFIGURATION
# =========================================================
load_dotenv()
app = Flask(__name__)
app.config["JSON_AS_ASCII"] = False

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] [%(levelname)s] %(message)s")
logger = logging.getLogger("santora")

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
SEARCHAPI_API_KEY = os.getenv("SEARCHAPI_API_KEY")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
SEARCH_API_URL = "https://www.searchapi.io/api/v1/search"
TIMEZONE = ZoneInfo("Asia/Kolkata")

if not GEMINI_API_KEY:
    raise RuntimeError("GEMINI_API_KEY is missing. Add it to your .env file.")
if not SEARCHAPI_API_KEY:
    raise RuntimeError("SEARCHAPI_API_KEY is missing. Add it to your .env file.")

client = genai.Client(api_key=GEMINI_API_KEY)


def current_time_info():
    now = datetime.now(TIMEZONE)
    return {
        "date": now.strftime("%A, %d %B %Y"),
        "date_short": now.strftime("%d %B %Y"),
        "date_api": now.strftime("%m/%d/%Y"),
        "time": now.strftime("%I:%M %p"),
        "iso": now.isoformat(),
    }


def ask_gemini(prompt):
    try:
        response = client.models.generate_content(model=GEMINI_MODEL, contents=prompt)
        answer = getattr(response, "text", None)
        return answer.strip() if answer and answer.strip() else None
    except Exception:
        logger.exception("Gemini request failed")
        return None


def format_history(history, limit=12):
    if not isinstance(history, list):
        return ""
    output = []
    for item in history[-limit:]:
        if not isinstance(item, dict):
            continue
        role = str(item.get("role") or item.get("sender") or "user").lower()
        content = item.get("content") or item.get("text") or item.get("message") or ""
        content = str(content).strip()
        if not content:
            continue
        if role in ("bot", "ai", "model"):
            role = "assistant"
        if role in ("user", "assistant"):
            output.append(f"{role.upper()}: {content[:3000]}")
    return "\n".join(output)


NEWS_WORDS = ("news", "headline", "headlines", "breaking", "local update", "latest update")
FOLLOWUP_WORDS = ("check and tell", "tell me", "give me", "show me", "more", "any update", "check again", "find more")


def is_news_request(message, history):
    text = message.lower()
    hist = format_history(history).lower()
    has_news_word = any(w in text for w in NEWS_WORDS)
    has_news_context = any(w in hist for w in NEWS_WORDS)
    has_followup = any(w in text for w in FOLLOWUP_WORDS) or bool(re.search(r"\b\d+\s+news\b", text))
    return has_news_word or (has_news_context and has_followup)


def needs_web_search(message, history):
    text = message.lower()
    live_terms = (
        "today", "tonight", "tomorrow", "yesterday", "latest", "recent", "current",
        "currently", "right now", "live", "weather", "forecast", "score", "fixture",
        "schedule", "gold price", "silver price", "stock price", "share price",
        "exchange rate", "job opening", "internship opening", "news", "headline",
        "breaking", "search online", "look up", "verify", "check online"
    )
    if any(term in text for term in live_terms):
        return True
    if is_news_request(message, history):
        return True
    # Ask Gemini only for less obvious current-information questions.
    prompt = f'''Should the assistant search the internet for current information?\n\nConversation:\n{format_history(history)}\n\nLatest message: {message}\n\nReturn only JSON: {{"search": true}} or {{"search": false}}'''
    result = ask_gemini(prompt)
    if result:
        try:
            match = re.search(r"\{[\s\S]*\}", result)
            if match:
                return json.loads(match.group()).get("search") is True
        except Exception:
            logger.warning("Could not parse Gemini search decision")
    return False


def detect_city(message, history):
    combined = (message + "\n" + format_history(history)).lower()
    if "madurai" in combined:
        return "Madurai"
    return ""


def make_queries(message, history):
    now = current_time_info()
    city = detect_city(message, history)
    text = (message + "\n" + format_history(history)).lower()

    if is_news_request(message, history):
        subject = city or "Tamil Nadu"
        return [
            f'{subject} Madurai district latest news',
            f'{subject} மதுரை செய்திகள் இன்று',
            f'Madurai Tamil Nadu local news today'
        ]

    prompt = f'''Create one concise web search query for the user's latest request.\nCurrent date: {now["date"]}; timezone IST.\nConversation:\n{format_history(history)}\nLatest request: {message}\nResolve follow-ups from conversation. Return only the query.'''
    query = ask_gemini(prompt)
    if query:
        return [query.strip().strip('"').replace("\n", " ")]
    return [f"{message} {now['date_short']}"]



def resolve_news_link(item):
    """Resolve Google's encrypted /goto link using SearchAPI's free Google Resolve endpoint."""
    token = item.get("link_token")
    if not token:
        return item.get("link") or item.get("url") or ""
    try:
        params = [
            ("engine", "google_resolve"),
            ("api_key", SEARCHAPI_API_KEY),
            ("results[][link_token]", str(token)),
        ]
        response = requests.get(SEARCH_API_URL, params=params, timeout=(5, 15))
        if response.ok:
            payload = response.json()
            resolved = payload.get("results") or payload.get("organic_results") or []
            if resolved and isinstance(resolved, list):
                return resolved[0].get("link") or resolved[0].get("url") or item.get("link") or ""
    except Exception:
        logger.exception("Could not resolve Google News link token")
    return item.get("link") or item.get("url") or ""


def _extract_results(data):
    """SearchAPI engines can return different result arrays; support all common ones."""
    items = []
    for key in ("organic_results", "news_results", "top_stories"):
        value = data.get(key) or []
        if isinstance(value, list):
            items.extend(value)
    return items


def search_api(query, news=False, today_only=False):
    now = current_time_info()
    params = {
        "engine": "google_news" if news else "google",
        "q": query,
        "api_key": SEARCHAPI_API_KEY,
        "gl": "in",
        "hl": "ta" if news else "en",
    }
    if news:
        params["location"] = "Madurai,Tamil Nadu,India" if "madurai" in query.lower() else "Tamil Nadu,India"
        params["sort_by"] = "most_recent"
        params["time_period"] = "last_day" if today_only else "last_week"

    try:
        response = requests.get(SEARCH_API_URL, params=params, timeout=(10, 30))
        if response.status_code != 200:
            logger.error("SearchAPI HTTP %s: %s", response.status_code, response.text[:1000])
            return []
        data = response.json()
        logger.info("SearchAPI response keys: %s", list(data.keys()))
        if data.get("error"):
            logger.error("SearchAPI returned error: %s", data.get("error"))

        results = []
        for item in _extract_results(data):
            link = resolve_news_link(item) if news else (item.get("link") or item.get("url") or "")
            title = item.get("title") or item.get("name") or ""
            if not link or not title:
                continue
            source_value = item.get("source") or {}
            if isinstance(source_value, dict):
                source = source_value.get("name") or source_value.get("title") or urlparse(link).netloc
            else:
                source = str(source_value) or urlparse(link).netloc
            date = item.get("date") or item.get("published_date") or item.get("date_published") or ""
            snippet = item.get("snippet") or item.get("description") or item.get("summary") or ""
            results.append({
                "title": str(title),
                "snippet": str(snippet),
                "link": str(link),
                "source": str(source),
                "date": str(date),
            })

        logger.info("SearchAPI engine=%s query=%r returned %d results", params["engine"], query, len(results))
        return results
    except requests.RequestException:
        logger.exception("SearchAPI request failed for query %r", query)
    except (ValueError, TypeError):
        logger.exception("Could not parse SearchAPI response for query %r", query)
    return []


def run_search(queries, news=False):
    collected = []
    seen = set()
    for query in queries:
        # News: first request is restricted to today. If it returns nothing,
        # retry the same query over the last seven days rather than inventing news.
        results = search_api(query, news=True, today_only=True) if news else search_api(query)
        if news and not results:
            results = search_api(query, news=True, today_only=False)
        for item in results:
            key = item["link"].split("?")[0].rstrip("/").lower()
            if key and key not in seen:
                seen.add(key)
                collected.append(item)
    return collected[:15]


def search_context(results):
    if not results:
        return "No results were returned by SearchAPI."
    chunks = []
    for i, item in enumerate(results, 1):
        chunks.append(
            f"SOURCE {i}\nHeadline: {item['title']}\nPublisher: {item['source']}\n"
            f"Published: {item['date'] or 'Not supplied by SearchAPI'}\n"
            f"Summary: {item['snippet']}\nURL: {item['link']}"
        )
    return "\n\n".join(chunks)


def deterministic_news_answer(results, city, requested_count=5):
    """A safe fallback so a Gemini wording failure cannot hide usable search results."""
    if not results:
        return (f"I searched for {city or 'local'} news, but SearchAPI returned no usable articles. "
                "Check that your SearchAPI key is active and that your plan supports the Google News engine.")
    lines = [f"Here are the latest {city + ' ' if city else ''}news results I could verify:"]
    for item in results[:requested_count]:
        published = item["date"] or "Publication time/date not supplied"
        snippet = item["snippet"] or "Open the article for its full details."
        lines.append(f"\n**{item['title']}**\n{snippet}\nPublisher: {item['source']} | Published: {published}\n[Read source]({item['link']})")
    if len(results) < requested_count:
        lines.append(f"\nI found {len(results)} usable result(s), so I have not added unverified stories to make up five.")
    return "\n".join(lines)


@app.route("/")
def home():
    return render_template("index.html")


@app.route("/health")
def health():
    return jsonify({"status": "ok", "model": GEMINI_MODEL, "timezone": "Asia/Kolkata", "current": current_time_info()})


@app.route("/api/chat", methods=["POST"])
def chat():
    try:
        data = request.get_json(silent=True) or {}
        message = str(data.get("message") or "").strip()
        history = data.get("history") or []
        if not isinstance(history, list):
            history = []
        if not message:
            return jsonify({"response": "Please enter a message.", "sources": [], "search_used": False}), 400

        now = current_time_info()
        logger.info("Incoming message: %s", message[:250])
        news_request = is_news_request(message, history)
        search_used = news_request or needs_web_search(message, history)
        queries = make_queries(message, history) if search_used else []
        city = detect_city(message, history)
        results = run_search(queries, news=news_request) if search_used else []
        logger.info("Search finished: news=%s queries=%s result_count=%d", news_request, queries, len(results))

        # News is grounded in actual result records. Ask Gemini to summarize, but
        # fall back to a source-linked list if it fails or ignores the evidence.
        if news_request:
            count_match = re.search(r"\b(\d+)\s+news\b", message.lower())
            requested_count = min(int(count_match.group(1)), 10) if count_match else 5
            prompt = f'''You are SANTORA AI. Answer the user's latest news request using ONLY the search results below.\nCurrent date: {now['date']} (IST).\nConversation:\n{format_history(history)}\nUser request: {message}\nSearch results:\n{search_context(results)}\nRules:\n- Provide up to {requested_count} distinct relevant articles.\n- Focus on {city or 'the requested location/topic'}.\n- Include headline, one-sentence summary, publisher, publication date/time if supplied, and source link.\n- Never invent publication times. If absent, write 'Publication time not provided'.\n- Do not call a previous-day article today's news. Clearly label its date.\n- Do not repeat duplicate stories or add facts not in the snippets.\n- If there are fewer than requested, say so.\n- If no results, explain that the search returned no usable results.\nWrite a concise, readable answer.'''
            answer = ask_gemini(prompt)
            if not answer or (not results and len(answer) < 30):
                answer = deterministic_news_answer(results, city, requested_count)
            elif results and any(phrase in answer.lower() for phrase in (
                "could not find specific", "no specific", "couldn't find", "unable to find"
            )):
                answer = deterministic_news_answer(results, city, requested_count)
        else:
            prompt = f'''You are SANTORA AI CHATBOT. Answer clearly and directly.\nCurrent date/time: {now['date']} {now['time']} IST.\nConversation:\n{format_history(history)}\nLatest user message: {message}\nWeb search results:\n{search_context(results) if search_used else 'No web search used.'}\nRules: Use search evidence for current facts. Never invent facts or links. Use only source URLs shown above. If results are insufficient, say so.''' 
            answer = ask_gemini(prompt) or "I couldn't generate a response just now. Please try again."

        return jsonify({
            "response": answer,
            "sources": results,
            "search_used": search_used,
            "search_query": queries[0] if queries else "",
            "search_queries": queries,
            "result_count": len(results),
            "current_date": now["date"],
            "current_time": now["time"],
        })
    except Exception:
        logger.exception("Unexpected error in /api/chat")
        return jsonify({"response": "Something went wrong. Check the Flask terminal for the error.", "sources": [], "search_used": False}), 500


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5000")), debug=os.getenv("FLASK_DEBUG", "true").lower() == "true")
