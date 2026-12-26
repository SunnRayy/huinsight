"""Pydantic request models of the ``Performance`` endpoints."""

from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, Field, model_validator


class FlowReviewDecision(BaseModel):
    decision: Literal['external_in', 'external_out', 'internal', 'manual']
    amount_cny: Optional[float] = Field(default=None, allow_inf_nan=False)
    note: str = Field(default='', max_length=2000)

    @model_validator(mode='after')
    def validate_amount(self):
        action, amount = self.decision, self.amount_cny
        if action == 'manual' and (amount is None or amount == 0):
            raise ValueError('Manual flows require a nonzero CNY amount')
        if action == 'internal' and amount is not None:
            raise ValueError('Internal decisions have no amount')
        if action in {'external_in', 'external_out'} and amount is not None and amount <= 0:
            raise ValueError('External overrides use positive magnitudes')
        return self
