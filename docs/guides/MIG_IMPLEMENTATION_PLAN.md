# MIG Implementation Plan for ASR/TTS GPU Consolidation

**Status**: ⏸️ DEFERRED  
**Date**: 2026-01-04  
**Related**: [ADR-002: GPU Partitioning](../decisions/ADR-002-gpu-partitioning.md)

> ⚠️ **DEFERRED**: MIG via Kubernetes is complex with Bright Cluster Manager (BCM).
> BCM's `nv-hostengine` daemon keeps GPUs busy, preventing MIG mode changes.
> 
> **If MIG is needed later**, use one of these approaches:
> 1. **BCM Native**: Configure via `cmsh` during maintenance window
> 2. **Node Reboot**: Run `nvidia-smi -mig 1` and reboot node
> 
> See [ADR-002](../decisions/ADR-002-gpu-partitioning.md) for full analysis.

---

## Executive Summary

This document outlines the step-by-step plan to consolidate ASR and TTS NIMs onto a single GPU using NVIDIA Multi-Instance GPU (MIG) technology, freeing up a GPU for LLM scaling.

### Current State

```
┌─────────────────────────────────────────────────────────────┐
│                 3x NVIDIA A100 80GB PCIe                     │
├─────────────────────────────────────────────────────────────┤
│ GPU 0: LLM NIM (Llama 3.1 8B)      [73.2 GB / 80 GB] 91% ✅ │
│ GPU 1: ASR NIM (Parakeet 1.1B)     [9.6 GB / 80 GB]  12% ❌ │
│ GPU 2: TTS NIM (Magpie)            [13.4 GB / 80 GB] 17% ❌ │
├─────────────────────────────────────────────────────────────┤
│ Wasted VRAM: 137 GB (57%)                                    │
│ LLM Scaling: Impossible (no free GPU)                        │
└─────────────────────────────────────────────────────────────┘
```

### Target State

```
┌─────────────────────────────────────────────────────────────┐
│                 3x NVIDIA A100 80GB PCIe                     │
├─────────────────────────────────────────────────────────────┤
│ GPU 0: LLM NIM (Full GPU)          [73.2 GB / 80 GB] 91% ✅ │
│ GPU 1: MIG 3g.40gb × 2                                       │
│        ├── Instance 0: ASR NIM     [9.6 GB / 40 GB]  24% ✅ │
│        └── Instance 1: TTS NIM     [13.4 GB / 40 GB] 34% ✅ │
│ GPU 2: FREE (LLM replica for HPA)  [0 GB / 80 GB]    0%     │
├─────────────────────────────────────────────────────────────┤
│ Efficiency: 96.2 GB used / 200 GB available = 48%            │
│ LLM Scaling: Possible (GPU 2 available for HPA) ✅           │
└─────────────────────────────────────────────────────────────┘
```

---

## System Discovery

### Hardware

| Property | Value |
|----------|-------|
| GPU Model | NVIDIA A100 80GB PCIe |
| GPU Count | 3 |
| MIG Status | Currently Disabled (all GPUs) |
| Worker Node | node001 |

### GPU UUIDs

| GPU | UUID | Current Workload |
|-----|------|------------------|
| 0 | `GPU-9c2c402d-b3a3-aa2f-898c-3a144b23004a` | LLM NIM |
| 1 | `GPU-0403ce1e-3871-6924-ea4a-2c3053421a7b` | ASR NIM |
| 2 | `GPU-f41f1fde-aab6-cce0-11b4-7ff746e6803c` | TTS NIM |

### MIG Profiles (A100 80GB)

| Profile | Memory | Instances/GPU | SMs | Use Case |
|---------|--------|---------------|-----|----------|
| `1g.10gb` | 9.5 GB | 7 | 14 | Small models |
| `2g.20gb` | 19.5 GB | 3 | 28 | Medium models |
| **`3g.40gb`** | **39.25 GB** | **2** | **42** | **ASR + TTS** ✅ |
| `4g.40gb` | 39.25 GB | 1 | 56 | Single larger model |
| `7g.80gb` | 79.0 GB | 1 | 98 | Full GPU |

### GPU Operator Status

| Component | Status |
|-----------|--------|
| GPU Operator | v25.3.3 ✅ |
| MIG Manager | Enabled ✅ |
| Current Strategy | `single` (all GPUs same config) |
| Default Config | `all-disabled` |

---

## Technical Challenge

### The Problem

