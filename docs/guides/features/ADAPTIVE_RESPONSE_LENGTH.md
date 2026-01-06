# Feature: Adaptive Response Length

**Status**: Planned  
**Priority**: 🟠 High  
**Effort**: 0.5 day  
**Impact**: Medium

## Problem

LLM generates responses of arbitrary length regardless of query complexity. This leads to:

- Simple "yes/no" questions getting paragraph-long answers
- Users waiting through unnecessary verbosity
- Unnatural conversation rhythm

## Solution

Dynamically adjust `max_tokens` based on query characteristics:
- Short questions → Short responses
- Complex questions → Longer responses allowed

## Implementation

### 1. Query Analysis

**File**: `services/voice-gateway/src/main.py`

```python
def estimate_response_length(transcript: str) -> int:
    """Estimate appropriate max_tokens based on query."""
    words = transcript.split()
    word_count = len(words)
    
    # Question type detection
    is_yes_no = any(transcript.lower().startswith(q) for q in 
                    ["is ", "are ", "do ", "does ", "can ", "will ", "should "])
    is_simple = any(w in transcript.lower() for w in 
                    ["what time", "what's the time", "what day", "how old"])
    is_explain = any(w in transcript.lower() for w in 
                     ["explain", "describe", "tell me about", "how does", "why"])
    
    # Length mapping
    if is_yes_no or is_simple:
        return 50   # Very brief
    elif word_count < 5:
        return 100  # Short question, short answer
    elif word_count < 15:
        return 200  # Normal question
    elif is_explain:
        return 400  # Explanation requested
    else:
        return 300  # Default for longer/complex queries
```

### 2. Integration with LLM Client

```python
# In StreamAudio, before LLM call:
max_tokens = estimate_response_length(transcript)

llm_stream = self.llm_client.generate_response(
    transcript,
    max_tokens_override=max_tokens
)
```

**File**: `services/voice-gateway/src/clients/llm.py`

```python
async def generate_response(
    self, 
    text_input: str, 
    system_prompt: str = None,
    max_tokens_override: int = None  # NEW
) -> AsyncGenerator[str, None]:
    
    effective_max_tokens = max_tokens_override or self.max_tokens
    
    stream = await self.client.chat.completions.create(
        model=self.model,
        messages=messages,
        stream=True,
        temperature=self.temperature,
        max_tokens=effective_max_tokens  # Use dynamic value
    )
```

### 3. System Prompt Reinforcement

Combine with system prompt instruction:

```
For simple yes/no questions, give a brief 1-sentence answer.
For "what is X" questions, give 1-2 sentences.
Only elaborate when explicitly asked ("explain", "tell me more", "why").
```

## Response Length Guidelines

| Query Type | Example | Target Tokens | Target Sentences |
|------------|---------|---------------|------------------|
| Yes/No | "Is it raining?" | 30-50 | 1 |
| Simple fact | "What's 2+2?" | 20-40 | 1 |
| Definition | "What is Python?" | 50-100 | 1-2 |
| How-to | "How do I..." | 100-200 | 2-4 |
| Explanation | "Explain quantum..." | 200-400 | 4-8 |
| Conversation | "What do you think..." | 100-150 | 2-3 |

## Advanced: Conversation-Aware Length

Consider previous turns when estimating length:

```python
def estimate_response_length_with_context(
    transcript: str, 
    conversation_history: list
) -> int:
    base_length = estimate_response_length(transcript)
    
    # If user asked for more detail, increase
    detail_requests = ["more", "elaborate", "explain further", "tell me more"]
    if any(d in transcript.lower() for d in detail_requests):
        return min(base_length * 2, 500)
    
    # If user interrupted/cut off last response, decrease
    if len(conversation_history) >= 2:
        last_assistant = conversation_history[-1].get("content", "")
        if len(last_assistant) < 50:  # Last response was cut short
            return max(base_length // 2, 50)
    
    return base_length
```

## Configuration

```yaml
data:
  ADAPTIVE_LENGTH_ENABLED: "true"
  MIN_RESPONSE_TOKENS: "30"
  MAX_RESPONSE_TOKENS: "500"
  DEFAULT_RESPONSE_TOKENS: "200"
```

## Metrics

Track response length distribution:

```python
METRICS.response_tokens.labels(query_type=query_type).observe(actual_tokens)
```

## Files to Modify

- `services/voice-gateway/src/main.py` - Add `estimate_response_length()`
- `services/voice-gateway/src/clients/llm.py` - Add `max_tokens_override` parameter
- `helm/voice-workflow/templates/configmap.yaml` - Add config options

## Testing

1. Ask "Is Paris in France?" → Should get ~1 sentence
2. Ask "Explain how photosynthesis works" → Should get longer response
3. Verify token counts in logs/metrics
4. A/B test user satisfaction

## Related

- [Conversational System Prompt](CONVERSATIONAL_SYSTEM_PROMPT.md) - Reinforces brevity
- [Conversation Memory](CONVERSATION_MEMORY.md) - Context-aware length estimation

