"""Property-separated qualification. Missing/failed predictions count against coverage."""
from __future__ import annotations
import random
import hashlib
import json
import math
import re
from collections import defaultdict
from itertools import combinations
from .contracts import AnalysisResult, Area
from .measurement import workload_hash


def dataset_hash(dataset: dict) -> str:
    # Local paths are deliberately excluded from portable, privacy-safe provenance.
    rows = [{k:v for k,v in row.items() if k != "path"} for row in dataset.get("videos", [])]
    payload = sorted(rows, key=lambda row: row["id"])
    if "qualificationThresholds" in dataset:
        payload = {"videos": payload, "qualificationThresholds": dataset["qualificationThresholds"]}
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def validate_thresholds(thresholds: dict[str, float]) -> None:
    if not isinstance(thresholds, dict):
        raise ValueError("threshold_invalid")
    for category, threshold in thresholds.items():
        if (category not in {area.value for area in Area} - {"unknown", "hallway"}
            or type(threshold) not in (int, float) or not math.isfinite(threshold) or not 0 <= threshold <= 1):
            raise ValueError("threshold_invalid")


def frozen_thresholds(dataset: dict) -> dict:
    policies = dataset.get("qualificationThresholds", {})
    if not isinstance(policies, dict):
        raise ValueError("thresholds_recipe_invalid")
    for config_hash, thresholds in policies.items():
        if not isinstance(config_hash, str) or not re.fullmatch(r"[a-f0-9]{64}", config_hash) or not thresholds:
            raise ValueError("thresholds_recipe_invalid")
        validate_thresholds(thresholds)
    if "qualificationThresholds" in dataset and dataset.get("datasetHash") != dataset_hash(dataset):
        raise ValueError("dataset_changed_after_freeze")
    return policies


def freeze_dataset(dataset: dict, thresholds_by_recipe: dict | None = None) -> dict:
    result = dict(dataset)
    if thresholds_by_recipe is not None:
        if "qualificationThresholds" in result and result["qualificationThresholds"] != thresholds_by_recipe:
            raise ValueError("thresholds_changed_after_freeze")
        result["qualificationThresholds"] = thresholds_by_recipe
    if dataset.get("datasetHash") and dataset["datasetHash"] != dataset_hash(dataset):
        raise ValueError("dataset_changed_after_freeze")
    result["datasetHash"] = dataset_hash(result)
    frozen_thresholds(result)
    return result


