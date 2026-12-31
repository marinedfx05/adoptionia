# Journal de bord — adoptionia

## J0 — 24/11/2026
**Fait :** structure du projet (dossiers etl, rag, api, ui…), .gitignore, .env.example, requirements.txt, environnement Python 3.11, outil GitHub (gh), premier envoi sur GitHub (Marine)
**Choix + pourquoi :** Python 3.11 plutôt que 3.14, car plusieurs bibliothèques (pandas…) ne sont pas encore disponibles en 3.14 sur Mac Intel ; embeddings via l'API OpenAI plutôt que sentence-transformers, car PyTorch ne s'installe plus sur Mac Intel ; installation avec --prefer-binary pour éviter de compiler des bibliothèques
**Problème rencontré + solution :**
- Homebrew impossible à installer sur Mac Intel → gh installé depuis le .zip téléchargé (copie dans /usr/local/bin)
- Dossier créé à la main au lieu d'être cloné → git init + git remote add origin, puis fusion avec le .gitignore déjà présent sur GitHub (conflit résolu en gardant notre version)
- GitHub a bloqué le push : des clés AWS étaient dans .env.example → clés déplacées dans .env (ignoré par Git), commit refait avec git reset --soft
- pip : torch introuvable, pandas et cryptography impossibles à compiler → Python 3.11, suppression de sentence-transformers, --prefer-binary
**Preuve :** dépôt https://github.com/marinedfx05/adoptionia (commit « structure initiale »), capture du terminal « Environnement OK »


## J1 — 24/11/2026
**Fait :** board + 13 issues (Marine), charte et schéma v1 (Marine), exploration HN (Alexandre), choix de la source enquête (Alexandre)
**Choix + pourquoi :** 
- LLM + RAG car texte libre ; HN car réel, renouvelé, sale ; mots-clés retenus : ChatGPT at work, AI mandate
- Anthropic Interviewer, sur Hugging Face. : seul jeu qui coche les 4 critères. 1 250 entretiens de vrais professionnels sur l'IA au travail, en texte libre, licence CC-BY (usage autorisé en citant la source), et les participants ont consenti à la publication.
- Écartés : WORKBank (aucune licence déclarée), ECHO/Reddit (licence floue), et deux jeux Kaggle/Mendeley qui sont synthétiques.
- Projet final AI fullstack

---

## Jour 1 — Partie 4 : exploration Hacker News (Alexandre, tranche données)

Objectif : choisir les mots-clés pour récupérer, via l'API Algolia de Hacker News, des commentaires où une personne raconte son expérience de l'adoption de l'IA au travail. Ces commentaires seront ensuite classés selon ADKAR.

Détail complet, chiffres et extraits : [`notebooks/explore_hn.ipynb`](../notebooks/explore_hn.ipynb).

### Décision

Endpoint `/search_by_date`, 6 mots-clés :

`"my job" AI` · `"my company" AI` · `"my team" AI` · `"my employer" AI` · `"my coworkers" AI` · `"my manager" AI`

La configuration à reprendre dans l'ETL (`MOTS_CLES`, `ENDPOINT`, `FILTRES`) se trouve dans la dernière cellule de code du notebook.

### Comment on a choisi