The GPU Operator's current strategy is `single`, meaning all GPUs must have the same MIG configuration. We need a **mixed** configuration:

| GPU | Desired State | Reason |
|-----|---------------|--------|
| GPU 0 | MIG **Disabled** | LLM needs full 80GB |
| GPU 1 | MIG **Enabled** (2x 3g.40gb) | ASR + TTS shared |
| GPU 2 | MIG **Disabled** | Available for LLM scaling |

### Solution Options

#### Option A: Per-GPU MIG Configuration (Recommended)

Create a custom MIG config that specifies per-device settings:

```yaml
mig-configs:
  voice-workflow-mixed:
    # GPU 0: LLM - Full GPU (MIG disabled)
    - device-filter: ["GPU-9c2c402d-b3a3-aa2f-898c-3a144b23004a"]
      devices: all
      mig-enabled: false
    
    # GPU 1: ASR + TTS - MIG enabled with 2x 3g.40gb
    - device-filter: ["GPU-0403ce1e-3871-6924-ea4a-2c3053421a7b"]
      devices: all
      mig-enabled: true
      mig-devices:
        "3g.40gb": 2
    
    # GPU 2: LLM Scaling - Full GPU (MIG disabled)
    - device-filter: ["GPU-f41f1fde-aab6-cce0-11b4-7ff746e6803c"]
      devices: all
      mig-enabled: false
```

#### Option B: Manual MIG Configuration

Configure MIG directly on node001 without GPU Operator management:

```bash
# On node001:
# Enable MIG on GPU 1 only
nvidia-smi -i 1 -mig 1
nvidia-smi mig -i 1 -cgi 9,9 -C  # Two 3g.40gb instances
```

**Recommendation**: Option A for reproducibility and GitOps compatibility.

---

## Implementation Phases

### Phase 1: Preparation & Backup ⏱️ 30 min

**Objective**: Ensure we can rollback and document current state.

#### Steps

- [ ] 1.1 Document current GPU state
- [ ] 1.2 Backup current NIM manifests
- [ ] 1.3 Scale down all GPU workloads
- [ ] 1.4 Verify cluster health

#### Commands

```bash
# 1.1 Document current state
ssh node001 "nvidia-smi -L && nvidia-smi --query-gpu=index,mig.mode.current --format=csv"

# 1.2 Backup manifests
mkdir -p backups/pre-mig
kubectl get nimservice -n voice-workflow -o yaml > backups/pre-mig/nimservices.yaml
kubectl get deployment -n voice-workflow -o yaml > backups/pre-mig/deployments.yaml

# 1.3 Scale down workloads
kubectl scale deployment asr-nim --replicas=0 -n voice-workflow
kubectl scale deployment tts-nim --replicas=0 -n voice-workflow
kubectl scale deployment meta-llama3-8b-instruct --replicas=0 -n voice-workflow
kubectl scale deployment voice-gateway-gateway --replicas=0 -n voice-workflow

# 1.4 Wait for pods to terminate
kubectl wait --for=delete pod -l app=asr-nim -n voice-workflow --timeout=120s
kubectl wait --for=delete pod -l app=tts-nim -n voice-workflow --timeout=120s
```

#### Checkpoint

- [ ] All GPU pods terminated
- [ ] No GPUs in use: `nvidia-smi` shows no processes
- [ ] Backup files created

---

### Phase 2: Create Custom MIG Configuration ⏱️ 15 min

**Objective**: Create and apply custom MIG config for voice-workflow.

#### Steps

- [ ] 2.1 Create MIG config manifest
- [ ] 2.2 Apply config to GPU Operator ConfigMap
- [ ] 2.3 Verify config registered

#### Files to Create

**`k8s/infra/mig-config.yaml`**:

