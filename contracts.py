"""P0 straight-road input contracts. No width or trajectory solver."""
from enum import StrEnum
from math import isfinite
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator, validate_call
from shapely import Polygon

Ref = Annotated[str, Field(pattern=r"^\S+$")]
Number = Annotated[float, Field(strict=True, allow_inf_nan=False)]
Nonnegative = Annotated[Number, Field(ge=0)]
Point = tuple[Number, Number]


class Source(StrEnum):
    MEASURED = "measured"
    MANUAL = "manual"
    INFERRED = "inferred"
    SYNTHETIC = "synthetic"
    SCENARIO = "scenario"
    UNKNOWN = "unknown"


class Grade(StrEnum):
    A = "A"
    B = "B"
    C = "C"


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")


class Scale(Contract):
    grade: Grade
    unit: Literal["m", "px", "unitless"]
    calibration_id: Ref | None = None
    basis: Annotated[str, Field(pattern=r"\S")] | None = None
    error_bound_m: Nonnegative | None = None
    independent_check_id: Ref | None = None

    @model_validator(mode="after")
    def check_scale(self) -> Self:
        if self.grade == Grade.C:
            if self.unit == "m" or self.error_bound_m is not None or self.independent_check_id:
                raise ValueError("C cannot declare metric precision or a passed check")
        else:
            if self.unit != "m" or not self.calibration_id or not self.basis:
                raise ValueError("metric scale needs metres, calibration and basis")
            if self.error_bound_m is None:
                raise ValueError("metric error bound required")
            if self.grade == Grade.A and not self.independent_check_id:
                raise ValueError("A needs a passed independent validation reference")
        return self


class SpatialRecord(Contract):
    schema_version: Literal["0.1"]
    road_id: Ref
    frame_id: Ref
    axes: Literal["s_forward_d_to_curb", "image_xy"]
    source: Source
    source_id: Ref
    source_sha256: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")] | None = None
    scale: Scale

    @model_validator(mode="after")
    def check_frame(self) -> Self:
        if self.scale.grade != Grade.C:
            if self.axes != "s_forward_d_to_curb" or self.source == Source.UNKNOWN:
                raise ValueError("metric input needs local s,d and known provenance")
            if self.source in (Source.SYNTHETIC, Source.SCENARIO) and self.scale.grade == Grade.A:
                raise ValueError("generated coordinates cannot claim measured A")
        return self


class Road(SpatialRecord):
    width: Annotated[Number, Field(gt=0)]
    length: Annotated[Number, Field(gt=0)]


class Distress(SpatialRecord):
    distress_id: Ref
    kind: Ref | None = None
    depth_m: Nonnegative | None = None
    depth_measurement_id: Ref | None = None
    contour: tuple[Point, ...] | None = None
    bbox_proxy: tuple[Number, Number, Number, Number] | None = None

    @model_validator(mode="after")
    def check_shape(self) -> Self:
        if (self.depth_m is None) != (self.depth_measurement_id is None):
            raise ValueError("depth needs a separate measurement reference")
        if self.depth_m is not None and self.scale.grade == Grade.C:
            raise ValueError("C records cannot carry metric depth")
        if (self.contour is None) == (self.bbox_proxy is None):
            raise ValueError("supply exactly one contour or bbox_proxy")
        if self.bbox_proxy is not None:
            x0, y0, x1, y1 = self.bbox_proxy
            if x0 >= x1 or y0 >= y1:
                raise ValueError("invalid box extents")
        if self.contour is not None:
            if len(set(self.contour)) < 3:
                raise ValueError("need at least three distinct vertices")
            polygon = Polygon(self.contour)
            if not polygon.is_valid or not isfinite(polygon.area) or polygon.area <= 0:
                raise ValueError("invalid polygon")
        return self


@validate_call
def require_metric(road: Road, distresses: tuple[Distress, ...], *,
                   scenario_id: Ref | None = None) -> None:
    """Reject incompatible inputs before any future metric operation."""
    seen = set()
    for item in distresses:
        if item.distress_id in seen:
            raise ValueError("duplicate distress_id")
        seen.add(item.distress_id)
        if item.road_id != road.road_id or item.frame_id != road.frame_id:
            raise ValueError("incompatible road or coordinate frame")
        if item.bbox_proxy is not None and scenario_id is None:
            raise ValueError("box proxy only allowed in a named scenario")
    for record in (road, *distresses):
        if record.scale.grade == Grade.C:
            raise ValueError("C is nonmetric")
        if scenario_id is None and (record.scale.grade == Grade.B
                                    or record.source == Source.INFERRED):
            raise ValueError("estimates require a named scenario")
