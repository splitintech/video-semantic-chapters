"""Property-separated qualification. Missing/failed predictions count against coverage."""
from __future__ import annotations
import random
import hashlib
import json
import math
from collections import defaultdict
from .contracts import AnalysisResult, Area
from .measurement import workload_hash


def dataset_hash(dataset: dict) -> str:
    # Local paths are deliberately excluded from portable, privacy-safe provenance.
    rows = [{k:v for k,v in row.items() if k != "path"} for row in dataset.get("videos", [])]
    return hashlib.sha256(json.dumps(sorted(rows, key=lambda r:r["id"]),sort_keys=True,separators=(",", ":")).encode()).hexdigest()


def freeze_dataset(dataset: dict) -> dict:
    result = dict(dataset)
    result["datasetHash"] = dataset_hash(result)
    return result


def evaluate(dataset: dict, predictions: dict[str, AnalysisResult], thresholds: dict[str, float]) -> dict:
    rows = dataset.get("videos", [])
    if not rows or len({v["id"] for v in rows}) != len(rows):
        raise ValueError("dataset_empty_or_duplicate")
    splits = defaultdict(set)
    hashes = defaultdict(set)
    for row in rows:
        splits[row["propertyId"]].add(row["split"])
        hashes[row["checksum"]].add(row["split"])
        if row.get("evaluationAuthorized") is not True:
            raise ValueError("evaluation_permission_missing")
    if any(len(s)>1 for s in list(splits.values())+list(hashes.values())):
        raise ValueError("dataset_leakage")
    if any(v["split"] not in {"test", "development", "train"} for v in rows):
        raise ValueError("dataset_split_invalid")
    if len({v["checksum"] for v in rows}) != len(rows):
        raise ValueError("dataset_duplicate_content")
    for category, threshold in thresholds.items():
        if category not in {a.value for a in Area} - {"unknown", "hallway"} or isinstance(threshold,bool) or not isinstance(threshold,(int,float)) or not math.isfinite(threshold) or not 0<=threshold<=1:
            raise ValueError("threshold_invalid")
    fingerprint = dataset_hash(dataset)
    if dataset.get("datasetHash") and dataset["datasetHash"] != fingerprint:
        raise ValueError("dataset_changed_after_freeze")
    test = [v for v in rows if v["split"] == "test"]
    configs = {predictions[v["id"]].configHash for v in test if v["id"] in predictions}
    if len(configs) > 1: raise ValueError("prediction_recipe_mismatch")
    totals = dict(published=0, correct=0, withinTwoSeconds=0, eligible=0, covered=0,
                  failedVideos=0, independentlyReviewed=0, ambiguousUnreviewed=0)
    categories = defaultdict(lambda: dict(eligible=0, published=0, correct=0, withinTwoSeconds=0))
    properties = defaultdict(lambda: dict(published=0, correct=0, eligible=0, covered=0))
    category_properties = defaultdict(lambda: defaultdict(lambda: dict(published=0,correct=0,eligible=0,covered=0,withinTwoSeconds=0)))
    boundary_errors = []
    correction_seconds = []
    for row in test:
        if isinstance(row.get("correctionSeconds"),(int,float)) and row["correctionSeconds"]>=0: correction_seconds.append(row["correctionSeconds"])
        annotations = row["areas"]
        previous_end = 0
        for annotation in annotations:
            if (annotation.get("areaType") not in {a.value for a in Area}
                or not isinstance(annotation.get("startMs"), int)
                or not isinstance(annotation.get("endMs"), int)
                or annotation["startMs"] < 0 or annotation["endMs"] <= annotation["startMs"]
                or annotation["endMs"] > row.get("durationMs", 300000)):
                raise ValueError("annotation_invalid")
            if annotation["startMs"] < previous_end: raise ValueError("annotation_overlap")
            previous_end = annotation["endMs"]
            bounds = annotation.get("boundaryRangeMs", [annotation["startMs"], annotation["startMs"]])
            if len(bounds) != 2 or not 0 <= bounds[0] <= bounds[1] <= annotation["endMs"]:
                raise ValueError("annotation_boundary_invalid")
        eligible = [a for a in annotations if a["endMs"]-a["startMs"] >= 3000 and a.get("recognizable", True)
                    and a["areaType"] not in {"hallway", "unknown"}]
        totals["eligible"] += len(eligible)
        prop = properties[row["propertyId"]]
        prop["eligible"] += len(eligible)
        for area in eligible:
            categories[area["areaType"]]["eligible"] += 1
            category_properties[area["areaType"]][row["propertyId"]]["eligible"] += 1
            independent = bool(area.get("reviewer") and area.get("secondReviewer") and area["reviewer"] != area["secondReviewer"])
            totals["independentlyReviewed"] += independent
            totals["ambiguousUnreviewed"] += bool(area.get("ambiguous") and not independent)
        prediction = predictions.get(row["id"])
        if prediction is None:
            totals["failedVideos"] += 1
            continue
        if (prediction.checksum != row["checksum"] or prediction.inputId != row["id"]
            or prediction.outputRevision != row.get("outputRevision") or prediction.durationMs != row.get("durationMs")):
            raise ValueError("prediction_input_mismatch")
        used = set()
        for chapter in prediction.chapters:
            area = chapter.areaType.value
            if area not in thresholds or chapter.evidenceScore < thresholds[area]:
                continue
            category_properties[area][row["propertyId"]]["published"] += 1
            totals["published"] += 1; prop["published"] += 1; categories[area]["published"] += 1
            candidates = [(i, a) for i, a in enumerate(eligible) if i not in used and a["areaType"] == area
                          and a["startMs"]-2000 <= chapter.startMs < a["endMs"]
                          and min(chapter.endMs,a["endMs"])-max(chapter.startMs,a["startMs"]) >= .5*(chapter.endMs-chapter.startMs)]
            if not candidates: continue
            index, target = min(candidates, key=lambda p: abs(p[1]["startMs"]-chapter.startMs))
            used.add(index)
            category_properties[area][row["propertyId"]]["correct"] += 1
            totals["correct"] += 1; prop["correct"] += 1; categories[area]["correct"] += 1
            lo, hi = target.get("boundaryRangeMs", [target["startMs"], target["startMs"]])
            error = max(lo-chapter.startMs, chapter.startMs-hi, 0)
            boundary_errors.append(error)
            if error <= 2000:
                category_properties[area][row["propertyId"]]["withinTwoSeconds"] += 1
                category_properties[area][row["propertyId"]]["covered"] += 1
                totals["withinTwoSeconds"] += 1; categories[area]["withinTwoSeconds"] += 1
                totals["covered"] += 1; prop["covered"] += 1
    def divide(a, b): return a / b if b else 0.0
    precision = divide(totals["correct"], totals["published"])
    boundaries = divide(totals["withinTwoSeconds"], totals["published"])
    coverage = divide(totals["covered"], totals["eligible"])
    qualified = [area for area, c in categories.items() if c["eligible"] >= 30 and c["published"] >= 30
                 and divide(c["correct"], c["published"]) >= .95
                 and divide(c["withinTwoSeconds"], c["published"]) >= .9]
    gates = {
        "properties": len(properties) >= 30 and dataset.get("datasetHash") == fingerprint, "visits": totals["eligible"] >= 200,
        "secondReview": divide(totals["independentlyReviewed"], totals["eligible"]) >= .2 and not totals["ambiguousUnreviewed"],
        "precision": precision >= .95, "boundaries": boundaries >= .9, "coverage": coverage >= .7,
        "categories": bool(qualified) and all(a in qualified for a in thresholds),
    }
    # Cluster bootstrap preserves correlated observations from the same property.
    rng = random.Random(0)
    samples = list(properties.values())
    bootstrap = []
    if samples:
        for _ in range(1000):
            picked = rng.choices(samples, k=len(samples))
            bootstrap.append(divide(sum(p["correct"] for p in picked), sum(p["published"] for p in picked)))
    bootstrap.sort()
    def intervals_for(groups):
        clusters=list(groups.values())
        if not clusters:return {}
        rng=random.Random(0);samples={key:[] for key in ('precision','coverage','boundaries')}
        for _ in range(1000):
            picked=rng.choices(clusters,k=len(clusters))
            for key,numerator,denominator in [('precision','correct','published'),('coverage','covered','eligible'),('boundaries','withinTwoSeconds','published')]:
                samples[key].append(divide(sum(p.get(numerator,0) for p in picked),sum(p[denominator] for p in picked)))
        return {key:[sorted(values)[25],sorted(values)[974]] for key,values in samples.items()}
    for prop in properties.values(): prop['withinTwoSeconds']=prop['covered']
    return {"schemaVersion": 1, "datasetHash": fingerprint,
            "workloadHash": workload_hash([dict(row, inputId=row["id"]) for row in test]) if test else None,
            "configHash": next(iter(configs), None), "thresholds": thresholds, "gates": gates, "qualified": all(gates.values()),
            "qualifiedCategories": qualified, "precision": precision, "boundaryAccuracy": boundaries,
            "boundaryErrorsMs": sorted(boundary_errors),
            "humanCorrectionSeconds": {"total":sum(correction_seconds),"measuredVideos":len(correction_seconds)},
            "coverage": coverage, "totals": totals, "categories": dict(categories),
            "propertyBootstrap95": intervals_for(properties), "perCategoryBootstrap95": {k:intervals_for(v) for k,v in category_properties.items()},
            "propertyBootstrapPrecision95": [bootstrap[25], bootstrap[974]] if bootstrap else [0, 0]}


