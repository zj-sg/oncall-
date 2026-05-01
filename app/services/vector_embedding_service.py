"""Embedding service built on top of DashScope's OpenAI-compatible API."""

from typing import List

from langchain_core.embeddings import Embeddings
from loguru import logger
from openai import OpenAI

from app.config import config


class DashScopeEmbeddings(Embeddings):
    """DashScope text embeddings implementing LangChain's Embeddings interface."""

    def __init__(
        self,
        api_key: str,
        model: str = "text-embedding-v3",
        dimensions: int = 1024,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.dimensions = dimensions
        self.client: OpenAI | None = None

        if api_key and api_key != "your-api-key-here":
            masked_key = self._mask_api_key(api_key)
            logger.info(
                "DashScope Embeddings initialized: "
                f"model={model}, dimensions={dimensions}, api_key={masked_key}"
            )
        else:
            logger.warning(
                "DASHSCOPE_API_KEY is not configured yet. "
                "The embeddings client will be initialized lazily on first use."
            )

    @staticmethod
    def _mask_api_key(api_key: str) -> str:
        if len(api_key) > 8:
            return f"{api_key[:8]}...{api_key[-4:]}"
        return "***"

    def _get_client(self) -> OpenAI:
        if not self.api_key or self.api_key == "your-api-key-here":
            raise ValueError("Please configure DASHSCOPE_API_KEY before using embeddings.")

        if self.client is None:
            self.client = OpenAI(
                api_key=self.api_key,
                base_url=config.dashscope_api_base,
            )

        return self.client

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        if not texts:
            return []

        try:
            logger.info(f"Embedding {len(texts)} documents")
            response = self._get_client().embeddings.create(
                model=self.model,
                input=texts,
                dimensions=self.dimensions,
                encoding_format="float",
            )
            embeddings = [item.embedding for item in response.data]
            logger.debug(f"Document embedding complete, dimension={len(embeddings[0])}")
            return embeddings
        except Exception as e:
            logger.error(f"Document embedding failed: {e}")
            raise RuntimeError(f"Document embedding failed: {e}") from e

    def embed_query(self, text: str) -> List[float]:
        if not text or not text.strip():
            raise ValueError("Query text cannot be empty.")

        try:
            logger.debug(f"Embedding query text of length {len(text)}")
            response = self._get_client().embeddings.create(
                model=self.model,
                input=text,
                dimensions=self.dimensions,
                encoding_format="float",
            )
            embedding = response.data[0].embedding
            logger.debug(f"Query embedding complete, dimension={len(embedding)}")
            return embedding
        except Exception as e:
            logger.error(f"Query embedding failed: {e}")
            raise RuntimeError(f"Query embedding failed: {e}") from e


vector_embedding_service = DashScopeEmbeddings(
    api_key=config.dashscope_api_key,
    model=config.dashscope_embedding_model,
    dimensions=1024,
)