```yaml
# Custom MIG Configuration for Voice Workflow
# GPU 0: LLM (full GPU)
# GPU 1: ASR + TTS (2x 3g.40gb MIG instances)
# GPU 2: LLM scaling (full GPU)
#
# Apply: kubectl apply -f k8s/infra/mig-config.yaml
# Activate: kubectl label node node001 nvidia.com/mig.config=voice-workflow-mixed --overwrite

apiVersion: v1
kind: ConfigMap
metadata:
  name: voice-workflow-mig-config
  namespace: gpu-operator
data:
  config.yaml: |
    version: v1
    mig-configs:
      voice-workflow-mixed:
        # GPU 0: LLM NIM - Full GPU (MIG disabled)
        - device-filter: ["GPU-9c2c402d-b3a3-aa2f-898c-3a144b23004a"]
          devices: [0]
          mig-enabled: false
        
        # GPU 1: ASR + TTS - MIG enabled with 2x 3g.40gb
        - device-filter: ["GPU-0403ce1e-3871-6924-ea4a-2c3053421a7b"]
          devices: [0]
          mig-enabled: true
          mig-devices:
            "3g.40gb": 2
        
        # GPU 2: LLM Scaling - Full GPU (MIG disabled)
        - device-filter: ["GPU-f41f1fde-aab6-cce0-11b4-7ff746e6803c"]
          devices: [0]
          mig-enabled: false
```

#### Commands

```bash
# 2.1 Create the MIG config
kubectl apply -f k8s/infra/mig-config.yaml

# 2.2 Patch the default config to include our custom config
# (Alternative: Update ClusterPolicy to use our ConfigMap)
kubectl get configmap default-mig-parted-config -n gpu-operator -o yaml > /tmp/mig-config-backup.yaml

# 2.3 Verify
kubectl get configmap -n gpu-operator | grep mig
```

---

### Phase 3: Enable MIG on GPU 1 ⏱️ 20 min

**Objective**: Enable MIG mode on GPU 1 and create instances.

#### Steps

- [ ] 3.1 Label node to trigger MIG configuration
- [ ] 3.2 Wait for MIG manager to apply config
- [ ] 3.3 Verify MIG instances created

#### Option A: Via GPU Operator (Preferred)

```bash
# 3.1 Label node to activate MIG config
kubectl label node node001 nvidia.com/mig.config=voice-workflow-mixed --overwrite

# 3.2 Watch MIG manager logs
kubectl logs -f -n gpu-operator -l app=nvidia-mig-manager

# 3.3 Verify MIG status
ssh node001 "nvidia-smi mig -lgi"
```

#### Option B: Manual Configuration (Fallback)

If GPU Operator doesn't support per-GPU config:

```bash
# On node001:
# 3.1 Enable MIG mode on GPU 1
sudo nvidia-smi -i 1 -mig 1

# 3.2 Reset GPU (required after enabling MIG)
# WARNING: This requires GPU reset or node reboot
sudo nvidia-smi -i 1 --gpu-reset

# 3.3 Create GPU instances
sudo nvidia-smi mig -i 1 -cgi 9,9 -C

# 3.4 Verify
nvidia-smi mig -lgi
nvidia-smi -L
```

#### Checkpoint

- [ ] GPU 1 shows MIG enabled
- [ ] Two MIG instances created (3g.40gb each)
- [ ] GPU 0 and GPU 2 remain MIG disabled
- [ ] Kubernetes sees MIG resources: `kubectl get nodes -o yaml | grep mig`

---

### Phase 4: Update NIM Manifests ⏱️ 30 min

**Objective**: Update ASR and TTS deployments to use MIG instances.

#### Steps

- [ ] 4.1 Update ASR NIM to use MIG resource
- [ ] 4.2 Update TTS NIM to use MIG resource
- [ ] 4.3 Deploy updated manifests

#### Updated Manifests

**`k8s/infra/asr-nim.yaml`** (changes):

```yaml
spec:
  resources:
    limits:
      # Changed from nvidia.com/gpu: "1"
      nvidia.com/mig-3g.40gb: "1"
    requests:
      cpu: "2"
      memory: 8Gi
```

**`k8s/infra/tts-nim.yaml`** (changes):

```yaml
spec:
  resources:
    limits:
      # Changed from nvidia.com/gpu: "1"
      nvidia.com/mig-3g.40gb: "1"
    requests:
      cpu: "2"
      memory: 8Gi
```

#### Commands

```bash
# 4.1 Apply updated manifests
kubectl apply -f k8s/infra/asr-nim.yaml
kubectl apply -f k8s/infra/tts-nim.yaml

# 4.2 Verify scheduling
kubectl get pods -n voice-workflow -w

# 4.3 Check GPU assignment
kubectl describe pod -n voice-workflow -l app=asr-nim | grep -A5 "Limits"
kubectl describe pod -n voice-workflow -l app=tts-nim | grep -A5 "Limits"
```

#### Checkpoint

- [ ] ASR NIM running on MIG instance
- [ ] TTS NIM running on MIG instance
- [ ] Both share GPU 1

---

