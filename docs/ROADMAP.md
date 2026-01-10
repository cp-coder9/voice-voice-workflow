# Project Roadmap

> **Last Updated**: 2026-01-10  
> **Current Version**: 1.6.0 (Barge-In Support)

## Overview

Voice-to-Voice is production-ready with full NIM stack (ASR + LLM + TTS), **conversation memory**, **filler audio acknowledgment**, and **barge-in support**. Current focus: **latency optimization and natural conversation improvements**.

**Status**: See [STATUS.md](STATUS.md) for what's working today.  
**History**: See [CHANGELOG.md](../CHANGELOG.md) for version history.

---

## 🔥 Now (Active Development)

What we're working on right now.

| Feature | Priority | Effort | Detail |
|---------|----------|--------|--------|
| Phrase-level TTS | 🟠 High | 1 day | Split at commas (~200ms latency gain) |

### Why This Next?

**Phrase-level TTS** - Start speaking earlier by synthesizing at phrase boundaries instead of sentence boundaries.

---

## 📅 Next (This Month)

Prioritized backlog. Will pick up after "Now" items complete.

### Natural Conversation

| Feature | Priority | Effort | Detail |
|---------|----------|--------|--------|
| Adaptive Response Length | 🟠 High | 0.5 day | [→](guides/features/ADAPTIVE_RESPONSE_LENGTH.md) |
| Conversational Repairs | 🟢 Quick | 0.5 day | [→](guides/features/CONVERSATIONAL_REPAIRS.md) |

### Latency Optimization

| Feature | Priority | Effort | Detail |
|---------|----------|--------|--------|
| ~~Pipeline Decoupling~~ | ✅ Done | - | Implemented via Producer-Consumer in v1.5.0 |
| Phrase-level TTS | 🟠 High | 1 day | Split at commas (~200ms gain) |

---

## 🔮 Later (Future)

Ideas and direction. Not committed, order may change.

### Voice Quality
- [ ] Voice Prosody & Warmth ([detail](guides/features/VOICE_PROSODY_WARMTH.md))
- [ ] Echo Cancellation (speaker mode support)
- [ ] Full-Duplex Architecture (listen while speaking)

### Scale & Performance  
- [ ] MIG GPU Partitioning ([ADR-002](decisions/ADR-002-gpu-partitioning.md))
- [ ] gRPC Compression
- [ ] Circuit Breaker

### Production Hardening
- [ ] TLS for gRPC
- [ ] API Authentication  
- [ ] Multi-language (Hindi)
- [ ] OpenTelemetry Tracing
- [ ] Alerting (PagerDuty/Slack)

### Testing
- [ ] Endurance testing (4-8 hour runs)
- [ ] Component isolation tests
- [ ] Failure injection

---

## ✅ Done (Recent)

Completed in last 30 days. Full history in [CHANGELOG.md](../CHANGELOG.md).

| Version | Date | Highlights |
|---------|------|------------|
| **1.6.0** | 2026-01-10 | Barge-in support with Hot-Cut pattern ([Feature](guides/features/BARGE_IN_SUPPORT.md)) |
| 1.5.0 | 2026-01-09 | Filler audio with First-Chunk Timeout pattern ([Feature](guides/features/FILLER_AUDIO_ACKNOWLEDGMENT.md)) |
| 1.4.0 | 2026-01-07 | Conversation memory with Redis session store ([ADR-003](decisions/ADR-003-conversation-memory.md)) |
| 1.3.0 | 2026-01-06 | Natural conversation system prompt |
| 1.2.0 | 2026-01-06 | Swap LLM to Qwen 2.5 7B |
| 1.1.1 | 2026-01-05 | Fix PV/PVC, MIG support |
| 1.0.0 | 2026-01-04 | Full NIM stack (Parakeet 1.1B ASR + Magpie TTS) |

---

## Feature Detail Pages

All features have detailed implementation specs in `docs/guides/features/`:

| Feature | Status | Page |
|---------|--------|------|
| System Prompt | ✅ Done (v1.3.0) | [CONVERSATIONAL_SYSTEM_PROMPT.md](guides/features/CONVERSATIONAL_SYSTEM_PROMPT.md) |
| Conversation Memory | ✅ Done (v1.4.0) | [CONVERSATION_MEMORY.md](guides/features/CONVERSATION_MEMORY.md) |
| Filler Audio | ✅ Done (v1.5.0) | [FILLER_AUDIO_ACKNOWLEDGMENT.md](guides/features/FILLER_AUDIO_ACKNOWLEDGMENT.md) |
| Barge-In | ✅ Done (v1.6.0) | [BARGE_IN_SUPPORT.md](guides/features/BARGE_IN_SUPPORT.md) |
| Adaptive Length | 📋 Planned | [ADAPTIVE_RESPONSE_LENGTH.md](guides/features/ADAPTIVE_RESPONSE_LENGTH.md) |
| Voice Prosody | 📋 Planned | [VOICE_PROSODY_WARMTH.md](guides/features/VOICE_PROSODY_WARMTH.md) |
| Conversational Repairs | 📋 Planned | [CONVERSATIONAL_REPAIRS.md](guides/features/CONVERSATIONAL_REPAIRS.md) |
| Thread Pool Analysis | ✅ Done | [THREAD_POOL_STARVATION_ANALYSIS.md](guides/features/THREAD_POOL_STARVATION_ANALYSIS.md) |

---

## Decision Records

Architecture decisions documented in `docs/decisions/`:

- [ADR-001: NIM Migration](decisions/ADR-001-nim-migration.md) - Why we moved from Riva SDK to NIMs
- [ADR-002: GPU Partitioning](decisions/ADR-002-gpu-partitioning.md) - MIG strategy for GPU efficiency
- [ADR-003: Conversation Memory](decisions/ADR-003-conversation-memory.md) - Redis session store for multi-turn context

---

## How to Contribute

1. Check **Now** section for active work
2. Pick from **Next** if Now is clear
3. Read the feature detail page before starting
4. Update this roadmap when starting/completing work

