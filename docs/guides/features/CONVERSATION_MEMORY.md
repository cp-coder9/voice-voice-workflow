# Feature: Conversation Memory

**Status**: ✅ Done (v1.4.0)  
**Priority**: 🔴 Critical  
**Effort**: 1.5 days  
**Impact**: Transformative  
**ADR**: [ADR-003-conversation-memory](../../decisions/ADR-003-conversation-memory.md)  
**Released**: 2026-01-07

## Problem

Each turn is stateless. The LLM receives only the current user message with no context of previous exchanges.

```
User: "What's the capital of France?"
AI: "The capital of France is Paris."
User: "What about Germany?"
AI: "I don't understand what you're asking about Germany."  ← No context!
```

This breaks natural conversation flow where users expect to reference previous turns.

## Solution

Implement **Redis-based centralized session store** with sliding window conversation history. This allows:
- Multi-pod scaling (HPA)
- Session persistence across pod restarts
- Graceful degradation if Redis unavailable

See [ADR-003](../../decisions/ADR-003-conversation-memory.md) for full architectural decision rationale.

## Architecture

```
┌─────────────┐                     ┌─────────────────────────────────────────┐
│   Client    │                     │           Voice Gateway Pod              │
│             │     gRPC Stream     │                                         │
│  session_id ├────────────────────►│  StreamAudio()                          │
│  (optional) │                     │    │                                    │
└─────────────┘                     │    ▼                                    │
                                    │  ASR ──► SessionStore ──► LLM ──► TTS   │
                                    │              │    ▲                     │
                                    │              │    │                     │
                                    └──────────────┼────┼─────────────────────┘
                                                   │    │
                                                   ▼    │
                                    ┌──────────────────────────────────────────┐
                                    │              Redis                        │
                                    │  ┌────────────────────────────────────┐  │
                                    │  │ voice:session:{id} = {             │  │
                                    │  │   "session_id": "...",             │  │
                                    │  │   "history": [...],                │  │
                                    │  │   "created_at": "...",             │  │
                                    │  │   "last_activity": "..."           │  │
                                    │  │ }                                  │  │
                                    │  │ TTL: 300 seconds                   │  │
                                    │  └────────────────────────────────────┘  │
                                    └──────────────────────────────────────────┘
```

## Design Decisions Summary

| Decision | Choice | Rationale |
|----------|--------|-----------|
| Session ID | Hybrid (client preferred) | Mobile reconnect after network handover |
| R/W Timing | Per-turn | Crash resilience, barge-in ready |
| Interface | SessionStore class | Testable, swappable backends |
| Error Handling | Fail-open | Never drop a call for DB error |
| Trimming | Fixed 5-turn window | Zero latency cost, no tokenizer |
| Key Schema | `voice:session:{id}` | Namespace hygiene |

Full details in [ADR-003](../../decisions/ADR-003-conversation-memory.md).

## Implementation

### 1. ConversationState Dataclass

**File**: `services/voice-gateway/src/session.py`

```python
@dataclass
class ConversationState:
    session_id: str
    history: List[Dict[str, str]] = field(default_factory=list)
    max_turns: int = 5
    created_at: datetime = field(default_factory=datetime.utcnow)
    last_activity: datetime = field(default_factory=datetime.utcnow)
    
    def add_turn(self, user_message: str, assistant_response: str):
        """Add a conversation turn and trim to max_turns."""
        self.history.append({"role": "user", "content": user_message})
        self.history.append({"role": "assistant", "content": assistant_response})
        self.last_activity = datetime.utcnow()
        
        # Fixed window trimming (Decision 5)
        max_messages = self.max_turns * 2
        if len(self.history) > max_messages:
            self.history = self.history[-max_messages:]
    
    def get_messages_for_llm(self, current_message: str) -> List[Dict]:
        """Get message list ready for LLM including current user message."""
        return self.history + [{"role": "user", "content": current_message}]
```

### 2. RedisSessionStore Class

**File**: `services/voice-gateway/src/session.py`

```python
class RedisSessionStore:
    """Redis-backed session store with fail-open error handling."""
    
    KEY_PREFIX = "voice:session"
    
    def __init__(self, redis_uri: str, ttl_seconds: int = 300, max_turns: int = 5):
        self.redis = redis.asyncio.from_url(redis_uri)
        self.ttl = ttl_seconds
        self.max_turns = max_turns
    
    def _key(self, session_id: str) -> str:
        return f"{self.KEY_PREFIX}:{session_id}"
    
    async def get(self, session_id: str) -> ConversationState:
        """Get session state. Returns empty state on Redis failure (fail-open)."""
        try:
            data = await self.redis.get(self._key(session_id))
            if data:
                return ConversationState.from_json(data)
            return ConversationState(session_id=session_id, max_turns=self.max_turns)
        except Exception as e:
            logger.warning(f"Redis GET failed for {session_id}: {e}. Continuing stateless.")
            return ConversationState(session_id=session_id, max_turns=self.max_turns)
    
    async def save(self, session_id: str, state: ConversationState) -> None:
        """Save session state. Logs warning on failure but doesn't raise."""
        try:
            await self.redis.setex(
                self._key(session_id),
                self.ttl,
                state.to_json()
            )
        except Exception as e:
            logger.warning(f"Redis SET failed for {session_id}: {e}. State not persisted.")
```

