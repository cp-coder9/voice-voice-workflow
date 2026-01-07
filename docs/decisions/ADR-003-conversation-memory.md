# ADR-003: Conversation Memory Architecture

**Status**: Implemented (v1.4.0)  
**Date**: 2026-01-07  
**Decision Makers**: Platform Team  
**Related**: [CONVERSATION_MEMORY.md](../guides/features/CONVERSATION_MEMORY.md)  
**Released**: 2026-01-07

---

## Context

### Current State

The voice-voice-workflow is **stateless** - each turn is independent with no memory of previous exchanges:

```
User: "What's the capital of France?"
AI: "The capital of France is Paris."
User: "What about Germany?"
AI: "I don't understand what you're asking about Germany."  ← No context!
```

This is the **#1 reason conversations feel robotic** (per ROADMAP.md). Users cannot reference previous turns naturally.

### System Constraints

| Constraint | Value | Impact |
|------------|-------|--------|
| Gateway replicas | 1 (can scale to 5 with HPA) | Session affinity matters |
| LLM context window | 8K tokens (Qwen 2.5 7B) | Limits history size |
| Current E2E latency | ~1.3s P50 | Budget for memory overhead |
| Session duration | ~5 minutes typical | TTL requirements |

---

## Decision Drivers

1. **Multi-replica scaling**: HPA can scale gateway 1→5 pods; sessions must work across pods
2. **Latency budget**: Cannot add >10ms overhead (0.8% of E2E)
3. **Failure resilience**: Sessions should survive pod restarts/deployments
4. **Simplicity**: Minimize operational complexity
5. **Industry alignment**: Follow patterns used by production voice AI systems

---

## Considered Options

### Option 1: In-Memory Session Store

Store conversation history in Python `dict` within gateway process.

| Aspect | Assessment |
|--------|------------|
| Latency | ✅ +0ms |
| Multi-replica | ❌ Breaks - different pods have different state |
| Pod restart | ❌ All sessions lost |
| Complexity | ✅ Minimal |

**Verdict**: Only suitable for single-replica dev/testing.

### Option 2: Redis External Session Store ⬅️ CHOSEN

Centralized session storage in Redis with TTL-based expiration.

| Aspect | Assessment |
|--------|------------|
| Latency | ⚠️ +1-5ms (acceptable within budget) |
| Multi-replica | ✅ All pods share state |
| Pod restart | ✅ Sessions persist |
| Complexity | ⚠️ Requires Redis deployment |

**Verdict**: Best balance of reliability and performance.

### Option 3: Client-Side History

Client sends conversation history with each gRPC request.

| Aspect | Assessment |
|--------|------------|
| Latency | ⚠️ +5-20ms (larger payloads) |
| Multi-replica | ✅ Stateless server |
| Pod restart | ✅ Client is source of truth |
| Complexity | ⚠️ Protocol change, client updates required |

**Verdict**: Good option but requires protocol changes and client updates.

### Option 4: Sticky Sessions + In-Memory

Use Kubernetes session affinity to route users to same pod.

| Aspect | Assessment |
|--------|------------|
| Latency | ✅ +0ms |
| Multi-replica | ⚠️ Works but uneven load distribution |
| Pod restart | ❌ Session lost if specific pod dies |
| Complexity | ⚠️ Affinity doesn't work through all proxies |

**Verdict**: Fragile; doesn't survive pod failures.

### Option 5: Hybrid (In-Memory + Async Redis Backup)

Read from local cache, async write to Redis.

| Aspect | Assessment |
|--------|------------|
| Latency | ✅ +0-2ms for reads |
| Multi-replica | ✅ Eventually consistent |
| Pod restart | ✅ Redis backup available |
| Complexity | ❌ Most complex, race conditions possible |

**Verdict**: Over-engineered for current scale.

### Option 6: Context Summarization

Use LLM to periodically summarize conversation history.

| Aspect | Assessment |
|--------|------------|
| Latency | ❌ +200-500ms periodic overhead |
| Memory efficiency | ✅ Longer effective memory (20+ turns) |
| Accuracy | ⚠️ Information loss in summarization |
| Complexity | ⚠️ Extra LLM calls |

**Verdict**: Future enhancement for long conversations, not initial implementation.

---

## Decision

**Chosen: Option 2 - Redis External Session Store**

