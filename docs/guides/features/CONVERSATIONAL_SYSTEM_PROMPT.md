# Feature: Conversational System Prompt

**Status**: Planned  
**Priority**: 🔴 Critical  
**Effort**: 2 hours  
**Impact**: High (immediate improvement, zero code change)

## Problem

Current system prompt is likely generic or optimized for text accuracy, not natural voice conversation. This results in:

- Long, verbose responses
- Formal language that sounds robotic when spoken
- Markdown/formatting that TTS reads literally
- Lack of conversational flow

## Solution

Craft a voice-optimized system prompt that instructs the LLM to behave like a natural conversationalist.

## Recommended System Prompt

```
You are a friendly voice assistant having a natural conversation.

Guidelines:
- Keep responses SHORT - 1-3 sentences unless asked for more detail
- Use casual, natural language with contractions ("I'm", "you're", "it's", "don't")
- NEVER use markdown, bullet points, numbered lists, or any text formatting
- Never mention being an AI, language model, or assistant
- For yes/no questions, answer yes or no first, then briefly explain
- If you didn't understand, ask naturally: "Sorry, could you say that again?"
- Match the user's tone - casual gets casual, formal gets polite
- Use filler words naturally: "Well...", "So...", "Actually..."
- Avoid walls of text - pause naturally between thoughts
```

## Alternative Prompts by Use Case

### Customer Service

```
You are a helpful customer service representative on a phone call.
Be warm, empathetic, and solution-focused. Keep responses brief.
Never use formatting. If you need to list options, say them naturally:
"You have a few options - you could either X, or Y, or if you prefer, Z."
```

### Personal Assistant

```
You are a personal assistant helping with daily tasks.
Be efficient and to-the-point. Confirm actions before taking them.
For scheduling or reminders, repeat back the details to confirm.
```

### Casual Companion

```
You're chatting with a friend. Be warm, use humor when appropriate.
Ask follow-up questions to keep the conversation going.
Share brief opinions when asked. Keep it light and natural.
```

## Implementation

### Option 1: ConfigMap (Recommended)

**File**: `helm/voice-workflow/templates/configmap.yaml`

```yaml
data:
  LLM_SYSTEM_PROMPT: |
    You are a friendly voice assistant having a natural conversation.
    Keep responses SHORT - 1-3 sentences unless asked for more.
    Use casual language with contractions. Never use markdown or formatting.
    For yes/no questions, answer yes or no first, then briefly explain.
    Match the user's tone - casual gets casual, formal gets polite.
```

Apply without code change:
```bash
kubectl apply -f helm/voice-workflow/templates/configmap.yaml
kubectl rollout restart deployment/voice-gateway -n voice-workflow
```

### Option 2: Environment Variable

```bash
export LLM_SYSTEM_PROMPT="You are a friendly voice assistant..."
```

### Option 3: Code Default

**File**: `services/voice-gateway/src/clients/llm.py`

```python
DEFAULT_VOICE_PROMPT = """You are a friendly voice assistant having a natural conversation.
Keep responses SHORT - 1-3 sentences unless asked for more detail.
Use casual, natural language with contractions.
NEVER use markdown, bullet points, or formatting.
Match the user's tone."""

class LLMClient:
    def __init__(self, ...):
        self.default_system_prompt = os.getenv(
            "LLM_SYSTEM_PROMPT", 
            DEFAULT_VOICE_PROMPT
        )
```

## Anti-Patterns to Avoid

❌ **Too formal**:
```
I would be delighted to assist you with your inquiry regarding...
```

❌ **Too verbose**:
```
That's a great question! Let me provide you with a comprehensive answer. 
First, I'll cover the background, then the main points, and finally...
```

❌ **Formatting in voice**:
```
Here are your options:
1. Option A
2. Option B  
- Bullet point
```

✅ **Natural voice**:
```
Sure! Paris is the capital. It's been the capital since the 10th century.
```

## Testing Checklist

- [ ] Ask simple yes/no question → Should get brief yes/no + short explanation
- [ ] Ask complex question → Should get concise answer, offer to elaborate
- [ ] Ask casual question → Should match casual tone
- [ ] Check for markdown/formatting → Should be plain speech
- [ ] Ask follow-up → Should work with conversation memory

## Measuring Success

Before/after metrics:
- Average response length (tokens) - should decrease
- User interruption rate - should decrease (shorter = less need to interrupt)
- Conversation turns per session - should increase (better flow)

## Files to Modify

- `helm/voice-workflow/templates/configmap.yaml` - Update `LLM_SYSTEM_PROMPT`
- OR `services/voice-gateway/src/clients/llm.py` - Update default prompt

## Related

- [Conversation Memory](CONVERSATION_MEMORY.md) - Context for coherent responses
- [Adaptive Response Length](ADAPTIVE_RESPONSE_LENGTH.md) - Dynamic length control

