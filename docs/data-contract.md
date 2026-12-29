# Contrat de données (bloc 3)

Ce contrat fixe les zones, les identifiants, les colonnes, les tables SQL et les formats de logs et d'alertes du pipeline adoptionia.
Chaque partie du code s'y conforme. Toute modification passe par une PR qui met à jour ce fichier.

**Répartition.** Alexandre gère la partie données : `etl/`, `pipeline/` et les docs de données. Marine gère la partie modèle et exploitation : `ml/`, `db/`, `monitoring/`, `docker-compose.yml` et `infra/`. Personne ne modifie un fichier de l'autre.

**Stockage.** Toutes les zones sont dans un bucket S3. Son nom est donné par la variable `S3_BUCKET` et n'est jamais écrit dans le code.

## Les zones

Les dossiers S3 actuels sont conservés. Ils reçoivent le nom de zone attendu par le référentiel. La colonne « Statut » indique ce qui existe déjà et le jour du plan où le reste arrive.

| Zone | Emplacement S3 | Contenu | Écrit par | Statut |
|---|---|---|---|---|
| Bronze | `raw/hn/<objectID>.json` | commentaire brut tel que renvoyé par l'API Hacker News, + `_query`, `_ingested_at`, `batch_id`, `run_id` | Alexandre | existe ; `batch_id` et `run_id` à J02 |
| Manifeste des lots | `raw/batches/<batch_id>.json` | comptes de la collecte et liste des identifiants du lot | Alexandre | à J03 |
| Silver | `clean/verbatims.parquet` | `verbatim_id`, `source`, `text`, `context`, `author_id`, `created_on`, `ingested_on`, `lang`, + `batch_id`, `transform_version` ; recalculé en entier chaque nuit depuis Bronze | Alexandre | existe ; nouvelles colonnes à J04 |
| Rejets | `rejected/<couche>_<date>.parquet` | lignes invalides + `reject_reason`, `reject_layer`, `rejected_at` | Alexandre | existe |
| Classements LLM | `clean/classified.parquet` | au moins `verbatim_id` et `adkar_stage` | Alexandre | existe, inchangé |
| Gold | `gold/verbatims_gold.parquet` | Silver + `adkar_stage` (vide si le LLM n'a pas encore classé le texte) | Alexandre | à J06 |
| Modèle | `models/<model_version>/model.joblib` + `models/latest.json` | modèle scikit-learn ; `latest.json` indique la version à utiliser | Marine | à J04 |
| Résultats | PostgreSQL | tables `predictions` et `alerts_log` | Marine | à J06 |

Bronze n'est jamais modifié une fois écrit : toute information sur un commentaire doit y entrer au moment de la collecte.

## Les identifiants

| Identifiant | Règle | Exemple |
|---|---|---|
| `verbatim_id` | identifiant unique du commentaire : `hn_` + `objectID` Hacker News | `hn_41234567` |
| `batch_id` | date UTC de la collecte, au format AAAA-MM-JJ. C'est la date de `_ingested_at` (timestamp Unix) : les fichiers collectés avant J02 en reçoivent un au nettoyage, sans être réécrits | `2026-12-18` |
| `run_id` | uuid4, un nouveau à chaque tentative, transmis par le runner dans la variable `RUN_ID` (créé par le script s'il est lancé seul) ; jamais dans une clé d'unicité | `3f2a9c1e-…` |
| `transform_version` | constante `TRANSFORM_VERSION` dans `etl/transform.py`, changée à chaque modification des règles de nettoyage | `v1`, puis `v2` |
| `model_version` | date d'entraînement + 7 premiers caractères du commit | `2026-12-20-a1b2c3d` |

`batch_id` désigne des données : il reste le même quand on rejoue un lot. `run_id` désigne une tentative : il change à chaque lancement.

## Les étapes ADKAR

`adkar_stage` (LLM) et `predicted_stage` (modèle) prennent une de ces six valeurs, définies dans `etl/schemas.py` :
`Awareness`, `Desire`, `Knowledge`, `Ability`, `Reinforcement`, `none` (texte hors sujet).

## Les colonnes de Gold

Le modèle lit ces colonnes : `verbatim_id`, `batch_id`, `transform_version`, `text`, `lang`, `created_on`, `adkar_stage`.

Tant que Gold n'existe pas, le modèle lit `clean/verbatims.parquet` joint à `clean/classified.parquet` sur `verbatim_id`.

## Les tables SQL (PostgreSQL)

```sql
CREATE TABLE predictions (
  verbatim_id     TEXT NOT NULL,
  model_version   TEXT NOT NULL,
  batch_id        TEXT NOT NULL,
  run_id          TEXT NOT NULL,
  predicted_stage TEXT NOT NULL,
  confidence      REAL,
  scored_at       TIMESTAMPTZ DEFAULT now(),
  PRIMARY KEY (verbatim_id, model_version)  -- jamais run_id
);
CREATE TABLE alerts_log (
  id         SERIAL PRIMARY KEY,
  run_id     TEXT,
  step       TEXT,
  level      TEXT,   -- INFO, WARNING, CRITICAL
  message    TEXT,
  created_at TIMESTAMPTZ DEFAULT now()
);
```

- Dans `predictions`, `batch_id` est le lot d'origine de la ligne Gold, jamais celui du lancement en cours.
- La clé primaire n'utilise pas `run_id` : relancer le pipeline sur les mêmes données met à jour les lignes existantes au lieu de créer des doublons.
- Connexion par 4 variables d'environnement : `POSTGRES_HOST` (`postgres` dans Docker, `localhost` en dehors), `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`.

## Le runner

`pipeline/runner.py` lance les étapes dans cet ordre fixe :

```
ingest → clean → classify → gold → score → load_sql → index
```

- Chaque étape est une fonction `main(ctx)`, avec `ctx = {"batch_id": ..., "run_id": ...}`. Elle lève une exception en cas d'échec, ce qui arrête les étapes suivantes.
- `classify` et `index` sont optionnelles : sans clé LLM (`LLM_API_KEY`), elles sont marquées `SKIPPED` sans arrêter le reste.
- `score` (`ml/score.py`) et `load_sql` (`db/load.py`) sont les étapes de Marine. Tant qu'elles n'existent pas, le runner les remplace par des étapes vides.
- Option `--from <étape>` : rejoue à partir d'une étape.
- Option `--batch-id <date>` : force le lot à rejouer.

## Le log du pipeline

Une ligne JSON par étape dans `logs/pipeline.jsonl`, avec les champs :
`ts`, `run_id`, `batch_id`, `step`, `status` (`OK`, `FAILED` ou `SKIPPED`), `duration_s`, `rows_in`, `rows_out`.

La dernière ligne d'un lancement a `step = "pipeline"` et `status = "OK"` ou `"FAILED"`. L'alerte de retard s'appuie sur cette ligne.

Exemple :

```json
{"ts": "2026-12-18T03:00:12Z", "run_id": "3f2a9c1e-…", "batch_id": "2026-12-18", "step": "ingest", "status": "OK", "duration_s": 41.2, "rows_in": 0, "rows_out": 57}
```

## Les alertes

Signature cible : `alert(message, level="CRITICAL", step=None, run_id=None)` dans `monitoring/alerts.py`. Aujourd'hui, la fonction n'accepte que `alert(message)`.
Les appels actuels, `alert(message)`, continueront de fonctionner sans changement.
