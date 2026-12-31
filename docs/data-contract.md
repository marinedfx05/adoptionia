# Contrat de données (bloc 3)

Ce contrat fixe les zones, les identifiants, les colonnes, les tables SQL et les formats de logs et d'alertes du pipeline adoptionia.
Chaque partie du code s'y conforme. Toute modification passe par une PR qui met à jour ce fichier.

**Répartition.** Alexandre gère la partie données : `etl/`, `pipeline/` et les docs de données. Marine gère la partie modèle et exploitation : `ml/`, `db/`, `monitoring/`, `docker-compose.yml` et `infra/`. Personne ne modifie un fichier de l'autre.

**Stockage.** Toutes les zones sont dans un bucket S3. Son nom est donné par la variable `S3_BUCKET` et n'est jamais écrit dans le code.

## Les zones

Les dossiers S3 actuels sont conservés. Ils reçoivent le nom de zone attendu par le référentiel. La colonne « Statut » indique ce qui existe déjà et le jour du plan où le reste arrive.

| Zone | Emplacement S3 | Contenu | Écrit par | Statut |
|---|---|---|---|---|
| Bronze | `raw/hn/<objectID>.json` | commentaire brut tel que renvoyé par l'API Hacker News, + `_query`, `_ingested_at`, `batch_id`, `run_id` | Alexandre | existe ; `batch_id` et `run_id` depuis J02 |
| Manifeste des lots | `raw/batches/<batch_id>.json` | comptes de la collecte et liste des identifiants du lot | Alexandre | depuis J03 (voir plus bas) |
| Silver | `clean/verbatims.parquet` | `verbatim_id`, `source`, `text`, `context`, `author_id`, `created_on`, `ingested_on`, `lang`, + `batch_id`, `transform_version` ; recalculé en entier chaque nuit depuis Bronze | Alexandre | existe ; `batch_id` et `transform_version` depuis J04 |
| Rejets | `rejected/<couche>_<date>.parquet` | lignes invalides + `reject_reason`, `reject_layer`, `rejected_at` | Alexandre | existe |
| Classements LLM | `clean/classified.parquet` | au moins `verbatim_id` et `adkar_stage` ; `prompt_version` et `llm_model` disent quel prompt et quel LLM ont répondu | Alexandre | existe ; `llm_model` ajouté après J08 |
| Gold | `gold/verbatims_gold.parquet` | Silver + `adkar_stage` (vide si le LLM n'a pas encore classé le texte) | Alexandre | depuis J06 (`etl/gold.py`) |
| Modèle | `models/<model_version>/model.joblib` + `models/latest.json` | modèle scikit-learn ; `latest.json` indique la version à utiliser | Marine | depuis J04 (`ml/train.py`) |
| Résultats | PostgreSQL | tables `predictions` et `alerts_log` | Marine | à J06 |

Bronze n'est jamais modifié une fois écrit : toute information sur un commentaire doit y entrer au moment de la collecte.

## Le manifeste du lot

Chaque lancement de `etl/ingest.py` ajoute une entrée dans `raw/batches/<batch_id>.json` (un deuxième lancement le même jour s'ajoute, sans écraser le premier) :

```json
{"batch_id": "2026-12-22",
 "runs": [{"run_id": "3f2a9c1e-…", "started_at": 1797908400, "days": 2,
           "counts": {"received": 26, "already_present": 20, "written": 6, "errors": 0},
           "per_query": {"\"my job\" AI": 12, "…": 4}, "max_per_query": 12, "api_cap": 1000,
           "reconciled": true, "written_ids": ["46350001", "…"], "error_ids": []}]}
```

- Les comptes portent sur les **identifiants uniques** : un même commentaire trouvé par deux mots-clés compte une fois.
- **Rapprochement :** `received = already_present + written + errors`. Si l'égalité ne tient pas, ou s'il y a des erreurs, le script s'arrête en erreur après avoir écrit le manifeste : `run_pipeline.sh` envoie alors l'alerte Discord.

## Dimensionnement de la collecte

L'API Algolia renvoie au plus 1 000 résultats par requête. Au-delà, des commentaires manquent sans erreur : le script affiche un avertissement et le manifeste garde `max_per_query`.

Mesure du 22/12/2026, pour les 6 mots-clés :

| Fenêtre | Maximum par mot-clé | Total des résultats | Identifiants uniques |
|---|---|---|---|
| 2 jours (réglage du cron) | 12 | 29 | 26 |
| 7 jours | 30 | 84 | 77 |
| 30 jours | 122 | 292 | 279 |

- **Marge :** la fenêtre de 2 jours utilise environ 1 % du plafond. Même un rattrapage de 30 jours reste à 12 % du plafond.
- **Fenêtre de perte :** le cron collecte chaque nuit les 2 derniers jours. Une nuit ratée est rattrapée automatiquement par la nuit suivante. À partir de deux nuits ratées, il manque des commentaires, mais rien n'est perdu définitivement : l'API garde l'historique, et un rattrapage manuel (`python etl/ingest.py 30`) les récupère, sans doublon grâce à l'idempotence.

## Les identifiants

| Identifiant | Règle | Exemple |
|---|---|---|
| `verbatim_id` | identifiant unique du commentaire : `hn_` + `objectID` Hacker News | `hn_41234567` |
| `batch_id` | date UTC de la collecte, au format AAAA-MM-JJ. C'est la date de `_ingested_at` (timestamp Unix) : les fichiers collectés avant J02 en reçoivent un au nettoyage, sans être réécrits | `2026-12-18` |
| `run_id` | uuid4, un nouveau à chaque tentative, transmis par le runner dans la variable `RUN_ID` (créé par le script s'il est lancé seul) ; jamais dans une clé d'unicité | `3f2a9c1e-…` |
| `transform_version` | constante `TRANSFORM_VERSION` dans `etl/transform.py`, changée à chaque modification des règles de nettoyage | `v1`, puis `v2` |
| `author_id` | pseudo Hacker News haché : HMAC-SHA256 avec la clé secrète `HASH_SALT`, 16 premiers caractères hexadécimaux ; la clé doit être identique en local, en dev et en prod, sinon les codes changent | `3f9a0c4e1b7d2a65` |
| `model_version` | date d'entraînement + 7 premiers caractères du commit | `2026-12-20-a1b2c3d` |

`batch_id` désigne des données : il reste le même quand on rejoue un lot. `run_id` désigne une tentative : il change à chaque lancement.

## Les étapes ADKAR

`adkar_stage` (LLM) et `predicted_stage` (modèle) prennent une de ces six valeurs, définies dans `etl/schemas.py` :
`Awareness`, `Desire`, `Knowledge`, `Ability`, `Reinforcement`, `none` (texte hors sujet).

## Les colonnes de Gold

Le modèle lit ces colonnes : `verbatim_id`, `batch_id`, `transform_version`, `text`, `lang`, `created_on`, `adkar_stage`.

Gold est produit par `python -m etl.gold` : jointure **à gauche** de Silver et de `adkar_stage` (pris seul dans `clean/classified.parquet`) sur `verbatim_id`. Toutes les lignes de Silver sont gardées ; `adkar_stage` est vide pour un texte que le LLM n'a pas encore classé. Le contrôle `gold_schema` (`etl/schemas.py`) est strict : exactement ces 7 colonnes, sinon rien n'est écrit.

En attendant de passer à Gold, `ml/train.py` lit `clean/verbatims.parquet` joint à `clean/classified.parquet` sur `verbatim_id`.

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

`pipeline/runner.py` (depuis J07) lance les étapes dans cet ordre fixe, avec `python -m pipeline.runner` :

```
ingest → clean → classify → gold → score → load_sql → index
```

- Chaque étape est une fonction `main(ctx)`, avec `ctx = {"batch_id": ..., "run_id": ...}`. Elle lève une exception en cas d'échec : les étapes suivantes sont marquées `SKIPPED`, une alerte part sur Discord et le runner sort avec le code 1.
- `main(ctx)` renvoie `{"rows_in": ..., "rows_out": ...}` :

| Étape | `rows_in` | `rows_out` |
|---|---|---|
| `ingest` | identifiants uniques reçus de l'API | nouveaux commentaires écrits dans Bronze |
| `clean` | fichiers bruts lus | verbatims propres |
| `classify` | textes envoyés au LLM | classements valides gardés |
| `gold` | lignes de Silver | lignes de Gold |
| `index` | verbatims lus | morceaux indexés dans ChromaDB |

- `classify` et `index` sont optionnelles : sans clé LLM (`LLM_API_KEY`), elles sont marquées `SKIPPED` sans arrêter le reste.
- `score` (`ml/score.py`) et `load_sql` (`db/load.py`) sont les étapes de Marine. Tant qu'elles n'existent pas, le runner les marque `SKIPPED`. Pour les brancher (J15) : remplacer `None` par `"ml.score"` et `"db.load"` dans la liste `STEPS`.
- Option `--from <étape>` : rejoue à partir d'une étape, sans recollecter.
- Option `--batch-id <date>` : force le lot à rejouer (par défaut : la date UTC du jour). Un autre lot que celui du jour est refusé si la collecte est lancée, car un commentaire collecté aujourd'hui appartient au lot d'aujourd'hui. Les étapes recalculent toujours Silver et Gold en entier : l'option indique au titre de quel lot on rejoue, elle ne filtre pas les lignes.
- `etl/run_pipeline.sh`, appelé par le cron, lance simplement le runner et lui transmet ses options.

## Le log du pipeline

Une ligne JSON par étape dans `logs/pipeline.jsonl`, avec les champs :
`ts`, `run_id`, `batch_id`, `step`, `status` (`OK`, `FAILED` ou `SKIPPED`), `duration_s`, `rows_in`, `rows_out`.

La dernière ligne d'un lancement a `step = "pipeline"` et `status = "OK"` ou `"FAILED"`. L'alerte de retard s'appuie sur cette ligne.

Exemple :

```json
{"ts": "2026-12-18T03:00:12Z", "run_id": "3f2a9c1e-…", "batch_id": "2026-12-18", "step": "ingest", "status": "OK", "duration_s": 41.2, "rows_in": 26, "rows_out": 6}
```

## Les alertes

Signature cible : `alert(message, level="CRITICAL", step=None, run_id=None)` dans `monitoring/alerts.py`. Aujourd'hui, la fonction n'accepte que `alert(message)`.
Les appels actuels, `alert(message)`, continueront de fonctionner sans changement.
