import logging
import os
import re
from dataclasses import dataclass
from functools import lru_cache
from itertools import batched, chain
from time import perf_counter
from typing import Literal
from uuid import UUID, uuid4

from fastembed import TextEmbedding
from fastembed.rerank.cross_encoder import TextCrossEncoder
from pydantic import BaseModel, Field, model_validator
from qdrant_client import QdrantClient, models
from rank_bm25 import BM25Plus

from app.documents import TextDocument

EmbeddingModel = Literal["BAAI/bge-small-en-v1.5", "sentence-transformers/all-MiniLM-L6-v2"]
CrossEncoderModel = Literal["Xenova/ms-marco-MiniLM-L-6-v2"]
COMPARISON_CANDIDATE_POOL_SIZE = 60


def benchmark_search_depth(top_k: int) -> int:
    return max(20, top_k * 3)


class PipelineConfig(BaseModel):
    chunking: Literal["fixed", "paragraph"] = "fixed"
    chunk_size: int = Field(default=500, ge=100, le=2000)
    chunk_overlap: int = Field(default=75, ge=0)
    embedding_model: EmbeddingModel = "BAAI/bge-small-en-v1.5"
    retrieval: Literal["dense", "bm25", "hybrid"] = "dense"
    reranker: Literal["none", "term_coverage", "cross_encoder"] = "none"
    cross_encoder_model: CrossEncoderModel = "Xenova/ms-marco-MiniLM-L-6-v2"
    candidate_pool_size: int | None = Field(default=None, ge=1, le=200)

    @model_validator(mode="after")
    def validate_overlap(self) -> "PipelineConfig":
        if self.chunk_overlap >= self.chunk_size // 2:
            raise ValueError("Chunk overlap must be less than half of chunk size.")
        return self


BASELINE_CONFIG = PipelineConfig()
TOKEN_PATTERN = re.compile(r"\w+")
logger = logging.getLogger(__name__)


class Passage(BaseModel):
    document_id: UUID
    filename: str
    text: str
    start: int
    end: int


class SearchHit(Passage):
    score: float


@dataclass(frozen=True)
class RetrievalRun:
    passages: list[Passage]
    hits: list[list[SearchHit]]
    query_ms: list[float]
    indexing_ms: float


