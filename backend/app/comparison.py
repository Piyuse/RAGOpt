from typing import Literal

from pydantic import BaseModel, Field, model_validator

from app.retrieval import EmbeddingModel, PipelineConfig


class ComparisonRange(BaseModel):
    minimum: int = Field(ge=0, le=2000)
    maximum: int = Field(ge=0, le=2000)
    step: int = Field(ge=1, le=2000)

    @model_validator(mode="after")
    def validate_bounds(self) -> "ComparisonRange":
        if self.maximum < self.minimum:
            raise ValueError("The maximum must be at least the minimum.")
        return self

    def values(self) -> range:
        return range(self.minimum, self.maximum + 1, self.step)


class ControlledComparison(BaseModel):
    embedding_models: tuple[EmbeddingModel, EmbeddingModel]
    chunk_size: ComparisonRange
    chunk_overlap: ComparisonRange
    chunking: Literal["fixed", "paragraph"] = "fixed"
    retrieval: Literal["dense", "hybrid"] = "dense"
    reranker: Literal["none", "term_coverage", "cross_encoder"] = "none"
    candidate_pool_size: int | None = Field(default=None, ge=1, le=200)

    @model_validator(mode="after")
    def validate_grid(self) -> "ControlledComparison":
        if self.embedding_models[0] == self.embedding_models[1]:
            raise ValueError("Select two different embedding models.")
        if self.chunk_size.minimum < 100:
            raise ValueError("Chunk size must be at least 100 characters.")
        if self.chunk_overlap.values()[-1] >= self.chunk_size.minimum // 2:
            raise ValueError("Every tested overlap must be less than half the smallest chunk size.")
        return self

    @property
    def trial_count(self) -> int:
        return len(self.embedding_models) * len(self.chunk_size.values()) * len(self.chunk_overlap.values())

    def pipeline(self, number: int) -> PipelineConfig:
        sizes = self.chunk_size.values()
        overlaps = self.chunk_overlap.values()
        pair, model = divmod(number, len(self.embedding_models))
        size_index, overlap_index = divmod(pair, len(overlaps))
        return PipelineConfig(
            chunk_size=sizes[size_index], chunk_overlap=overlaps[overlap_index],
            embedding_model=self.embedding_models[model], chunking=self.chunking,
            retrieval=self.retrieval, reranker=self.reranker, candidate_pool_size=self.candidate_pool_size,
        )
