"""Help articles."""

from pydantic import Field

from connectors_gpucloud.models.base import GpuCloudModel


class KnowledgeSearchRequest(GpuCloudModel):
    query: str = Field(
        title="What to look for",
        description="Keywords or a short question, e.g. 'Xid 79' or 'GPU temperature high'.",
        min_length=2,
        max_length=300,
    )
    limit: int = Field(
        default=3, ge=1, le=10, title="Most articles", description="How many articles to return."
    )


class KnowledgeArticle(GpuCloudModel):
    article_id: str
    title: str
    body: str
    url: str
