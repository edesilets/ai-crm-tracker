from decimal import Decimal
from typing import Annotated, ClassVar

from pydantic import BaseModel, ConfigDict, Field, model_validator

Money = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2)]
Quantity = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]
Depth = Annotated[Decimal, Field(ge=0, max_digits=5, decimal_places=2)]
Str100 = Annotated[str, Field(min_length=1, max_length=100)]
Str200 = Annotated[str, Field(min_length=1, max_length=200)]
OptStr20 = Annotated[str | None, Field(default=None, max_length=20)]
OptStr100 = Annotated[str | None, Field(default=None, max_length=100)]
OptStr200 = Annotated[str | None, Field(default=None, max_length=200)]
OptStr255 = Annotated[str | None, Field(default=None, max_length=255)]


class ORMModel(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class PatchModel(BaseModel):
    """Partial update. Fields listed in NOT_NULL may be omitted but not set to null."""

    NOT_NULL: ClassVar[tuple[str, ...]] = ()

    @model_validator(mode="after")
    def _reject_nulls(self):
        bad = [
            f
            for f in self.NOT_NULL
            if f in self.model_fields_set and getattr(self, f) is None
        ]
        if bad:
            raise ValueError(f"these fields cannot be null: {', '.join(bad)}")
        return self


# ---------- snowfall tiers ----------


class TierIn(BaseModel):
    min_depth_in: Depth
    max_depth_in: Depth | None = Field(
        default=None, description="Empty = no upper limit"
    )
    rate: Money

    @model_validator(mode="after")
    def _max_above_min(self):
        if self.max_depth_in is not None and self.max_depth_in <= self.min_depth_in:
            raise ValueError("max_depth_in must be greater than min_depth_in")
        return self


class TierOut(ORMModel):
    id: int
    min_depth_in: Decimal
    max_depth_in: Decimal | None
    rate: Decimal


def check_tiers(tiers: list[TierIn]) -> None:
    """Tiers must not overlap. A tier covers min <= depth < max."""
    ordered = sorted(tiers, key=lambda t: t.min_depth_in)
    for prev, nxt in zip(ordered, ordered[1:], strict=False):
        if prev.max_depth_in is None or prev.max_depth_in > nxt.min_depth_in:
            raise ValueError(
                f"snowfall tiers overlap: {prev.min_depth_in}-"
                f"{prev.max_depth_in or 'up'} and {nxt.min_depth_in}-"
                f"{nxt.max_depth_in or 'up'}"
            )


class PricedLineIn(BaseModel):
    """A service line priced either at a fixed rate or by snowfall tiers."""

    service_id: int
    tiers: list[TierIn] = []
    activation_depth_in: Depth | None = Field(
        default=None,
        description="No charge below this snowfall (overrides the agreement's).",
    )

    def _check_rate_or_tiers(self, rate: Decimal | None) -> None:
        if (rate is None) == (not self.tiers):
            raise ValueError("give either a fixed rate/unit_price or snowfall tiers")
        check_tiers(self.tiers)
