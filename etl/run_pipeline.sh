#!/bin/bash
# Enchaîne tout le pipeline : collecte -> nettoyage -> classification -> indexation.
# Lancer depuis n'importe où : bash etl/run_pipeline.sh
# Sur le serveur (CRON)      : docker compose run --rm api bash etl/run_pipeline.sh >> logs/etl.log 2>&1 && docker compose restart api
# S'arrête à la première erreur (set -e) et l'écrit dans le journal.
set -e
cd "$(dirname "$0")/.."                    # se place à la racine du projet
export PYTHONUNBUFFERED=1                  # messages écrits tout de suite dans le journal (pas en fin d'étape)
# En cas d'échec : une ligne dans le journal + une alerte Discord (un seul trap : un 2e remplacerait le 1er)
trap 'L=$LINENO; echo "=== ÉCHEC du pipeline (ligne $L) : $(date) ==="
      python -m monitoring.alerts "Pipeline ETL en échec (ligne $L), voir logs/etl.log"' ERR

echo "=== Début du pipeline : $(date) ==="
echo "--- 1/4 Collecte"        ; python etl/ingest.py 2           # nouvelles données (2 derniers jours)
echo "--- 2/4 Nettoyage"      ; python -m etl.run_clean          # nettoyage et anonymisation
echo "--- 3/4 Classification" ; python -m etl.run_classify       # classification des nouveaux verbatims
echo "--- 4/4 Indexation"     ; python -m rag.index              # mise à jour de la base vectorielle
echo "=== Fin du pipeline : $(date) (durée : ${SECONDS} s) ==="   # SECONDS : compteur intégré à bash
