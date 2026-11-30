"""Choose an approved greeting once per stage. No account data leaves the process."""
from functools import lru_cache
import requests
from settings import setting

OPTIONS = ("Please find the invoices due for payment below. Could you confirm the expected payment date?",
           "We are following up on the outstanding invoices below. Please share a payment update.")
@lru_cache(maxsize=32)
def choose(repeat, day):
    fallback = OPTIONS[int(repeat)]
    if setting("AI_ENABLED", "true").lower() != "true":
        return fallback
    prompt = ("Choose the more appropriate payment reminder for a " + ("repeat" if repeat else "first") +
              " follow-up. Reply only A or B. A: " + OPTIONS[0] + " B: " + OPTIONS[1])
    for provider in ("GROQ", "GEMINI"):
        for suffix in ("", "_SECONDARY"):
            key = setting(provider + "_API_KEY" + suffix)
            if not key:
                continue
            if provider == "GROQ":
                url = "https://api.groq.com/openai/v1/chat/completions"
                headers = {"Authorization": "Bearer " + key}
                data = {"model": setting("GROQ_MODEL", "openai/gpt-oss-20b"),
                        "messages": [{"role": "user", "content": prompt}], "max_completion_tokens": 192}
            else:
                model = setting("GEMINI_MODEL", "gemini-3.1-flash-lite")
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
                headers = {"x-goog-api-key": key}
                data = {"contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"maxOutputTokens": 128}}
            try:
                res = requests.post(url, headers=headers, json=data, timeout=(2, 4), allow_redirects=False)
                if res.status_code == 429:
                    break  # Organization/project quota can be shared by both keys
                res.raise_for_status()
                result = res.json()
                answer = (result["choices"][0]["message"]["content"] if provider == "GROQ"
                          else result["candidates"][0]["content"]["parts"][-1]["text"])
                if answer.strip() in ("A", "B"):
                    return OPTIONS[answer.strip() == "B"]
            except (requests.RequestException, ValueError, KeyError, IndexError, TypeError, AttributeError):
                continue
    return fallback

