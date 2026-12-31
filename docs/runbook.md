# Runbook — adoptionia

Ce document dit quoi faire quand quelque chose ne va pas, **sans avoir besoin de l'équipe d'origine**.
Chaque fiche suit le même ordre : **Symptôme → Diagnostic → Réparation → Vérification**.


## Avant tout : se connecter au serveur

Serveur : EC2 `adoptionia` (eu-north-1, Stockholm). IP publique actuelle : **13.53.235.169**
(elle change si l'instance est arrêtée puis redémarrée : voir fiche 7).

Par SSH (votre IP doit être autorisée, voir fiche 9) :

    ssh -o IdentitiesOnly=yes -i ~/.ssh/adoptionia ec2-user@13.53.235.169
    cd ~/adoptionia

Par Session Manager (sans SSH, si votre IP change souvent) :

    set -a; source .env; set +a
    aws ssm start-session --target <ID_INSTANCE> --region eu-north-1
    sudo su - ec2-user
    cd ~/adoptionia

N.B : L' <ID_INSTANCE> réel est lisible dans la console EC2.

Vérifiez toujours où vous êtes : la ligne doit commencer par `[ec2-user@ip-…]`, pas par `…@macbookpro`.

Tâches planifiées (`crontab -l`) :

| Quand | Quoi | Journal |
|---|---|---|
| chaque nuit à 3h UTC | pipeline complet | `logs/etl.log` |
| toutes les 5 min | contrôle de l'API | `logs/health.log` |
| lundi 6h UTC | contrôle qualité et dérive | `logs/quality.log` |

---

## 1. L'application ne répond plus

**Symptôme :** alerte Discord « API injoignable », ou la page http://13.53.235.169:8501 ne s'ouvre pas.

**Diagnostic :**

    docker compose ps -a                   # un service est-il "Exited" ou "Restarting" ? (sans -a, les services arrêtés sont cachés)
    docker compose logs --tail 50 api      # lire la dernière erreur
    docker compose logs --tail 50 ui
    free -h                                # mémoire pleine ?
    df -h                                  # disque plein ?

**Réparation :**

    docker compose up -d                   # relance les services arrêtés
    docker compose restart api             # si le service est "Up" mais ne répond plus (ou : restart ui)

Si le disque est plein : `docker system prune -f`, puis `docker compose up -d`.

**Vérification :** `curl -s localhost:8000/health` renvoie `{"status":"ok"}`, la page s'ouvre, et le message « ✅ API rétablie » arrive dans `#alertes` dans les 5 minutes.

---

## 2. Le pipeline ETL a échoué

**Symptôme :** alerte Discord « Pipeline en échec à l'étape X (type d'erreur), lot …, tentative … ».

**Diagnostic :**

    tail -n 50 logs/etl.log     # quelle étape a échoué ? lire "Bilan des étapes" ; l'erreur complète est juste au-dessus

