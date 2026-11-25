from functools import lru_cache
from uuid import UUID

from fastembed import TextEmbedding
from pydantic import BaseModel
from qdrant_client import QdrantClient, models

from app.documents import TextDocument

CHUNK_SIZE = 500
CHUNK_OVERLAP = 75
COLLECTION = "passages"


class Passage(BaseModel):
    document_id: UUID
    filename: str
    text: str
    start: int
    end: int


class SearchHit(Passage):
    score: float


def split_into_passages(document: TextDocument) -> list[Passage]:
    passages: list[Passage] = []
    step = CHUNK_SIZE - CHUNK_OVERLAP

    for start in range(0, len(document.text), step):
        end = min(start + CHUNK_SIZE, len(document.text))
        text = document.text[start:end]

        if text.strip():
            passages.append(
                Passage(
                    document_id=document.id,
                    filename=document.filename,
                    text=text,
                    start=start,
                    end=end,
                )
            )

        if end == len(document.text):
            break

    return passages


@lru_cache(maxsize=1)
def get_embedding_model() -> TextEmbedding:
    return TextEmbedding(model_name="BAAI/bge-small-en-v1.5")


def retrieve_passages(
    document: TextDocument, question: str, top_k: int
) -> list[SearchHit]:
    return retrieve_corpus_passages([document], question, top_k)


def retrieve_corpus_passages(
    documents: list[TextDocument], question: str, top_k: int
) -> list[SearchHit]:
    passages = [
        passage
        for document in documents
        for passage in split_into_passages(document)
    ]
    if not passages:
        return []

    model = get_embedding_model()
    vectors = list(model.passage_embed(passage.text for passage in passages))
    query_vector = next(iter(model.query_embed(question))).tolist()

    client = QdrantClient(":memory:")
    try:
        client.create_collection(
            collection_name=COLLECTION,
            vectors_config=models.VectorParams(
                size=len(query_vector), distance=models.Distance.COSINE
            ),
        )
        client.upsert(
            collection_name=COLLECTION,
            points=[
                models.PointStruct(
                    id=index,
                    vector=vector.tolist(),
                    payload=passage.model_dump(mode="json"),
                )
                for index, (passage, vector) in enumerate(
                    zip(passages, vectors, strict=True)
                )
            ],
        )
        matches = client.query_points(
            collection_name=COLLECTION,
            query=query_vector,
            limit=top_k,
            with_payload=True,
        ).points
        return [
            SearchHit.model_validate({**(match.payload or {}), "score": match.score})
            for match in matches
        ]
    finally:
        client.close()