### Phase 5: Restore LLM and Gateway ⏱️ 15 min

**Objective**: Bring back LLM and Gateway services.

#### Steps

- [ ] 5.1 Scale up LLM NIM (GPU 0)
- [ ] 5.2 Scale up Gateway
- [ ] 5.3 Verify E2E flow

#### Commands

```bash
# 5.1 Scale up LLM
kubectl scale deployment meta-llama3-8b-instruct --replicas=1 -n voice-workflow

# 5.2 Wait for LLM ready
kubectl wait --for=condition=available deployment/meta-llama3-8b-instruct -n voice-workflow --timeout=600s

# 5.3 Scale up Gateway
kubectl scale deployment voice-gateway-gateway --replicas=1 -n voice-workflow

# 5.4 Quick smoke test
cd services/voice-gateway
python -m tests.test_mic_client --quick
```

#### Checkpoint

- [ ] LLM NIM running on GPU 0
- [ ] Gateway healthy
- [ ] E2E test passes

---

### Phase 6: Validation & Load Testing ⏱️ 30 min

**Objective**: Verify performance is acceptable with MIG.

#### Steps

- [ ] 6.1 Run baseline load test
- [ ] 6.2 Compare latency metrics
- [ ] 6.3 Test LLM scaling

#### Commands

```bash
# 6.1 Run load test
cd services/voice-gateway
python -m tests.load_test --scenario medium --duration 120

# 6.2 Check GPU utilization
ssh node001 "nvidia-smi dmon -s u -d 1 -c 60"

# 6.3 Test HPA scaling (should now use GPU 2)
kubectl get hpa -n voice-workflow
# Trigger scale with heavy load
python -m tests.load_test --scenario heavy --duration 180
```

#### Expected Results

| Metric | Before MIG | After MIG | Acceptable? |
|--------|------------|-----------|-------------|
| ASR Latency P50 | ~800ms | <1000ms | < 25% increase |
| TTS Latency P50 | ~600ms | <800ms | < 33% increase |
| E2E P50 | ~1300ms | <1600ms | < 25% increase |
| Success Rate | 100% | 100% | Must be 100% |

#### Checkpoint

- [ ] Load test passes
- [ ] Latency within acceptable range
- [ ] LLM can scale to 2 replicas

---

### Phase 7: Documentation & Commit ⏱️ 15 min

**Objective**: Document changes and commit.

#### Steps

- [ ] 7.1 Update CHANGELOG.md
- [ ] 7.2 Update ROADMAP.md
- [ ] 7.3 Update architecture diagrams
- [ ] 7.4 Commit and tag

#### Commit Message

```
feat(infra): Enable MIG for ASR/TTS GPU consolidation

- Configured GPU 1 with 2x 3g.40gb MIG instances
- ASR NIM and TTS NIM now share single GPU
- GPU 2 freed for LLM HPA scaling (1→2 replicas)
- Created k8s/infra/mig-config.yaml for reproducibility

Performance impact:
- ASR/TTS latency: <25% increase (acceptable)
- LLM scaling: Now possible with GPU 2

Closes #XXX
```

---

## Rollback Plan

### If MIG Fails

```bash
# 1. Scale down all workloads
kubectl scale deployment asr-nim tts-nim --replicas=0 -n voice-workflow

# 2. Remove MIG label
kubectl label node node001 nvidia.com/mig.config- --overwrite

# 3. Or manually disable MIG
ssh node001 "sudo nvidia-smi -i 1 -mig 0"

# 4. Restore original manifests
kubectl apply -f backups/pre-mig/nimservices.yaml

# 5. Scale back up
kubectl scale deployment asr-nim tts-nim --replicas=1 -n voice-workflow
```

---

## Scripts

### `scripts/setup_mig.sh`

