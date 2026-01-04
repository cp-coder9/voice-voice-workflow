# ADR-002: GPU Partitioning Strategy for ASR/TTS NIMs

**Status**: Accepted (Deferred)  
**Date**: 2026-01-04  
**Updated**: 2026-01-04  
**Decision Makers**: Platform Team  
**Related**: [ADR-001-nim-migration.md](ADR-001-nim-migration.md)

## Decision

**Keep current 3-GPU configuration. Defer MIG implementation.**

MIG configuration via Kubernetes is complex in our Bright Cluster Manager (BCM) environment. The operational overhead outweighs the benefits at current scale. If MIG is needed in the future, configure it via BCM at the node level during a maintenance window.

---

## Context

### Current GPU Allocation (Post NIM Migration)

After completing the NIM migration (v1.0.0), our GPU allocation is:

```
┌────────────────────────────────────────────────────────────┐
│                    3x NVIDIA A100 80GB                      │
├────────────────────────────────────────────────────────────┤
│ GPU 0: LLM NIM (Llama 3.1 8B)                               │
│        Memory: 73.2 GB / 80 GB (91% used)                   │
│        ████████████████████████████████████████████████░░░ │
├────────────────────────────────────────────────────────────┤
│ GPU 1: ASR NIM (Parakeet 1.1B)                              │
│        Memory: 9.6 GB / 80 GB (12% used)                    │
│        ████░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░ │
├────────────────────────────────────────────────────────────┤
│ GPU 2: TTS NIM (Magpie)                                     │
│        Memory: 13.4 GB / 80 GB (17% used)                   │
│        ██████░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░ │
└────────────────────────────────────────────────────────────┘

Total VRAM Used: 96.2 GB / 240 GB (40%)
Wasted VRAM: 143.8 GB (60%) 🔴
```

### The Problem

| Component | Memory Used | GPU Allocated | Efficiency |
|-----------|-------------|---------------|------------|
| LLM NIM | 73.2 GB | 80 GB (1 GPU) | 91% ✅ |
| ASR NIM | 9.6 GB | 80 GB (1 GPU) | 12% ❌ |
| TTS NIM | 13.4 GB | 80 GB (1 GPU) | 17% ❌ |

**Key Insight**: ASR + TTS together use only **23 GB**, but occupy **160 GB** (2 full GPUs).

---

## Decision Drivers

1. **Cost Efficiency**: 60% GPU memory wasted
2. **Scalability**: Free GPU could enable LLM scaling (2 replicas)
3. **Resource Optimization**: Better utilization of expensive hardware
4. **Future Growth**: More headroom for additional models

---

## Options Analysis

### Option 1: MIG (Multi-Instance GPU) ⭐ Recommended

**What is MIG?**
- NVIDIA Multi-Instance GPU technology
- Physically partitions a single A100 into isolated GPU instances
- Each instance has dedicated memory, SMs, and cache
- Available on A100, A30, H100 GPUs

**MIG Profiles for A100 80GB:**

| Profile | SMs | Memory | Max Instances |
|---------|-----|--------|---------------|
| 1g.10gb | 1/7 | 10 GB | 7 |
| 2g.20gb | 2/7 | 20 GB | 3 |
| 3g.40gb | 3/7 | 40 GB | 2 |
| 4g.40gb | 4/7 | 40 GB | 1 |
| 7g.80gb | 7/7 | 80 GB | 1 (full GPU) |

**Proposed Configuration:**

```
┌────────────────────────────────────────────────────────────┐
│ GPU 0: LLM NIM (Full A100)                                  │
│        7g.80gb - 73 GB used                                 │
│        ████████████████████████████████████████████████░░░ │
├────────────────────────────────────────────────────────────┤
│ GPU 1: SHARED (MIG Partitioned)                             │
│        ┌─────────────────┬─────────────────┐               │
│        │  3g.40gb        │  3g.40gb        │               │
│        │  ASR NIM        │  TTS NIM        │               │
│        │  (10 GB used)   │  (14 GB used)   │               │
│        │  ████░░░░░░░░░░ │  █████░░░░░░░░░ │               │
│        └─────────────────┴─────────────────┘               │
├────────────────────────────────────────────────────────────┤
│ GPU 2: FREE (Available for LLM scaling)                     │
│        ░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░░ │
└────────────────────────────────────────────────────────────┘

New Utilization: 160 GB / 240 GB (67%) + 1 free GPU for scaling
```

**Pros:**
- ✅ Hardware-level isolation (no interference)
- ✅ Guaranteed memory bandwidth
- ✅ Native Kubernetes support (via GPU Operator)
- ✅ Frees up GPU for LLM scaling
- ✅ No code changes required

