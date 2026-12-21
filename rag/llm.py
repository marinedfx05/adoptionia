"""Point d'entrée unique vers le LLM (Mistral AI, appelé avec le SDK openai : l'API Mistral est compatible OpenAI)."""
import json, os
from dotenv import load_dotenv
from openai import OpenAI
from tenacity import retry, stop_after_attempt, wait_exponential

def _log_retry(state):
    print(f"  Échec ({state.outcome.exception()}), nouvel essai n°{state.attempt_number + 1}...")

RETRY = retry(stop=stop_after_attempt(3),                      # 3 essais au maximum
              wait=wait_exponential(multiplier=2, min=2, max=16),  # attend 2 s, puis 4 s
              before_sleep=_log_retry,
              reraise=True)                                    # après le 3e échec, l'erreur remonte (et déclenche l'alerte ETL)

load_dotenv()
client = OpenAI(
    # Clé Mistral AI (la clé OpenAI de la passerelle Jedha ne fonctionne plus depuis décembre 2026)
    api_key=os.environ["LLM_API_KEY"],
    base_url=os.environ.get("LLM_BASE_URL", "https://api.mistral.ai/v1"),
    max_retries=0                                               # les réessais sont gérés par @RETRY (tenacity), pas en double
)

MODEL = os.environ.get("LLM_MODEL", "mistral-small-latest")

@RETRY
def ask(prompt: str, temperature: float = 0.0, as_json: bool = False):
    """Envoie un prompt au LLM. Renvoie le texte, ou un dictionnaire Python si as_json=True."""
    extra = {"response_format": {"type": "json_object"}} if as_json else {}
    resp = client.chat.completions.create(
        model=MODEL,
        temperature=temperature,
        messages=[{"role": "user", "content": prompt}],
        **extra,
    )
    text = resp.choices[0].message.content
    return json.loads(text) if as_json else text

if __name__ == "__main__":
    print(ask("Dis bonjour en une phrase, en français."))