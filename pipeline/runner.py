"""Runner du pipeline : lance les étapes dans un ordre fixe (le DAG) et s'arrête à la première erreur.
Tout lancer       : python -m pipeline.runner
Reprendre à gold  : python -m pipeline.runner --from gold --batch-id 2026-12-18
Code de sortie    : 0 si tout va bien, 1 si une étape a échoué, 2 si une option est fausse."""
import argparse, importlib, os, sys, time, traceback, uuid
from datetime import date, datetime, timezone
from typing import NamedTuple, Optional
from dotenv import load_dotenv
from monitoring.alerts import alert


class Step(NamedTuple):
    name: str
    module: Optional[str]            # module qui contient main(ctx) ; None = pas encore écrit, l'étape est sautée
    needs_llm: bool = False          # sautée sans erreur si LLM_API_KEY est absente


# Le DAG : une chaîne simple, chaque étape dépend de la précédente (docs/data-contract.md)
STEPS = [
    Step("ingest", "etl.ingest"),
    Step("clean", "etl.run_clean"),
    Step("classify", "etl.run_classify", needs_llm=True),
    Step("gold", "etl.gold"),
    Step("score", None),             # J15 : "ml.score"
    Step("load_sql", None),          # J15 : "db.load"
    Step("index", "rag.index", needs_llm=True),
]


def skip_reason(step: Step) -> Optional[str]:
    """Pourquoi sauter cette étape sans erreur, ou None s'il faut la lancer."""
    if step.module is None:
        return "pas encore branchée"
    if step.needs_llm and not os.environ.get("LLM_API_KEY"):
        return "LLM_API_KEY absente"
    return None


def run_step(step: Step, ctx: dict) -> dict:
    """Lance une étape et renvoie son résultat. Une erreur donne le statut FAILED, elle ne remonte pas."""
    print(f"--- {step.name}", flush=True)
    result = {"step": step.name, "status": "OK", "duration_s": 0.0, "rows_in": None, "rows_out": None, "detail": ""}
    start = time.monotonic()
    try:
        # Import ici et pas en haut du fichier : certains modules exigent S3 ou la clé LLM dès leur import
        counts = importlib.import_module(step.module).main(ctx) or {}
        result.update(rows_in=counts.get("rows_in"), rows_out=counts.get("rows_out"))
    except (Exception, SystemExit) as e:                 # SystemExit : arrêt volontaire de run_clean (.env incomplet)
        traceback.print_exc(file=sys.stdout)             # détail complet dans le journal, à sa place dans l'ordre
        result.update(status="FAILED", detail=type(e).__name__)
    result["duration_s"] = round(time.monotonic() - start, 1)
    return result


def run(ctx: dict, start: str) -> list:
    """Parcourt le DAG à partir de l'étape start. Renvoie un résultat par étape, y compris les étapes sautées."""
    results, reason = [], f"reprise à {start}"           # reason : pourquoi on saute (None = on lance)
    for step in STEPS:
        if step.name == start:
            reason = None
        skip = reason or skip_reason(step)
        if skip:
            results.append({"step": step.name, "status": "SKIPPED", "duration_s": 0.0,
                            "rows_in": None, "rows_out": None, "detail": skip})
            continue
        results.append(run_step(step, ctx))
        if results[-1]["status"] == "FAILED":            # des données incomplètes seraient pires qu'un arrêt
            reason = f"échec de {step.name}"
    return results


def print_summary(results: list) -> None:
    print("\nBilan des étapes :")
    for r in results:
        rows = "" if r["rows_in"] is None else f"{r['rows_in']} -> {r['rows_out']} lignes"
        print(f"  {r['step']:10s} {r['status']:8s} {r['duration_s']:7.1f} s  {r['detail'] or rows}")


def parse_args(argv: Optional[list]) -> argparse.Namespace:
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")          # lot = date UTC, comme etl/ingest.py
    parser = argparse.ArgumentParser(prog="python -m pipeline.runner", description="Lance le pipeline adoptionia.")
    parser.add_argument("--from", dest="start", choices=[s.name for s in STEPS], default=STEPS[0].name,
                        help="reprendre à cette étape (les précédentes sont sautées)")
    parser.add_argument("--batch-id", type=lambda d: date.fromisoformat(d).isoformat(), default=today,
                        metavar="AAAA-MM-JJ", help="lot à rejouer (par défaut : la date UTC du jour)")
    args = parser.parse_args(argv)
    # Bronze doit rester vrai : un commentaire collecté aujourd'hui ne peut pas porter le lot d'un autre jour
    if args.start == "ingest" and args.batch_id != today:
        parser.error("la collecte crée toujours le lot du jour : pour rejouer un autre lot, ajouter --from clean")
    return args


def main(argv: Optional[list] = None) -> int:
    args = parse_args(argv)
    load_dotenv()
    ctx = {"batch_id": args.batch_id, "run_id": str(uuid.uuid4())}   # nouvelle tentative à chaque lancement
    os.environ["RUN_ID"] = ctx["run_id"]                             # lu par etl/ingest.py
    print(f"=== Début du pipeline : lot {ctx['batch_id']}, tentative {ctx['run_id']} ===", flush=True)

    start = time.monotonic()
    results = run(ctx, args.start)
    print_summary(results)

    failed = next((r for r in results if r["status"] == "FAILED"), None)
    if failed:
        print(f"=== ÉCHEC du pipeline à l'étape {failed['step']} ===", flush=True)
        # Seulement le type d'erreur : un message d'erreur peut contenir un texte de commentaire ou un secret
        alert(f"Pipeline en échec à l'étape {failed['step']} ({failed['detail']}), lot {ctx['batch_id']}, "
              f"tentative {ctx['run_id']} : voir logs/etl.log")
        return 1
    print(f"=== Fin du pipeline (durée : {time.monotonic() - start:.0f} s) ===", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
