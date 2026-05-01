"""Milvus vector store manager with lazy initialization."""

from typing import List
from uuid import uuid4

from langchain_core.documents import Document
from langchain_milvus import Milvus
from loguru import logger
from pymilvus import MilvusClient, connections

from app.config import config
from app.core.milvus_client import milvus_manager
from app.services.vector_embedding_service import vector_embedding_service

COLLECTION_NAME = "biz"


class VectorStoreManager:
    """Wrap Milvus vector-store operations and initialize only when needed."""

    def __init__(self) -> None:
        self.vector_store: Milvus | None = None
        self.collection_name = COLLECTION_NAME

    def _initialize_vector_store(self) -> Milvus:
        if self.vector_store is not None:
            return self.vector_store

        if not milvus_manager.health_check():
            milvus_manager.connect()

        uri = f"http://{config.milvus_host}:{config.milvus_port}"
        priming_client = MilvusClient(uri=uri)
        orm_alias = priming_client._using
        if not connections.has_connection(orm_alias):
            connections.connect(alias=orm_alias, uri=uri)

        connection_args = {
            "uri": uri,
        }

        self.vector_store = Milvus(
            embedding_function=vector_embedding_service,
            collection_name=self.collection_name,
            connection_args=connection_args,
            auto_id=False,
            drop_old=False,
            text_field="content",
            vector_field="vector",
            primary_field="id",
            metadata_field="metadata",
        )

        logger.info(
            f"VectorStore initialized: {config.milvus_host}:{config.milvus_port}, "
            f"collection={self.collection_name}"
        )
        return self.vector_store

    def add_documents(self, documents: List[Document]) -> List[str]:
        try:
            vector_store = self._initialize_vector_store()
            ids = [str(uuid4()) for _ in documents]
            result_ids = vector_store.add_documents(documents, ids=ids)
            logger.info(f"Added {len(documents)} documents to VectorStore")
            return result_ids
        except Exception as e:
            logger.error(f"Failed to add documents: {e}")
            raise

    def delete_by_source(self, file_path: str) -> int:
        try:
            if not milvus_manager.health_check():
                milvus_manager.connect()

            collection = milvus_manager.get_collection()
            expr = f'metadata["_source"] == "{file_path}"'
            result = collection.delete(expr)
            deleted_count = result.delete_count if hasattr(result, "delete_count") else 0
            logger.info(f"Deleted source data for {file_path}, count={deleted_count}")
            return deleted_count
        except Exception as e:
            logger.warning(f"Failed to delete previous source data for {file_path}: {e}")
            return 0

    def get_vector_store(self) -> Milvus:
        return self._initialize_vector_store()

    def similarity_search(self, query: str, k: int = 3) -> List[Document]:
        try:
            docs = self._initialize_vector_store().similarity_search(query, k=k)
            logger.debug(f"Similarity search completed, results={len(docs)}")
            return docs
        except Exception as e:
            logger.error(f"Similarity search failed: {e}")
            return []


vector_store_manager = VectorStoreManager()