def select_recipe(reports: list[dict]) -> dict | None:
    paired = defaultdict(set)
    candidates = []
    for report in reports:
        if not isinstance(report, dict) or report.get("providerEvidenceComplete") is not True:
            continue
        quality = report.get("quality")
        if not isinstance(quality, dict) or not quality.get("datasetHash"):
            continue
        workload = report.get("workloadHash")
        recipe = report.get("configHash")
        provider = report.get("provider")
        if (not workload or workload != quality.get("workloadHash") or not recipe
            or recipe != quality.get("configHash") or provider not in {"modal", "daytona"}):
            continue
        if not (report.get("billingReconciled") is True and type(report.get("modelCount")) is int
                and report["modelCount"] >= 1 and all(type(report.get(key)) in (int, float)
                and math.isfinite(report[key]) and report[key] >= 0
                for key in ("p95TurnaroundSeconds", "costPerFiveMinutesUsd"))):
            continue
        identity = (quality["datasetHash"], workload, recipe, report["modelCount"])
        paired[identity].add(provider)
        if quality.get("qualified") is True and report["p95TurnaroundSeconds"] <= 3600 and report["costPerFiveMinutesUsd"] <= .10:
            candidates.append((identity, report))
    passing = [report for identity, report in candidates if paired[identity] == {"modal", "daytona"}]
    if len({(report["quality"]["datasetHash"], report["workloadHash"]) for report in passing}) > 1:
        raise ValueError("incomparable_frozen_workloads")
    if not passing: return None
    cheapest = min(r["costPerFiveMinutesUsd"] for r in passing)
    return min((r for r in passing if r["costPerFiveMinutesUsd"] <= cheapest*1.1),
               key=lambda r: (r["modelCount"], r["p95TurnaroundSeconds"], r["configHash"]))

