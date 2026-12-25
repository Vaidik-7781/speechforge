"""
Stage 6 — Compare each speaker with the voices people registered.

Thresholds come from real clips (read, interview and phone speech): across 550 pairs of different
people the highest similarity was 0.47, and 39 of 45 same-person pairs were above 0.50. That is a small
set, so between 0.40 and 0.50 the result is only a suggestion that a person has to confirm. This is similarity, never proof of identity.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.optimize import linear_sum_assignment

MATCH = 0.50
POSSIBLE = 0.40
MARGIN = 0.08


@dataclass
class Match:
    state: str                    # matched | possible | unknown
    profile_id: str | None = None
    name: str | None = None
    score: float | None = None


def profile_scores(voice: np.ndarray, samples: list[np.ndarray]) -> float:
    """Score against the average of the samples, or the best single one if that is higher."""
    mean = np.mean(samples, axis=0)
    mean /= np.linalg.norm(mean) + 1e-9
    return float(max(voice @ mean, max(voice @ s for s in samples) - 0.02))


def identify(centroids: np.ndarray, profiles: list[tuple[str, str, list[np.ndarray]]]) -> list[Match]:
    """One person cannot be two speakers, so speakers and profiles are paired one to one."""
    if not len(centroids):
        return []
    profiles = [p for p in profiles if p[2]]
    if not profiles:
        return [Match("unknown") for _ in centroids]
    S = np.array([[profile_scores(c, s) for _, _, s in profiles] for c in centroids])
    out = [Match("unknown") for _ in centroids]
    for i, j in zip(*linear_sum_assignment(-S)):
        score = float(S[i, j])
        rivals = np.delete(S[i], j)
        clear = not len(rivals) or score - rivals.max() >= MARGIN
        pid, name, _ = profiles[j]
        if score >= MATCH and clear:
            out[i] = Match("matched", pid, name, round(score, 3))
        elif score >= POSSIBLE:
            out[i] = Match("possible", pid, name, round(score, 3))
    return out
