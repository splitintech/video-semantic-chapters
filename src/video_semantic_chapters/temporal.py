"""Time-based persistence; embeddings provide evidence, never a required transition."""
from __future__ import annotations
import math
from .contracts import Area, Observation, Recipe, Interval, Chapter, LABELS, HIDDEN


def winner(observation: Observation, recipe: Recipe) -> tuple[Area, float]:
    ranked = sorted(observation.scores.items(), key=lambda item: item[1], reverse=True)
    if not ranked:
        return Area.UNKNOWN, 0
    area, score = ranked[0]
    second = ranked[1][1] if len(ranked) > 1 else 0
    if score < recipe.score_threshold or score - second < recipe.margin:
        return Area.UNKNOWN, score
    return area, score


def segment(observations: list[Observation], duration: int, recipe: Recipe) -> list[Interval]:
    observations = sorted({o.atMs: o for o in observations if o.atMs < duration}.values(), key=lambda o: o.atMs)
    runs = []
    for observation in observations:
        area, _ = winner(observation, recipe)
        if not runs or runs[-1][0] != area:
            runs.append([area, observation.atMs, observation.atMs])
        else:
            runs[-1][2] = observation.atMs
    boundaries = []
    if not runs or runs[0][1] > 0:
        boundaries.append((0, Area.UNKNOWN, None, "transition"))
    for area, start, last in runs:
        stable = area != Area.UNKNOWN and last - start >= recipe.persistence_ms
        boundaries.append((start, area if stable else Area.UNKNOWN,
                           area if area != Area.UNKNOWN and not stable else None,
                           "stable" if stable else "short" if area != Area.UNKNOWN else "transition"))
    intervals = []
    memories: dict[Area, list[tuple[str, list[list[float]]]]] = {}
    for i, (start, area, suggested, observation_status) in enumerate(boundaries):
        end = boundaries[i + 1][0] if i + 1 < len(boundaries) else duration
        contained = [o for o in observations if start <= o.atMs < end]
        score = sum(o.scores.get(area, 0) for o in contained) / max(len(contained), 1)
        vectors = [o.embedding for o in contained if o.embedding][:8]
        identity, state = None, "uncertain"
        if area not in HIDDEN and vectors:
            matches = [(max(cosine(a, b) for a in vectors for b in old), key)
                       for key, old in memories.get(area, []) if old]
            matches.sort(reverse=True)
            # Conservative suggestions, not proof of physical identity.
            if matches and matches[0][0] >= 0.94 and (len(matches) == 1 or matches[0][0] - matches[1][0] >= 0.05):
                identity, state = matches[0][1], "likely_same"
            elif not matches or matches[0][0] < 0.65:
                identity, state = f"{area.value}-{i}", "likely_new"
                memories.setdefault(area, []).append((identity, vectors))
        intervals.append(Interval(id=f"visit-{i}", areaType=area, startMs=start, endMs=end,
                                  areaInstanceId=identity, identityStatus=state, evidenceScore=score,
                                  suggestedArea=suggested, observationStatus=observation_status))
    return intervals


def cosine(a: list[float], b: list[float]) -> float:
    if len(a) != len(b) or not a:
        return 0
    norm = math.sqrt(sum(x*x for x in a) * sum(x*x for x in b))
    return sum(x*y for x, y in zip(a, b)) / norm if norm else 0


def chapter_candidates(intervals: list[Interval], recipe: Recipe) -> list[Chapter]:
    return [Chapter(id=i.id, areaType=i.areaType, areaInstanceId=i.areaInstanceId,
                    label=LABELS[i.areaType], startMs=i.startMs, endMs=i.endMs,
                    evidenceScore=i.evidenceScore)
            for i in intervals if i.areaType not in HIDDEN and i.endMs-i.startMs >= recipe.minimum_visit_ms][:100]


def refinement_times(intervals: list[Interval], duration: int, recipe: Recipe, existing: set[int]) -> tuple[list[int], bool]:
    windows = [(max(0, i.startMs-recipe.refinement_radius_ms), min(duration, i.startMs+recipe.refinement_radius_ms))
               for i in intervals if i.startMs > 0]
    windows += [(i.startMs, i.endMs) for i in intervals if i.areaType == Area.UNKNOWN]
    # A set merges overlaps; prefer proximity to boundaries when budget is exhausted.
    times = set(t for start, end in windows for t in range(start, end, recipe.fine_step_ms)) - existing
    boundaries = [i.startMs for i in intervals] or [0]
    ordered = sorted(times, key=lambda t: (min(abs(t-b) for b in boundaries), t))
    remaining = max(0, recipe.max_frames-len(existing))
    return sorted(ordered[:remaining]), len(ordered) > remaining