### Rationale

| Factor | Weight | In-Memory | Redis | Client-Side |
|--------|--------|-----------|-------|-------------|
| Multi-replica support | Critical | ❌ | ✅ | ✅ |
| Latency overhead | High | ✅ 0ms | ⚠️ 1-5ms | ⚠️ 5-20ms |
| Implementation effort | Medium | ✅ 1 day | ⚠️ 1.5 days | ❌ 3+ days |
| Protocol changes | High | ✅ None | ✅ None | ❌ Required |
| Industry standard | Medium | ❌ Dev only | ✅ Yes | ⚠️ Less common |

**Redis provides the best balance** of reliability, performance, and implementation effort.

### Industry Validation

Research into production voice AI systems confirms this pattern:

- **Amazon Alexa**: Uses DynamoDB (similar external store pattern)
- **Google Assistant**: Server-side session with external storage
- **Letta/MemGPT**: Database-backed persistent memory
- **Enterprise platforms (SpiderX)**: Hybrid cache + persistent store

---

## Implementation Architecture

### Data Flow

```
┌─────────┐     ┌─────────────────┐     ┌─────────────┐
│ Client  │────►│ Gateway Pod 1   │────►│             │
└─────────┘     │ ┌─────────────┐ │     │             │
                │ │SessionStore │◄┼────►│   Redis     │
                │ └─────────────┘ │     │   (6379)    │
┌─────────┐     └─────────────────┘     │             │
│ Client  │────►┌─────────────────┐     │  session:*  │
└─────────┘     │ Gateway Pod 2   │────►│  TTL: 300s  │
                │ ┌─────────────┐ │     │             │
                │ │SessionStore │◄┼────►│             │
                │ └─────────────┘ │     └─────────────┘
                └─────────────────┘
```

### Session Data Structure

```python
@dataclass
class ConversationState:
    session_id: str
    history: List[Dict[str, str]]  # [{"role": "user/assistant", "content": "..."}]
    max_turns: int = 5             # Sliding window size
    created_at: datetime
    last_activity: datetime

# Redis key format (namespaced per Decision 6)
"voice:session:{session_id}" → JSON serialized ConversationState
# TTL: 300 seconds (auto-expire)
```

### Token Budget

| Turns | Est. Tokens | % of 8K Context | Recommendation |
|-------|-------------|-----------------|----------------|
| 3 | ~500 | 6% | Minimal |
| 5 | ~800 | 10% | **Default** |
| 10 | ~1500 | 19% | Extended |
| 20 | ~3000 | 37% | Risk of overflow |

**Default: 5 turns** - Provides good context without risking context overflow.

---

## Implementation Design Decisions

The following sub-decisions define the exact behavior of the Redis session store, optimized for **low-latency voice**.

### Decision 1: Session ID Source → Hybrid (Client Preferred)

| Option | Description | Verdict |
|--------|-------------|---------|
| A. Client-provided | Client sends `session_id` in StreamConfig | Requires client changes |
| B. Server-generated | Gateway generates UUID per stream | No reconnect support |
| **C. Hybrid** ✅ | Client provides if available, server generates fallback | **Best flexibility** |

**Rationale**: Mobile networks are flaky. If a user switches from WiFi to 5G, the TCP connection drops. If the client app sends a stable UUID `session_id` in the `StreamConfig`, the user can reconnect seamlessly - the server says "Oh, it's you again" and restores context. If the server generates it, a reconnect looks like a stranger.

**Implementation**:
```python
session_id = first_msg.config.session_id or str(uuid.uuid4())
```

---

### Decision 2: Read/Write Timing → Per-Turn

| Option | Description | Latency | Data Safety |
|--------|-------------|---------|-------------|
| A. Per-turn ✅ | Read before LLM, write after LLM response | +2-4ms/turn | ✅ Safest |
| B. Stream lifecycle | Read at start, write at end | +2-4ms total | ❌ Loses data on crash |
| C. Lazy + Batch | Read on first turn, periodic writes | +1-2ms amortized | ⚠️ Complex |