```bash
#!/bin/bash
# MIG Configuration Script for Voice Workflow
# Creates 2x 3g.40gb MIG instances on GPU 1 for ASR + TTS

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
NAMESPACE="voice-workflow"
GPU_NODE="node001"

echo "═══════════════════════════════════════════════════════════"
echo "  MIG Configuration for Voice Workflow"
echo "═══════════════════════════════════════════════════════════"

# Phase 1: Pre-flight checks
echo ""
echo "📋 Phase 1: Pre-flight Checks"
echo "────────────────────────────────────────────────────────────"

echo "Checking GPU status..."
ssh ${GPU_NODE} "nvidia-smi --query-gpu=index,name,mig.mode.current --format=csv"

echo ""
echo "Current GPU workloads:"
kubectl get pods -n ${NAMESPACE} -o custom-columns="NAME:.metadata.name,GPU:.spec.containers[*].resources.limits.nvidia\.com/gpu"

# Phase 2: Scale down workloads
echo ""
echo "🔽 Phase 2: Scaling Down Workloads"
echo "────────────────────────────────────────────────────────────"

read -p "Scale down all GPU workloads? (y/N) " confirm
if [[ "$confirm" != "y" && "$confirm" != "Y" ]]; then
    echo "Aborted."
    exit 1
fi

kubectl scale deployment asr-nim --replicas=0 -n ${NAMESPACE}
kubectl scale deployment tts-nim --replicas=0 -n ${NAMESPACE}
kubectl scale deployment meta-llama3-8b-instruct --replicas=0 -n ${NAMESPACE}
kubectl scale deployment voice-gateway-gateway --replicas=0 -n ${NAMESPACE}

echo "Waiting for pods to terminate..."
sleep 10
kubectl get pods -n ${NAMESPACE}

# Phase 3: Apply MIG configuration
echo ""
echo "⚙️  Phase 3: Applying MIG Configuration"
echo "────────────────────────────────────────────────────────────"

# Apply custom MIG config
kubectl apply -f ${PROJECT_ROOT}/k8s/infra/mig-config.yaml

# Label node to activate
kubectl label node ${GPU_NODE} nvidia.com/mig.config=voice-workflow-mixed --overwrite

echo "Waiting for MIG manager to apply configuration..."
sleep 30

# Verify MIG status
echo ""
echo "MIG Status:"
ssh ${GPU_NODE} "nvidia-smi mig -lgi 2>/dev/null || echo 'MIG not yet configured'"

# Phase 4: Update NIM manifests
echo ""
echo "📝 Phase 4: Updating NIM Manifests"
echo "────────────────────────────────────────────────────────────"

kubectl apply -f ${PROJECT_ROOT}/k8s/infra/asr-nim.yaml
kubectl apply -f ${PROJECT_ROOT}/k8s/infra/tts-nim.yaml

# Phase 5: Restore services
echo ""
echo "🔼 Phase 5: Restoring Services"
echo "────────────────────────────────────────────────────────────"

kubectl scale deployment meta-llama3-8b-instruct --replicas=1 -n ${NAMESPACE}

echo "Waiting for LLM NIM to be ready..."
kubectl wait --for=condition=available deployment/meta-llama3-8b-instruct -n ${NAMESPACE} --timeout=600s

kubectl scale deployment voice-gateway-gateway --replicas=1 -n ${NAMESPACE}

echo ""
echo "✅ MIG Configuration Complete!"
echo "════════════════════════════════════════════════════════════"
echo ""
echo "GPU Allocation:"
kubectl get pods -n ${NAMESPACE} -o custom-columns="NAME:.metadata.name,GPU:.spec.containers[*].resources.limits.nvidia\.com/gpu,MIG:.spec.containers[*].resources.limits.nvidia\.com/mig-3g\.40gb"

echo ""
echo "Next steps:"
echo "  1. Run E2E test: cd services/voice-gateway && python -m tests.test_mic_client"
echo "  2. Run load test: python -m tests.load_test --scenario medium"
```

---

## Risk Assessment

| Risk | Likelihood | Impact | Mitigation |
|------|------------|--------|------------|
| NIMs don't support MIG | Medium | High | Test before committing; rollback ready |
| Performance degradation | Low | Medium | Benchmark before/after; accept <25% increase |
| MIG manager fails | Low | Medium | Manual fallback configuration |
| GPU Operator incompatible | Low | Medium | Manual MIG setup via SSH |
| Node reboot required | Possible | Medium | Schedule maintenance window |

---

## References

- [NVIDIA MIG User Guide](https://docs.nvidia.com/datacenter/tesla/mig-user-guide/)
- [GPU Operator MIG Support](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/latest/gpu-sharing.html)
- [A100 MIG Profiles](https://docs.nvidia.com/datacenter/tesla/mig-user-guide/#supported-profiles)
- [kubernetes-sigs/nvidia-device-plugin MIG](https://github.com/NVIDIA/k8s-device-plugin#deployment-via-helm)

---

## Changelog

| Date | Author | Change |
|------|--------|--------|
| 2026-01-04 | Platform Team | Initial plan created |

