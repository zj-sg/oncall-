"""Configuration management for the application."""

from typing import Any, Dict

from pydantic import AliasChoices, Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application configuration
    app_name: str = Field(
        default="java-ai-langchain4j",
        validation_alias=AliasChoices("APP_NAME", "SPRING_APPLICATION_NAME"),
    )
    app_version: str = "1.0.0"
    debug: bool = Field(
        default=False,
        validation_alias=AliasChoices("APP_DEBUG"),
    )
    host: str = "0.0.0.0"
    port: int = Field(
        default=8080,
        validation_alias=AliasChoices("PORT", "SERVER_PORT"),
    )

    # DashScope configuration
    dashscope_api_key: str = Field(
        default="",
        validation_alias=AliasChoices("DASHSCOPE_API_KEY"),
    )
    dashscope_api_base: str = Field(
        default="https://dashscope.aliyuncs.com/compatible-mode/v1",
        validation_alias=AliasChoices("DASHSCOPE_API_BASE"),
    )
    dashscope_model: str = Field(
        default="qwen-max",
        validation_alias=AliasChoices("DASHSCOPE_MODEL", "DASHSCOPE_CHAT_MODEL"),
    )
    dashscope_streaming_model: str = Field(
        default="qwen-plus",
        validation_alias=AliasChoices(
            "DASHSCOPE_STREAMING_CHAT_MODEL",
            "DASHSCOPE_CHAT_MODEL",
            "DASHSCOPE_MODEL",
        ),
    )
    dashscope_embedding_model: str = Field(
        default="text-embedding-v3",
        validation_alias=AliasChoices("DASHSCOPE_EMBEDDING_MODEL"),
    )

    # Milvus configuration
    milvus_host: str = "localhost"
    milvus_port: int = 19530
    milvus_timeout: int = 10000

    # RAG configuration
    rag_top_k: int = 3
    rag_model: str = Field(
        default="qwen-max",
        validation_alias=AliasChoices("RAG_MODEL", "DASHSCOPE_CHAT_MODEL", "DASHSCOPE_MODEL"),
    )
    chunk_max_size: int = 800
    chunk_overlap: int = 100

    # Compatibility fields copied from the user's Spring project.
    # The current Python project does not consume Mongo/MySQL directly yet,
    # but keeping them here avoids maintaining two separate env files.
    knowledge_ingestion_enabled: bool = Field(
        default=False,
        validation_alias=AliasChoices("KNOWLEDGE_INGESTION_ENABLED"),
    )
    knowledge_dir: str = Field(
        default="./data/knowledge",
        validation_alias=AliasChoices("KNOWLEDGE_DIR"),
    )
    mongodb_uri: str = Field(
        default="mongodb://localhost:27017/chat_memory_db",
        validation_alias=AliasChoices("MONGODB_URI"),
    )
    db_url: str = Field(
        default=(
            "jdbc:mysql://localhost:3306/guiguxiaozhi"
            "?useUnicode=true&characterEncoding=UTF-8"
            "&serverTimezone=Asia/Shanghai&useSSL=false"
        ),
        validation_alias=AliasChoices("DB_URL"),
    )
    db_username: str = Field(
        default="root",
        validation_alias=AliasChoices("DB_USERNAME"),
    )
    db_password: str = Field(
        default="123456",
        validation_alias=AliasChoices("DB_PASSWORD"),
    )

    # MCP service configuration
    mcp_cls_transport: str = "streamable-http"
    mcp_cls_url: str = "http://localhost:8003/mcp"
    mcp_monitor_transport: str = "streamable-http"
    mcp_monitor_url: str = "http://localhost:8004/mcp"
    log_enqueue: bool = Field(
        default=False,
        validation_alias=AliasChoices("LOG_ENQUEUE"),
    )

    @field_validator("debug", "knowledge_ingestion_enabled", mode="before")
    @classmethod
    def parse_bool_flags(cls, value: Any) -> Any:
        """Accept common string-style env values such as release/prod/dev."""
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"1", "true", "yes", "on", "debug", "dev", "development"}:
                return True
            if normalized in {"0", "false", "no", "off", "release", "prod", "production"}:
                return False
        return value

    @property
    def mcp_servers(self) -> Dict[str, Dict[str, Any]]:
        """Return the MCP server configuration in the existing structure."""
        return {
            "cls": {
                "transport": self.mcp_cls_transport,
                "url": self.mcp_cls_url,
            },
            "monitor": {
                "transport": self.mcp_monitor_transport,
                "url": self.mcp_monitor_url,
            },
        }


config = Settings()