def evaluate(dataset: dict, predictions: dict[str, AnalysisResult], thresholds: dict[str, float],
             execution: dict | None = None, *, revisit: bool = False) -> dict:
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
    validate_thresholds(thresholds)
    fingerprint = dataset_hash(dataset)
    if dataset.get("datasetHash") and dataset["datasetHash"] != fingerprint:
        raise ValueError("dataset_changed_after_freeze")
    test = [v for v in rows if v["split"] == "test"]
    workload = workload_hash([dict(row, inputId=row["id"]) for row in test]) if test else None
    configs = {predictions[v["id"]].configHash for v in test if v["id"] in predictions}
    if execution is not None:
        if execution.get("datasetHash") != fingerprint or execution.get("heldOutWorkloadHash") != workload:
            raise ValueError("prediction_workload_mismatch")
        configs.add(execution["configHash"])
    if len(configs) > 1: raise ValueError("prediction_recipe_mismatch")
    config = next(iter(configs), None)
    policies = frozen_thresholds(dataset)
    locked = policies.get(config)
    if locked is not None and locked != thresholds:
        raise ValueError("thresholds_changed_after_freeze")
    totals = dict(published=0, correct=0, withinTwoSeconds=0, eligible=0, covered=0,
                  failedVideos=0, annotations=0, independentlyReviewed=0, missingPrimaryReviewer=0,
                  ambiguous=0, ambiguousUnreviewed=0)
    categories = defaultdict(lambda: dict(eligible=0, published=0, correct=0, withinTwoSeconds=0, covered=0))
    properties = defaultdict(lambda: dict(published=0, correct=0, eligible=0, covered=0))
    category_properties = defaultdict(lambda: defaultdict(lambda: dict(published=0,correct=0,eligible=0,covered=0,withinTwoSeconds=0)))
    boundary_errors = []
    correction_seconds = []
    identity_pairs = dict(annotated=0, abstained=0, trueSame=0, falseSame=0, trueDifferent=0, falseDifferent=0,
                          annotatedSame=0)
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
            reviewer, second = (annotation.get(key) for key in ("reviewer", "secondReviewer"))
            primary = isinstance(reviewer, str) and bool(reviewer.strip())
            independent = primary and isinstance(second, str) and bool(second.strip()) and reviewer.strip() != second.strip()
            ambiguous = bool(annotation.get("ambiguous") or bounds[0] != bounds[1])
            totals["annotations"] += 1
            totals["missingPrimaryReviewer"] += not primary
            totals["independentlyReviewed"] += independent
            totals["ambiguous"] += ambiguous
            totals["ambiguousUnreviewed"] += ambiguous and not independent
        eligible = [a for a in annotations if a["endMs"]-a["startMs"] >= 3000 and a.get("recognizable", True)
                    and a["areaType"] not in {"hallway", "unknown"}]
        totals["eligible"] += len(eligible)
        prop = properties[row["propertyId"]]
        prop["eligible"] += len(eligible)
        for area in eligible:
            categories[area["areaType"]]["eligible"] += 1
            category_properties[area["areaType"]][row["propertyId"]]["eligible"] += 1
        prediction = predictions.get(row["id"])
        if prediction is None:
            totals["failedVideos"] += 1
            if revisit:
                count_identity_pairs(eligible, {}, identity_pairs)
            continue
        if (prediction.checksum != row["checksum"] or prediction.inputId != row["id"]
            or prediction.outputRevision != row.get("outputRevision") or prediction.durationMs != row.get("durationMs")):
            raise ValueError("prediction_input_mismatch")
        used = set()
        identity_matches = {}
        for chapter in prediction.chapters:
            if chapter.source != "machine":
                raise ValueError("prediction_source_invalid")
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
                categories[area]["covered"] += 1
                totals["covered"] += 1; prop["covered"] += 1
                if revisit and chapter.areaInstanceId:
                    identity_matches[index] = chapter.areaInstanceId
        if revisit:
            count_identity_pairs(eligible, identity_matches, identity_pairs)
    def divide(a, b): return a / b if b else 0.0
    precision = divide(totals["correct"], totals["published"])
    boundaries = divide(totals["withinTwoSeconds"], totals["published"])
    coverage = divide(totals["covered"], totals["eligible"])
    qualified = []
    for area, category in categories.items():
        category["precision"] = divide(category["correct"], category["published"])
        category["boundaryAccuracy"] = divide(category["withinTwoSeconds"], category["published"])
        category["coverage"] = divide(category["covered"], category["eligible"])
        category["unmatchedEligible"] = category["eligible"] - category["correct"]
        if (category["eligible"] >= 30 and category["published"] >= 30 and category["precision"] >= .95
            and category["boundaryAccuracy"] >= .9 and category["coverage"] >= .7):
            qualified.append(area)
    totals["unmatchedEligible"] = totals["eligible"] - totals["correct"]
    gates = {
        "properties": len(properties) >= 30 and dataset.get("datasetHash") == fingerprint, "visits": totals["eligible"] >= 200,
        "thresholdsFrozen": locked is not None,
        "secondReview": (divide(totals["independentlyReviewed"], totals["annotations"]) >= .2
                         and totals["missingPrimaryReviewer"] == totals["ambiguousUnreviewed"] == 0),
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
    report = {"schemaVersion": 1, "datasetHash": fingerprint,
            "workloadHash": workload,
            "configHash": config, "thresholds": thresholds, "gates": gates, "qualified": all(gates.values()),
            "qualifiedCategories": qualified, "precision": precision, "boundaryAccuracy": boundaries,
            "boundaryErrorsMs": sorted(boundary_errors),
            "humanCorrectionSeconds": {"total":sum(correction_seconds),"measuredVideos":len(correction_seconds)},
            "coverage": coverage, "totals": totals, "categories": dict(categories),
            "propertyBootstrap95": intervals_for(properties), "perCategoryBootstrap95": {k:intervals_for(v) for k,v in category_properties.items()},
            "propertyBootstrapPrecision95": [bootstrap[25], bootstrap[974]] if bootstrap else [0, 0]}
    if revisit:
        report["revisitEvidence"] = {
            **identity_pairs,
            "sameRoomPrecision": divide(identity_pairs["trueSame"], identity_pairs["trueSame"] + identity_pairs["falseSame"]),
            "sameRoomRecall": divide(identity_pairs["trueSame"], identity_pairs["annotatedSame"]),
            "pairCoverage": divide(identity_pairs["annotated"] - identity_pairs["abstained"], identity_pairs["annotated"]),
        }
    return report


def count_identity_pairs(eligible, matches, counts):
    groups = defaultdict(list)
    for index, annotation in enumerate(eligible):
        room = annotation.get("physicalRoomId")
        if isinstance(room, str) and room.strip():
            groups[annotation["areaType"]].append((index, room.strip()))
    for group in groups.values():
        for (first, first_room), (second, second_room) in combinations(group, 2):
            actual_same = first_room == second_room
            counts["annotated"] += 1
            counts["annotatedSame"] += actual_same
            if first not in matches or second not in matches:
                counts["abstained"] += 1
            elif matches[first] == matches[second]:
                counts["trueSame" if actual_same else "falseSame"] += 1
            else:
                counts["falseDifferent" if actual_same else "trueDifferent"] += 1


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

