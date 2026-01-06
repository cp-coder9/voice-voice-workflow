# MIG Setup Guide

**Status**: Active  
**Last Updated**: 2026-01-05

This guide explains how to configure MIG (Multi-Instance GPU) for the Voice Workflow deployment.

---

## Overview

MIG allows partitioning a single A100/H100 GPU into multiple isolated instances. For Voice Workflow:

```
┌─────────────────────────────────────────────────────────────┐
│                 3x NVIDIA A100 80GB PCIe                     │
├─────────────────────────────────────────────────────────────┤
│ GPU 0: MIG Enabled (2x 3g.40gb instances)                    │
│        ┌─────────────────┬─────────────────┐                │
│        │  3g.40gb (40GB) │  3g.40gb (40GB) │                │
│        │  ASR NIM        │  TTS NIM        │                │
│        │  (~10GB used)   │  (~14GB used)   │                │
│        └─────────────────┴─────────────────┘                │
├─────────────────────────────────────────────────────────────┤
│ GPU 1: Full GPU (MIG Disabled)                               │
│        LLM NIM (Llama 3.1 8B) - ~73GB used                   │
├─────────────────────────────────────────────────────────────┤
│ GPU 2: Full GPU (MIG Disabled) - FREE for scaling            │
└─────────────────────────────────────────────────────────────┘
```

**Benefits:**
- ASR + TTS share one GPU → frees GPU 2 for LLM scaling
- Better resource utilization (from 40% to 67%)
- Hardware-level isolation between ASR and TTS

---

## Prerequisites

- NVIDIA A100 or H100 GPU (MIG-capable)
- NVIDIA Driver 470+ with MIG support
- SSH access to GPU node with sudo privileges
- Cluster downtime window (MIG mode change requires GPU reset)

---

## Step 1: Check Current MIG Status

```bash
ssh node001

# Check MIG mode for all GPUs
nvidia-smi --query-gpu=index,name,mig.mode.current --format=csv

# Expected output (before MIG):
# index, name, mig.mode.current
# 0, NVIDIA A100 80GB PCIe, Disabled
# 1, NVIDIA A100 80GB PCIe, Disabled
# 2, NVIDIA A100 80GB PCIe, Disabled
```

---

## Step 2: Enable MIG Mode on GPU 0

```bash
# Enable MIG mode on GPU 0 only
sudo nvidia-smi -i 0 -mig 1

# Verify MIG is enabled (pending reboot)
nvidia-smi --query-gpu=index,mig.mode.current,mig.mode.pending --format=csv
```

> **Note**: MIG mode change requires a GPU reset. Reboot is the cleanest way.

---

## Step 3: Reboot Node

```bash
sudo reboot
```

Wait for node to come back online:

```bash
# From headnode
ssh node001 "nvidia-smi --query-gpu=index,mig.mode.current --format=csv"

# Expected output (after reboot):
# index, mig.mode.current
# 0, Enabled
# 1, Disabled
# 2, Disabled
```

---

## Step 4: Create MIG Instances

```bash
ssh node001

# Create 2x 3g.40gb instances on GPU 0
# Profile ID 9 = 3g.40gb (42 SMs, 40GB memory)
sudo nvidia-smi mig -i 0 -cgi 9,9 -C

# Verify instances
nvidia-smi mig -lgi
```

Expected output:
```
+-----------------------------------------------------------------------------+
| GPU instances:                                                              |
| GPU   Name             Profile  Instance   Placement    Size                |
|                          ID       ID       Start:Size   Memory-Usage        |
|=============================================================================|
|   0  MIG 3g.40gb          9        1          0:4       40192MiB / 40192MiB |
|   0  MIG 3g.40gb          9        2          4:4       40192MiB / 40192MiB |
+-----------------------------------------------------------------------------+
```

---

## Step 5: Verify MIG Resources in Kubernetes

Wait 1-2 minutes for the GPU device plugin to detect MIG instances:

```bash
# Check allocatable MIG resources on node
kubectl get node node001 -o jsonpath='{.status.allocatable}' | jq

# Should show:
# "nvidia.com/mig-3g.40gb": "2"
```

---

## Step 6: Create Storage Directories (One-Time)

Local PersistentVolumes require pre-existing directories on the node:

```bash
ssh node001

# Create storage directories for NIM model caches
sudo mkdir -p /mnt/nim-models/voice-workflow   # LLM NIM cache
sudo mkdir -p /mnt/nim-models/tts-nim          # TTS NIM cache  
sudo mkdir -p /mnt/riva-models/voice-workflow  # ASR NIM cache

# Set permissions
sudo chmod -R 777 /mnt/nim-models /mnt/riva-models

# Verify
ls -la /mnt/nim-models/ /mnt/riva-models/
```

> **Note**: This is a one-time setup. Directories persist across deployments and PV/PVC recreation.

---

## Step 7: Deploy Voice Workflow with MIG

```bash
cd voice-voice-workflow
./scripts/deploy_mig.sh
```

---

## MIG Profiles Reference (A100 80GB)

| Profile | Memory | SMs | Max Instances | Use Case |
|---------|--------|-----|---------------|----------|
| 1g.10gb | 10 GB  | 14  | 7             | Small inference |
| 2g.20gb | 20 GB  | 28  | 3             | Medium models |
| **3g.40gb** | **40 GB** | **42** | **2** | **ASR + TTS** ✅ |
| 4g.40gb | 40 GB  | 56  | 1             | Single large model |
| 7g.80gb | 80 GB  | 98  | 1             | Full GPU |

---

## Rollback: Disable MIG

If you need to revert to full GPUs:

```bash
ssh node001

# Destroy MIG instances
sudo nvidia-smi mig -i 0 -dci
sudo nvidia-smi mig -i 0 -dgi

# Disable MIG mode
sudo nvidia-smi -i 0 -mig 0

# Reboot to apply
sudo reboot
```

Then deploy with standard configuration:
```bash
./scripts/deploy_standard.sh
```

---

## Troubleshooting

### MIG instances not visible in Kubernetes

```bash
# Restart GPU device plugin
kubectl delete pod -n gpu-operator -l app=nvidia-device-plugin-daemonset

# Wait 1-2 minutes, then check
kubectl get node node001 -o jsonpath='{.status.allocatable}' | jq | grep mig
```

### "Unable to determine MIG mode" error

GPU driver may need restart:
```bash
sudo systemctl restart nvidia-persistenced
```

### Pods stuck in Pending (no MIG resources)

Check if MIG instances exist:
```bash
ssh node001 "nvidia-smi mig -lgi"
```

If empty, create instances (Step 4).

---

## References

- [NVIDIA MIG User Guide](https://docs.nvidia.com/datacenter/tesla/mig-user-guide/)
- [A100 MIG Profiles](https://docs.nvidia.com/datacenter/tesla/mig-user-guide/#supported-profiles)
- [GPU Operator MIG Support](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/latest/gpu-sharing.html)

