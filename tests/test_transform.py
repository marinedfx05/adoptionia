"""Tests du nettoyage : chaque test vérifie qu'une règle de etl/transform.py fait ce qu'on attend.
Lancer depuis la racine du projet : pytest -v"""
import pandas as pd
from etl.transform import strip_html, anonymize, hash_author, is_about_work, remove_quotes, clean_hn

# --- Les 4 tests du guide (une règle = un test) ---

def test_strip_html():
    assert strip_html("<p>It&#x27;s <i>great</i></p>") == "It's great"

def test_anonymize_email_and_url():
    out = anonymize("Write to bob@acme.com or see https://acme.com/x")
    assert "bob@acme.com" not in out
    assert "https" not in out

def test_hash_is_stable_and_hides_the_name():
    assert hash_author("bob42") == hash_author("bob42")    # même pseudo = même code
    assert hash_author("bob42") != "bob42"                  # le pseudo n'apparaît plus

def test_work_filter():
    assert is_about_work("My manager forced us to use Copilot")
    assert not is_about_work("I like pizza")

# --- Tests ajoutés pour les règles en plus du guide ---

def test_remove_quotes():
    """Une citation d'un autre commentaire (qui commence par '>') est retirée."""
    out = remove_quotes("<p>&gt; someone else said this<p>My manager forced Copilot on us")
    assert "someone else" not in out
    assert "My manager" in out

def test_salt_changes_the_hash(monkeypatch):
    """Avec une autre clé secrète, le code d'un pseudo change : impossible de le retrouver sans la clé."""
    monkeypatch.setenv("HASH_SALT", "sel_A")
    code_a = hash_author("bob42")
    monkeypatch.setenv("HASH_SALT", "sel_B")
    assert hash_author("bob42") != code_a

def test_work_filter_needs_a_whole_word():
    """'network' contient 'work' mais ne parle pas de travail : il ne doit pas passer (revue PR #35)."""
    assert not is_about_work("I fixed my home network with an AI assistant")
    assert is_about_work("Our teams and companies now use AI at work.")    # pluriels et ponctuation OK

def test_context_is_anonymized():
    """Le titre du fil est anonymisé comme le texte (revue PR #35)."""
    long_text = "My manager asked our whole team to adopt an AI assistant for code reviews this year."
    raw = pd.DataFrame({"objectID": ["1"], "comment_text": [long_text],
                        "story_title": ["Contact bob@acme.com or see https://acme.com/post"],
                        "author": ["bob42"], "created_at": ["2026-11-12T10:00:00Z"],
                        "_ingested_at": [1795000000]})
    clean, _ = clean_hn(raw)
    assert "bob@acme.com" not in clean.loc[0, "context"]
    assert "https" not in clean.loc[0, "context"]

def test_save_parquet_refuses_empty_table():
    """Un tableau vide ne doit jamais écraser le bon fichier dans S3 (revue PR #35)."""
    import pytest
    from etl.load import save_parquet
    with pytest.raises(ValueError):
        save_parquet(pd.DataFrame(), "clean/verbatims.parquet")    # s'arrête avant tout envoi à S3

def test_clean_hn_full_pipeline():
    """Test de bout en bout sur 4 faux commentaires : chaque règle retire ce qu'elle doit."""
    long_text = "My manager asked our whole team to adopt an AI assistant for code reviews this year."
    raw = pd.DataFrame({
        "objectID":     ["1", "2", "3", "4"],
        "comment_text": [f"<p>{long_text} Mail me at bob@acme.com",   # gardé, e-mail masqué
                         f"<p>{long_text} Mail me at bob@acme.com",   # même texte : doublon retiré
                         "Too short",                                   # trop court : retiré
                         long_text],                                    # fil d'offres d'emploi : retiré
        "story_title":  ["AI at work", "AI at work", "AI at work", "Ask HN: Who is hiring? (November 2026)"],
        "author":       ["bob42", "ann", "zoe", "max"],
        "created_at":   ["2026-11-12T10:00:00Z"] * 4,
        "_ingested_at": [1795000000] * 4,
    })
    clean, stats = clean_hn(raw)
    assert len(clean) == 1                                              # 1 seul survivant
    assert list(clean.columns) == ["verbatim_id", "source", "text", "context", "author_id",
                                   "created_on", "ingested_on", "lang",
                                   "batch_id", "transform_version"]  # le schéma validé
    row = clean.iloc[0]
    assert row["verbatim_id"] == "hn_1"
    assert "@" not in row["text"] and "<" not in row["text"]           # ni e-mail ni HTML
    assert row["author_id"] != "bob42"                                  # pseudo remplacé
    assert stats["entree"] == 4


