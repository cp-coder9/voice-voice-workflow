# Feature: Conversation Memory

**Status**: Planned  
**Priority**: 🔴 Critical  
**Effort**: 1 day  
**Impact**: Transformative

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

Implement sliding window conversation history per session, stored in the gateway and passed to LLM with each request.

## Architecture

```
┌─────────────────────────────────────────────────┐
│              VoiceGatewayServicer               │
│                                                 │
│  sessions: Dict[session_id, ConversationState]  │
│                                                 │
│  ConversationState:                             │
│    - history: List[{role, content}]             │
│    - max_turns: int (default 5)                 │
│    - created_at: datetime                       │
│    - last_activity: datetime                    │
└─────────────────────────────────────────────────┘
```

## Implementation

### 1. Add ConversationState class

**File**: `services/voice-gateway/src/main.py`

```python
from dataclasses import dataclass, field
from typing import List, Dict
from datetime import datetime

@dataclass
class ConversationState:
    history: List[Dict[str, str]] = field(default_factory=list)
    max_turns: int = 5
    created_at: datetime = field(default_factory=datetime.now)
    last_activity: datetime = field(default_factory=datetime.now)
    
    def add_turn(self, user_message: str, assistant_response: str):
        self.history.append({"role": "user", "content": user_message})
        self.history.append({"role": "assistant", "content": assistant_response})
        self.last_activity = datetime.now()
        
        # Trim to max_turns (each turn = 2 messages)
        max_messages = self.max_turns * 2
        if len(self.history) > max_messages:
            self.history = self.history[-max_messages:]
    
    def get_messages_for_llm(self, current_message: str) -> List[Dict]:
        return self.history + [{"role": "user", "content": current_message}]
```

### 2. Session management in servicer

```python
class VoiceGatewayServicer:
    def __init__(self):
        # ... existing init ...
        self.sessions: Dict[str, ConversationState] = {}
        self.session_timeout = int(os.getenv("SESSION_TIMEOUT_SECONDS", "300"))
    
    def get_or_create_session(self, session_id: str) -> ConversationState:
        if session_id not in self.sessions:
            self.sessions[session_id] = ConversationState()
        return self.sessions[session_id]
```

### 3. Modify LLM client call

```python
# In StreamAudio method, after ASR final:
session = self.get_or_create_session(session_id)
messages = session.get_messages_for_llm(transcript)

# Pass history to LLM
llm_stream = self.llm_client.generate_response_with_history(messages)

# After full response collected:
session.add_turn(transcript, full_response)
```

### 4. Update LLMClient

**File**: `services/voice-gateway/src/clients/llm.py`

```python
async def generate_response_with_history(
    self, 
    messages: List[Dict[str, str]],
    system_prompt: str = None
) -> AsyncGenerator[str, None]:
    """Generate response with conversation history."""
    full_messages = []
    
    if system_prompt or self.default_system_prompt:
        full_messages.append({
            "role": "system", 
            "content": system_prompt or self.default_system_prompt
        })
    
    full_messages.extend(messages)
    
    # ... rest of generation logic unchanged ...
```

## Configuration

Add to ConfigMap:

```yaml
data:
  CONVERSATION_MAX_TURNS: "5"      # Sliding window size
  SESSION_TIMEOUT_SECONDS: "300"   # 5 minutes
```

## Token Budget Considerations

| Turns | Est. Tokens | Notes |
|-------|-------------|-------|
| 3 | ~500 | Minimal context |
| 5 | ~800 | Good balance |
| 10 | ~1500 | Risk of context overflow |

With Llama 3.1 8B (8K context), 5 turns is safe default.

## Session Cleanup

Add periodic cleanup for expired sessions:

```python
async def cleanup_expired_sessions(self):
    now = datetime.now()
    expired = [
        sid for sid, state in self.sessions.items()
        if (now - state.last_activity).seconds > self.session_timeout
    ]
    for sid in expired:
        del self.sessions[sid]
```

## Files to Modify

- `services/voice-gateway/src/main.py` - Add ConversationState, session management
- `services/voice-gateway/src/clients/llm.py` - Add `generate_response_with_history`
- `helm/voice-workflow/templates/configmap.yaml` - Add new config vars

## Testing

1. Start conversation, ask follow-up referencing previous turn
2. Verify context maintained across 5+ turns
3. Test session timeout/cleanup
4. Load test with many concurrent sessions (memory usage)

## Related

- [Conversational System Prompt](CONVERSATIONAL_SYSTEM_PROMPT.md) - Works together
- [Adaptive Response Length](ADAPTIVE_RESPONSE_LENGTH.md) - Token budget sharing

