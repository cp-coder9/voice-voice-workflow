# Project Roadmap

> **Last Updated**: 2026-01-06  
> **Current Version**: 1.0.0 (Full NIM Stack)

## Overview

Voice-to-Voice is production-ready with full NIM stack (ASR + LLM + TTS). Current focus: **making conversations feel natural**, not robotic.

**Status**: See [STATUS.md](STATUS.md) for what's working today.  
**History**: See [CHANGELOG.md](../CHANGELOG.md) for version history.

---

## 🔥 Now (Active Development)

What we're working on right now.

| Feature | Priority | Effort | Owner | Detail |
|---------|----------|--------|-------|--------|
| Conversation Memory | 🔴 Critical | 1 day | - | [→](guides/features/CONVERSATION_MEMORY.md) |
| Conversational System Prompt | 🔴 Critical | 2 hrs | - | [→](guides/features/CONVERSATIONAL_SYSTEM_PROMPT.md) |

### Why These First?

1. **Conversation Memory** - Without this, every turn is stateless. Users can't say "What about X?" referring to previous context. This is the #1 reason conversations feel robotic.

2. **System Prompt** - Quick config change that immediately improves response quality. No code needed.

---

## 📅 Next (This Month)

Prioritized backlog. Will pick up after "Now" items complete.

### Natural Conversation

| Feature | Priority | Effort | Detail |
|---------|----------|--------|--------|
| Filler Audio | 🔴 Critical | 0.5 day | [→](guides/features/FILLER_AUDIO_ACKNOWLEDGMENT.md) |
| Barge-In Support | 🔴 Critical | 2-3 days | [→](guides/features/BARGE_IN_SUPPORT.md) |
| Adaptive Response Length | 🟠 High | 0.5 day | [→](guides/features/ADAPTIVE_RESPONSE_LENGTH.md) |
| Conversational Repairs | 🟢 Quick | 0.5 day | [→](guides/features/CONVERSATIONAL_REPAIRS.md) |

### Latency Optimization

| Feature | Priority | Effort | Detail |
|---------|----------|--------|--------|
| Pipeline Decoupling | 🔴 Critical | 2-3 days | LLM→TTS async queue (~400ms gain) |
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
| **1.0.0** | 2026-01-04 | Full NIM stack (Parakeet 1.1B ASR + Magpie TTS) |
| 0.6.0 | 2025-12-31 | LLM parameter optimization (max_tokens, temperature) |
| 0.5.0 | 2025-12-30 | HPA with custom metrics (Prometheus Adapter) |

---

## Feature Detail Pages

All features have detailed implementation specs in `docs/guides/features/`:

| Feature | Status | Page |
|---------|--------|------|
| Conversation Memory | 📋 Planned | [CONVERSATION_MEMORY.md](guides/features/CONVERSATION_MEMORY.md) |
| System Prompt | 📋 Planned | [CONVERSATIONAL_SYSTEM_PROMPT.md](guides/features/CONVERSATIONAL_SYSTEM_PROMPT.md) |
| Filler Audio | 📋 Planned | [FILLER_AUDIO_ACKNOWLEDGMENT.md](guides/features/FILLER_AUDIO_ACKNOWLEDGMENT.md) |
| Barge-In | 📋 Planned | [BARGE_IN_SUPPORT.md](guides/features/BARGE_IN_SUPPORT.md) |
| Adaptive Length | 📋 Planned | [ADAPTIVE_RESPONSE_LENGTH.md](guides/features/ADAPTIVE_RESPONSE_LENGTH.md) |
| Voice Prosody | 📋 Planned | [VOICE_PROSODY_WARMTH.md](guides/features/VOICE_PROSODY_WARMTH.md) |
| Conversational Repairs | 📋 Planned | [CONVERSATIONAL_REPAIRS.md](guides/features/CONVERSATIONAL_REPAIRS.md) |
| Thread Pool Analysis | ✅ Done | [THREAD_POOL_STARVATION_ANALYSIS.md](guides/features/THREAD_POOL_STARVATION_ANALYSIS.md) |

---

## Decision Records

Architecture decisions documented in `docs/decisions/`:

- [ADR-001: NIM Migration](decisions/ADR-001-nim-migration.md) - Why we moved from Riva SDK to NIMs
- [ADR-002: GPU Partitioning](decisions/ADR-002-gpu-partitioning.md) - MIG strategy for GPU efficiency

---

## How to Contribute

1. Check **Now** section for active work
2. Pick from **Next** if Now is clear
3. Read the feature detail page before starting
4. Update this roadmap when starting/completing work

