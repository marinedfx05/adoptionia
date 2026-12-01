# adoptionia — Assistant d'analyse de l'adoption de l'IA (ADKAR)

Aide les managers à comprendre **où leur équipe bloque** dans l'adoption d'un outil d'IA, selon le modèle ADKAR,
et génère des **plans d'action appuyés sur de vrais verbatims**, cités et vérifiables.

**Démo :** http://13.53.235.169:8501
**Équipe :** Alexandra, Alexandre, Florian, Marine — Jedha, formation AI Fullstack


![Tableau de bord](docs/img/j6_dashboard.png)

## Le problème
Un manager qui déploie un outil d'IA reçoit des dizaines de retours en texte libre sans savoir où l'équipe bloque.
Les lire et les trier prend environ une journée, et les actions sont choisies « au feeling ».

## La solution
1. **Collecte et nettoyage** : chaque nuit, un ETL récupère des témoignages réels sur l'IA au travail (API Hacker News),
   les nettoie, les valide (Pandera) et les **anonymise** avant tout traitement.
2. **Classification** : un LLM (OpenAI, via la passerelle Jedha) classe chaque verbatim dans l'étape ADKAR qui bloque
   (Awareness, Desire, Knowledge, Ability, Reinforcement), en s'appuyant sur notre guide ADKAR (RAG).
3. **Plans d'action** : un RAG génère un plan de 3 actions qui **cite ses verbatims sources**.
4. **Production** : API FastAPI + interface Streamlit dans Docker, sur AWS (EC2 + S3) décrit en Terraform,
   pipeline planifié par CRON, surveillance (logs, latence p95, alertes Discord, contrôle hebdomadaire de la qualité).

## Architecture
![Diagramme logique](docs/architecture_logique.png)
![Diagramme physique](docs/architecture_physique.png)

## Résultats
| Mesure | Valeur |
| --- | --- |
| Exactitude de la classification ADKAR (90 verbatims annotés) | 54 % (prompt v2 ; 49 % en v1) |
| Note des plans d'action (grille sur 5, 10 plans, 3 correcteurs) | 4,3 / 5 (pertinent 4,6 · actionnable 4,5 · fondé 4,0) |
| Pertinence de la recherche sémantique | 7 / 15 en anglais (3 / 10 en français) |
| Données en production | 200 verbatims, 95 frictions ; blocage principal : Desire (44 %) |
| Latence p95 (premier test en local) | 0,8 s |
| Délai d'alerte quand l'API tombe | 1 min 12 s |
| Tests automatiques | 19 tests (pytest) |
| Coût du projet | 0 € payé : ~2 $ AWS couverts par les crédits + 0,44 € de LLM (plafond Jedha : 10 €) |

## Sécurité et données personnelles
- Anonymisation dès le nettoyage : pseudos remplacés par une empreinte, e-mails, URLs et mentions masqués ; aucun texte de verbatim dans les logs.
- Aucun secret dans le dépôt ni dans l'image Docker (`.env` ignoré par Git et par Docker).
- Le serveur n'a aucune clé AWS : il utilise un rôle IAM limité à son seul bucket.
- Pare-feu minimal : seule l'interface (port 8501) est publique ; SSH réservé à l'équipe ; API joignable uniquement depuis le serveur.

## Lancer en local (Mac)
Prérequis : Docker Desktop, et un fichier `.env` à la racine contenant les variables suivantes (valeurs fournies par l'équipe, jamais sur GitHub) :

    AWS_ACCESS_KEY_ID=...
    AWS_SECRET_ACCESS_KEY=...
    AWS_DEFAULT_REGION=eu-north-1
    S3_BUCKET=adoptionia-dev-md
    JEDHA_AI_API_KEY=...
    JEDHA_AI_BASE_URL=...
    LLM_MODEL=...
    HASH_SALT=...              # sert à coder les pseudos (anonymisation)
    EMBEDDING_MODEL=...        # facultatif (par défaut : text-embedding-3-small)
    DISCORD_WEBHOOK=...        # facultatif : alertes

Puis :

    git clone https://github.com/marinedfx05/adoptionia.git && cd adoptionia
    # créer le fichier .env ci-dessus
    mkdir -p data logs
    docker compose up -d --build
    docker compose run --rm api bash etl/run_pipeline.sh
    # ouvrir http://localhost:8501

Tests : `pytest -v`

## Mise en production
Infrastructure : `infra/` (Terraform). Installation du serveur, CRON et dépannage : voir le [runbook](docs/runbook.md).

## Structure du dépôt
| Dossier | Contenu |
| --- | --- |
| etl/ | collecte, nettoyage, anonymisation, contrôles Pandera, pipeline |
| rag/ | embeddings, ChromaDB, classification, plans d'action |
| api/ | API FastAPI (analyse, statistiques, plans, métriques) |
| ui/ | interface Streamlit |
| monitoring/ | journal des requêtes, alertes Discord, contrôle qualité |
| infra/ | Terraform (AWS) |
| eval/ | jeu de test annoté, évaluation, grille des plans |
| knowledge/ | guide ADKAR (base de connaissances du RAG) |
| notebooks/ | explorations (choix des mots-clés Hacker News, tests) |
| docs/ | charte, diagrammes, runbook, lignée, journal, captures |

## Limites
Les témoignages viennent de Hacker News (surtout des développeurs anglophones) : ce ne sont pas les salariés d'une entreprise.
L'architecture est prête pour une vraie enquête interne : seule l'étape de collecte changerait.

## Documentation
- [Charte](docs/charte.md) · [Sources de données](docs/sources_donnees.md) · [Runbook](docs/runbook.md) · [Lignée des données](docs/lineage.md) · [Journal](docs/journal.md)