**Cons:**
- ❌ Requires GPU node restart to configure
- ❌ Fixed partitions (can't change dynamically)
- ❌ Only works on A100/A30/H100
- ❌ Some NIMs may not support MIG

**Implementation:**

```bash
# 1. Enable MIG mode (requires reboot)
sudo nvidia-smi -i 1 -mig 1

# 2. Create MIG instances
sudo nvidia-smi mig -i 1 -cgi 19,19 -C  # Two 3g.40gb instances

# 3. Verify
nvidia-smi mig -lgi

# 4. Update K8s to use MIG resources
# Pod spec:
#   resources:
#     limits:
#       nvidia.com/mig-3g.40gb: 1
```

---

### Option 2: NVIDIA MPS (Multi-Process Service)

**What is MPS?**
- Software-based GPU sharing
- Time-slices GPU between processes
- No hardware partitioning

**Pros:**
- ✅ No reboot required
- ✅ Dynamic allocation
- ✅ Works on any NVIDIA GPU

**Cons:**
- ❌ No memory isolation (processes can interfere)
- ❌ Shared fault domain (one crash affects all)
- ❌ Not recommended for production
- ❌ Limited Kubernetes support

**Verdict**: ❌ **Not recommended** for production workloads.

---

### Option 3: Kubernetes Time-Sharing (GPU Scheduler)

**What is it?**
- Software scheduling of GPU access
- Multiple pods share a GPU via time-slicing
- Implemented via GPU Operator or custom scheduler

**Pros:**
- ✅ Flexible allocation
- ✅ No hardware changes
- ✅ Can oversubscribe

**Cons:**
- ❌ No memory isolation
- ❌ Performance unpredictable under load
- ❌ OOM risk if pods exceed shared memory
- ❌ Latency spikes during context switches

**Verdict**: ⚠️ **Possible for dev/test**, not recommended for production.

---

### Option 4: vGPU (Virtual GPU)

**What is it?**
- NVIDIA GRID vGPU technology
- Hypervisor-level GPU virtualization
- Requires NVIDIA vGPU license

**Pros:**
- ✅ Strong isolation
- ✅ Live migration support
- ✅ Fine-grained allocation

**Cons:**
- ❌ Requires vGPU license ($$$$)
- ❌ Hypervisor overhead
- ❌ Complex setup
- ❌ Not for bare-metal K8s

**Verdict**: ❌ **Not applicable** (bare-metal Kubernetes cluster).

---

### Option 5: Smaller GPU for ASR/TTS

**What is it?**
- Use smaller GPUs (e.g., A30, L4) for ASR/TTS
- Keep A100 for LLM only

**Pros:**
- ✅ Cost-effective
- ✅ Right-sized resources
- ✅ No partitioning complexity

**Cons:**
- ❌ Requires hardware change
- ❌ Different node types to manage
- ❌ Not applicable to current cluster

**Verdict**: ⚠️ **Good for new deployments**, not applicable here.

---

### Option 6: Keep Current Setup (Status Quo)

**Pros:**
- ✅ Working and stable
- ✅ No changes required
- ✅ Simple operations

**Cons:**
- ❌ 60% GPU waste
- ❌ No room for LLM scaling
- ❌ Suboptimal cost efficiency

**Verdict**: ⚠️ **Acceptable** if optimization is not a priority.

---

## Comparison Matrix

| Option | Isolation | Complexity | Performance | Production Ready |
|--------|-----------|------------|-------------|------------------|
| **MIG** ⭐ | Hardware | Medium | Guaranteed | ✅ Yes |
| MPS | None | Low | Variable | ❌ No |
| Time-Sharing | None | Low | Variable | ⚠️ Dev only |
| vGPU | VM-level | High | Good | ❌ N/A |
| Smaller GPU | Physical | Medium | Good | ⚠️ New deploy |
| Status Quo | Full GPU | None | Best | ✅ Yes |

---

## Recommendation

### Phase 1: Validate MIG Compatibility (1-2 days)

Before implementing, verify:

```bash
# 1. Check if NIMs support MIG
# ASR NIM documentation
# TTS NIM documentation

# 2. Test MIG on non-production GPU
sudo nvidia-smi -i 2 -mig 1
sudo nvidia-smi mig -i 2 -cgi 19,19 -C

# 3. Run ASR/TTS on MIG instance locally
docker run --gpus '"device=2:0"' nvcr.io/nim/nvidia/parakeet-1-1b-rnnt-multilingual:latest
```

### Phase 2: Implement MIG (If Compatible)

**Configuration:**

| GPU | Mode | Instances | Workload |
|-----|------|-----------|----------|
| GPU 0 | Full | 7g.80gb | LLM NIM (primary) |
| GPU 1 | MIG | 3g.40gb × 2 | ASR NIM + TTS NIM |
| GPU 2 | Full | 7g.80gb | LLM NIM (replica, HPA) |

**Expected Outcome:**

| Metric | Before | After | Improvement |
|--------|--------|-------|-------------|
| GPUs for ASR+TTS | 2 | 1 | 50% reduction |
| Free GPUs | 0 | 1 | +1 for scaling |
| LLM max replicas | 1 | 2 | 2x capacity |
| Memory efficiency | 40% | 67%+ | +27% |

---

## Risks and Mitigations

| Risk | Likelihood | Impact | Mitigation |
|------|------------|--------|------------|
| NIM doesn't support MIG | Medium | High | Test before committing |
| Performance degradation | Low | Medium | Benchmark before/after |
| Scheduling complexity | Low | Low | Use K8s MIG resource names |
| Node restart required | Certain | Low | Schedule maintenance window |

---

## Implementation Checklist

- [ ] Verify ASR NIM MIG support
- [ ] Verify TTS NIM MIG support
- [ ] Test MIG on dev GPU
- [ ] Benchmark latency impact
- [ ] Create MIG setup script
- [ ] Update K8s manifests for MIG resources
- [ ] Schedule maintenance window
- [ ] Implement and validate
- [ ] Update documentation

---

## References

- [NVIDIA MIG User Guide](https://docs.nvidia.com/datacenter/tesla/mig-user-guide/)
- [MIG Support in Kubernetes](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/latest/gpu-sharing.html)
- [A100 MIG Profiles](https://docs.nvidia.com/datacenter/tesla/mig-user-guide/#supported-profiles)
- [NIM GPU Requirements](https://docs.nvidia.com/nim/)

---

## Lessons Learned (2026-01-04)

### Why MIG Was Deferred

We attempted MIG implementation via Kubernetes GPU Operator but encountered significant friction:

**1. Bright Cluster Manager (BCM) Conflict**
```
/cm/local/apps/cuda-dcgm/current/bin/nv-hostengine --no-daemon
```
BCM runs its own DCGM host engine (`nv-hostengine`) as a system service. This keeps GPU handles open, preventing the GPU reset required for MIG mode change.

**2. Timing Issues**
- Kubernetes GPU client pods (dcgm-exporter, device-plugin) restart quickly
- MIG manager tries to reset GPUs while processes are still active
- Results in "GPU in use by another client" errors

**3. Complex Orchestration**
MIG via K8s requires:
- Scaling down all GPU workloads
- Stopping DCGM, device-plugin, gpu-feature-discovery pods
- Stopping system-level `nv-hostengine` (requires sudo on node)
- Applying MIG config before anything restarts
- Precise timing that's hard to achieve reliably

### Recommended Approaches (If MIG Is Needed Later)

| Approach | Complexity | When to Use |
|----------|------------|-------------|
| **BCM Native** | Low | Use `cmsh` to configure MIG at node level during maintenance |
| **Node Reboot** | Medium | Configure MIG via `nvidia-smi`, reboot node cleanly |
| **K8s GPU Operator** | High | Only if no BCM/system DCGM is present |

**BCM MIG Configuration:**
```bash
# In cmsh (Bright Cluster Manager shell)
cmsh
device use node001
set mig-config "GPU 0: disabled, GPU 1: 3g.40gb,3g.40gb, GPU 2: disabled"
commit
```

**Node Reboot Approach:**
```bash
# On node001 (during maintenance window)
sudo nvidia-smi -i 1 -mig 1              # Enable MIG on GPU 1
sudo reboot                               # Clean reboot
# After reboot:
sudo nvidia-smi mig -i 1 -cgi 19,19 -C   # Create 2x 3g.40gb instances
```

### Current Accepted Configuration

```
┌────────────────────────────────────────────────────────────┐
│                    3x NVIDIA A100 80GB                      │
├────────────────────────────────────────────────────────────┤
│ GPU 0: ASR NIM     │ 13.8 GB / 80 GB │ ███░░░░░░░░░░░░░░░ │
│ GPU 1: TTS NIM     │  9.6 GB / 80 GB │ ██░░░░░░░░░░░░░░░░ │
│ GPU 2: LLM NIM     │ 75.0 GB / 80 GB │ █████████████████░ │
└────────────────────────────────────────────────────────────┘
```

- **Efficiency**: 41% memory utilization (acceptable)
- **Simplicity**: No partitioning complexity
- **Stability**: All services isolated on dedicated GPUs
- **Future**: Revisit MIG when scaling demands it

---

## Changelog

| Date | Author | Change |
|------|--------|--------|
| 2026-01-04 | Platform Team | Initial ADR created |
| 2026-01-04 | Platform Team | Attempted MIG via K8s, encountered BCM conflicts |
| 2026-01-04 | Platform Team | Decision: Defer MIG, keep 3-GPU config |
