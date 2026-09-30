import argparse
import json
import os
from pathlib import Path
from .contracts import AnalysisRequest, AnalysisResult


def read(path): return json.loads(Path(path).read_text())


def main():
    parser = argparse.ArgumentParser(prog="video-semantic-chapters")
    sub = parser.add_subparsers(dest="command", required=True)
    analyze = sub.add_parser("analyze")
    analyze.add_argument("video"); analyze.add_argument("--request", required=True)
    analyze.add_argument("--output", required=True); analyze.add_argument("--device", default="cpu")
    validate = sub.add_parser("validate"); validate.add_argument("result")
    evaluate = sub.add_parser("evaluate")
    evaluate.add_argument("dataset"); evaluate.add_argument("predictions"); evaluate.add_argument("thresholds")
    benchmark = sub.add_parser("benchmark"); benchmark.add_argument("reports", nargs="?")
    benchmark.add_argument("--dataset"); benchmark.add_argument("--recipe"); benchmark.add_argument("--output"); benchmark.add_argument("--device", default="cpu")
    sub.add_parser("worker")
    dispatch = sub.add_parser("dispatch"); dispatch.add_argument('--cleanup-only', action='store_true')
    measure = sub.add_parser("qualification-report"); measure.add_argument("quality"); measure.add_argument("attempts"); measure.add_argument("--model-count",type=int,required=True)
    freeze = sub.add_parser("freeze-dataset"); freeze.add_argument("dataset"); freeze.add_argument("--output", required=True)
    schema = sub.add_parser("schema"); schema.add_argument("--output", required=True)
    args = parser.parse_args()
    if args.command == "analyze":
        from .engine import analyze
        from .models import EvidenceAdapter
        request = AnalysisRequest.model_validate(read(args.request))
        result = analyze(Path(args.video), request, EvidenceAdapter(request.recipe, args.device))
        Path(args.output).write_text(result.model_dump_json(indent=2)+"\n")
    elif args.command == "validate":
        AnalysisResult.model_validate(read(args.result)); print("valid")
    elif args.command == "evaluate":
        from .evaluation import evaluate
        predictions = {p.stem: AnalysisResult.model_validate_json(p.read_text()) for p in Path(args.predictions).glob("*.json") if p.name != "execution-report.json"}
        print(json.dumps(evaluate(read(args.dataset), predictions, read(args.thresholds)), indent=2))
    elif args.command == "benchmark":
        if args.dataset:
            if not args.recipe or not args.output: parser.error("--dataset requires --recipe and --output")
            from .benchmark import run_dataset
            print(json.dumps(run_dataset(read(args.dataset), read(args.recipe), args.output, args.device), indent=2))
        else:
            if not args.reports: parser.error("provide reports or --dataset")
            from .evaluation import select_recipe
            print(json.dumps({"selected": select_recipe(read(args.reports))}, indent=2))
    elif args.command == "worker":
        from .runtime import run_attempt
        run_attempt(json.loads(os.environ["CHAPTER_ATTEMPT"]))
    elif args.command == "dispatch":
        from .runtime import ControlClient, HttpJobStore, dispatch_once
        from .providers import provider
        name = os.environ["EXECUTION_PROVIDER"]
        client = ControlClient(os.environ["CHAPTER_CONTROL_URL"], os.environ["CHAPTER_DISPATCH_TOKEN"])
        from .dispatch_journal import DispatchJournal
        journal = DispatchJournal(os.environ["CHAPTER_DISPATCH_STATE"])
        try: dispatch_once(HttpJobStore(client), provider(name), name, args.cleanup_only, journal)
        finally: journal.close(); client.close()
    elif args.command == "qualification-report":
        from .measurement import qualification_report
        print(json.dumps(qualification_report(read(args.quality),read(args.attempts),args.model_count),indent=2))
    elif args.command == "freeze-dataset":
        from .evaluation import freeze_dataset
        Path(args.output).write_text(json.dumps(freeze_dataset(read(args.dataset)), indent=2)+"\n")
    elif args.command == "schema":
        Path(args.output).write_text(json.dumps(AnalysisResult.model_json_schema(), indent=2)+"\n")


if __name__ == "__main__": main()
