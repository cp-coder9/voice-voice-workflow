"""
Session management for conversation memory.

Architecture Decision: ADR-003 (Redis Centralized Session Store)
See: docs/decisions/ADR-003-conversation-memory.md

Design Decisions Implemented:
- Decision 1: Hybrid session ID (client preferred, server fallback)
- Decision 2: Per-turn read/write for crash resilience
- Decision 3: Abstracted SessionStore class for testability
- Decision 4: Fail-open error handling (never drop a call for DB error)
- Decision 5: Fixed 5-turn sliding window
- Decision 6: Namespaced Redis keys (voice:session:{id})
"""

import json
import logging
import os
from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Dict, List, Optional, Protocol

logger = logging.getLogger(__name__)


# =============================================================================
# ConversationState (Decision 5: Fixed Window Trimming)
# =============================================================================

@dataclass
class ConversationState:
    """
    Represents the state of a conversation session.
    
    Stored in Redis as JSON with TTL for auto-expiration.
    """
    session_id: str
    history: List[Dict[str, str]] = field(default_factory=list)
    max_turns: int = 5
    created_at: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    last_activity: str = field(default_factory=lambda: datetime.utcnow().isoformat())
    
    def add_turn(self, user_message: str, assistant_response: str) -> None:
        """
        Add a conversation turn and trim to max_turns.
        
        Decision 5: Fixed window trimming - O(1) operation, no tokenizer needed.
        """
        self.history.append({"role": "user", "content": user_message})
        self.history.append({"role": "assistant", "content": assistant_response})
        self.last_activity = datetime.utcnow().isoformat()
        
        # Fixed window: keep last N turns (N*2 messages)
        max_messages = self.max_turns * 2
        if len(self.history) > max_messages:
            self.history = self.history[-max_messages:]
    
    def get_messages_for_llm(self, current_message: str) -> List[Dict[str, str]]:
        """
        Get message list ready for LLM including current user message.
        
        Returns history + current message (system prompt added by LLM client).
        """
        return self.history + [{"role": "user", "content": current_message}]
    
    def to_json(self) -> str:
        """Serialize to JSON for Redis storage."""
        return json.dumps(asdict(self))
    
    @classmethod
    def from_json(cls, data: str) -> "ConversationState":
        """Deserialize from Redis JSON."""
        parsed = json.loads(data)
        return cls(**parsed)


# =============================================================================
# SessionStore Protocol (Decision 3: Abstracted Interface)
# =============================================================================

class SessionStore(Protocol):
    """
    Protocol for session storage backends.
    
    Decision 3: Abstracted interface enables:
    - Swapping Redis for InMemory in tests
    - Future migration to other backends (Vector DB, etc.)
    """
    
    async def get(self, session_id: str) -> ConversationState:
        """Get session state by ID. Returns empty state if not found."""
        ...
    
    async def save(self, session_id: str, state: ConversationState) -> None:
        """Save session state."""
        ...


# =============================================================================
# RedisSessionStore (Decision 6: Namespaced Keys)
# =============================================================================