**Rationale**:
- **Crash Resilience**: If Gateway Pod crashes during Turn 3, the "Stream Lifecycle" approach would lose the entire conversation history. "Per-Turn" ensures Turns 1 and 2 are already safe in Redis.
- **Barge-in Ready**: In voice, users often interrupt. Per-turn write ensures the most up-to-date state before handling interruptions.
- **Latency Cost**: ~2-4ms in a pipeline where LLM takes ~500ms is invisible (0.8% overhead).

**Implementation**:
```python
# Before LLM call
state = await self.session_store.get(session_id)
messages = state.get_messages(transcript)

# After LLM completes
state.add_turn(transcript, full_response)
await self.session_store.save(session_id, state)
```

---

### Decision 3: Interface Design → Abstracted SessionStore Class

| Option | Description | Testability | Flexibility |
|--------|-------------|-------------|-------------|
| A. Direct Redis | Redis commands inline in main.py | ❌ Poor | ❌ Coupled |
| **B. SessionStore Class** ✅ | Protocol-based abstraction | ✅ Excellent | ✅ Swappable |
| C. ConversationManager | High-level manager wrapping store | ⚠️ Good | ✅ Over-engineered |

**Rationale**:
- **Testing**: Swap in `InMemorySessionStore` for unit tests without Docker/Redis
- **Future-Proofing**: If we later add Vector DB for long-term memory, only change one file
- **Cleanliness**: Keeps `main.py` focused on orchestration, not data access

**Implementation**:
```python
class SessionStore(Protocol):
    async def get(self, session_id: str) -> ConversationState: ...
    async def save(self, session_id: str, state: ConversationState) -> None: ...

class RedisSessionStore(SessionStore):
    """Production Redis implementation."""

class InMemorySessionStore(SessionStore):
    """For testing and single-pod fallback."""
```

---

### Decision 4: Error Handling → Fail-Open (Graceful Degradation)

| Option | Behavior | User Experience |
|--------|----------|-----------------|
| A. Fail closed | Return error, stop processing | ❌ Conversation breaks |
| **B. Fail open** ✅ | Continue without history | ⚠️ Degraded but works |
| C. Retry + fallback | Retry 2-3x, then fail open | ✅ Best effort |

**Rationale**: **Never drop a voice call for a database error.** If Redis dies, the bot becomes "stateless" but keeps working. Users experience degraded service (no context), but the call continues. This is far better than hanging up.

**Implementation**:
```python
async def get(self, session_id: str) -> ConversationState:
    try:
        data = await self.client.get(key)
        return ConversationState.from_json(data) if data else ConversationState()
    except Exception as e:
        logger.error(f"Redis read failed: {e}. Returning empty state.")
        return ConversationState()  # Fail open - continue stateless
```

---

### Decision 5: History Trimming → Fixed Window (5 Turns)

| Option | Description | Performance | Accuracy |
|--------|-------------|-------------|----------|
| **A. Fixed window** ✅ | Keep last N turns (5) | ✅ O(1) instant | ⚠️ Loses old |
| B. Token-based | Keep turns until X tokens | ❌ CPU-heavy | ✅ Optimal |
| C. Time-based | Keep turns from last X minutes | ⚠️ Variable | ⚠️ Unpredictable |
| D. Summarize old | LLM summarizes old turns | ❌ +200-500ms | ✅ Best recall |

**Rationale**:
- **Performance**: Token-based trimming requires running a tokenizer on every turn - CPU cost and latency. A simple `list[-10:]` slice is instant.
- **Safety**: With Qwen 2.5 7B (8K context), 5 turns (~800 tokens max) is extremely safe.
- **Simplicity**: Predictable behavior, easy to debug.

**Implementation**:
```python
def add_turn(self, user_message: str, assistant_response: str):
    self.history.append({"role": "user", "content": user_message})
    self.history.append({"role": "assistant", "content": assistant_response})
    
    # Fixed window: keep last N turns (N*2 messages)
    max_messages = self.max_turns * 2
    if len(self.history) > max_messages:
        self.history = self.history[-max_messages:]
```

---

### Decision 6: Redis Key Schema → Namespaced

| Option | Format | Collision Risk |
|--------|--------|----------------|
| A. Simple | `session:{id}` | ⚠️ May collide |
| **B. Namespaced** ✅ | `voice:session:{id}` | ✅ Safe |
| C. Multi-key | `voice:session:{id}:history` + `:meta` | ❌ Over-complex |

