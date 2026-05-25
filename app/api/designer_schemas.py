from typing import Any

from pydantic import BaseModel, Field


class DesignRenderRequest(BaseModel):
    design: dict[str, Any] = Field(description="Importable/exportable design JSON.")
    data: dict[str, Any] = Field(default_factory=dict, description="Business data used by data bindings.")


class DesignValidationIssue(BaseModel):
    path: str = Field(description="JSON path that triggered the issue.")
    message: str = Field(description="Human-readable validation message.")


class DesignValidationResponse(BaseModel):
    valid: bool
    errors: list[DesignValidationIssue]
    warnings: list[DesignValidationIssue]
