# Features et modèle scikit-learn (bloc 3)

Ce fichier décrit ce que voit le modèle qui prédit l'étape ADKAR d'un verbatim, comment on évite la fuite de données, et ce que valent ses scores face aux références.

Code : `ml/features.py` (le modèle) et `ml/train.py` (l'entraînement, lancé par `python -m ml.train`).

## À quoi sert ce modèle

Le LLM (Mistral) classe chaque verbatim dans une étape ADKAR, mais il ne s'entraîne pas et chaque appel coûte un peu. Le modèle scikit-learn apprend les étapes données par le LLM, puis note les nouveaux verbatims à chaque passage du pipeline (étape `score`, J07), sans appel à une API et pour 0 € par texte.

## Les données d'entraînement

| Étape | Nombre |
| --- | --- |
| Verbatims propres (Silver) classés par Mistral, le 21/12/2026 | 492 |
| Retirés : textes annotés à la main (`eval/test_set.csv`), réservés à l'évaluation finale | 51 |
| Textes utilisables | 441 |
| Train / test (découpage stratifié 80/20, `random_state=42`) | 352 / 89 |

- **Étiquettes :** les étapes données par Mistral (`clean/classified.parquet`), jointes à Silver sur `verbatim_id`. C'est la règle de `docs/data-contract.md` tant que la zone Gold n'existe pas.
- **Classes rares :** Knowledge n'a que 12 textes classés, et Reinforcement un seul, qui fait partie des textes annotés retirés. Le modèle n'a donc vu aucun exemple de Reinforcement. Une étape qui aurait moins de 2 textes est retirée par `ml/train.py`, qui l'affiche.

## Les features

Le texte est transformé en nombres par un **TF-IDF** (`TfidfVectorizer`) :

| Réglage | Valeur | Pourquoi |
| --- | --- | --- |
| `ngram_range` | `(1, 2)` | les mots seuls et les paires de mots (« can't use », « my manager ») |
| `min_df` | `2` | un terme vu dans un seul texte du train est ignoré (bruit, fautes de frappe) |
| `sublinear_tf` | `True` | un mot répété 10 fois ne pèse pas 10 fois plus |
| Taille du vocabulaire | 7 174 termes | appris sur le train (run du 29/12/2026) |

Le classifieur est une **régression logistique** (`LogisticRegression`, `max_iter=1000`, `random_state=42`).

## Le rééquilibrage des classes

Près de la moitié des textes sont « hors sujet » (`none`). Sans correction, le modèle répondrait presque toujours `none`. Avec `class_weight="balanced"`, chaque étape pèse autant dans l'apprentissage : une erreur sur une étape rare (Knowledge) coûte plus cher qu'une erreur sur `none`.

## Pas de fuite de données

Le TF-IDF et la régression logistique sont dans **un seul Pipeline**, ajusté sur le train seulement. Le vocabulaire et les poids des mots sont donc appris sans jamais voir le test :

```python
model = build_pipeline().fit(X_train, y_train)   # ml/train.py
```

Deux autres précautions :
- les 90 textes annotés à la main sont retirés **avant** le découpage : le modèle ne les voit jamais ;
- le découpage est fixé par `random_state=42` : deux lancements donnent exactement les mêmes chiffres (vérifié le 29/12 : notebook de J02 et `python -m ml.train` identiques).

Un test le vérifie à chaque modification : `tests/test_train.py::test_vocabulaire_appris_sur_le_train_seulement`.

## Les scores

### Sur les 90 textes annotés à la main (la vraie mesure)

| Classifieur | Accuracy | F1 macro |
| --- | --- | --- |
| Toujours « hors sujet » (`none`) | 0,589 | 0,124 |
| LLM `gpt-4.1`, prompt v2 (mesure du 02/12/2026, projet de groupe) | 0,69 | non mesuré |
| LLM Mistral `mistral-small-latest` | à mesurer | à mesurer |
| **Modèle scikit-learn** (run MLflow `2026-12-29-91033e4`) | **0,356** | **0,114** |

### Sur le test interne (89 textes, étiquettes de Mistral)

| Classifieur | Accuracy | F1 macro |
| --- | --- | --- |
| Toujours l'étape la plus fréquente (`none`) | 0,483 | 0,130 |
| **Modèle scikit-learn** | **0,438** | **0,234** |

F1 par étape sur ce test : `none` 0,59, Awareness 0,38, Desire 0,20, Ability 0, Knowledge 0.

## Ce que disent ces chiffres

- **Le modèle imite Mistral, pas les humains.** Sur le test interne, il trouve en partie Awareness et Desire, ce que la référence ne fait jamais (F1 macro 0,234 contre 0,130). Mais sur les textes annotés à la main, il fait moins bien que « toujours none », en accuracy comme en F1 macro.
- **La cause principale est l'écart entre Mistral et nous :** Mistral classe 46 % des textes en `none`, nous 59 % en annotant. Le modèle a appris à voir des étapes ADKAR là où un humain voit souvent du hors-sujet.
- **Les autres causes :** peu de données (352 textes pour entraîner), et des étapes presque absentes (Knowledge 12 textes, Reinforcement aucun dans le train).
- **Pourquoi le garder quand même :** il tourne dans le pipeline sans API ni coût, il est versionné (`model_version`, MLflow, S3) et il sert de base à l'étape de scoring. Le LLM reste la référence de qualité.

## Pistes d'amélioration (non réalisées)

- Plus de données : collecter sur une période plus longue avant d'entraîner.
- De meilleures étiquettes : annoter à la main une partie du train, ou faire classer par un LLM plus fort.
- Mesurer Mistral sur les 90 textes annotés, pour savoir si l'écart vient du LLM ou du modèle.

## Traçabilité

- Run MLflow : expérience `adkar-sklearn`, run `2026-12-29-91033e4` (capture : `docs/img/j04_mlflow.png`).
- Modèle : `s3://<bucket>/models/2026-12-29-91033e4/model.joblib`, désigné par `models/latest.json`.
