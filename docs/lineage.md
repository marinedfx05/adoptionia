# Dictionnaire de données et lignée — adoptionia

Ce fichier répond à la question « d'où vient ce champ, et qu'est-ce qu'on lui a fait ? » pour chaque donnée du projet.

## Vue d'ensemble

```
API Algolia Hacker News
   │  etl/ingest.py  (6 mots-clés du J1, /search_by_date, idempotent)
   ▼
S3 raw/hn/<objectID>.json      ← copie exacte de la réponse de l'API (+ _query, _ingested_at, batch_id, run_id)
S3 raw/batches/<batch_id>.json ← manifeste du lot : comptes rapprochés et identifiants écrits (voir data-contract.md)
   │  python -m etl.run_clean  (extract.py → transform.py → load.py)
   ▼
S3 clean/verbatims.parquet     ← verbatims propres et anonymisés
   │  python -m etl.run_classify  (LLM + guide ADKAR, 200 nouveaux verbatims au maximum par lancement)
   ▼
S3 clean/classified.parquet    ← les mêmes verbatims, avec leur étape ADKAR
   │  python -m etl.gold  (Silver + adkar_stage, jointure à gauche)
   ▼
S3 gold/verbatims_gold.parquet ← 7 colonnes du contrat, lues par le modèle scikit-learn
   │  python -m rag.index
   ▼
ChromaDB data/chroma           ← collections « verbatims » et « adkar_knowledge »
```

`python -m etl.rebuild` refait le fichier propre et la base vectorielle depuis la zone brute. Il faut ensuite lancer `python -m pipeline.runner --from classify` (classement, Gold, puis indexation) pour retrouver les étapes ADKAR.

Chaque nuit, `pipeline/runner.py` enchaîne toutes ces étapes (voir data-contract.md, « Le runner »).

## Zone brute : S3 raw/hn/

Un fichier JSON par commentaire, nommé par son `objectID` : relancer l'ingestion ne crée aucun doublon.

| Champ | Origine | Remarque |
| --- | --- | --- |
| objectID, comment_text, author, created_at, created_at_i, story_title, story_id, parent_id, story_url, updated_at, _tags, _highlightResult | réponse de l'API Algolia HN, sans modification | contient encore le pseudo (`author`) et le HTML : la zone brute n'est jamais exposée |
| _query | ajouté par etl/ingest.py | le premier mot-clé qui a trouvé le commentaire |
| _ingested_at | ajouté par etl/ingest.py | horodatage Unix de l'ingestion (le même pour tout un lancement) |
| batch_id | ajouté par etl/ingest.py | lot : date UTC de `_ingested_at` (AAAA-MM-JJ), clé du manifeste `raw/batches/<batch_id>.json` |
| run_id | ajouté par etl/ingest.py | tentative qui a écrit le fichier : variable `RUN_ID`, sinon uuid4 |

## Fichier propre : clean/verbatims.parquet