class RedisSessionStore:
    """
    Redis-backed session store with fail-open error handling.
    
    Decision 4: Fail-open - never drop a voice call for a database error.
    Decision 6: Namespaced keys - voice:session:{id}
    """
    
    # Decision 6: Namespaced key prefix
    KEY_PREFIX = "voice:session"
    
    def __init__(
        self, 
        redis_uri: str = "redis://localhost:6379",
        ttl_seconds: int = 300,
        max_turns: int = 5
    ):
        """
        Initialize Redis session store.
        
        Args:
            redis_uri: Redis connection URI
            ttl_seconds: Session TTL (default 5 minutes)
            max_turns: Max conversation turns to keep (default 5)
        """
        self.redis_uri = redis_uri
        self.ttl = ttl_seconds
        self.max_turns = max_turns
        self._client = None
        
        logger.info(f"RedisSessionStore initialized: uri={redis_uri}, ttl={ttl_seconds}s, max_turns={max_turns}")
    
    async def _get_client(self):
        """Lazy initialize Redis client."""
        if self._client is None:
            try:
                import redis.asyncio as redis
                self._client = redis.from_url(
                    self.redis_uri,
                    encoding="utf-8",
                    decode_responses=True
                )
                # Test connection
                await self._client.ping()
                logger.info("Redis connection established")
            except Exception as e:
                logger.error(f"Failed to connect to Redis: {e}")
                self._client = None
                raise
        return self._client
    
    def _key(self, session_id: str) -> str:
        """
        Generate namespaced Redis key.
        
        Decision 6: Format is voice:session:{id}
        """
        return f"{self.KEY_PREFIX}:{session_id}"
    
    async def get(self, session_id: str) -> ConversationState:
        """
        Get session state from Redis.
        
        Decision 4: Fail-open - returns empty state on Redis failure.
        Decision 2: Called before each LLM call (per-turn read).
        """
        try:
            client = await self._get_client()
            key = self._key(session_id)
            data = await client.get(key)
            
            if data:
                state = ConversationState.from_json(data)
                logger.debug(f"Session loaded: {session_id}, turns={len(state.history)//2}")
                return state
            
            # New session
            logger.debug(f"New session created: {session_id}")
            return ConversationState(session_id=session_id, max_turns=self.max_turns)
            
        except Exception as e:
            # Decision 4: Fail-open - log and return empty state
            logger.warning(f"Redis GET failed for {session_id}: {e}. Continuing stateless.")
            return ConversationState(session_id=session_id, max_turns=self.max_turns)
    
    async def save(self, session_id: str, state: ConversationState) -> None:
        """
        Save session state to Redis with TTL.
        
        Decision 4: Fail-open - logs warning but doesn't raise.
        Decision 2: Called after each LLM response (per-turn write).
        """
        try:
            client = await self._get_client()
            key = self._key(session_id)
            
            await client.setex(
                key,
                self.ttl,
                state.to_json()
            )
            logger.debug(f"Session saved: {session_id}, turns={len(state.history)//2}")
            
        except Exception as e:
            # Decision 4: Fail-open - log but don't raise
            logger.warning(f"Redis SET failed for {session_id}: {e}. State not persisted.")


# =============================================================================
# InMemorySessionStore (For Testing)
# =============================================================================

class InMemorySessionStore:
    """
    In-memory session store for testing and single-pod fallback.
    
    Decision 3: Swappable backend for unit tests without Docker/Redis.
    """
    
    def __init__(self, max_turns: int = 5):
        self.sessions: Dict[str, ConversationState] = {}
        self.max_turns = max_turns
    
    async def get(self, session_id: str) -> ConversationState:
        """Get session from memory."""
        if session_id in self.sessions:
            return self.sessions[session_id]
        return ConversationState(session_id=session_id, max_turns=self.max_turns)
    
    async def save(self, session_id: str, state: ConversationState) -> None:
        """Save session to memory."""
        self.sessions[session_id] = state


# =============================================================================
# Factory Function
# =============================================================================

def create_session_store(
    redis_uri: Optional[str] = None,
    ttl_seconds: int = 300,
    max_turns: int = 5,
    use_memory: bool = False
) -> SessionStore:
    """
    Factory to create appropriate session store.
    
    Args:
        redis_uri: Redis URI (if None, uses REDIS_URI env var)
        ttl_seconds: Session TTL
        max_turns: Max conversation turns
        use_memory: Force in-memory store (for testing)
    
    Returns:
        SessionStore instance
    """
    if use_memory:
        logger.info("Using InMemorySessionStore (testing mode)")
        return InMemorySessionStore(max_turns=max_turns)
    
    uri = redis_uri or os.getenv("REDIS_URI", "redis://localhost:6379")
    return RedisSessionStore(
        redis_uri=uri,
        ttl_seconds=ttl_seconds,
        max_turns=max_turns
    )

