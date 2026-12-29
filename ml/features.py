"""Les features du modèle ADKAR : TF-IDF sur les mots et les paires de mots, puis régression logistique.

Tout est dans un seul Pipeline scikit-learn : quand on appelle fit() sur le train, le TF-IDF apprend
son vocabulaire sur le train seulement. Le test ne sert jamais à construire les features (pas de fuite).
"""
from sklearn.feature_extraction.text import TfidfVectorizer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import Pipeline

RANDOM_STATE = 42


def build_vectorizer() -> TfidfVectorizer:
    """Texte -> nombres : poids des mots et des paires de mots (vus au moins 2 fois dans le train)."""
    return TfidfVectorizer(ngram_range=(1, 2), min_df=2, sublinear_tf=True)


def build_pipeline() -> Pipeline:
    """Le modèle complet. class_weight="balanced" compense le grand nombre de textes « none »."""
    return Pipeline([
        ("tfidf", build_vectorizer()),
        ("clf", LogisticRegression(class_weight="balanced", max_iter=1000, random_state=RANDOM_STATE)),
    ])
