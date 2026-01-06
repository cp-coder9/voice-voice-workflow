# MIG Deployment Guide for Voice Workflow

**Status**: ✅ Active  
**Last Updated**: 2026-01-05

---

## ⚠️ IMPORTANT ASSUMPTIONS

**This deployment assumes MIG is already provisioned on the GPU node.**

Before running `./scripts/deploy_mig.sh`, ensure:

1. **GPU 0**: MIG Enabled with 2x `3g.40gb` instances
2. **GPU 1**: MIG Disabled (full GPU)
3. **GPU 2**: MIG Disabled (full GPU)

To configure MIG, see: [MIG_SETUP.md](MIG_SETUP.md)

---

## Overview

### Standard Deployment (3 GPUs)

```
┌─────────────────────────────────────────────────────────────┐
│                 3x NVIDIA A100 80GB PCIe                     │
├─────────────────────────────────────────────────────────────┤
│ GPU 0: ASR NIM (Parakeet 1.1B)     [9.6 GB / 80 GB]  12% ❌ │
│ GPU 1: TTS NIM (Magpie)            [13.4 GB / 80 GB] 17% ❌ │
│ GPU 2: LLM NIM (Llama 3.1 8B)      [73.2 GB / 80 GB] 91% ✅ │
├─────────────────────────────────────────────────────────────┤
│ Total VRAM Used: 96.2 GB / 240 GB (40%)                     │
│ Wasted VRAM: 143.8 GB (60%) 🔴                              │
│ Free GPUs for scaling: 0                                     │
└─────────────────────────────────────────────────────────────┘
```

### MIG Deployment (Optimized)

```
┌─────────────────────────────────────────────────────────────┐
│                 3x NVIDIA A100 80GB PCIe                     │
├─────────────────────────────────────────────────────────────┤
│ GPU 0: MIG Enabled (2x 3g.40gb instances)                    │
│        ┌─────────────────┬─────────────────┐                │
│        │  Instance 0     │  Instance 1     │                │
│        │  ASR NIM        │  TTS NIM        │                │
│        │  10GB / 40GB    │  14GB / 40GB    │                │
│        └─────────────────┴─────────────────┘                │
├─────────────────────────────────────────────────────────────┤
│ GPU 1: LLM NIM (Llama 3.1 8B)      [73.2 GB / 80 GB] 91% ✅ │
├─────────────────────────────────────────────────────────────┤
│ GPU 2: FREE (Available for LLM scaling)              🆓     │
└─────────────────────────────────────────────────────────────┘

Benefits:
  ✅ ASR + TTS share 1 GPU instead of 2
  ✅ GPU 2 freed for LLM HPA scaling (1→2 replicas)
  ✅ Hardware-level isolation (no interference)
  ✅ 67% memory efficiency (up from 40%)
```

---

## Deployment Options

### Option A: MIG Deployment (Recommended)

**When to use**: Production environments where LLM scaling is needed.

```bash
# 1. Configure MIG first (one-time, requires node reboot)
# See: docs/guides/MIG_SETUP.md

# 2. Deploy services
./scripts/deploy_mig.sh

# 3. Deploy gateway
./scripts/deploy_gateway.sh
```

### Option B: Standard Deployment

**When to use**: Development, testing, or when MIG is not available.

```bash
# Deploy services (each NIM gets full GPU)
./scripts/deploy_standard.sh

# Deploy gateway
./scripts/deploy_gateway.sh
```

---

## Scripts Reference

| Script | Description | GPU Usage |
|--------|-------------|-----------|
| `deploy_mig.sh` | Deploy with MIG configuration | ASR+TTS on MIG, LLM on full GPU |
| `deploy_standard.sh` | Deploy without MIG | Each NIM on full GPU |
| `deploy_gateway.sh` | Deploy voice gateway | No GPU |

### Script Options

```bash
# MIG Deployment
./scripts/deploy_mig.sh              # Deploy all (ASR, TTS, LLM)
./scripts/deploy_mig.sh --asr-only   # Deploy only ASR
./scripts/deploy_mig.sh --tts-only   # Deploy only TTS
./scripts/deploy_mig.sh --llm-only   # Deploy only LLM
./scripts/deploy_mig.sh --skip-llm   # Deploy ASR + TTS only
./scripts/deploy_mig.sh --status     # Show status

# Standard Deployment
./scripts/deploy_standard.sh         # Deploy all
./scripts/deploy_standard.sh --status
```

---

## Kubernetes Manifests

### MIG Manifests

| File | Resource Request | Description |
|------|------------------|-------------|
| `k8s/infra/asr-nim-mig.yaml` | `nvidia.com/mig-3g.40gb: 1` | ASR on MIG instance |
| `k8s/infra/tts-nim-mig.yaml` | `nvidia.com/mig-3g.40gb: 1` | TTS on MIG instance |
| `k8s/infra/nim-llm.yaml` | `nvidia.com/gpu: 1` | LLM on full GPU |

### Standard Manifests

| File | Resource Request | Description |
|------|------------------|-------------|
| `k8s/infra/asr-nim.yaml` | `nvidia.com/gpu: 1` | ASR on full GPU |
| `k8s/infra/tts-nim.yaml` | `nvidia.com/gpu: 1` | TTS on full GPU |
| `k8s/infra/nim-llm.yaml` | `nvidia.com/gpu: 1` | LLM on full GPU |

---

## Verification

### Check MIG Status

```bash
# On GPU node
ssh node001 "nvidia-smi mig -lgi"

# In Kubernetes
kubectl get node node001 -o jsonpath='{.status.allocatable}' | jq | grep mig
```

### Check Deployment Status

```bash
# NIMService status
kubectl get nimservice -n voice-workflow

# Pod GPU allocation
kubectl get pods -n voice-workflow -o custom-columns="\
NAME:.metadata.name,\
GPU:.spec.containers[*].resources.limits.nvidia\.com/gpu,\
MIG:.spec.containers[*].resources.limits.nvidia\.com/mig-3g\.40gb"
```

---

## Troubleshooting

### Pods stuck in Pending

**Cause**: MIG resources not available

```bash
# Check if MIG resources exist
kubectl describe node node001 | grep -A5 "Allocatable"

# If nvidia.com/mig-3g.40gb is 0, MIG is not configured
# See: docs/guides/MIG_SETUP.md
```

### Wrong GPU assigned

Kubernetes scheduler picks any available MIG instance. Both ASR and TTS get isolated instances regardless of which specific MIG device they land on.

### Performance issues

MIG instances have dedicated SMs and memory bandwidth. If latency is higher than expected:

1. Check if TensorRT engines were rebuilt (first run takes 10-30 min)
2. Verify no other processes on the MIG instances: `nvidia-smi`

---

## References

- [MIG Setup Guide](MIG_SETUP.md)
- [NVIDIA MIG User Guide](https://docs.nvidia.com/datacenter/tesla/mig-user-guide/)
- [ADR-002: GPU Partitioning](../decisions/ADR-002-gpu-partitioning.md)
