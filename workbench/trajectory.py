"""Rider trajectory extraction for Method B.

Method B needs rider observations for each defect. The workbench video pipeline
does not produce them yet. ``TrajectoryExtractor`` is the default extractor. It
returns no observations and sets ``last_reason`` to
``trajectory_extraction_not_implemented``, so Method B holds with that reason.
Callers can supply observations to ``evaluate_priority_v0`` instead.

The station search for Method A lives in ``workbench/priority_v0.py``.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Mapping
from typing import Any

from priority_grading_v0 import V0Observation

NOT_IMPLEMENTED_REASON = "trajectory_extraction_not_implemented"


class TrajectoryExtractorBase(ABC):
    """Source of V0 rider observations for one workbench scenario.

    Planned method, not implemented:
    1. YOLO fine-tune with SAHI slicing for detection.
    2. ByteTrack for tracking.
    3. ORB + RANSAC for camera stabilization.
    4. GSD conversion from pixels to metres (workbench/video/gsd.py).
    5. Kalman + RTS smoothing of the rider trajectory.
    6. A per-V0-field decision. A field is set to 'unknown' when the evidence is uncertain.

    Each returned observation carries its upstream baseline (``upstream_free`` and the
    upstream speeds), which the slowdown field needs. A future version must also map each
    observation to a distress_id. The current evaluate_priority_v0 cannot do that and
    raises NotImplementedError when an extractor returns rows.

    Each implementation sets ``last_reason`` on every call. It holds a reason code
    when the returned list is empty, and None when the list is not empty.
    """

    last_reason: str | None = None

    @abstractmethod
    def observations(
        self, job: Any, lane: Mapping, gsd: Mapping | None,
    ) -> list[V0Observation]:
        """Return the V0 rider observations for ``job``, ``lane`` and ``gsd``."""


class TrajectoryExtractor(TrajectoryExtractorBase):
    """Default extractor. It has no trajectory pipeline yet, so it returns no observations."""

    def observations(
        self, job: Any, lane: Mapping, gsd: Mapping | None,
    ) -> list[V0Observation]:
        self.last_reason = NOT_IMPLEMENTED_REASON
        return []
