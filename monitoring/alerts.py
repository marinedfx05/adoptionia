"""Envoie un message dans le salon Discord #alertes.
Test : python -m monitoring.alerts "mon message" """
import os, sys
import requests
from dotenv import load_dotenv
load_dotenv()


def alert(message: str) -> bool:
    """Poste le message sur Discord (si DISCORD_WEBHOOK est défini) et l'écrit dans le terminal / le journal.
    Ne plante jamais : une alerte qui échoue ne doit pas masquer l'erreur qu'elle signale.
    Renvoie True si Discord a accepté le message."""
    print("ALERTE :", message, flush=True)
    url = os.environ.get("DISCORD_WEBHOOK")
    if not url:
        print("(DISCORD_WEBHOOK absent du .env : message non envoyé sur Discord)")
        return False
    try:
        resp = requests.post(url, json={"content": f"⚠️ adoptionia : {message}"[:2000]},   # 2000 = limite Discord
                             timeout=10)
        resp.raise_for_status()
        return True
    except requests.RequestException as e:
        print(f"(envoi Discord impossible : {type(e).__name__})")      # jamais l'URL : c'est un secret
        return False


if __name__ == "__main__":           # permet : python -m monitoring.alerts "mon message"
    sys.exit(0 if alert(" ".join(sys.argv[1:]) or "test") else 1)