| Champ | Type | Origine | Transformation |
| --- | --- | --- | --- |
| verbatim_id | texte | objectID de l'API HN | préfixe "hn_" ; unique |
| source | texte | ajouté | "hn" (la valeur "survey" est prévue pour l'enquête) |
| text | texte | comment_text de l'API HN | citations d'autres commentaires (`>`) retirées ; HTML retiré et entités décodées ; e-mails → [EMAIL], URLs → [URL], mentions @ → [USER] |
| context | texte | story_title de l'API HN | anonymisé comme `text` ; vide si absent |
| author_id | texte | author de l'API HN | hash à clé HMAC-SHA256 du pseudo, avec la clé secrète HASH_SALT (dans le .env), 16 caractères hexadécimaux (depuis J05, 8 avant) ; le pseudo n'est jamais conservé |
| created_on | date (UTC) | created_at de l'API HN | converti en date UTC |
| ingested_on | date (UTC) | _ingested_at, ajouté à l'ingestion | converti en date UTC |
| lang | texte | calculé | détection automatique (langdetect, résultat stable) ; on garde en et fr |
| batch_id | texte (AAAA-MM-JJ) | batch_id du fichier brut | repris tel quel ; pour les fichiers collectés avant J02, date UTC de _ingested_at |
| transform_version | texte (v1, v2…) | constante TRANSFORM_VERSION d'etl/transform.py | version des règles de nettoyage qui ont produit la ligne |

## Fichier classé : clean/classified.parquet

Toutes les colonnes de `clean/verbatims.parquet`, plus la réponse du LLM (`rag/classify.py`) :

| Champ | Type | Contenu |
| --- | --- | --- |
| adkar_stage | texte | Awareness, Desire, Knowledge, Ability, Reinforcement ou none (hors sujet) |
| friction | vrai / faux / inconnu | le verbatim décrit-il un frein ? |
| theme | texte | thème en 3 à 5 mots, écrit librement par le LLM |
| sentiment | texte | negatif, neutre ou positif |
| justification | texte | une phrase qui explique le choix |
| prompt_version | texte | version du prompt utilisée (ex. v2) |
| llm_model | texte | modèle demandé au moment du classement (variable LLM_MODEL, ex. mistral-small-latest) ; vide pour les lignes classées avant l'ajout de cette colonne |

Un verbatim déjà classé n'est pas reclassé. Une réponse invalide part dans `rejected/` et le verbatim est réessayé au lancement suivant.
Après un changement de modèle, `llm_model` montre quelles lignes viennent de l'ancien : elles ne sont pas reclassées automatiquement.
Limite connue : un nom comme `mistral-small-latest` désigne la dernière version du fournisseur, qui peut changer sans que le nom change.

## Zone Gold : gold/verbatims_gold.parquet

Produite par `etl/gold.py`, contrôlée par `gold_schema` (strict : aucune colonne en plus).

| Champ | Origine |
| --- | --- |
| verbatim_id, batch_id, transform_version, text, lang, created_on | Silver (`clean/verbatims.parquet`), sans modification |
| adkar_stage | `clean/classified.parquet` ; vide si le texte n'est pas encore classé |

## Règles de filtrage (dans l'ordre d'etl/transform.py)

| # | Règle | Pourquoi | Lignes restantes (25/11/2026) |
| --- | --- | --- | --- |
| 0 | Entrée : fichiers de raw/hn/ | | 471 |
| 1 | Texte présent (comment_text non vide) | un commentaire supprimé n'a pas de texte | 471 |
| 2 | Exclure les fils « Who is hiring / Seeking work » | ce sont des offres d'emploi, pas des témoignages | 458 |
| 3 | Doublons d'identifiant | sécurité, en plus de l'ingestion idempotente | 458 |
| 4 | Doublons de texte | même texte publié sous deux identifiants | 458 |
| 5 | Longueur entre 30 et 3 000 caractères | trop court = pas de témoignage ; trop long = rare et dilue le sens | 452 |
| 6 | Parle du travail : un mot de WORK_WORDS (etl/transform.py) en début de mot | « network » ne compte pas, « teams » oui | 447 |
| 7 | Langue en ou fr | le modèle et le guide sont en anglais/français | 447 |

Tests : `pytest -v` (tests/test_transform.py) vérifie chaque règle.

## Base vectorielle : ChromaDB (dossier data/chroma, non versionné)

| Collection | Contenu | Identifiant | Origine |
| --- | --- | --- | --- |
| verbatims | morceaux de `text` (texte entier si ≤ 800 caractères, sinon morceaux de 500 avec 50 de chevauchement) + embedding mistral-embed (1 024 nombres) | `<verbatim_id>_<n° du morceau>` | clean/classified.parquet |
| adkar_knowledge | une section par étape ADKAR (titre `## …`) + embedding | `kb_<n°>` | knowledge/adkar_guide.md (rédigé par l'équipe) |

Métadonnées de chaque morceau de verbatim : verbatim_id, source, lang, adkar_stage, created_on.
L'indexation utilise un `upsert` : relancer `python -m rag.index` ne crée aucun doublon.

## Données personnelles

- Pseudos : jamais en clair après la zone brute (empreinte salée).
- E-mails, URLs, mentions : masqués dans `text` et `context`.
- Limite connue : les noms propres écrits dans un texte ne sont pas masqués (il faudrait un outil de reconnaissance des noms, piste J9).
- Seuls des verbatims déjà anonymisés sont envoyés à l'API d'embeddings et au LLM, y compris ceux saisis sur la page « Analyser un verbatim ».



## De l'écran du manager jusqu'à la source

| Ce qu'affiche l'app | Calculé par | À partir de | Source d'origine |
| --- | --- | --- | --- |
| "Blocage principal : Desire, 32 % des frictions" (au 02/12) | route /stats (part de adkar_stage parmi les frictions) | clean/classified.parquet | LLM appliqué à text, issu de comment_text (API HN) |
| Top 5 des thèmes | route /stats (theme le plus fréquent) | clean/classified.parquet | LLM, champ theme |
| Plan d'action | route /action-plan | 8 morceaux ChromaDB "verbatims" de l'étape + 2 sections "adkar_knowledge" | API HN + knowledge/adkar_guide.md (rédigé par l'équipe) |
| Identifiant cité [hn_412] | métadonnée ChromaDB verbatim_id | clean/verbatims.parquet | objectID de l'API HN |
| Latence p95 | route /metrics | logs/api.jsonl | middleware de l'API |
| Lignes rejetées | etl/schemas.py | rejected/*.parquet (colonne reject_reason) | règles Pandera |
