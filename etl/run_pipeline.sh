#!/bin/bash
# Lance tout le pipeline. L'ordre des étapes, l'arrêt sur erreur et l'alerte Discord sont dans pipeline/runner.py.
# Lancer depuis n'importe où : bash etl/run_pipeline.sh   (options transmises au runner, ex. : --from gold)
# Sur le serveur (CRON)      : docker compose run --rm api bash etl/run_pipeline.sh >> logs/etl.log 2>&1 && docker compose restart api
cd "$(dirname "$0")/.." || exit 1          # se place à la racine du projet
export PYTHONUNBUFFERED=1                  # messages écrits tout de suite dans le journal (pas en fin d'étape)
exec python -m pipeline.runner "$@"        # exec : le code de sortie du runner est celui du script