**Rationale**:
- **Hygiene**: Redis is often shared. If you add a web dashboard or rate limiter that also uses Redis, namespacing prevents collisions.
- **Operations**: Pattern matching for ops - "Clear all voice sessions" → `DEL voice:session:*`
- **Debugging**: Easy to identify which keys belong to which service.

**Implementation**:
```python
KEY_PREFIX = "voice:session"

def _key(self, session_id: str) -> str:
    return f"{KEY_PREFIX}:{session_id}"
```

---

### Summary: Voice-First Design Decisions

| Decision | Choice | Voice AI Rationale |
|----------|--------|-------------------|
| **Session ID** | Hybrid (client preferred) | Mobile reconnect after WiFi↔5G handover |
| **R/W Timing** | Per-turn | Crash resilience, barge-in ready |
| **Interface** | SessionStore class | Testable, swappable backends |
| **Error Handling** | Fail-open | Never drop a call for DB error |
| **Trimming** | Fixed 5-turn window | Zero latency, no tokenizer needed |
| **Key Schema** | `voice:session:{id}` | Namespace hygiene, ops-friendly |

---

## Technical Implementation

### Components Modified

| File | Change |
|------|--------|
| `services/voice-gateway/src/session.py` | NEW - ConversationState, RedisSessionStore |
| `services/voice-gateway/src/main.py` | Add session management to StreamAudio |
| `services/voice-gateway/src/clients/llm.py` | Add `generate_response_with_history()` |
| `services/voice-gateway/pyproject.toml` | Add `redis>=5.0.0` dependency |
| `helm/voice-workflow/values.yaml` | Add session configuration |
| `helm/voice-workflow/templates/configmap.yaml` | Add session env vars |
| `k8s/infra/redis.yaml` | NEW - Redis deployment |

### Configuration

```yaml
# values.yaml
config:
  session:
    enabled: true
    redisUri: "redis://redis:6379"
    maxTurns: 5
    timeoutSeconds: 300
```

### Graceful Degradation

If Redis is unavailable:
1. Log warning
2. Continue with empty history (stateless fallback)
3. Don't crash the gateway

---

## Latency Impact Analysis

| Operation | Latency | Notes |
|-----------|---------|-------|
| Redis GET (same pod network) | 0.5-1ms | TCP within cluster |
| Redis SET (same pod network) | 0.5-1ms | Async fire-and-forget possible |
| JSON serialize/deserialize | 0.1ms | ~2KB payload |
| **Total overhead** | **1-3ms** | 0.2% of 1.3s E2E |

This is well within acceptable bounds.

---

## Risks and Mitigations

| Risk | Likelihood | Impact | Mitigation |
|------|------------|--------|------------|
| Redis unavailable | Low | Medium | Graceful degradation to stateless |
| Redis latency spike | Low | Low | Connection pooling, timeout |
| Memory growth | Medium | Low | TTL auto-expiration (300s) |
| Session ID collision | Very Low | Low | UUID-based session IDs |

---

## Consequences

### Positive

- ✅ Conversations feel natural (context preserved)
- ✅ Works with HPA scaling (any pod can serve any session)
- ✅ Survives pod restarts and deployments
- ✅ Industry-standard pattern (proven at scale)
- ✅ Foundation for future features (summarization, user profiles)

### Negative

- ❌ Requires Redis deployment (additional infrastructure)
- ❌ +1-3ms latency overhead per turn
- ❌ New failure mode (Redis availability)

### Neutral

- 🔄 Minimal code changes to existing pipeline
- 🔄 No protocol/client changes required

---

## Future Enhancements

1. **Summarization Layer** (Option 6): Add periodic summarization for 20+ turn conversations
2. **User Profiles**: Persistent preferences across sessions (different Redis key pattern)
3. **Redis Cluster**: For HA Redis deployment at scale
4. **Metrics**: Add session hit/miss metrics for monitoring

---

## References

- [CONVERSATION_MEMORY.md](../guides/features/CONVERSATION_MEMORY.md) - Feature specification
- [Letta Stateful Voice Agents](https://www.letta.com/blog/stateful-voice-agents) - Industry reference
- [Redis Persistence](https://redis.io/docs/management/persistence/) - Redis durability options

---

## Changelog

| Date | Author | Change |
|------|--------|--------|
| 2026-01-07 | Platform Team | Initial ADR created |

