"""RAG agent service backed by LangGraph and ChatQwen."""

from typing import Annotated, Any, AsyncGenerator, Dict, Sequence

from langchain.agents import create_agent
from langchain_core.messages import (
    BaseMessage,
    HumanMessage,
    RemoveMessage,
    SystemMessage,
)
from langchain_qwq import ChatQwen
from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph.message import REMOVE_ALL_MESSAGES, add_messages
from loguru import logger
from typing_extensions import TypedDict

from app.agent.mcp_client import get_mcp_client_with_retry
from app.config import config
from app.tools import get_current_time, retrieve_knowledge


class AgentState(TypedDict):
    """Minimal agent state schema for history trimming helpers."""

    messages: Annotated[Sequence[BaseMessage], add_messages]


def trim_messages_middleware(state: AgentState) -> dict[str, Any] | None:
    """Trim long histories while preserving the system prompt."""

    messages = state["messages"]
    if len(messages) <= 7:
        return None

    first_msg = messages[0]
    recent_messages = messages[-6:] if len(messages) % 2 == 0 else messages[-7:]
    new_messages = [first_msg] + list(recent_messages)

    logger.debug("Trim message history: {} -> {}", len(messages), len(new_messages))
    return {
        "messages": [
            RemoveMessage(id=REMOVE_ALL_MESSAGES),
            *new_messages,
        ]
    }


