# Preuves des indicateurs (bloc 3)

Ce fichier relie chaque indicateur du bloc 3 à une preuve vérifiable : le commit qui l'apporte, la commande qui le montre et la sortie obtenue.

**Règles :**
- Chaque tâche terminée ajoute une ligne, dans la PR qui apporte le travail.
- Alexandre remplit la section « Données », Marine la section « Modèle et exploitation » : pas de conflit Git.
- Commit : les 7 premiers caractères du hash. Sortie : une ligne courte, ou un lien vers une capture dans `docs/img/`.
- Les identifiants et formats cités sont ceux de [data-contract.md](data-contract.md).

## Données

| Indicateur | Commit | Commande | Sortie |
|---|---|---|---|
| 7.3 Doc reprenable (J01) | 9f5f010 | lire `docs/data-contract.md` | zones, identifiants, tables SQL, runner, logs et alertes décrits |
| 1.2, 7.1 `batch_id` et `run_id` en Bronze (J02) | 5e3d6a8 | `pytest tests/test_ingest.py -v` | tests `stamp`, `run_id` et fichier Bronze : OK ; vrai fichier `raw/hn/` à vérifier après la 1re collecte |
| 1.2, 7.1 Manifeste et rapprochement (J03) | 7d17185 | `pytest tests/test_ingest.py -v` | 10 passed ; manifeste `raw/batches/<batch_id>.json` à vérifier après la 1re collecte |
| 1.2 Dimensionnement (J03) | 7d17185 | mesure sur l'API, section « Dimensionnement » de `docs/data-contract.md` | 12 résultats au maximum par mot-clé sur 2 jours, plafond 1 000 |
| 2.1, 2.3, 7.1 `batch_id` et `transform_version` dans Silver (J04) | a29ef7c | `pytest tests/test_transform.py tests/test_schemas.py -v` | lot gardé ou déduit de `_ingested_at`, version `v1` ; ligne sans lot ni version rejetée |
| 5.1, 5.2 Hash à clé HMAC (J05) | 60a393b | `pytest tests/test_transform.py tests/test_schemas.py -v` | `hash_author` = HMAC-SHA256(`HASH_SALT`), 16 caractères ; pseudo en clair ou ancien code refusé par `clean_schema` ; clé hors du code (`.env`) |
| 2.1, 4.1 Zone Gold contrôlée (J06) | 23b1450 | `pytest tests/test_gold.py -v` | 9 passed : jointure à gauche, 7 colonnes du contrat, schéma strict, étape inconnue rejetée |
| 3.2 Runner : DAG explicite, arrêt sur erreur, reprise (J07) | dfe8d4a | `pytest tests/test_runner.py -v` | 21 passed : `gold` en échec → `score`, `load_sql` et `index` `SKIPPED`, une alerte, code de sortie 1 ; `--from gold` ne recollecte pas ; lancement complet sur S3 à vérifier |
| 3.2, 3.3 Pipeline complet rejoué deux fois (relecture) | 770761e | `pytest tests/test_pipeline_complet.py tests/test_classify.py -v` | vraies étapes, S3 et LLM simulés : aucun doublon, Bronze intact, seul le nouveau texte va au LLM, aucun pseudo après Bronze ; une panne du LLM garde les classements déjà faits |
| 3.3, 7.1 Tests automatiques et nom du LLM par classement | voir PR des améliorations | `pytest tests/test_classify.py -v` ; onglet « Actions » de GitHub | `.github/workflows/tests.yml` lance tous les tests à chaque PR, sans secret ; `llm_model` enregistré avec chaque nouveau classement |

## Modèle et exploitation

| Indicateur | Commit | Commande | Sortie |
|---|---|---|---|
