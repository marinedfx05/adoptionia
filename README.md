# adoptionia — Assistant d'analyse de l'adoption de l'IA (ADKAR)

Aide les managers à comprendre **où leur équipe bloque** dans l'adoption d'un outil d'IA, selon le modèle ADKAR,
et génère des **plans d'action appuyés sur de vrais verbatims**, cités et vérifiables.

**Démo :** http://13.53.235.169:8501
**Vidéo de production (2-3 min) :** [voir sur Google Drive](https://drive.google.com/drive/folders/17Z61ui7J4cfk8hn-hvnR46MipZ86BM8B)
**Présentation de soutenance :** [voir sur Google Slides](https://docs.google.com/presentation/d/1BD3DLEojKTxXARBL2m75yhMeHukzhdMQ/edit)
**Suivi du projet :** [board GitHub](https://github.com/users/marinedfx05/projects/1)
**Équipe :** Marine et Alexandre — Jedha, formation AI Fullstack (première version, jusqu'en décembre 2026, réalisée avec Alexandra et Florian)


![Tableau de bord](docs/img/j10_dashboard.png)

## Le problème
Un manager qui déploie un outil d'IA reçoit des dizaines de retours en texte libre sans savoir où l'équipe bloque.
Les lire et les trier prend environ une journée, et les actions sont choisies « au feeling ».

## La solution
1. **Collecte et nettoyage** : chaque nuit, un ETL récupère des témoignages réels sur l'IA au travail (API Hacker News),
   les nettoie, les valide (Pandera) et les **anonymise** avant tout traitement.
2. **Classification** : un LLM (Mistral AI ; OpenAI via la passerelle Jedha jusqu'en décembre 2026) classe chaque verbatim dans l'étape ADKAR qui bloque
   (Awareness, Desire, Knowledge, Ability, Reinforcement), en s'appuyant sur notre guide ADKAR (RAG).
3. **Plans d'action** : un RAG génère un plan de 3 actions qui **cite ses verbatims sources**.
4. **Production** : API FastAPI + interface Streamlit dans Docker, sur AWS (EC2 + S3) décrit en Terraform,
   pipeline planifié par CRON, surveillance (logs, latence p95, alertes Discord, contrôle hebdomadaire de la qualité).

## Architecture
![Diagramme logique](docs/architecture_logique.png)
![Diagramme physique](docs/architecture_physique.png)

## Résultats
Les chiffres ci-dessous ont été mesurés en décembre 2026 avec les modèles OpenAI (`gpt-4.1`, `gpt-4.1-mini`) de la passerelle Jedha. Depuis le 21/12/2026, le projet utilise Mistral AI (`mistral-small-latest`, embeddings `mistral-embed`) : ces chiffres seront mesurés à nouveau avec ce modèle.

| Mesure | Valeur |
| --- | --- |
| Exactitude de la classification ADKAR (90 verbatims annotés) | environ 70 % avec `gpt-4.1`, le modèle en production (63 et 62 sur 90, deux essais) ; 54 % avec `gpt-4.1-mini`, notre premier modèle |
| Référence à battre : répondre toujours « hors sujet » | 59 % (53 des 90 verbatims sont hors sujet) |
| Bonne étape trouvée sur les 37 vrais freins | 16 sur 37 avec `gpt-4.1` : c'est notre principale marge de progrès |
| Note des plans d'action (grille sur 5, 10 plans, 3 correcteurs) | 4,3 / 5 (pertinent 4,6 · actionnable 4,5 · fondé 4,0) |
| Pertinence de la recherche sémantique | 7 / 15 en anglais (3 / 10 en français) |
| Données en production | au 02/12 : 236 verbatims, 94 frictions ; trois blocages presque à égalité : Desire 32 %, Awareness 30 %, Ability 27 % (Reinforcement 7 %, Knowledge 4 %) |
| Durée d'un plan d'action en production (02/12, 6 plans) | moins de 10 s avec `gpt-4.1` (5 plans sur 6 entre 4 et 6 s) ; avant, avec `gpt-4.1-mini`, la latence p95 de l'application était d'environ 15 s |
| Délai d'alerte quand l'API tombe | 1 min 12 s |
| Tests automatiques | 33 tests (pytest) |
| Coût du projet | 0 € payé : ~2 $ AWS couverts par les crédits + 1,23 € de LLM sur la clé de production au 02/12, reclassement avec `gpt-4.1` compris (plafond Jedha : 10 €) |

## Sécurité et données personnelles
- Anonymisation dès le nettoyage : pseudos remplacés par une empreinte, e-mails, URLs et mentions masqués, y compris dans les textes saisis sur la page « Analyser un verbatim » ; aucun texte de verbatim dans les logs.
- Aucun secret dans le dépôt ni dans l'image Docker (`.env` ignoré par Git et par Docker).
- Le serveur n'a aucune clé AWS : il utilise un rôle IAM limité à son seul bucket.
- Pare-feu minimal : seule l'interface (port 8501) est publique ; SSH réservé à l'équipe ; API joignable uniquement depuis le serveur.

## Lancer en local (Mac)
Prérequis : Docker Desktop, et un fichier `.env` à la racine contenant les variables suivantes (valeurs fournies par l'équipe, jamais sur GitHub) :

    AWS_ACCESS_KEY_ID=...
    AWS_SECRET_ACCESS_KEY=...
    AWS_DEFAULT_REGION=eu-north-1
    S3_BUCKET=adoptionia-dev-md
    LLM_API_KEY=...            # clé Mistral AI
    LLM_BASE_URL=...           # facultatif (par défaut : https://api.mistral.ai/v1)
    LLM_MODEL=...              # facultatif (par défaut : mistral-small-latest)
    HASH_SALT=...              # sert à coder les pseudos (anonymisation)
    EMBEDDING_MODEL=...        # facultatif (par défaut : mistral-embed)
    DISCORD_WEBHOOK=...        # facultatif : alertes

Puis :

    git clone https://github.com/marinedfx05/adoptionia.git && cd adoptionia
    # créer le fichier .env ci-dessus
    mkdir -p data logs
    docker compose up -d --build
    docker compose run --rm api bash etl/run_pipeline.sh
    # ouvrir http://localhost:8501

Tests : `pytest -v` (lancés aussi par GitHub Actions à chaque Pull Request)

## Mise en production
Infrastructure : `infra/` (Terraform). Installation du serveur, CRON et dépannage : voir le [runbook](docs/runbook.md).

## Structure du dépôt
| Dossier | Contenu |
| --- | --- |
| etl/ | collecte, nettoyage, anonymisation, contrôles Pandera, pipeline |
| pipeline/ | runner : enchaîne les étapes, s'arrête sur erreur, reprend à une étape (`python -m pipeline.runner --from gold`) |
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
L'architecture est prête pour une vraie enquête interne : il faudrait adapter la collecte et le nettoyage.

Le jeu de test est petit (90 verbatims, donc 1 verbatim ≈ 1 point) et il a aussi servi à régler le prompt : l'exactitude sur de nouveaux textes peut être plus basse.
La note des plans d'action (4,3 / 5) a été donnée à des plans écrits par `gpt-4.1-mini`.
Les thèmes sont écrits librement par le LLM : presque chaque verbatim a le sien, donc la liste « Thèmes les plus fréquents » dit peu de choses pour l'instant.
Une deuxième source, Anthropic Interviewer, a été étudiée mais n'est pas encore intégrée (voir [Sources de données](docs/sources_donnees.md)).

## Documentation
- [Charte](docs/charte.md) · [Sources de données](docs/sources_donnees.md) · [Runbook](docs/runbook.md) · [Lignée des données](docs/lineage.md) · [Journal](docs/journal.md)


