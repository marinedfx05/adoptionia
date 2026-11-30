#!/bin/bash
# Vérifie que l'API répond, et que le taux d'erreur et la latence restent sous les seuils. Alerte Discord sinon.
# Tourne sur le serveur, HORS Docker (il doit marcher même quand l'application est arrêtée), toutes les 5 min :
#   */5 * * * * /home/ec2-user/adoptionia/monitoring/healthcheck.sh >> /home/ec2-user/adoptionia/logs/health.log 2>&1
# Une seule alerte par panne : l'état est gardé dans logs/health_state (pas un message toutes les 5 min),
# et un message « rétablie » est envoyé au retour à la normale.
cd "$(dirname "$0")/.."                       # racine du projet, où que soit installé le dépôt
set -a; source <(tr -d '\r' < .env); set +a   # lit DISCORD_WEBHOOK du .env (tr : ignore les fins de ligne Windows)
API=${API_URL:-http://localhost:8000}
SEUIL_ERREURS=0.1                             # 10 % de réponses en erreur (5xx)
SEUIL_P95_MS=15000                            # charte : une réponse en moins de 15 secondes
STATE=logs/health_state
mkdir -p logs

send() {                                      # send "<message complet>" : journal + Discord
  echo "$(date '+%F %T') $1"
  [ -z "$DISCORD_WEBHOOK" ] && { echo "(DISCORD_WEBHOOK absent du .env : pas d'envoi)"; return; }
  # Python fabrique le JSON (accents, apostrophes, guillemets bien encodés) ; message de secours s'il échoue
  { python3 -c 'import json, sys; print(json.dumps({"content": sys.argv[1]}))' "$1" ||
    echo '{"content": "adoptionia : alerte, voir logs/health.log sur le serveur"}'; } |
    curl -s --max-time 10 -H "Content-Type: application/json; charset=utf-8" -d @- "$DISCORD_WEBHOOK" > /dev/null
}

# Compare à l'état précédent : alerte au début d'une panne, message au retour à la normale.
report() {                                    # report <ok|panne> <message>
  local before; before=$(cat "$STATE" 2>/dev/null || echo ok)
  if [ "$1" = panne ] && [ "$before" = ok ]; then send "⚠️ adoptionia : $2"; fi
  if [ "$1" = ok ] && [ "$before" = panne ]; then send "✅ adoptionia : API rétablie, tout est revenu à la normale"; fi
  [ "$1" = ok ] && echo "$(date '+%F %T') OK"
  echo "$1" > "$STATE"
}

# 1. Vivante ?
if ! curl -sf --max-time 10 "$API/health" > /dev/null; then
  report panne "API injoignable ($(date '+%d/%m %H:%M'))"
  exit 0
fi

# 2. Erreurs et latence sous les seuils ? (un seul appel à Python : lit les chiffres et les compare aux seuils)
M=$(curl -sf --max-time 30 "$API/metrics")
PROBLEME=$(echo "$M" | python3 -c "
import sys, json
try:
    m = json.load(sys.stdin)
except ValueError:
    print('route /metrics illisible ou absente'); sys.exit()
pb = []
if m.get('error_rate', 0) > $SEUIL_ERREURS:
    pb.append(f\"taux d'erreur élevé : {m['error_rate']:.0%}\")
if m.get('latency_p95_ms', 0) > $SEUIL_P95_MS:
    pb.append(f\"latence p95 élevée : {m['latency_p95_ms'] / 1000:.1f} s\")
print(' ; '.join(pb))
") || PROBLEME="contrôle impossible (python3 en erreur)"   # jamais « OK » si on n'a pas pu vérifier
if [ -n "$PROBLEME" ]; then
  report panne "API lente ou en erreur : $PROBLEME"
else
  report ok
fi
exit 0
