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
    analyze.add_argument("--observations", help="Private image-free score cache for offline calibration")
    analyze.add_argument("--output", required=True); analyze.add_argument("--device", default="cpu")
    validate = sub.add_parser("validate"); validate.add_argument("result")
    evaluate = sub.add_parser("evaluate")
    evaluate.add_argument("dataset"); evaluate.add_argument("predictions"); evaluate.add_argument("thresholds")
    evaluate.add_argument("--revisit", action="store_true", help="Report separately reviewed physical-room pair evidence")
    benchmark = sub.add_parser("benchmark"); benchmark.add_argument("reports", nargs="?")
    benchmark.add_argument("--dataset"); benchmark.add_argument("--recipe"); benchmark.add_argument("--output"); benchmark.add_argument("--device", default="cpu")
    sub.add_parser("worker")
    dispatch = sub.add_parser("dispatch"); dispatch.add_argument('--cleanup-only', action='store_true')
    measure = sub.add_parser("qualification-report"); measure.add_argument("quality"); measure.add_argument("attempts"); measure.add_argument("--model-count",type=int,required=True)
    freeze = sub.add_parser("freeze-dataset"); freeze.add_argument("dataset"); freeze.add_argument("--output", required=True)
    freeze.add_argument("--thresholds-by-recipe", help="JSON mapping recipe hashes to per-category thresholds")
    schema = sub.add_parser("schema"); schema.add_argument("--output", required=True)
    calibrate_parser = sub.add_parser("calibrate")
    calibrate_parser.add_argument("dataset"); calibrate_parser.add_argument("--recipe", required=True)
    calibrate_parser.add_argument("--output", required=True)
    calibrate_parser.add_argument("--minimum-accepted",type=int,default=10)
    calibrate_parser.add_argument("--minimum-properties",type=int,default=3)
    calibrated_eval = sub.add_parser("evaluate-calibration")
    calibrated_eval.add_argument("dataset"); calibrated_eval.add_argument("report")
    calibrated_eval.add_argument("--output", required=True)
    replay_parser = sub.add_parser("replay-decisions")
    replay_parser.add_argument("dataset"); replay_parser.add_argument("--recipe", required=True)
    replay_parser.add_argument("--output", required=True)
    args = parser.parse_args()
    if args.command == "analyze":
        from .engine import analyze
        from .models import EvidenceAdapter
        request = AnalysisRequest.model_validate(read(args.request))
        observations = []
        result = analyze(Path(args.video), request, EvidenceAdapter(request.recipe, args.device),
                         observation_sink=observations.append if args.observations else None)
        if args.observations:
            from .calibration import evidence_recipe_hash
            from .attestation import engine_identity
            cache = {"schemaVersion":1,"sourceEngineHash":engine_identity(),"evidenceRecipeHash":evidence_recipe_hash(request.recipe),
                     "inputId":request.inputId,"outputRevision":request.outputRevision,
                     "checksum":request.checksum,"durationMs":request.durationMs,
                     "observations":[o.model_dump(mode='json',exclude={'embedding'})
                                     for o in sorted(observations,key=lambda o:o.atMs)]}
            target = Path(args.observations)
            # Score caches are private diagnostics; refuse accidental overwrites.
            with target.open('x') as output:
                os.chmod(target,0o600); json.dump(cache,output,indent=2)

        Path(args.output).write_text(result.model_dump_json(indent=2)+"\n")
    elif args.command in {"calibrate", "evaluate-calibration", "replay-decisions"}:
        from .calibration import CalibrationDataset, CalibrationSettings, calibrate, evaluate_calibration, replay
        from .contracts import Recipe
        dataset = CalibrationDataset.model_validate(read(args.dataset))
        if args.command == "calibrate":
            report = calibrate(dataset,Recipe.model_validate(read(args.recipe)),CalibrationSettings(
                minimum_accepted=args.minimum_accepted,minimum_properties=args.minimum_properties))
        elif args.command == "evaluate-calibration":
            report = evaluate_calibration(dataset,read(args.report))
        else:
            report = replay(dataset,Recipe.model_validate(read(args.recipe)))
        with Path(args.output).open('x') as output:
            os.chmod(args.output,0o600); json.dump(report,output,indent=2)
    elif args.command == "validate":
        AnalysisResult.model_validate(read(args.result)); print("valid")
    elif args.command == "evaluate":
        from .evaluation import evaluate
        directory = Path(args.predictions)
        report_path = directory / "execution-report.json"
        execution = read(report_path) if report_path.is_file() else None
        if execution is not None and "heldOutWorkloadHash" not in execution:
            execution = None  # Legacy execution reports have no workload binding.
        predictions = {p.stem: AnalysisResult.model_validate_json(p.read_text()) for p in directory.glob("*.json") if p != report_path}
        print(json.dumps(evaluate(read(args.dataset), predictions, read(args.thresholds), execution, revisit=args.revisit), indent=2))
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
        print(json.dumps(run_attempt(json.loads(os.environ["CHAPTER_ATTEMPT"]))))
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
        policies = read(args.thresholds_by_recipe) if args.thresholds_by_recipe else None
        dataset = freeze_dataset(read(args.dataset), policies)
        with open(args.output, "x", opener=lambda path, flags: os.open(path, flags, 0o600)) as output:
            json.dump(dataset, output, indent=2)
            output.write("\n")
    elif args.command == "schema":
        Path(args.output).write_text(json.dumps(AnalysisResult.model_json_schema(), indent=2)+"\n")


if __name__ == "__main__": main()
