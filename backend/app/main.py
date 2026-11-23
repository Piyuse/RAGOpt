from typing import Literal

from fastapi import FastAPI
from pydantic import BaseModel

app = FastAPI(title="RAGOpt")


class HealthResponse(BaseModel):
    status: Literal["ok"]


@app.get("/api/health")
def get_health() -> HealthResponse:
    return HealthResponse(status="ok")