### 3. Integration in StreamAudio

**File**: `services/voice-gateway/src/main.py`

```python
class VoiceGatewayServicer:
    def __init__(self):
        # ... existing init ...
        
        # Session store (Decision 2: Redis)
        redis_uri = os.getenv("REDIS_URI", "redis://localhost:6379")
        session_ttl = int(os.getenv("SESSION_TIMEOUT_SECONDS", "300"))
        session_max_turns = int(os.getenv("SESSION_MAX_TURNS", "5"))
        self.session_store = RedisSessionStore(redis_uri, session_ttl, session_max_turns)

    async def StreamAudio(self, request_iterator, context):
        # ... existing code until config handling ...
        
        # Decision 1: Hybrid session ID (client preferred, server fallback)
        session_id = first_msg.config.session_id if first_msg.config.session_id else str(uuid.uuid4())
        
        # ... in the LLM processing section ...
        
        # Decision 2: Per-turn read
        state = await self.session_store.get(session_id)
        messages = state.get_messages_for_llm(transcript)
        
        # Generate with history
        llm_stream = self.llm_client.generate_response_with_history(messages)
        
        full_response = ""
        async for text_chunk in llm_stream:
            full_response += text_chunk
            # ... existing TTS streaming ...
        
        # Decision 2: Per-turn write
        state.add_turn(transcript, full_response)
        await self.session_store.save(session_id, state)
```

### 4. LLM Client Update

**File**: `services/voice-gateway/src/clients/llm.py`

```python
async def generate_response_with_history(
    self, 
    messages: List[Dict[str, str]],
    system_prompt: str = None
) -> AsyncGenerator[str, None]:
    """Generate response with conversation history."""
    full_messages = []
    
    # System prompt first
    effective_prompt = system_prompt or self.default_system_prompt
    if effective_prompt:
        full_messages.append({"role": "system", "content": effective_prompt})
    
    # Then conversation history + current message
    full_messages.extend(messages)
    
    # ... existing streaming logic with full_messages ...
```

## Configuration

### Helm Values

```yaml
# values.yaml
config:
  session:
    enabled: true
    redisUri: "redis://redis:6379"
    maxTurns: "5"
    timeoutSeconds: "300"
```

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `REDIS_URI` | `redis://localhost:6379` | Redis connection string |
| `SESSION_TIMEOUT_SECONDS` | `300` | Session TTL (5 minutes) |
| `SESSION_MAX_TURNS` | `5` | Sliding window size |

## Token Budget

| Turns | Est. Tokens | % of 8K Context | Status |
|-------|-------------|-----------------|--------|
| 3 | ~500 | 6% | Minimal |
| **5** | **~800** | **10%** | **Default** |
| 10 | ~1500 | 19% | Extended |
| 20 | ~3000 | 37% | Risk |

With Qwen 2.5 7B (8K context), 5 turns is safe default.

## Files to Modify

| File | Change |
|------|--------|
| `services/voice-gateway/src/session.py` | **NEW** - ConversationState, RedisSessionStore |
| `services/voice-gateway/src/main.py` | Add session store integration |
| `services/voice-gateway/src/clients/llm.py` | Add `generate_response_with_history()` |
| `services/voice-gateway/pyproject.toml` | Add `redis>=5.0.0` dependency |
| `helm/voice-workflow/values.yaml` | Add session configuration |
| `helm/voice-workflow/templates/configmap.yaml` | Add session env vars |
| `k8s/infra/redis.yaml` | **NEW** - Redis deployment |

## Testing

1. **Basic context**: Ask follow-up referencing previous turn
2. **Window trim**: Verify 6th turn drops 1st turn
3. **Reconnect**: Same session_id restores context
4. **Fail-open**: Kill Redis, verify stateless fallback
5. **Load test**: Many concurrent sessions (Redis memory)

## Latency Impact

| Operation | Latency |
|-----------|---------|
| Redis GET | 0.5-1ms |
| Redis SET | 0.5-1ms |
| JSON ser/de | 0.1ms |
| **Total** | **1-3ms** (0.2% of E2E) |

## Related

- [ADR-003: Conversation Memory](../../decisions/ADR-003-conversation-memory.md) - Architecture decision
- [Conversational System Prompt](CONVERSATIONAL_SYSTEM_PROMPT.md) - Works together
- [Adaptive Response Length](ADAPTIVE_RESPONSE_LENGTH.md) - Token budget sharing
