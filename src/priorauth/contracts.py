"""Data contracts for the FHIR resources the pipeline accepts.

Each model checks only the fields the warehouse depends on and ignores the rest, so a
sender can add elements without breaking the load.
"""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

EXT = "https://example.org/fhir/StructureDefinition"

ResourceId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9\-.]{1,64}$")]


class _Fhir(BaseModel):
    # hide_input_in_errors: a rejected row may hold PHI, and errors end up in logs.
    model_config = ConfigDict(extra="ignore", hide_input_in_errors=True)


class Meta(_Fhir):
    versionId: str = Field(pattern=r"^\d+$")  # noqa: N815 - FHIR name
    lastUpdated: AwareDatetime  # noqa: N815


class Reference(_Fhir):
    reference: str = Field(pattern=r"^[A-Z][A-Za-z]+/[A-Za-z0-9\-.]+$")


class Coding(_Fhir):
    code: str = Field(min_length=1)


class Concept(_Fhir):
    coding: list[Coding] = Field(min_length=1)


class Extension(_Fhir):
    url: str
    valueDateTime: AwareDatetime | None = None  # noqa: N815
    valueCode: str | None = None  # noqa: N815
    valueBoolean: bool | None = None  # noqa: N815
    valueCodeableConcept: Concept | None = None  # noqa: N815


class Resource(_Fhir):
    id: ResourceId
    meta: Meta


class Item(_Fhir):
    category: Concept
    productOrService: Concept  # noqa: N815


class Claim(Resource):
    resourceType: Literal["Claim"]  # noqa: N815
    status: Literal["active", "cancelled", "draft", "entered-in-error"]
    use: Literal["claim", "preauthorization", "predetermination"]
    patient: Reference
    created: AwareDatetime
    insurer: Reference
    priority: Concept
    item: list[Item] = Field(min_length=1)
    extension: list[Extension]

    @model_validator(mode="after")
    def _has_receipt_time(self) -> Claim:
        received = [e.valueDateTime for e in self.extension if e.url == f"{EXT}/received-at"]
        if not received or received[0] is None:
            raise ValueError("received-at extension is required: the decision clock starts there")
        if received[0] < self.created:
            raise ValueError("received before it was created")
        return self


class ClaimResponse(Resource):
    resourceType: Literal["ClaimResponse"]  # noqa: N815
    status: Literal["active", "cancelled", "draft", "entered-in-error"]
    patient: Reference
    created: AwareDatetime
    request: Reference
    extension: list[Extension] = Field(min_length=1)


class Task(Resource):
    resourceType: Literal["Task"]  # noqa: N815
    status: str
    code: Concept
    focus: Reference
    authoredOn: AwareDatetime  # noqa: N815
    lastModified: AwareDatetime | None = None  # noqa: N815
    businessStatus: Concept | None = None  # noqa: N815


class Patient(Resource):
    resourceType: Literal["Patient"]  # noqa: N815
    birthDate: str = Field(pattern=r"^\d{4}(-\d{2}(-\d{2})?)?$")  # noqa: N815


CONTRACTS: dict[str, type[Resource]] = {
    "Claim": Claim,
    "ClaimResponse": ClaimResponse,
    "Task": Task,
    "Patient": Patient,
}