Les étapes se suivent dans cet ordre : `ingest` (collecte), `clean` (nettoyage), `classify` (classification), `gold` (zone Gold), `score` et `load_sql` (modèle et SQL, pas encore branchées), `index` (indexation). Statuts : `OK`, `FAILED` (en échec) ou `SKIPPED` (sautée, avec la raison).
- `classify` et `index` en `SKIPPED` avec « LLM_API_KEY absente » : ce n'est pas un échec et aucune alerte ne part, mais les nouveaux textes ne sont pas classés. Ajoutez la clé dans le `.env` (fiche 4).
- `Échec (...), nouvel essai n°2...` puis `n°3...` : l'API Hacker News ou le LLM ne répondait pas. Chaque appel est réessayé 3 fois (attente de 2 s, puis 4 s). Si le pipeline a échoué malgré tout, la panne a duré plus longtemps : relancez plus tard.
- `[raw] structure invalide, rien n'est écrit : ...` : le format des données Hacker News a changé (l'identifiant `objectID` a disparu). Le fichier propre n'a pas été modifié : voir fiche 3.

**Réparation :** corriger la cause, puis relancer à la main :

    docker compose run --rm api bash etl/run_pipeline.sh >> logs/etl.log 2>&1 && docker compose restart api

Le pipeline est idempotent : le relancer ne crée aucun doublon.

Pour reprendre à l'étape en échec sans tout refaire (ici `gold`), avec la date du lot indiquée dans l'alerte :

    docker compose run --rm api python -m pipeline.runner --from gold --batch-id 2026-12-18 >> logs/etl.log 2>&1 && docker compose restart api

**Panne de plus de 2 jours :** le pipeline ne collecte que les 2 derniers jours. Rattrapez d'abord les jours manqués (ici 7 jours), puis relancez le pipeline :

    docker compose run --rm api python etl/ingest.py 7

**Vérification :** la dernière ligne de `logs/etl.log` est `=== Fin du pipeline … (durée : … s) ===`.

---

## 3. Beaucoup de lignes dans rejected/

**Symptôme :** alerte « X % des fichiers bruts rejetés » (seuil : 20 %), ou des rejets `raw` qui augmentent chaque nuit dans `logs/etl.log`.

**Comment ça marche :** un contrôle Pandera (`etl/schemas.py`) vérifie les données à 3 endroits : le brut (`raw`), le propre (`clean`) et la réponse du LLM (`classified`). Une ligne invalide ne fait pas planter le pipeline : elle est mise de côté dans `rejected/` (notre Dead Letter Queue), avec la raison du rejet, et le reste continue. En temps normal : **0 rejet** (bucket de développement, le 01/12 : 512 bruts, 486 propres, 477 classés).

**Attention, limite connue :** le pourcentage est calculé sur **tout** l'historique, relu chaque nuit. Si la source change de format, les quelques nouveaux fichiers cassés (10 sur 510 = 2 %) ne déclenchent pas l'alerte tout de suite. Le nombre de rejets dans le journal est donc le premier signe à regarder. Une ligne `raw` invalide est aussi rejetée à nouveau chaque nuit : c'est normal.

**Diagnostic :**

    grep "lignes rejetées" logs/etl.log | tail -n 5     # quelle couche, combien, quelles raisons

Pour le détail : console S3 → bucket `adoptionia-prod-md` → dossier `rejected/` → téléchargez le dernier fichier, nommé `<couche>_<date>_<heure>.parquet`. Lisez-le sur votre poste, dans l'environnement Python du projet :

    python -c "import pandas as pd, sys; print(pd.read_parquet(sys.argv[1])['reject_reason'].value_counts())" <fichier>.parquet

La colonne `reject_reason` indique la colonne et la règle en cause, par exemple `comment_text : not_nullable` (texte vide) ou `text : str_length(30, 3000)` (texte trop court ou trop long).

Les fichiers `raw_…` contiennent les pseudos en clair (rejet avant anonymisation) : ne les partagez pas et supprimez-les de votre poste après lecture.

**Réparation :**
- **Quelques lignes rejetées :** rien à faire, c'est le rôle de la zone des rejets.
- **Réponses `classified` rejetées** (le LLM a répondu `error`) : rien à faire, ces verbatims ne sont pas enregistrés comme classés et seront réessayés automatiquement la nuit suivante.
- **Beaucoup de rejets `raw` :** la source a sûrement changé de format. Adaptez `etl/transform.py` ou `etl/schemas.py` (Pull Request), puis appliquez la fiche 6 et reconstruisez :

      docker compose run --rm api python -m etl.rebuild
      docker compose run --rm api python -m pipeline.runner --from classify
      docker compose restart api

  La reconstruction applique les mêmes contrôles que le pipeline. **Ne sautez pas la 2e commande** : après `etl.rebuild` seul, la base vectorielle ne connaît plus les étapes ADKAR et les plans d'action renvoient une erreur 500.

**Vérification :** au pipeline suivant, `logs/etl.log` affiche `[raw] 0 lignes rejetées sur …`, et un plan d'action se génère depuis l'interface.

---

## 4. Erreurs du LLM (401 ou 429)

**Symptôme :** `/action-plan` renvoie une erreur 500 ; `/analyze` renvoie une erreur 500 ou l'étape `error` ; la classification de la nuit échoue, ou ses lignes partent dans `rejected/` (fiche 3).

**Diagnostic :**

    docker compose logs --tail 200 api | grep -E "401|429"     # l'application
    tail -n 200 logs/etl.log | grep -E "401|429"               # le pipeline de la nuit

Chaque appel au LLM est déjà réessayé 3 fois (2 s, puis 4 s) : une erreur dans les logs veut dire que les 3 essais ont échoué.

**Réparation :**
- **401** = clé invalide ou révoquée : créez une nouvelle clé sur la console Mistral AI, mettez-la dans le `.env` du serveur (`nano .env`, ligne `LLM_API_KEY=`), puis `docker compose up -d --force-recreate`. Vérifiez aussi `LLM_BASE_URL` s'il est renseigné (par défaut : `https://api.mistral.ai/v1`).
- **429 + quota dépassé** = la limite du compte Mistral AI est atteinte. Vérifiez la consommation sur la console Mistral AI, puis attendez la fin de la période ou augmentez la limite.
- **Alerte « Pipeline en échec à l'étape classify » :** les classements obtenus avant la panne sont gardés. Une fois la cause corrigée, `docker compose run --rm api python -m pipeline.runner --from classify` reprend là où il s'est arrêté.
- **429 seul** = trop de requêtes : attendez, ou réduisez `CLASSIFY_LIMIT`.

**Vérification :** un plan d'action se génère depuis l'interface.

---

## 5. Alerte qualité : l'exactitude a baissé, ou dérive des données

**Symptôme :** alerte « Qualité en baisse : accuracy X % (référence 69 %) » ou « Dérive des données : une étape ADKAR a varié de X % ».

**Diagnostic :**

    tail -n 20 logs/quality.log

- Une seule mesure basse peut être du bruit : sur 90 textes, 1 verbatim ≈ 1 point.
- Plusieurs semaines de suite : le fournisseur a peut-être changé de modèle.
- Dérive seule (exactitude stable) : les sujets dont parlent les gens changent. Ce n'est pas une panne, c'est une information pour le manager.

**Réparation :** fixer une version précise du modèle dans `LLM_MODEL`, ou ajuster le prompt (nouvelle `PROMPT_VERSION`), puis relancer le contrôle :

    docker compose run --rm api python -m monitoring.quality_check 2>&1 | tee -a logs/quality.log

Si vous changez de `PROMPT_VERSION` ou de `LLM_MODEL`, relancez d'abord `python -m eval.evaluate` et mettez à jour `BASELINE_ACC` dans `monitoring/quality_check.py`.

**Vérification :** l'exactitude repasse au-dessus de 59 % (référence 69 % − 10 points).

---

## 6. Mettre en production une nouvelle version du code

**Quand :** après la fusion d'une Pull Request sur `main`.

    cd ~/adoptionia
    git pull
    docker compose build          # toujours obligatoire : le code est copié dans l'image
    docker compose up -d

**Vérification :**
- `docker compose ps` montre `api` et `ui` en `Up` ;
- l'interface et la page *Monitoring* s'ouvrent ;
- si le code de l'ETL a changé, lancez le nettoyage une fois : `docker compose run --rm api python -m etl.run_clean`. Il doit afficher `[raw] 0 lignes rejetées sur …` et `[clean] 0 lignes rejetées sur …`.

---

## 7. Le serveur a redémarré, ou SSH ne répond plus

**Symptôme :** `ssh` affiche `Operation timed out`, ou l'application est injoignable depuis tout le monde.

**Diagnostic :**
- Console AWS (région Stockholm) → EC2 → Instances : l'instance est-elle « Running » ?
- Votre IP a-t-elle changé ? Depuis votre poste : `curl -4 -s https://checkip.amazonaws.com`.

**Réparation :**
- **Instance arrêtée :** *État de l'instance → Démarrer*. **L'IP publique change** : notez la nouvelle (colonne « Adresse IPv4 publique »), mettez à jour ce runbook, le README et prévenez l'équipe. Les conteneurs redémarrent seuls.
- **Votre IP a changé :** voir fiche 9.
- **Si un service est "Exited" (`docker compose ps -a`) :** `docker compose up -d`
- **Si aucun conteneur ne tourne après un redémarrage :** Docker ne s'est peut-être pas lancé au démarrage. Vérifiez avec `sudo systemctl is-enabled docker` ; si la réponse n'est pas `enabled`, tapez `sudo systemctl enable --now docker`, puis `docker compose up -d`.
- **SSH bloqué mais l'instance tourne :** passez par Session Manager (voir « Avant tout ») pour entrer quand même sur le serveur.

**Vérification :** `ssh` fonctionne ; `docker compose ps` montre deux services `Up`.

---

## 8. Tout recréer depuis zéro

**Quand :** le serveur est perdu ou doit être reconstruit. Les données du bucket de production sont recréées depuis l'API Hacker News (étape 6).

1. **Infrastructure.** Sur le Mac de Marine (seule à détenir `infra/terraform.tfstate`), dans `infra/` :

```
set -a; source ../.env; set +a
terraform apply -var="my_ip=$(curl -4 -s https://checkip.amazonaws.com)"
```

Lire le plan avant de taper `yes`. Noter `public_ip`.

2. **Connexion** (3 minutes après l'apply) : `ssh -o IdentitiesOnly=yes -i ~/.ssh/adoptionia ec2-user@<public_ip>`

Depuis un autre poste : Session Manager (voir « Avant tout »).

3. **Code :**

```
git clone https://<JETON>@github.com/marinedfx05/adoptionia.git
cd adoptionia
mkdir -p data logs
```

`<JETON>` : jeton GitHub en lecture seule (Settings → Developer settings → Fine-grained tokens → Contents : Read-only), créé par Marine.

4. **Secrets :** `nano .env`, puis :

```
AWS_DEFAULT_REGION=eu-north-1
S3_BUCKET=adoptionia-prod-md
LLM_API_KEY=<clé Mistral AI>
LLM_MODEL=mistral-small-latest
HASH_SALT=<la même valeur que dans les autres .env de l'équipe>
DISCORD_WEBHOOK=<URL du webhook>
```

Pas de clé AWS : le serveur utilise son rôle IAM. `HASH_SALT` est obligatoire : sans lui, le nettoyage s'arrête (les pseudos hachés seraient retrouvables).

5. **Application :** `docker compose build && docker compose up -d`

6. **Données :**

```
docker compose run --rm api python etl/ingest.py 30
docker compose run --rm api python -m pipeline.runner --from clean   # nettoyage, guide ADKAR, classement, Gold, indexation
```

Le classement traite 200 textes par lancement : relancer avec `--from classify` jusqu'à « 0 à classer maintenant », puis `docker compose restart api`.

7. **Tâches planifiées :** `chmod +x monitoring/healthcheck.sh`, puis `EDITOR=nano crontab -e` avec :

```
0 3 * * * cd /home/ec2-user/adoptionia && docker compose run --rm api bash etl/run_pipeline.sh >> logs/etl.log 2>&1 && docker compose restart api
*/5 * * * * /home/ec2-user/adoptionia/monitoring/healthcheck.sh >> /home/ec2-user/adoptionia/logs/health.log 2>&1
0 6 * * 1 cd /home/ec2-user/adoptionia && docker compose run --rm api python -m monitoring.quality_check >> logs/quality.log 2>&1
```

Le `restart api` recharge l'index ChromaDB : sans lui, l'API garde l'ancien en mémoire et plante (`Error finding id`) sur les étapes qui ont reçu de nouveaux verbatims.

8. **Accès de l'équipe :** ajouter les clés SSH de chacun (fiche 9).

**Vérification :** l'application s'ouvre en 4G et `crontab -l` affiche 3 lignes.

---

## 9. Un membre de l'équipe ne peut pas se connecter au serveur

**Symptôme et cause :**

| Message | Cause |
|---|---|
| `Operation timed out` | son IP n'est pas autorisée par le pare-feu |
| `Permission denied (publickey)` | sa clé publique n'est pas sur le serveur, ou elle est coupée en deux |
| `Connection closed` | son Mac essaie d'autres clés avant la bonne |

**Réparation :**
- **IP :** sur le Mac de Marine, ajouter son IP dans `infra/team.auto.tfvars` (`team_ips = ["…", "…"]`), puis `terraform apply` dans `infra/` : le plan doit dire `0 to add, 1 to change, 0 to destroy`. Ce fichier n'est **jamais** envoyé sur GitHub.
- **Clé :** sur le serveur, `nano ~/.ssh/authorized_keys`, une clé par ligne, chacune commençant par `ssh-ed25519`.
- **Connection closed :** utiliser `ssh -o IdentitiesOnly=yes -i ~/.ssh/adoptionia …`.
- **IP qui change tous les jours :** passer par Session Manager (voir « Avant tout »). Session Manager exige l'AWS CLI et le plugin session-manager-plugin installés sur le poste. 
    L'utilisateur IAM doit avoir la politique `adoptionia-ssm-session` (ajoutée à la main dans la console IAM).

**Vérification :** la personne arrive sur `[ec2-user@ip-…]`.

---

## 10. Terraform veut détruire ou recréer le serveur

**Symptôme :** `terraform plan` ou `apply` affiche `1 to add, 1 to destroy`, ou `forces replacement`.

**Diagnostic :** faire défiler le plan et chercher la ligne marquée `# forces replacement`.

**Réparation :** **taper `no`**. Ne jamais valider un `destroy` non prévu : tout ce qui est installé sur le serveur serait perdu. Si c'est l'image (`ami`) ou le script de démarrage (`user_data`), vérifier que `ignore_changes = [ami, user_data]` est bien dans le bloc `lifecycle` de `aws_instance` (`infra/main.tf`).

**Vérification :** le plan dit `0 to destroy`.

---

## 11. Le webhook Discord a fuité, ou les alertes n'arrivent plus

**Symptôme :** messages inconnus dans `#alertes`, URL du webhook visible quelque part, ou plus aucune alerte (même au test).

**Diagnostic :**

    docker compose run --rm api python -m monitoring.alerts "test"     # sur le serveur, dans ~/adoptionia

**Réparation :** Discord → salon `#alertes` → *Modifier le salon → Intégrations → Webhooks* → supprimer l'ancien, créer un nouveau, copier l'URL. La mettre dans **tous** les `.env` (Mac et serveur), ligne `DISCORD_WEBHOOK=`, puis sur le serveur `docker compose up -d --force-recreate`. Partager l'URL uniquement en message privé.

**Vérification :** le message « test » arrive dans `#alertes`.

---

## 12. La page Monitoring affiche une erreur, ou /metrics renvoie 500

**Symptôme :** page *Monitoring* vide ou en erreur ; alerte « route /metrics illisible ou absente ». 

Remarque : 

"requests": 0 est normal en l'absence de trafic. « HORS LIGNE » sur la page Monitoring signifie que l'API est arrêtée (voir fiche 1)

**Diagnostic :**

    curl -s localhost:8000/metrics
    docker compose logs --tail 30 api | grep -i error
    tail -n 5 logs/api.jsonl

**Réparation :**
- `KeyError: 'ts'` : journal vide. Corrigé dans le code (vérification `df.empty`) : faites `git pull` puis `docker compose up -d --build api`.
- Route absente (404) : le serveur n'a pas la dernière version, voir fiche 6.

**Vérification :** `/metrics` renvoie un JSON avec `"requests"` ; la page *Monitoring* affiche les chiffres.

---

## 13. Alerte de budget AWS, ou coût inattendu

**Symptôme :** e-mail AWS Budgets « adoptionia-budget exceeded » (seuil : 1 $, créé à la main dans la console, pas dans Terraform).

**Diagnostic :** console AWS → *Billing and Cost Management* :
- **Budgets** affiche la consommation **avant** les crédits (2,06 $ le 01/12) : c'est elle qui déclenche l'alerte.
- **Cost Explorer** affiche le coût **net**, après les crédits : c'est ce qui sera vraiment payé (0,00 $ le 01/12).
- **Credits** : montant restant et date d'expiration.

Ordre de grandeur normal : le serveur t3.small coûte environ 0,50 $ par jour, et le LLM environ 3 centimes par contrôle qualité.

**Réparation :**
- Coût net à 0 et crédits suffisants : rien à faire.
- Coût net qui monte : vérifiez dans *Bills* quel service coûte. Un serveur oublié ? Après la soutenance, `terraform destroy` (J10, étape 7).

**Vérification :** Cost Explorer affiche le coût net attendu.

---

*Dernière mise à jour : 02/12/2026 — relu par : Marine, Florian, Alexandra, Alexandre-Arthur*