def test_batch_id_from_bronze_or_from_ingestion_date():
    """J04 : le batch_id écrit à la collecte est gardé ; un ancien fichier (sans batch_id) reçoit la date UTC
    de _ingested_at ; chaque ligne porte la version des règles."""
    from etl.transform import TRANSFORM_VERSION
    text = "My manager asked our whole team to adopt an AI assistant for code reviews this year."
    raw = pd.DataFrame({
        "objectID":     ["1", "2"],
        "comment_text": [text, text + " It was a long and painful change for everyone at work."],
        "story_title":  ["AI at work"] * 2,
        "author":       ["bob", "ann"],
        "created_at":   ["2026-12-20T10:00:00Z"] * 2,
        "_ingested_at": [1797908400, 1797897599],      # 22/12 03:00 UTC ; 21/12 23:59:59 UTC
        "batch_id":     ["2026-12-22", None],          # nouveau fichier (J02) ; ancien fichier
    })
    clean, _ = clean_hn(raw)
    lots = dict(zip(clean["verbatim_id"], clean["batch_id"]))
    assert lots == {"hn_1": "2026-12-22", "hn_2": "2026-12-21"}
    assert (clean["transform_version"] == TRANSFORM_VERSION).all()


def test_batch_id_when_no_file_has_one():
    """Avant J02, aucune colonne batch_id dans Bronze : le repli sur _ingested_at s'applique à tout."""
    text = "My manager asked our whole team to adopt an AI assistant for code reviews this year."
    raw = pd.DataFrame({"objectID": ["1"], "comment_text": [text], "story_title": ["AI at work"],
                        "author": ["bob"], "created_at": ["2026-12-20T10:00:00Z"], "_ingested_at": [1797908400]})
    clean, _ = clean_hn(raw)
    assert clean["batch_id"].tolist() == ["2026-12-22"]


def test_batch_id_stays_on_its_row_even_with_odd_row_numbers():
    """Le lot reste sur la bonne ligne même si les numéros de ligne du brut sont désordonnés."""
    text = "My manager asked our whole team to adopt an AI assistant for code reviews this year."
    raw = pd.DataFrame({
        "objectID":     ["1", "2"],
        "comment_text": [text, text + " It was a long and painful change for everyone at work."],
        "story_title":  ["AI at work"] * 2,
        "author":       ["bob", "ann"],
        "created_at":   ["2026-12-20T10:00:00Z"] * 2,
        "_ingested_at": [1797908400, 1797908400],
        "batch_id":     ["2026-12-22", "2026-12-23"],
    }, index=[7, 3])
    clean, _ = clean_hn(raw)
    assert dict(zip(clean["verbatim_id"], clean["batch_id"])) == {"hn_1": "2026-12-22", "hn_2": "2026-12-23"}


def test_hash_is_a_standard_hmac(monkeypatch):
    """J05 : le code est un HMAC-SHA256 de la clé HASH_SALT, tronqué à 16 caractères hexadécimaux."""
    import hashlib, hmac
    monkeypatch.setenv("HASH_SALT", "cle-de-test")
    expected = hmac.new(b"cle-de-test", b"bob42", hashlib.sha256).hexdigest()[:16]
    assert hash_author("bob42") == expected
    assert len(hash_author("bob42")) == 16
    assert hash_author("bob42") != hash_author("bob43")   # deux pseudos, deux codes