class RagAgentService:
    """RAG agent service with MCP tools and streaming support."""

    def __init__(self, streaming: bool = True):
        self.model_name = config.rag_model
        self.streaming = streaming
        self.system_prompt = self._build_system_prompt()

        self.model = ChatQwen(
            model=self.model_name,
            api_key=config.dashscope_api_key,
            api_base=config.dashscope_api_base,
            temperature=0.7,
            streaming=streaming,
        )

        self.tools = [retrieve_knowledge, get_current_time]
        self.mcp_tools: list = []
        self.checkpointer = MemorySaver()
        self.agent = None
        self._agent_initialized = False

        logger.info(
            "RAG Agent service initialized, model={}, streaming={}",
            self.model_name,
            streaming,
        )

    @staticmethod
    def _get_text_from_block(block: dict[str, Any]) -> str:
        """Extract text from a streamed content block."""

        for key in ("text", "content", "reasoning_content", "reasoning"):
            value = block.get(key)
            if isinstance(value, str) and value:
                return value
        return ""

    def _extract_stream_events(self, token: Any, node_name: str) -> list[Dict[str, Any]]:
        """Normalize model chunks for the frontend SSE stream."""

        events: list[Dict[str, Any]] = []

        additional_kwargs = getattr(token, "additional_kwargs", {}) or {}
        reasoning_text = additional_kwargs.get("reasoning_content") or additional_kwargs.get(
            "reasoning"
        )
        if isinstance(reasoning_text, str) and reasoning_text:
            events.append(
                {
                    "type": "reasoning",
                    "data": reasoning_text,
                    "node": node_name,
                }
            )

        content_blocks = getattr(token, "content_blocks", None)
        saw_content_block = False
        if isinstance(content_blocks, list):
            for block in content_blocks:
                if not isinstance(block, dict):
                    continue

                block_type = block.get("type")
                block_text = self._get_text_from_block(block)
                if not block_text:
                    continue

                if block_type in {"reasoning", "thinking"}:
                    events.append(
                        {
                            "type": "reasoning",
                            "data": block_text,
                            "node": node_name,
                        }
                    )
                elif block_type in {"text", "output_text"}:
                    saw_content_block = True
                    events.append(
                        {
                            "type": "content",
                            "data": block_text,
                            "node": node_name,
                        }
                    )

        content = getattr(token, "content", "")
        if isinstance(content, str) and content and not saw_content_block:
            events.append(
                {
                    "type": "content",
                    "data": content,
                    "node": node_name,
                }
            )

        return events

    async def _initialize_agent(self) -> None:
        """Initialize the agent lazily after MCP tools are ready."""

        if self._agent_initialized:
            return

        mcp_client = await get_mcp_client_with_retry()
        mcp_tools = await mcp_client.get_tools()
        logger.info("Loaded {} MCP tools", len(mcp_tools))

        self.mcp_tools = mcp_tools
        all_tools = self.tools + self.mcp_tools
        self.agent = create_agent(
            self.model,
            tools=all_tools,
            checkpointer=self.checkpointer,
        )
        self._agent_initialized = True

        if all_tools:
            tool_names = [tool.name if hasattr(tool, "name") else str(tool) for tool in all_tools]
            logger.info("Available tools: {}", ", ".join(tool_names))

    def _build_system_prompt(self) -> str:
        """Build the reusable system prompt."""

        return (
            "你是一个专业的 AI 助手，能够使用多种工具帮助用户解决问题。\n"
            "工作原则：\n"
            "1. 理解用户需求，选择合适的工具来完成任务。\n"
            "2. 当需要获取实时信息或专业知识时，主动使用相关工具。\n"
            "3. 基于工具返回的结果提供准确、专业的回答。\n"
            "4. 如果工具无法提供足够信息，请诚实告知用户。\n"
            "回答要求：\n"
            "- 保持友好、专业的语气。\n"
            "- 回答简洁明了，重点突出。\n"
            "- 基于事实，不编造信息。\n"
            "- 如有不确定的地方，明确说明。"
        )

    @staticmethod
    def _should_reset_session_on_error(error: Exception) -> bool:
        """Return True when the session state is likely corrupted."""

        error_text = str(error)
        markers = (
            "tool_call_id",
            '"tool_calls"',
            "StructuredTool does not support sync invocation",
        )
        return any(marker in error_text for marker in markers)

    async def query(self, question: str, session_id: str) -> str:
        """Handle a non-streaming question."""

        try:
            await self._initialize_agent()
            logger.info("[{}] RAG Agent received query: {}", session_id, question)

            agent_input = {
                "messages": [
                    SystemMessage(content=self.system_prompt),
                    HumanMessage(content=question),
                ]
            }
            config_dict = {
                "configurable": {
                    "thread_id": session_id,
                },
                "durability": "exit",
            }

            result = await self.agent.ainvoke(agent_input, config_dict)
            messages_result = result.get("messages", [])
            if not messages_result:
                logger.warning("[{}] Agent returned empty result", session_id)
                return ""

            last_message = messages_result[-1]
            answer = last_message.content if hasattr(last_message, "content") else str(last_message)

            if hasattr(last_message, "tool_calls") and last_message.tool_calls:
                tool_names = [tc.get("name", "unknown") for tc in last_message.tool_calls]
                logger.info("[{}] Agent tool calls: {}", session_id, tool_names)

            logger.info("[{}] RAG Agent query complete", session_id)
            return answer

        except Exception as exc:
            if self._should_reset_session_on_error(exc):
                logger.warning("[{}] Reset corrupted session history", session_id)
                self.clear_session(session_id)
            logger.error("[{}] RAG Agent query failed: {}", session_id, exc)
            raise

    async def query_stream(
        self,
        question: str,
        session_id: str,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """Handle a streaming question."""

        try:
            await self._initialize_agent()
            logger.info("[{}] RAG Agent received streaming query: {}", session_id, question)

            agent_input = {
                "messages": [
                    SystemMessage(content=self.system_prompt),
                    HumanMessage(content=question),
                ]
            }
            config_dict = {
                "configurable": {
                    "thread_id": session_id,
                },
                "durability": "exit",
            }

            async for token, metadata in self.agent.astream(
                input=agent_input,
                config=config_dict,
                stream_mode="messages",
            ):
                node_name = (
                    metadata.get("langgraph_node", "unknown")
                    if isinstance(metadata, dict)
                    else "unknown"
                )
                message_type = type(token).__name__
                if message_type in ("AIMessage", "AIMessageChunk"):
                    for event in self._extract_stream_events(token, node_name):
                        yield event

            logger.info("[{}] RAG Agent streaming query complete", session_id)
            yield {"type": "complete"}

        except Exception as exc:
            if self._should_reset_session_on_error(exc):
                logger.warning("[{}] Reset corrupted streaming session history", session_id)
                self.clear_session(session_id)
            logger.error("[{}] RAG Agent streaming query failed: {}", session_id, exc)
            yield {
                "type": "error",
                "data": str(exc),
            }
            raise

    def get_session_history(self, session_id: str) -> list:
        """Return session history from the checkpointer."""

        try:
            config_dict = {"configurable": {"thread_id": session_id}}
            checkpoint_tuple = self.checkpointer.get(config_dict)
            if not checkpoint_tuple:
                logger.info("Get session history {}: 0 messages", session_id)
                return []

            if hasattr(checkpoint_tuple, "checkpoint"):
                checkpoint_data = checkpoint_tuple.checkpoint  # type: ignore[attr-defined]
            else:
                checkpoint_data = checkpoint_tuple[0] if checkpoint_tuple else {}

            messages = checkpoint_data.get("channel_values", {}).get("messages", [])

            history = []
            for msg in messages:
                if isinstance(msg, SystemMessage):
                    continue

                role = "user" if isinstance(msg, HumanMessage) else "assistant"
                content = msg.content if hasattr(msg, "content") else str(msg)
                timestamp = getattr(msg, "timestamp", None)

                if timestamp:
                    history.append(
                        {
                            "role": role,
                            "content": content,
                            "timestamp": timestamp,
                        }
                    )
                else:
                    from datetime import datetime

                    history.append(
                        {
                            "role": role,
                            "content": content,
                            "timestamp": datetime.now().isoformat(),
                        }
                    )

            logger.info("Get session history {}: {} messages", session_id, len(history))
            return history

        except Exception as exc:
            logger.error("Get session history failed: {}, error: {}", session_id, exc)
            return []

    def clear_session(self, session_id: str) -> bool:
        """Delete all checkpoints for the given session."""

        try:
            self.checkpointer.delete_thread(session_id)
            logger.info("Cleared session history: {}", session_id)
            return True
        except Exception as exc:
            logger.error("Clear session history failed: {}, error: {}", session_id, exc)
            return False

    async def cleanup(self) -> None:
        """Release service resources."""

        try:
            logger.info("Cleaning up RAG Agent service resources...")
            logger.info("RAG Agent service resources cleaned up")
        except Exception as exc:
            logger.error("Cleanup failed: {}", exc)


rag_agent_service = RagAgentService(streaming=True)
