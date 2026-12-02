"""The only shape an instruction can take.

The Worker AI must produce exactly this, and nothing else. Every field is an
enum, a fixed-format ID or a bounded integer: there is deliberately no free-text
field, so an injected sentence has no field to ride through to the next stage.
"""
from __future__ import annotations

from enum import Enum
from typing import Annotated, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Action(str, Enum):
    PLEDGE = "PLEDGE"
    RELEASE = "RELEASE"
    TRANSFER = "TRANSFER"


class Purpose(str, Enum):
    LOAN_COLLATERAL = "LOAN_COLLATERAL"
    MARGIN_FINANCING = "MARGIN_FINANCING"
    OWN_ACCOUNT_TRANSFER = "OWN_ACCOUNT_TRANSFER"
    GIFT = "GIFT"
    INHERITANCE = "INHERITANCE"
    PLEDGE_RELEASE = "PLEDGE_RELEASE"


AccountId = Annotated[str, Field(pattern=r"^SA-\d{5}$")]
PartyId = Annotated[str, Field(pattern=r"^(BANK|BRK|FIN)-[A-Z0-9]{2,10}$")]
Symbol = Annotated[str, Field(pattern=r"^[A-Z]{2,8}$")]
Quantity = Annotated[int, Field(strict=True, gt=0, le=10_000_000)]


class Instruction(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    request_id: Annotated[str, Field(pattern=r"^REQ-[A-Z0-9]{4,16}$")]
    submitted_by: PartyId                       # the participant (usually a broker)
    action: Action
    purpose: Purpose
    account: AccountId                          # whose shares
    symbol: Symbol
    quantity: Quantity
    pledgee: Optional[PartyId] = None           # PLEDGE only
    to_account: Optional[AccountId] = None      # TRANSFER only
    pledge_id: Optional[Annotated[str, Field(pattern=r"^PLG-[0-9a-f]{8}$")]] = None  # RELEASE only

    @model_validator(mode="after")
    def _fields_match_action(self) -> "Instruction":
        need = {
            Action.PLEDGE: ("pledgee",),
            Action.TRANSFER: ("to_account",),
            Action.RELEASE: ("pledge_id",),
        }[self.action]
        forbidden = {"pledgee", "to_account", "pledge_id"} - set(need)
        for f in need:
            if getattr(self, f) is None:
                raise ValueError(f"{self.action.value} requires {f}")
        for f in forbidden:
            if getattr(self, f) is not None:
                raise ValueError(f"{self.action.value} must not set {f}")
        if self.action is Action.TRANSFER and self.to_account == self.account:
            raise ValueError("transfer to the same account")
        return self

    def as_dict(self) -> dict:
        return self.model_dump(mode="json")