- 54 mots-clés testés et 4 269 commentaires lus et notés à la main, sans voir le mot-clé qui les avait ramenés (0 = hors sujet, 1 = partiel, 2 = témoignage riche).
- Ce qui fonctionne : une expression personnelle entre guillemets suivie de « AI ». Score moyen de 31/100, contre 8/100 pour les mots-clés sans guillemets.
- Les mots-clés pensés pour une étape ADKAR précise (« AI will replace my job », « don't know how to use AI »…) ne fonctionnent pas. Les étapes ADKAR apparaissent dans les témoignages ramenés par les 6 expressions.
- Chaque mot-clé retenu a été vérifié sur 70 commentaires (deux passes de lecture) : entre 39 et 60 % de commentaires pertinents. Les 6 mots-clés ne partagent que 3 % de doublons.

### Volume attendu

- Environ 5 400 commentaires bruts depuis 2023, dont environ 1 700 pertinents (estimation à ±25 %).
- Environ 25 nouveaux commentaires pertinents par semaine, donc les 2 000 seront atteints vers fin février 2027.
- Si on manque de données avant, 4 mots-clés de réserve sont prêts (deuxième passe de lecture à faire avant de les ajouter) : `"my org" AI`, `"my workplace" AI`, `"my boss" AI`, `"our company" AI`.

### Pour l'ETL

- Paramètres : `tags=comment` et `restrictSearchableAttributes=comment_text` (pour ne pas récupérer des commentaires où « AI » n'apparaît que dans le titre du fil).
- Découper la collecte par tranches de 6 mois : l'API ne renvoie jamais plus de 1 000 résultats par requête.
- Ne pas se fier à `nbHits` : c'est parfois une estimation fausse. Il faut compter les résultats réellement téléchargés.
- Une pause de 0,6 s entre deux appels, un timeout de 15 s et 3 essais en cas d'erreur.

### Pour le nettoyage

- Retirer le HTML (`<p>`, `<a>`, `<code>`) et décoder les entités (`&#x27;`, `&gt;`…) avec `html.unescape`. On en trouve dans 85 % des commentaires.
- Supprimer les citations d'autres commentaires, c'est-à-dire les lignes qui commencent par `>` (18 % des commentaires).
- Supprimer le champ `author` (pseudo).
- Dédoublonner sur `objectID`, puis sur le texte normalisé (le même texte est parfois publié sous deux identifiants).
- Écarter les textes de moins de 150 caractères et les fils « Who is hiring » / « Seeking work ».

### Pour la classification

- Environ la moitié des commentaires collectés sera hors sujet. Il faut d'abord trier « pertinent / pas pertinent », puis classer selon ADKAR.
- Les notes manuelles (environ 4 800 commentaires, fichier `data/notes_pertinence.json`) peuvent servir de jeu de test étiqueté. Elles ne sont pas sur Git : demander le fichier à Alexandre.

### Limites à assumer

- Population : surtout des développeurs anglophones de la tech, plutôt critiques envers l'IA.
- Les étapes Knowledge et Reinforcement sont peu représentées. Ability (la mise en pratique qui échoue) domine.
- Notation faite par une seule personne. Un deuxième annotateur sur une centaine de commentaires renforcerait le résultat.
- Les témoignages pertinents sont surtout récents (2025-2026). Avant 2025, seul un commentaire sur cinq est utile environ.

**Chiffres :** 
- Mots-clés retenus : 6 expressions personnelles entre guillemets suivies de « AI » : "my job", "my company", "my team", "my employer", "my coworkers", "my manager". Elles ont été choisies parmi 54 mots-clés testés, après la lecture et la notation manuelle de 4 269 commentaires (voir notebooks/explore_hn.ipynb).
**Problème rencontré + solution :** 
- push refusé (clés AWS dans .env.example) → clés retirées, .env.example vidé
**Preuve :** docs/img/j1_board.png, PR #5, PR #6


## J2 — 24/11/2026

**Fait :**
- Marine : création du bucket S3 `adoptionia-dev-md` et partage des accès aux trois autres (utilisateur IAM `adoptionia-dev`, jamais de clés root).
- Alexandre : script `etl/ingest.py` qui récupère les commentaires Hacker News via l'API Algolia (30 derniers jours) et les dépose dans `raw/hn/` ; explication du principe aux trois autres avant de coder.
- Florian : script d'ingestion de la source enquête (PR #36, fermée sans fusion : cette source n'est pas intégrée au pipeline, voir `docs/sources_donnees.md`) ; premier conteneur Docker (« Bonjour depuis Docker »).
- Marine : guide ADKAR (5 étapes, branche `8-guide-adkar`).
- Alexandra : relecture de la Pull Request du guide ADKAR.
**Choix + pourquoi :**
- Région `eu-north-1` (Stockholm) : imposée par la nouvelle console « projets » d'AWS (non modifiable) ; données en Union européenne, donc conformes au RGPD.
- Ingestion idempotente (`already_in_s3`) : relancer le script ne crée pas de doublons, ce qui est indispensable pour le CRON nocturne du J7.
- On garde les données brutes telles quelles dans `raw/` : le nettoyage se fait au J3 dans `clean/`, et on peut toujours revenir à la source.
- https://docs.google.com/spreadsheets/d/1W936TQeUWrjJgbOS5q2qEh7ce0rEgzYP/edit?usp=sharing&ouid=112029323168542978884&rtpof=true&sd=true Pour créer le guide, j'ai repris les commentaires clean du dataset HN et j'ai créé ensuite dans adkar_guide.md toutes les actions à proposer au manager suivant chaque problématique et les signaux que l'on reçoit. 

**Chiffres :**
- 470 fichiers dans raw/hn/ après le 1er lancement (objectif ≥ 300).
- 2e lancement : 496 « déjà présent », 0 nouveaux (preuve : pas de doublons).
- Durée d'un lancement : moins d'1 min (relance chronométrée : 36 s).

Le 1er lancement couvrait 60 jours au lieu de 30 : sur 30 jours, nos 6 mots-clés ne ramenaient qu'environ 250 commentaires, sous l'objectif de 300.
« 496 déjà présents » est plus grand que 470 parce que 26 commentaires contiennent deux de nos mots-clés : le script les voit deux fois, mais ne les écrit qu'une fois.
Aujourd'hui, raw/hn/ contient 471 fichiers : 1 nouveau commentaire publié entre deux lancements.
Preuve en image : docs/img/j2_idempotence.png (PR #34). 

**Problème rencontré + solution :**
- `.env` encore réglé sur `eu-west-3` (Paris), d'où des erreurs d'accès au bucket → remplacé par `AWS_REGION=eu-north-1` et l'équipe prévenue.
- `git checkout` refusé à cause de modifications locales du notebook → `git restore` sur le notebook, puis commit du reste.
- Fichiers « disparus » (journal, charte, guide) : ils étaient sur d'autres branches → retrouvés avec `git log --all -- <fichier>` et `git branch -a --contains <commit>`.
**Preuve :** capture console S3 (`raw/hn/`), capture du 2e lancement, PR #34 (ingestion, Closes #6), PR #36 (Florian, issue #7, fermée sans fusion), PR #18 (guide ADKAR), PR #17 (journal J2).



## J3 — 25/11/2026

**Fait :**
- Alexandra : atelier « bases de pandas » (20 min, chacun·e dans son notebook) puis validation du schéma cible ; renommage des colonnes `author_id`, `created_on`, `ingested_on` pour un schéma plus lisible.
- Alexandre : ETL en 4 fichiers (`extract.py`, `transform.py`, `load.py`, `run_clean.py`), lancé → `clean/verbatims.parquet` sur S3 ; notebook `check_clean.ipynb` pour relire le résultat.
- Florian : tests `pytest` écrits le matin sans attendre l'ETL (version non enregistrée dans Git ; les tests du nettoyage du dépôt sont ceux de la PR #40 : 10 passed, relancés le 31/12/2026) ; il a mené la vérification de la qualité à l'œil.
- Marine : premier essai de Terraform (`init`, `plan`, `apply`, `destroy` sur un bucket de test) ; guide ADKAR enrichi avec 25 verbatims réels (5 par étape) tirés de `clean/verbatims.parquet`.

**Choix + pourquoi :**
- Une fonction par règle de nettoyage : chaque règle est testable seule et on sait combien de lignes elle retire.
- Pseudo de l'auteur remplacé par un code (hash SHA-256) ; emails, URL et @mentions masqués : aucune donnée personnelle dans `clean/` (RGPD).
- Texte de 30 à 3 000 caractères : en dessous, pas de sens exploitable ; au-dessus, ce sont des essais, pas des verbatims.
- Filtre « travail » (company, team, manager…) : on ne garde que ce qui parle d'adoption de l'IA *en entreprise*.
- Langues `en` et `fr` uniquement : ce sont les deux langues que l'équipe sait relire et annoter.
- Les données brutes `raw/` restent intactes : le nettoyage est rejouable à tout moment.

**Chiffres (tableau de comptage) :**
- le script prend les 471 commentaires bruts du J2, les nettoie, et range 447 commentaires propres dans S3 (clean/verbatims.parquet).

| Étape | Lignes restantes |
|---|---|
| Entrée (fichiers bruts) | [471] |
| Après nettoyage | [447] |

Signaux ADKAR repérés par mots-clés : 163 verbatims candidats (Awareness 65, Desire 25, Knowledge 28, Ability 71, Reinforcement 3). Ensuite, 25 ont été choisis à la main.

**Exemples avant/après nettoyage :**
1. `<p>It&#x27;s great</p>` → `It's great` (HTML retiré)
2. `contact me at bob@mail.com` → `contact me at [EMAIL]` (anonymisation)
3. auteur `bob42` → `a91f3c2e` (pseudo haché)

**Problème rencontré + solution :**
- Florian : apprentissage d'utilisation de GitHub
- Alexandre: paramètrage compte AWS


## J4 — 26/11/2026

**Fait :**
- Les quatre : essai des embeddings dans un notebook (similarité « formation » EN/FR vs « pizza »).
- Sasha : fichiers outils `rag/embedder.py` (embeddings OpenAI `text-embedding-3-small`, 1 536 nombres par texte, envoi par paquets de 100) et `rag/store.py` (ChromaDB dans `data/chroma`, collections `verbatims` et `adkar_knowledge`).
- Alexandre : découpage des textes (`rag/chunking.py`), remplissage de ChromaDB avec Sasha (`rag/index.py`) et `etl/rebuild.py` (PR #43), dictionnaire de données `docs/lineage.md` (PR #42) ; corrections du nettoyage après la revue de Florian (PR #35) ; tests et notebook de contrôle qualité (PR #40).
- Florian : revue de la PR #35 (filtre « travail » trop large) ; test de la recherche par le sens sur 3 questions.
- Marine : relecture du guide ADKAR (enrichi au J3 avec 25 verbatims réels) ; relecture des PR #35 et #36 ; création des issues du Sprint 2.

**Choix + pourquoi :**
- Embeddings par l'API OpenAI plutôt qu'un modèle local : rien à installer sur Mac Intel ni sur le serveur, et le même modèle comprend l'anglais et le français.
- ChromaDB en simple dossier local : aucune base de données à administrer ; on peut le reconstruire à tout moment depuis S3 (`rebuild.py`), donc il n'est pas sauvegardé sur GitHub.
- Deux collections séparées : `verbatims` (ce que disent les salariés) et `adkar_knowledge` (notre guide), pour que le RAG cherche au bon endroit.
- Filtre « travail » par mot entier (`\b`) : « network » ou « steam » ne comptent plus comme parlant de travail (revue de Florian).
- Le titre du fil de discussion est anonymisé comme le texte, et un tableau vide ne peut jamais écraser le fichier propre.

**Chiffres :**
- Fichier propre : 447 verbatims, 100 % en anglais, de 49 à 2 812 caractères, du 26/09 au 25/11/2026 ; 24 liens masqués, 0 e-mail.
- Tests : 10 tests sur le nettoyage (`pytest -v` : 10 passed).
- Morceaux indexés : 862 dans `verbatims`, 5 dans `adkar_knowledge` (une section par étape ADKAR).
- Recherche par le sens : 7/15 résultats pertinents sur 3 questions en anglais : « nobody trained us on the tool » (1/5), « afraid AI will replace my job » (4/5), « management forces us to use AI » (2/5). En français : 3/10 sur 2 questions (« on ne sait pas à quoi ça sert » 0/5, « mon manager nous oblige à utiliser l'IA » 3/5).
- Lecture : la recherche marche bien quand les verbatims parlent directement du sujet (peur pour l'emploi), mal quand le sujet est rare dans les données (formation) ou formulé de façon abstraite. Le multilingue fonctionne mais avec des distances plus grandes (1,05-1,5 contre 0,7-0,9 en anglais).

**Problème rencontré + solution :**
- `ConnectError` sur les embeddings : le client utilisait l'adresse `JEDHA_AI_BASE_URL`, injoignable → client OpenAI direct, sans `base_url`.
- Revue de Florian sur la PR #35 : le filtre par sous-chaîne gardait des textes hors sujet → filtre par mot entier.
- Contrôle qualité : il reste 1 `@` dans un verbatim → [vérifié : pas une donnée personnelle / règle d'anonymisation corrigée].
- Annotation du J5 réorganisée : Alexandre étant pris, Marine et Florian annoteront 45 verbatims chacun·e.

**Rétrospective Sprint 1 :**
- Ce qui a bien marché : [ex. un fichier par personne, travail en parallèle sans s'attendre, revues de PR utiles (#35)].
- Ce qu'on change pour le Sprint 2 : [ex. ouvrir la PR dès que la branche est poussée, faire `git log` avant d'ouvrir une PR, noter les chiffres réels au fil de la journée].

**Preuve :** capture du notebook d'embeddings, capture du test de recherche, PR #35 


## J5 — 26/11/2026

**Fait :**
- Marine + Florian : jeu de test de 90 verbatims tirés au hasard (`eval/test_set.csv`, PR #48). Annoté à la main par Marine et Sasha (35 textes hors sujet classés en none)
- Sasha : connexion au LLM (`rag/llm.py`, fonction unique `ask`) et classification ADKAR (`rag/classify.py`) : prompt enrichi par RAG avec les 2 sections du guide les plus proches, température 0, réponse en JSON strict, 2 essais si la réponse est invalide.
- Florian : mesure de la classification (`eval/evaluate.py`), exactitude, rapport par étape et matrice de confusion, historique dans MLflow (PR #49) ; Docker et docker-compose (PR #51).
- Marine : prompt v2 (étape 6), puis classification de tous les verbatims (`etl/run_classify.py`) et ajout de l'étape ADKAR dans ChromaDB (`rag/index.py`) (PR #50) ; génération des 10 plans, grille de notation (Google Sheets) et organisation de la notation.
- Alexandre : plans d'action RAG (`rag/plan.py`) avec vérification des sources citées, et tests (`tests/test_plan.py`).

**Choix + pourquoi :**
- Une seule fonction `ask` pour appeler le LLM : changer de fournisseur ne modifie qu'un fichier.
- Température 0 pour classer (réponse stable d'un lancement à l'autre), 0,4 pour rédiger les plans (un peu de variété).
- JSON strict : le programme lit la réponse sans ambiguïté ; une réponse invalide est retentée puis marquée `error`, jamais inventée.
- Plans « fondés » : le LLM ne doit utiliser que les verbatims fournis et citer leurs identifiants ; `plan.py` vérifie que chaque identifiant cité existe dans les sources.
- Classification calculée une fois et stockée (`clean/classified.parquet`), sans redemander au LLM à chaque affichage ; script idempotent, qui ne reclasse jamais un verbatim déjà classé.
- On s'arrête à une seule amélioration du prompt (v2) : le reste de la chaîne passe avant (conseil de Jedha).

**Chiffres :**
- Exactitude v1 : 49 % (44/90). Confusion principale : textes hors sujet (`none`) auxquels le LLM donne une étape, soit 34 des 46 erreurs (surtout Ability, Awareness, Desire).
- Prompt v2 : ajout de deux consignes (« réponds none si le texte ne décrit pas une difficulté concrète d'adoption dans une équipe : publicité, opinion générale, marché de l'emploi, témoignage positif » et « en cas de doute, choisis none »).
- Exactitude v2 : **54 % (49/90)**, +5 points. Le LLM répond désormais `none` sur 36 des 53 textes hors sujet. Confusions restantes : `none` → Ability (8) et Awareness (5), Desire dispersé (Awareness 3, Reinforcement 3).
- Objectif de la charte (70 %) non atteint : à retravailler au Sprint 3 (exemples dans le prompt, définitions plus nettes entre Desire et Reinforcement).
- Verbatims classés : 447/447 avec le prompt v2. Répartition des frictions par étape : voir les chiffres du J6.
- Base ChromaDB : [~860] morceaux de verbatims avec leur étape ADKAR, 5 sections du guide.

**Problème rencontré + solution :**
- `KeyError: 'JEDHA_AI_BASE_URL'` : `rag/llm.py` exigeait l'adresse Jedha → rendue optionnelle (`os.environ.get`).
- Clé API refusée (`401`) : `sk-` écrit deux fois, puis clé Jedha envoyée à OpenAI → configuration Jedha complète dans le `.env` (adresse + préfixe `openai/` des modèles).
- Classification interrompue avant la fin : le script n'enregistre qu'à la fin d'un lancement → relance par paquets de 50 (`for i in …; do CLASSIFY_LIMIT=50 …`), chaque paquet est sauvegardé.
- Plans sans filtre par étape tant que `classified.parquet` n'existait pas → réindexation après la classification, puis filtre `where` remis par Alexandre.
- Jeu de test d'abord poussé sur la mauvaise branche (`charte-gitignore`) → fichier recopié sur `jeu-de-test`, branche inutile supprimée.
- Limite à assumer : le jeu de test a été annoté à la main par Marine et Sasha ; l'accord entre deux humains (étape 2.4) n'a pas été mesuré.

**Preuve :** `docs/img/j5_mlflow.png`, `docs/img/j5_mlflow_v1_v2.png` (branche `23-evaluation`), `eval/results_v1.csv`, `eval/results_v2.csv`, `eval/plans_a_noter.md`, `eval/rubric.csv`, PR #48, #49, #50, #51


## J6 — 27/11/2026

**Fait :**
- Sasha : API FastAPI à 4 routes (`api/main.py`, PR #56) : `/health` (l'application répond), `/analyze` (classe un nouveau verbatim), `/stats` (frictions par étape et par thème pour le tableau de bord), `/action-plan` (plan d'action RAG). Documentation automatique sur `/docs`.
- Alexandre : interface Streamlit à 3 pages pour le manager (`ui/app.py`, PR #57) : tableau de bord, plan d'action avec les verbatims utilisés, analyse d'un verbatim. Correction du graphique (ordre ADKAR, axes nommés) et captures des 3 pages (PR #58).
- Florian : Dockerfile, `.dockerignore` et `docker-compose.yml` (PR #51, à terminer au J7) ; test Docker au tour 4 de l'étape 7.
- Marine : fichiers Terraform de production (`infra/main.tf`, `infra/variables.tf`, PR #54) vérifiés avec `terraform plan`, sans `apply` ; envoi des 10 plans et de la grille de notation (PR #55) ; relecture et merge des PR #56 et #57, relecture de la PR #51.
- Les quatre : test de bout en bout à distance, en relais sur Discord (Alexandre : collecte, nettoyage, classification → S3 ; Alexandra puis Marine : indexation, API, interface sur leur propre Mac), vidéo de secours de la démo. Résultat : 460 verbatims propres et classés dans S3 (447 avant la nouvelle collecte).

**Choix + pourquoi :**
- Une API entre l'IA et l'interface : l'interface ne connaît que 4 adresses, on peut changer le LLM ou la base sans la toucher, et on pourra brancher d'autres outils plus tard.
- Pydantic vérifie les entrées de l'API (texte de 10 à 3 000 caractères, étape ADKAR connue) : une mauvaise demande reçoit une erreur claire (400/422) au lieu de faire planter l'application.
- L'interface affiche des données d'exemple et un avertissement si l'API ne répond pas : la démo ne s'arrête pas net.
- Docker : la même application tourne à l'identique sur nos 4 Mac et sur le serveur. Les secrets restent dans `.env`, lu au lancement, jamais copié dans l'image. L'API n'est joignable que depuis la machine (`127.0.0.1:8000`), seule l'interface est publique (8501).
- Terraform écrit aujourd'hui, appliqué demain : on vérifie à tête reposée la liste de ce qui sera créé (`plan`), et le serveur payant n'est allumé qu'au moment de s'en servir.
- Sécurité de l'infrastructure : bucket S3 privé (accès public bloqué), serveur avec un rôle IAM limité à ce seul bucket (aucune clé AWS sur le serveur), SSH ouvert seulement depuis notre IP.
- Test de bout en bout en relais : chacun·e lance sa partie sur son propre Mac, les données passent par le bucket S3 commun. Ça prouve aussi que l'application marche sur plusieurs machines.

**Chiffres :**
- Test de bout en bout : 460 verbatims propres et classés dans S3 après la nouvelle collecte (+13).
- `/stats` (capture avant la nouvelle collecte) : 447 verbatims analysés, 226 frictions ; blocage principal **Ability** (89 frictions, 39 %), puis Desire 51, Awareness 47, Reinforcement 21, Knowledge 18.
- Thèmes les plus fréquents : qualité du code produit par l'IA (7), peur de perdre son emploi (4), qualité et usage de l'IA (3), perte de plaisir au travail (3).
- Plan d'action : 8 verbatims sources par plan 
- `terraform plan` : 8 ressources à créer, 0 à modifier, 0 à supprimer.
- Tests automatiques : 19 tests pytest OK.

**Problème rencontré + solution :**
- `terraform plan` refusé (`not a valid CIDR block`) : l'adresse IP collée était en IPv6, avec un `%` ajouté par le terminal → IPv4 récupérée directement dans la commande : `-var="my_ip=$(curl -4 -s https://checkip.amazonaws.com)"`.
- Commandes git tapées sur une seule ligne, séparées par des virgules → une commande par ligne.
- Nom de branche `<num>-terraform` refusé par le terminal : `<num>` était à remplacer par le numéro de l'issue (29).
- PR #53 en double : son contenu était déjà sur `main` via la PR #50 (fichiers identiques) → fermée sans merge.
- L'interface ne pouvait pas démarrer tant que `ui/app.py` n'était pas sur `main` → merge de la PR #57 avant le test de bout en bout.
- Graphique du tableau de bord dans l'ordre alphabétique → remis dans l'ordre ADKAR (PR #58).
- `data/` n'était plus ignoré par git depuis la PR #46 (seul `data/raw/` l'était) : la base ChromaDB locale risquait d'être poussée sur GitHub → `data/` remis dans le `.gitignore` (PR #59).

**Preuve :** `docs/img/j6_api_docs.png`, `docs/img/j6_stats_before.png`, `docs/img/j6_stats_after.png`, `docs/img/j6_terraform_plan.png`, `docs/img/j6_dashboard.png`, `docs/img/j6_plan.png`, `docs/img/j6_analyse.png`, `docs/img/j6_demo.mov` (ou lien Google Drive), PR #51, #54, #55, #56, #57, #58



## J7 — 27/11 et 30/11/2026

**Fait :**
- Marine : infrastructure de production créée avec Terraform (`terraform apply`, 8 ressources : bucket S3 privé, rôle IAM, pare-feu, clé SSH, serveur EC2), puis 2e `apply` sans changement (PR #54). Jeton GitHub en lecture seule pour le serveur, première connexion SSH, ajout des clés et des IP de l'équipe, accès Session Manager pour Sasha. Diagramme d'architecture physique (PR #62).
- Florian : Docker terminé et testé (`docker compose up --build`, les 3 pages OK, PR #51) ; planification CRON de l'ETL sur le serveur (issue #32).
- Sasha : installation de l'application sur le serveur (code, `.env` sans clé AWS, `docker compose build`, données de production, application lancée en continu) ; correctif Terraform pour installer buildx au premier démarrage (PR #76).
- Alexandre : script du pipeline complet `etl/run_pipeline.sh` (collecte → nettoyage → classification → indexation, arrêt à la première erreur, PR #61) et lecture S3 en parallèle ; diagramme d'architecture logique.

**Choix + pourquoi :**
- Infrastructure décrite en Terraform : tout est recréable à l'identique, et un 2e `apply` ne change rien (idempotence, capture `j7_terraform_no_changes.png`).
- Aucune clé AWS sur le serveur : il utilise son rôle IAM, limité à notre seul bucket. Le `.env` du serveur ne contient que la clé du LLM.
- Pare-feu minimal : interface Streamlit (8501) ouverte à tous ; API (8000) joignable seulement depuis le serveur ; SSH (22) seulement depuis les IP de l'équipe. Ces IP sont dans `infra/team.auto.tfvars`, qui n'est pas envoyé sur GitHub (`*.tfvars` dans le `.gitignore`) car ce sont des adresses personnelles.
- Session Manager (AWS Systems Manager) en plus de SSH : accès au serveur sans port ouvert ni IP à autoriser, pour une connexion dont l'IP change tous les jours.
- `lifecycle { ignore_changes = [ami] }` : une nouvelle image Amazon Linux ne doit pas provoquer la destruction et la recréation du serveur.
- `terraform.tfstate` reste uniquement sur le Mac de Marine, jamais sur GitHub (il décrit toute l'infrastructure).
- Le pipeline s'arrête à la première erreur et l'écrit dans `logs/etl.log` : CRON et les futures alertes peuvent s'appuyer sur ce journal.

**Chiffres :**
- Serveur : EC2 t3.small, 30 Go de disque, IP publique 13.53.235.169, application sur http://13.53.235.169:8501.
- `terraform apply` : 8 ressources créées ; 2e `apply` : 0 changement.
- Pipeline (test sur le bucket dev) : 11 nouveaux commentaires, 469 verbatims propres et classés, 912 morceaux indexés ; relance sans nouveauté en 38 s (70 s avant la lecture S3 en parallèle, qui passe de 30 s à 4 s). 19 tests pytest OK.

**Problème rencontré + solution :**
- `not a valid CIDR block` : l'IP collée était en IPv6 (avec un `%` ajouté par le terminal) → IPv4 récupérée dans la commande : `-var="my_ip=$(curl -4 -s https://checkip.amazonaws.com)"`.
- `No configuration files` : Terraform lancé depuis la racine du projet → toujours depuis `infra/`.
- Lundi matin, le `plan` voulait détruire et recréer le serveur (`1 to add, 1 to destroy`) car Amazon avait publié une nouvelle image → refusé, puis `lifecycle { ignore_changes = [ami] }` ajouté.
- SSH bloqué pour Sasha et Florian : le pare-feu n'autorisait que l'IP de Marine → variable `team_ips` (fichier non versionné) ; pour Sasha, dont l'IP change chaque jour, accès par Session Manager.
- Florian : `Connection closed` alors que sa clé était bonne → son Mac proposait d'autres clés avant la bonne ; solution : `ssh -o IdentitiesOnly=yes -i ~/.ssh/adoptionia …`.
- `docker compose build` refusé sur le serveur (`requires buildx`) : le paquet Docker d'Amazon Linux n'inclut pas buildx → installé à la main, puis ajouté au script de premier démarrage (PR #76).
- Jeton GitHub visible en entier sur une capture d'écran → [révoqué et remplacé].
- Commandes git et `ssh` tapées avec les repères `<num>` ou `<public_ip>` du guide → toujours remplacer par la vraie valeur, sans `< >`.

**Rétrospective du Sprint 2 :**
- Ce qui a marché : [ex. travail en relais à distance avec partage d'écran, relecture des PR avant fusion, captures prises au fur et à mesure].
- Ce qui a coincé : [ex. accès au serveur à distance (IP, clés), commandes tapées sur le Mac au lieu du serveur].
- Ce qu'on change pour le Sprint 3 : [ex. vérifier sur quelle machine on est avant chaque commande (`macbookpro` ou `ec2-user`), noter les chiffres au moment où on les obtient].

**Preuve :** `docs/img/j6_terraform_plan.png`, `docs/img/j7_terraform_no_changes.png`, `docs/architecture_logique.png`, `docs/architecture_physique.png`, capture de l'application en 4G, `logs/etl.log` sur le serveur, PR #51, #54, #61, #62, #76


## J8 — 30/11/2026

**Fait :**
- Marine : journal de chaque requête (`monitoring/logger.py` + un « chronomètre » autour de chaque route de l'API, étape 3) et route `/metrics` qui calcule les chiffres de santé à partir de ce journal (étape 4.1) (PR #83).
- Alexandre : serveur Discord, salon `#alertes` et webhook (étape 5) ; module d'alerte `monitoring/alerts.py`, contrôle de l'API toutes les 5 minutes `monitoring/healthcheck.sh`, et alerte en cas d'échec du pipeline dans `etl/run_pipeline.sh` (étape 6) (PR #82).
- Sasha : page *Monitoring* dans l'interface (étape 4.2 : statut de l'API, requêtes sur 24 h, taux d'erreur, latence p95, temps médian par route, dans la PR #83) ; contrôle hebdomadaire de la qualité et de la dérive `monitoring/quality_check.py` (étape 7) : rejoue la classification sur les 90 verbatims annotés, compare la répartition ADKAR des 7 derniers jours aux 30 jours d'avant, mesure la part de réponses en erreur, enregistre le tout dans MLflow (expérience `adkar-monitoring`) et alerte sur Discord si ça se dégrade (PR #81).

**Choix + pourquoi :**
- Journal en JSON, une ligne par requête (route, statut, temps de réponse, heure) : lisible par un humain et calculable par un programme. **Aucun texte de verbatim** dans les logs : ils circulent plus que les données.
- `/health` et `/metrics` ne sont pas journalisées : sinon, le contrôle des 5 minutes fausserait les chiffres.
- Latence **p95** plutôt que moyenne : la moyenne cache les quelques utilisateurs qui attendent très longtemps.
- Une seule source de chiffres (`/metrics`) pour la page Monitoring **et** pour les alertes : les deux affichent toujours la même chose.
- Alertes sur Discord : gratuit, notification sur le téléphone des quatre. L'URL du webhook est un secret : uniquement dans les `.env`, jamais sur GitHub ni affichée par le code.
- Contrôle de l'API **hors Docker**, sur le serveur lui-même : il doit fonctionner même quand l'application est arrêtée. Une seule alerte par panne (pas un message toutes les 5 minutes) et un message « ✅ API rétablie » au retour.
- Pipeline : l'alerte est ajoutée **dans** le `trap` existant, car un 2e `trap ... ERR` aurait remplacé le premier et supprimé la ligne d'échec du journal.
- Référence d'exactitude à 54 % (prompt v2 mesuré au J5, celui en production), et non la valeur d'exemple du guide (72 %).
- « Réponses inutilisables » = seulement `error`. Le guide comptait aussi `none`, mais dans notre classifieur `none` est une réponse valide pour les textes hors sujet (53 des 90 textes du jeu de test) : l'indicateur aurait affiché environ 50 % sans signaler de vrai problème.
- Seuils d'alerte : 10 % d'erreurs et 15 s de latence p95 (charte) ; −10 points d'exactitude et +15 points sur une étape ADKAR (raisonnables pour démarrer, à ajuster avec plus d'historique).

**Chiffres :**
- `/metrics` en local (premier test) : 6 requêtes, 0 % d'erreur, latence moyenne 188 ms, p95 834 ms ; `/stats` est la route la plus lente (environ 1,1 s, lecture S3).
- Alertes : 15 scénarios testés sur une fausse API (API éteinte, erreurs 20 et 50 %, p95 16 et 20 s, `/metrics` absente, pipeline en échec…) : tous OK ; vrai message reçu dans `#alertes`.
- Premier contrôle qualité (Mac, bucket de dev) : exactitude 44 % (référence 54 %, juste à la limite du seuil d'alerte), plus grand écart de répartition 10 %, réponses en erreur 0 %. Coût : environ 3 centimes pour 90 appels au LLM.
- Délai entre l'arrêt de l'API et la réception de l'alerte Discord : 1min12s.

**Problème rencontré + solution :**
- L'exactitude baisse de 10 points au premier contrôle : bruit possible (90 textes, environ 1 point par verbatim, et le LLM n'est pas parfaitement déterministe même à `temperature=0`) ou changement du modèle derrière l'API. Le contrôle lancé sur le serveur (étape 8) sert de deuxième mesure.
- `quality_check.py` dépend de `monitoring/alerts.py` (PR d'Alexandre) : testé avec une copie locale temporaire, puis PR #82 fusionnée **avant** la PR #81.
- Sur le serveur, `docker compose run --rm` ne conserve pas les runs MLflow (`mlruns/` et `mlflow.db` ne sont pas montés en volume) : seul `logs/quality.log` garde l'historique. `mlflow.db` ajouté au `.gitignore`.
- Modifications des logs commencées par erreur sur la branche du diagramme → nouvelle branche `63-logs-metriques` créée avant le commit (rien n'était encore commité).
- Pour tester `POST /action-plan` dans `/docs`, l'étape par défaut (`"string"`) renvoie une erreur 400 : c'est la validation prévue, il faut une vraie étape ADKAR.
- /metrics plantait (erreur 500) quand le journal était vide → vérification ajoutée après la lecture (PR #86), repéré par Florian lors du déploiement.

**Preuve :** `docs/img/j8_monitoring.png`, `docs/img/j8_mlflow_quality.png`, capture de l'alerte Discord après `docker compose stop api`, `crontab -l` (3 lignes), PR #81, #82, #83


## J9 — 01/12/2026

**Fait :**
- Sasha : réessais automatiques sur les appels réseau, avec `tenacity` sur `fetch` (API Hacker News, `etl/ingest.py`) et sur `ask` (LLM, `rag/llm.py`) (PR #94, Closes #68).
- Alexandre : contrôles Pandera à chaque couche (`etl/schemas.py`) et zone des rejets `rejected/` dans S3, testée avec un faux fichier cassé (PR #96, Closes #67) ; une réponse « error » du LLM n'est plus enregistrée comme classée et sera réessayée
- Florian : table de lignée complète, de chaque chiffre affiché jusqu'à sa source (docs/lineage.md, PR #91) ; mise à jour du serveur le 02/12 (git pull, docker compose build, up -d, pipeline relancé avec les contrôles Pandera, 3 lignes CRON vérifiées) ; rédaction des fiches 7 et 8 du runbook et relecture des fiches 1, 5, 9 et 12.
- Marine : runbook de 12 fiches, chacune avec un rédacteur et un relecteur (PR #90) ; README complet : problème, solution, architecture, résultats chiffrés, coûts, lancement, limites (PR #93) ; journal J8 complété (PR #89, #92) ; vérification des coûts AWS et LLM ; présentation de soutenance de 16 slides sur le modèle Jedha, partagée sur Google Drive.
- Les quatre : relecture croisée (README, lignée, runbook) et répétition orale des 6 questions fait le 01/12 (le runbook a été relu par Alexandra et Florian).

**Choix + pourquoi :**
- Réessais avec attente croissante (backoff exponentiel) : une coupure de quelques secondes ne doit pas faire échouer le pipeline de la nuit, et on ne surcharge pas un service déjà en difficulté.
- Un seul mécanisme de réessai : l'ancienne boucle manuelle de `fetch` (3 essais) s'ajoutait à `@RETRY`, jusqu'à 9 essais. Elle a été supprimée, et `max_retries=0` a été mis sur le client OpenAI, qui réessayait déjà 2 fois de son côté.
- Après le 3e échec, l'erreur remonte (`reraise=True`) : le pipeline s'arrête et l'alerte Discord part, au lieu d'échouer en silence.
- Lignes invalides envoyées dans `rejected/` avec la raison du rejet (Dead Letter Queue) : une donnée cassée ne bloque plus le pipeline, et rien n'est perdu.
- Coûts vérifiés dans les consoles plutôt qu'estimés : on donne au jury un chiffre réel, avec la preuve.

**Chiffres :**
- Réessais : 3 essais au maximum, avec 2 s puis 4 s d'attente. Test par une coupure réseau pendant `python etl/ingest.py 1` : échec, essai n°2, essai n°3 réussi ; `0 nouveaux, 10 déjà présents` (l'idempotence tient).
- Zone des rejets : 0 rejet sur les vraies données (512 bruts, 486 propres, 477 classés) ; faux fichier sans texte → [raw] 1 ligne rejetée sur 513, raison « comment_text : not_nullable », pipeline allé au bout.
- Coût AWS : environ 2,06 $ consommés (serveur t3.small, environ 0,50 $ par jour, stockage, réseau ; 12 services), entièrement couverts par les crédits AWS. Coût net : 0,00 $.
- Alerte de budget AWS fixée à 1 $ : dépassée à 206 %, les 2 seuils d'alerte se sont déclenchés comme prévu.
- Coût LLM : 0,44 € consommés sur le plafond de 10 € de la passerelle Jedha (4 %), développement, évaluations et production compris. Pour comparaison, un contrôle qualité (90 appels) coûte environ 3 centimes (J8).
- Sans les crédits : environ 15 $ par mois pour le serveur, plus quelques centimes de LLM par lancement.
- Pull requests : 51 au total, dont 44 fusionnées ; 42 issues ; 115 commits sur `main`.
- Tests : `pytest -v` : 28 passed (9 nouveaux tests sur les contrôles)

**Problème rencontré + solution :**
- Premier test des réessais trompeur : c'était l'ancienne boucle de `fetch` qui réessayait, pas `tenacity` → boucle supprimée ; il ne reste qu'un mécanisme, le même dans les deux fichiers.
- Réessais empilés côté LLM (SDK OpenAI + `tenacity`) → `max_retries=0` sur le client.
- Le budget AWS affichait 2,06 $ « dépassé », alors que la facture était à 0 → le budget compte la consommation avant les crédits ; le coût net se lit dans Billing → Cost Explorer.
- `git push` refusé sur la branche `readme` : le README avait aussi été modifié directement sur GitHub → `git pull --no-rebase`, conflit résolu dans VS Code (« Accept Current Change »), puis push. Règle : modifier une branche soit sur GitHub, soit sur le Mac, pas les deux.
- README : il mentionnait Pandera et le runbook avant leur fusion → README fusionné après les PR Pandera et runbook.
- À savoir : `classify()` garde sa propre boucle de 2 essais (JSON invalide), donc un verbatim peut coûter jusqu'à 6 appels en cas de panne durable ; `rag/embedder.py` garde les réessais par défaut du SDK.

**Preuve :** `docs/img/j9_retry.png`, `docs/img/j9_dlq.png`, captures du budget AWS, de Cost Explorer (coût net 0,00 $) et de la passerelle Jedha (0,44 € / 10 €), `adoptionia_soutenance` sur Google Drive, PR #89, #90, #91, #92, #93, #94, #96


## J10 — 02/12/2026

**Fait :**
- Marine : définition courte de chaque étape ADKAR dans l'interface, à la demande de la formatrice (PR #99) ; mise à jour du serveur avec tout `main` (Closes #74) ; dépôt GitHub rendu public après vérification de tout l'historique (aucun secret) ; présentation ramenée à 6 minutes ; passage de la production à `gpt-4.1` et reclassement complet (voir plus bas) ; relecture et fusion des PR #102 et #103, puis déploiement ; slides mises à jour avec les chiffres officiels du 2 décembre.
- Alexandre : audit complet du projet (J1 à J9) avec mesures sur les 90 textes annotés ; correction de 3 défauts de code (PR #102) : une coupure S3 ne peut plus écraser l'historique, la page « Analyser » masque les e-mails et liens avant l'envoi au LLM, 3 appels au maximum par plan au lieu de 9 ; mise à jour du README, de la lignée, de la charte, des sources et du runbook, et `BASELINE_ACC` passée de 0.54 à 0.69 (PR #103) ; fiche de révision et nouvelles captures.
- Florian : déploiement de la surveillance confirmé sur le serveur (Closes #73) ; vidéo de production de 2-3 minutes filmée sur son Mac (EC2, S3, Terraform, application, CRON, monitoring et alerte) (Closes #72).
- Alexandra : relecture du runbook (fiches 2, 4, 5, 8, 11, 13).
- Les quatre : répétition de la présentation, chronométrée 6:04min ; questions du jury travaillées.

**Passage à gpt-4.1 (Marine, sur le serveur) :**
1. Tests sans rien modifier : `gpt-4.1` répond (test → Desire), guide ADKAR indexé (5 sections), modèle d'origine `gpt-4.1-mini`, 236 textes propres et 236 classés, budget Jedha 0,46 € / 10 €.
2. Sauvegarde de l'ancien classement : `backup/classified_2026-12-02.parquet` (236 lignes, vérifiée).
3. `LLM_MODEL=openai/gpt-4.1` dans le `.env`, puis `docker compose up -d --force-recreate`.
4. Ancien classement retiré, puis reclassement complet : 236 lignes, 0 rejetée.
5. Base vectorielle réindexée : 454 morceaux de verbatims, 5 sections ADKAR.
6. Contrôle : `/stats` répond, les 5 plans d'action répondent 200 en 4 à 6 s, et l'application fonctionne dans le navigateur.

**Choix + pourquoi :**
- Passer à `gpt-4.1` : l'audit a montré que notre premier modèle (54 %) faisait moins bien qu'une réponse toujours « hors sujet » (59 %), car 53 des 90 textes annotés sont hors sujet. `gpt-4.1` atteint environ 70 % (63 et 62 sur 90), l'objectif de la charte, sans changer le prompt, avec des plans 2 fois plus rapides, pour environ 0,80 € de plus.
- Tout reclasser : le premier lot de production avait très probablement été classé avant l'indexation du guide ADKAR, et le nom du modèle n'est pas enregistré à côté du classement.
- Sauvegarde avant toute suppression, et retour en arrière préparé à chaque étape : une erreur la veille de la présentation aurait été difficile à rattraper.
- Le prompt n'a pas été changé : deux versions v3 testées par l'audit ne faisaient pas mieux.
- Présentation en 6 minutes : 9 slides présentées, démo en captures plutôt qu'en direct, slides détaillées gardées en annexe pour les questions.
- Dépôt public : le jury et la formatrice peuvent ouvrir les liens sans invitation.

**Chiffres officiels au 2 décembre :**
- Classification : environ 70 % avec `gpt-4.1` (54 % avec `gpt-4.1-mini`) ; repère « toujours hors sujet » : 59 % ; 16 vrais freins sur 37 dans la bonne étape.
- Production : 236 verbatims, 94 freins (40 %) ; trois blocages presque à égalité : Desire 32 %, Awareness 30 %, Ability 27 % (Reinforcement 7 %, Knowledge 4 %).
- Plans d'action : moins de 10 s (6 plans mesurés) ; notés 4,3 / 5 (notation faite sur des plans de `gpt-4.1-mini`).
- Tests : 33 (pytest).
- Coût total du projet : 0 € payé (environ 2 $ d'AWS couverts par les crédits, 1,23 € de LLM sur le plafond de 10 € de la passerelle Jedha).
- GitHub : 61 Pull Requests, dont 54 fusionnées ; 39 issues, dont 37 fermées ; 153 commits sur `main`.

**Problème rencontré + solution :**
- Notre 54 % était présenté comme « 3 fois le hasard », alors qu'une réponse toujours « hors sujet » fait 59 % → audit, comparaison de configurations, passage à `gpt-4.1`, et discours corrigé partout (README, slides, fiche de révision).
- Les chiffres « 512 bruts, 486 propres, 477 classés » du J9 venaient du bucket de développement ; la production n'avait que 236 textes → corrigé dans le runbook.
- Plusieurs lignes collées d'un coup après `ssh`, ou collées à la suite d'une commande restée sur la ligne → sur le serveur, une commande à la fois, et toujours partir d'une invite vide.
- Le terminal de VS Code s'est rechargé pendant le travail sur le serveur → reconnexion, et vérification de l'état (`git log`, sauvegarde) avant de continuer.
- Présentation de 16 slides trop longue pour 6 minutes → fusion des slides Données + ETL et Infrastructure + Monitoring + Robustesse ; le reste en annexe.
- Le 03/12, `/action-plan` renvoyait une erreur 500 pour Awareness et Ability (`Error finding id`) : l'API gardait en mémoire l'ancienne base ChromaDB, modifiée pendant la nuit par le pipeline → `docker compose restart api` après chaque indexation, ajouté au CRON et au runbook (PR #104).

**Rétrospective du Sprint 3 (J8-J10) :**
- Ce qui a marché : la surveillance testée en conditions réelles (alerte en 1 min 12 s) ; Pandera et les réessais ajoutés sans rien casser ; un audit complet la veille de la présentation, suivi d'une migration de modèle préparée, sauvegardée et vérifiée étape par étape.
- Ce qui a coincé : plusieurs PR ouvertes en même temps sur les mêmes fichiers ont créé des conflits ; un chiffre clé (54 %) n'avait jamais été comparé à une référence simple.
- À refaire autrement : une seule personne à la fois sur un même fichier de documentation ; comparer chaque score à une référence simple dès qu'on le mesure.

**Rétrospective du projet entier :**
- Ce qui a marché : un journal de bord tenu chaque jour, source unique du README, de la présentation et des réponses au jury ; des PR relues avant fusion (54 fusionnées) ; une chaîne complète en production dès le J7, améliorée ensuite ; aucun secret publié sur GitHub.
- Ce qui a coincé : annoter et noter prend plus de temps que prévu ; la recherche en français reste faible (3 / 10) ; une seule personne détient l'état Terraform ; notre jeu de test est petit (90 textes) et a aussi servi à régler le prompt.
- Ce qu'on referait autrement : construire le jeu de test avant le prompt, avec plus de vrais freins, et le faire annoter par deux personnes ; garder un second jeu jamais utilisé pour régler le prompt ; enregistrer le nom du modèle à côté de chaque classement ; installer Docker plus tôt ; stocker l'état Terraform dans S3 ; choisir dès le départ une source plus proche d'une vraie entreprise.

**Preuve :** vidéo de production (https://drive.google.com/drive/folders/17Z61ui7J4cfk8hn-hvnR46MipZ86BM8B), présentation `adoptionia_soutenance_V2` sur Google Drive, application en ligne http://13.53.235.169:8501, sauvegarde `backup/classified_2026-12-02.parquet` dans S3, captures `docs/img/j10_dashboard.png` et `j10_plan.png`, PR #95, #97, #98, #99, #101, #102, #103 ; issues #70, #73, #74 fermées.