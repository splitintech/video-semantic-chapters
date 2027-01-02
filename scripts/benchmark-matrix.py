"""Run a fixed classifier comparison and optional separate revisit experiments."""
import argparse
import json
from pathlib import Path

from video_semantic_chapters.benchmark import comparison_recipes, run_matrix
from video_semantic_chapters.contracts import ModelSpec


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('dataset', nargs='?')
    parser.add_argument('--siglip', type=Path, required=True)
    parser.add_argument('--places', type=Path, required=True)
    parser.add_argument('--objects', type=Path, required=True)
    parser.add_argument('--embeddings', type=Path)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--device', default='cpu')
    parser.add_argument('--recipes-only', action='store_true', help='List recipe hashes before freezing thresholds')
    args = parser.parse_args()
    models = [ModelSpec.model_validate_json(path.read_text()) if path else None
              for path in (args.siglip, args.places, args.objects, args.embeddings)]
    if args.recipes_only:
        recipes, revisit = comparison_recipes(*models)
        result = {'classifierComparison': {name: recipe.identity for name, recipe in recipes.items()},
                  'separateRevisitRuns': {name: recipe.identity for name, recipe in revisit.items()}}
    else:
        if not args.dataset or not args.output:
            parser.error('dataset and --output are required for a matrix run')
        dataset = json.loads(Path(args.dataset).read_text())
        result = run_matrix(dataset, args.output, *models, device=args.device)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
