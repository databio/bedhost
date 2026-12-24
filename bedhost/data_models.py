from enum import Enum
from typing import Annotated

from fastapi import Path
from pydantic import BaseModel, Field, StringConstraints

from .const import MAX_CHROM_ENTRIES, MAX_CHROM_NAME_LENGTH

RemoteClassEnum = Enum(
    "RemoteClassEnum",
    {"http": "http"},
)


class BedList(BaseModel):
    md5sums: list


ex_chr = "chr1"

# API query path definitions
BedDigest = Path(
    ...,
    description="BED digest",
    pattern=r"^\w+$",
    max_length=32,
    min_length=32,
    # example=ex_bed_digest,
)

CROM_NUMBERS = Path(
    ...,
    description="Chromosome number",
    pattern=r"^\S+$",
    examples=[ex_chr],
)


class Type(BaseModel):
    group: str
    artifact: str
    version: str


class Organization(BaseModel):
    name: str
    url: str


class ComponentVersions(BaseModel):
    bedhost_version: str
    bbconf_version: str
    python_version: str
    geniml_version: str
    openapi_version: str


class EmbeddingModels(BaseModel):
    region2vec: str
    text2vec: str


class ServiceInfoResponse(BaseModel):
    id: str
    name: str
    type: Type
    description: str
    organization: Organization
    contactUrl: str
    documentationUrl: str
    updatedAt: str
    environment: str
    version: str
    component_versions: ComponentVersions
    embedding_models: EmbeddingModels
    feedback: bool = Field(
        False, description="Whether this server takes notes at POST /v1/feedback"
    )


class CreateBEDsetRequest(BaseModel):
    registry_path: str


ChromName = Annotated[
    str, StringConstraints(min_length=1, max_length=MAX_CHROM_NAME_LENGTH)
]
ChromLength = Annotated[int, Field(ge=0)]


class ChromLengthUploadModel(BaseModel):
    bed_file: dict[ChromName, ChromLength] = Field(
        ...,
        min_length=1,
        max_length=MAX_CHROM_ENTRIES,
        description=f"Map of chromosome name to length (1-{MAX_CHROM_ENTRIES} entries, lengths >= 0)",
    )


class BatchBedRequest(BaseModel):
    ids: list[str]


class CollectionStatsRequest(BaseModel):
    ids: list[str]


class UmapPlacement(BaseModel):
    """An uploaded file's place on the bedbase.org UMAP, with the cloud drawn around it."""

    x: float
    y: float
    matches: list[tuple[float, float]] | None = Field(
        None,
        description="Positions of the file's closest matches on the map, nearest "
        "first (up to 10). Null for method=umap.",
    )
    width: float | None = Field(
        None,
        description="Standard deviation, in map units, of the Gaussian drawn on "
        "each match. Null for method=umap.",
    )
