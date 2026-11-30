import os, time
import requests

PROVIDER = os.getenv("PROVIDER", "gemini").lower()


def _gemini(prompt: str) -> str:
    model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash")
    for attempt in range(4):
        r = requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
            headers={"x-goog-api-key": os.getenv("GEMINI_API_KEY", "")},
            json={"contents": [{"parts": [{"text": prompt}]}],
                  "generationConfig": {"maxOutputTokens": 1000}},
            timeout=120,
        )
        if r.status_code == 429:  # free-tier limit: wait, retry
            time.sleep(10 * (attempt + 1))
            continue
        r.raise_for_status()
        return r.json()["candidates"][0]["content"]["parts"][0]["text"].strip()
    raise RuntimeError("Free AI limit reached, thodi der baad try karo.")


def _ollama(prompt: str) -> str:
    r = requests.post(
        f"{os.getenv('OLLAMA_URL', 'http://localhost:11434')}/api/generate",
        json={"model": os.getenv("OLLAMA_MODEL", "llama3.1:8b"), "prompt": prompt, "stream": False},
        timeout=600,
    )
    r.raise_for_status()
    return r.json()["response"].strip()


def ask(prompt: str, system: str = "") -> str:
    full = f"{system}\n\n{prompt}" if system else prompt
    return (_ollama if PROVIDER == "ollama" else _gemini)(full)
