"""Validated HTTP search options, extending the shared MCP filter vocabulary."""

from pydantic import Field, model_validator
from ..mcp.contracts import SearchRestaurantsInput


class SearchFilters(SearchRestaurantsInput):
    min_price_paise: int | None = Field(default=None, ge=0)
    max_price_paise: int | None = Field(default=None, ge=0)
    is_open: bool | None = None

    @model_validator(mode="after")
    def validate_price_range(self) -> "SearchFilters":
        if (self.min_price_paise is not None and self.max_price_paise is not None
                and self.min_price_paise > self.max_price_paise):
            raise ValueError("min_price_paise cannot exceed max_price_paise")
        return self