def split_into_passages(
    document: TextDocument, config: PipelineConfig = BASELINE_CONFIG
) -> list[Passage]:
    passages: list[Passage] = []
    start = 0
    while start < len(document.text):
        end = min(start + config.chunk_size, len(document.text))
        if config.chunking == "paragraph" and end < len(document.text):
            boundary = document.text.rfind("\n\n", start + config.chunk_size // 2, end)
            if boundary != -1:
                end = boundary + 2

        excerpt = document.text[start:end]
        if excerpt.strip():
            passages.append(
                Passage(document_id=document.id, filename=document.filename,
                        text=excerpt, start=start, end=end)
            )

        if end == len(document.text):
            break
        start = end - config.chunk_overlap
    return passages


@lru_cache(maxsize=2)
def get_embedding_model(model_name: EmbeddingModel = "BAAI/bge-small-en-v1.5") -> TextEmbedding:
    return TextEmbedding(model_name=model_name)


@lru_cache(maxsize=1)
def get_cross_encoder(model_name: CrossEncoderModel) -> TextCrossEncoder:
    return TextCrossEncoder(model_name=model_name, providers=["CPUExecutionProvider"])


def tokens(text: str) -> list[str]:
    return TOKEN_PATTERN.findall(text.casefold())


def dense_index(
    client: QdrantClient, collection: str, model: TextEmbedding, passages: list[Passage]
) -> None:
    vectors = iter(model.passage_embed(passage.text for passage in passages))
    first = next(vectors)
    client.create_collection(
        collection_name=collection,
        vectors_config=models.VectorParams(size=len(first), distance=models.Distance.COSINE),
    )
    indexed_vectors = enumerate(chain([first], vectors))
    for batch in batched(indexed_vectors, 128):
        client.upsert(collection_name=collection, points=[
            models.PointStruct(id=index, vector=vector.tolist()) for index, vector in batch
        ])


def query_index(
    client: QdrantClient, collection: str, query_vector: list[float], top_k: int
) -> list[tuple[int, float]]:
    return [
        (int(point.id), point.score)
        for point in client.query_points(collection_name=collection, query=query_vector, limit=top_k).points
    ]


def rank_candidates(
    dense: list[tuple[int, float]], lexical: list[tuple[int, float]], mode: str
) -> list[tuple[int, float]]:
    if mode != "hybrid":
        return dense if mode == "dense" else lexical
    fused: dict[int, float] = {}
    for ranking in (dense, lexical):
        for rank, (index, _) in enumerate(ranking, start=1):
            fused[index] = fused.get(index, 0) + 1 / (60 + rank)
    return sorted(fused.items(), key=lambda item: (-item[1], item[0]))


def run_retrieval(
    documents: list[TextDocument],
    questions: list[str],
    top_k: int,
    config: PipelineConfig = BASELINE_CONFIG,
) -> RetrievalRun:
    model = get_embedding_model(config.embedding_model) if documents and questions and config.retrieval != "bm25" else None
    cross_encoder = (
        get_cross_encoder(config.cross_encoder_model)
        if documents and questions and config.reranker == "cross_encoder" else None
    )
    started = perf_counter()
    passages = [passage for document in documents for passage in split_into_passages(document, config)]
    if not passages or not questions:
        return RetrievalRun(passages, [[] for _ in questions], [0.0] * len(questions), 0.0)

    uses_lexical = config.retrieval in ("bm25", "hybrid")
    term_lists = [tokens(passage.text) for passage in passages] if uses_lexical or config.reranker == "term_coverage" else []
    lexical_index = BM25Plus(term_lists) if uses_lexical and any(term_lists) else None
    term_sets = [set(terms) for terms in term_lists]
    remote_url = os.getenv("RAGOPT_QDRANT_URL")
    client = (QdrantClient(url=remote_url, timeout=15) if remote_url else QdrantClient(":memory:")) if model else None
    collection = f"ragopt_{uuid4().hex}"
    collection_created = False
    try:
        if client is not None and model is not None:
            try:
                dense_index(client, collection, model, passages)
            finally:
                collection_created = True

        indexing_ms = (perf_counter() - started) * 1000
        pool_size = config.candidate_pool_size
        if cross_encoder is not None and pool_size is None:
            pool_size = COMPARISON_CANDIDATE_POOL_SIZE
        legacy_depth = top_k * 3 if config.reranker == "term_coverage" else top_k
        depth = min(len(passages), pool_size if pool_size is not None else legacy_depth)
        ranked_lists: list[list[SearchHit]] = []
        latencies: list[float] = []

        for question in questions:
            query_started = perf_counter()
            question_tokens = tokens(question)
            query_terms = set(question_tokens)
            dense = (
                query_index(client, collection, next(iter(model.query_embed(question))).tolist(), depth)
                if client is not None and model is not None else []
            )
            lexical = []
            if lexical_index is not None:
                scores = lexical_index.get_scores(question_tokens)
                lexical = sorted(
                    ((i, float(score)) for i, score in enumerate(scores) if query_terms & term_sets[i]),
                    key=lambda item: (-item[1], item[0]),
                )[:depth]
            candidates = rank_candidates(dense, lexical, config.retrieval)
            if pool_size is not None:
                candidates = candidates[:pool_size]
            if config.reranker == "term_coverage":
                candidates.sort(key=lambda item: -len(query_terms & term_sets[item[0]]))
            elif cross_encoder is not None and candidates:
                scores = cross_encoder.rerank(
                    question, (passages[index].text for index, _ in candidates)
                )
                candidates = sorted(
                    ((index, float(score)) for (index, _), score in zip(candidates, scores, strict=True)),
                    key=lambda item: -item[1],
                )
            ranked_lists.append([
                SearchHit(**passages[index].model_dump(), score=score)
                for index, score in candidates[:top_k]
            ])
            latencies.append((perf_counter() - query_started) * 1000)
        return RetrievalRun(passages, ranked_lists, latencies, indexing_ms)
    finally:
        if client is not None:
            try:
                if remote_url and collection_created and client.collection_exists(collection):
                    client.delete_collection(collection)
            except Exception:
                logger.exception("Could not remove temporary Qdrant collection %s", collection)
            finally:
                client.close()


def retrieve_corpus_queries(
    documents: list[TextDocument], questions: list[str], top_k: int
) -> list[list[SearchHit]]:
    return run_retrieval(documents, questions, top_k).hits


def retrieve_corpus_passages(
    documents: list[TextDocument], question: str, top_k: int
) -> list[SearchHit]:
    return retrieve_corpus_queries(documents, [question], top_k)[0]


def retrieve_passages(
    document: TextDocument, question: str, top_k: int
) -> list[SearchHit]:
    return retrieve_corpus_passages([document], question, top_k)
