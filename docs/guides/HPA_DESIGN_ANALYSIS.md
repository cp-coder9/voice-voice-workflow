# HPA Design Analysis: NIM Operator vs KEDA

## Executive Summary

This document analyzes **three approaches** for implementing Horizontal Pod Autoscaling (HPA) for the Voice-to-Voice workflow:

| Option | Approach | Custom Metrics | Conflict Risk |
|--------|----------|----------------|---------------|
| **A** | NIM Operator Native HPA (CPU-based) | ❌ No | None |
| **B** | Prometheus Adapter + K8s HPA (Recommended) | ✅ Yes | Low |
| **C** | KEDA for all components | ✅ Yes | Medium |

**Recommendation**: Option B - Prometheus Adapter with native Kubernetes HPA for custom metrics like `num_requests_waiting` and TTFT.

## Current State

### Deployment Ownership

| Component | Deployment Name | Owner | Controller |
|-----------|-----------------|-------|------------|
| Voice Gateway | `voice-gateway-gateway` | Helm Release | No (direct) |
| LLM NIM | `meta-llama3-8b-instruct` | NIMService CRD | **Yes** (operator-managed) |
| ASR (Riva) | `riva-asr` | NIM Operator | Yes |
| TTS (Riva) | `riva-tts` | NIM Operator | Yes |

### Key Finding: LLM Deployment Ownership

```json
{
  "ownerReferences": [{
    "apiVersion": "apps.nvidia.com/v1alpha1",
    "controller": true,
    "kind": "NIMService",
    "name": "meta-llama3-8b-instruct"
  }]
}
```

The NIM Operator **owns** the LLM deployment with `controller: true`. This means:
- The operator's reconciliation loop manages the deployment
- External changes to replicas may be reverted by the operator
- KEDA targeting this deployment could cause **scaling conflicts**

---

## Option A: NIM Operator Native HPA (Simplest)

### Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    Autoscaling Strategy                      │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  ┌─────────────┐     KEDA ScaledObject                      │
│  │   Gateway   │◄────(active_streams, CPU)                  │
│  │ Deployment  │     Prometheus Metrics                     │
│  └─────────────┘                                            │
│                                                             │
│  ┌─────────────┐     NIM Operator HPA                       │
│  │  LLM NIM    │◄────(CPU utilization only)                 │
│  │ NIMService  │     Native Integration                     │
│  └─────────────┘                                            │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

### LLM: NIM Operator Native HPA

| Feature | Configuration |
|---------|---------------|
| Scaler | Kubernetes HPA (via NIM Operator) |
| Metrics | CPU utilization only |
| Min/Max | 1-2 replicas |
| Scale Up | 80% CPU |
| Scale Down | Cooldown 600s (slow LLM startup) |

### Pros
- ✅ **No conflicts**: Works with operator's reconciliation loop
- ✅ **Simple configuration**: Native CRD support
- ✅ **Production-ready**: Officially supported by NVIDIA
- ✅ **Portable**: Works on any k8s cluster with NIM Operator

### Cons
- ⚠️ **Limited metrics**: Only CPU/memory (no custom Prometheus metrics)
- ⚠️ **Reactive scaling**: Scales after CPU spikes, not proactively
- ⚠️ **No queue-based scaling**: Can't scale on `num_requests_waiting`

### Configuration

```yaml
# NIMService with HPA enabled
apiVersion: apps.nvidia.com/v1alpha1
kind: NIMService
metadata:
  name: meta-llama3-8b-instruct
spec:
  replicas: 1
  scale:
    enabled: true
    hpa:
      minReplicas: 1
      maxReplicas: 2
      metrics:
        - type: Resource
          resource:
            name: cpu
            target:
              type: Utilization
              averageUtilization: 80
```

---

## Option B: Prometheus Adapter + K8s HPA (RECOMMENDED)

### Architecture

```
┌─────────────────────────────────────────────────────────────────────────┐
│                     Custom Metrics Autoscaling                           │
├─────────────────────────────────────────────────────────────────────────┤
│                                                                          │
│  ┌─────────────┐     ┌─────────────┐     ┌──────────────────┐           │
│  │ DCGM/NIM    │────▶│ Prometheus  │────▶│ Prometheus       │           │
│  │ Metrics     │ (1) │             │ (2) │ Adapter          │           │
│  └─────────────┘     └─────────────┘     └────────┬─────────┘           │
│                                                    │                     │
│  Key NIM Metrics:                                  │ (3) Register        │
│  • num_requests_waiting (queue depth!)             ▼                     │
│  • num_requests_running                   ┌──────────────────┐           │
│  • time_to_first_token_seconds            │ Custom Metrics   │           │
│  • gpu_cache_usage_perc                   │ API              │           │
│                                           └────────┬─────────┘           │
│                                                   │ (4) Query            │
│                                                   ▼                     │
│  ┌─────────────┐                        ┌──────────────────┐           │
│  │ Deployment  │◀───────────────────────│ Native K8s HPA   │           │
│  │ (NIM Pods)  │     (5) Scale          │                  │           │
│  └─────────────┘                        └──────────────────┘           │
│                                                                          │
└─────────────────────────────────────────────────────────────────────────┘
```

### Why This Is Best for LLM Autoscaling

**Key NIM Metrics for Scaling** (from Module 3a):

| Metric | Description | Scaling Signal |
|--------|-------------|----------------|
| `num_requests_waiting` | Requests queued | **Best trigger!** Queue > 0 = scale up |
| `num_requests_running` | Active requests | Load indicator |
| `gpu_cache_usage_perc` | KV Cache usage | Memory pressure |
| `time_to_first_token_seconds` | TTFT histogram | Latency degradation |

### Why Queue Depth (`num_requests_waiting`) Is The Best Signal

```
┌─────────────────────────────────────────────────────────────┐
│  Scaling Signal Comparison for LLM Inference                 │
├──────────────────────┬──────────────────────────────────────┤
│  CPU Utilization     │  ❌ Poor signal - LLM is GPU-bound    │
│  GPU Utilization     │  🟡 OK but lags behind actual load    │
│  num_requests_waiting│  ✅ Best! Proactive, direct signal    │
│  TTFT P95            │  ✅ Good for latency SLAs            │
└──────────────────────┴──────────────────────────────────────┘

Why Queue Depth Works:
• waiting > 0 means GPU can't keep up
• Scales BEFORE latency degrades
• Direct measure of capacity vs demand
```

### Step 1: Install Prometheus Adapter

```bash
# Add helm repo
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts

# Install adapter
helm install prometheus-adapter prometheus-community/prometheus-adapter \
    --namespace prometheus \
    --set prometheus.url=http://kube-prometheus-stack-prometheus.prometheus.svc.cluster.local \
    --set prometheus.port=9090
```

### Step 2: Create Recording Rules for Clean Metrics

```yaml
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata:
  name: nim-autoscaling-rules
  namespace: prometheus
spec:
  groups:
    - name: nim.autoscaling
      interval: 15s
      rules:
        # Queue depth per pod (primary scaling signal)
        - record: nim:requests_waiting:by_pod
          expr: sum by (pod) (num_requests_waiting{model_name=~".*llama.*"})
        
        # TTFT P95 in milliseconds
        - record: nim:ttft_p95_ms
          expr: histogram_quantile(0.95, sum(rate(time_to_first_token_seconds_bucket[5m])) by (le)) * 1000
        
        # KV Cache utilization percentage
        - record: nim:kv_cache_percent
          expr: gpu_cache_usage_perc{model_name=~".*llama.*"} * 100
        
        # Request throughput
        - record: nim:throughput_tps
          expr: rate(generation_tokens_total{model_name=~".*llama.*"}[5m])
```

### Step 3: Configure Prometheus Adapter Rules

```yaml
# values.yaml for prometheus-adapter
rules:
  custom:
    - seriesQuery: 'nim:requests_waiting:by_pod'
      resources:
        overrides:
          namespace: {resource: "namespace"}
          pod: {resource: "pod"}
      name:
        matches: "^nim:(.*)$"
        as: "nim_${1}"
      metricsQuery: 'sum(<<.Series>>) by (<<.GroupBy>>)'
```

### Step 4: Create HPA with Custom Metrics

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: nim-llm-hpa
  namespace: voice-workflow
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: meta-llama3-8b-instruct
  
  minReplicas: 1
  maxReplicas: 2  # Limited by GPU availability
  
  metrics:
    # Primary: Scale when queue builds up
    - type: Pods
      pods:
        metric:
          name: nim_requests_waiting_by_pod
        target:
          type: AverageValue
          averageValue: "1"  # Scale if avg queue > 1
    
    # Secondary: Scale on high TTFT
    - type: External
      external:
        metric:
          name: nim_ttft_p95_ms
        target:
          type: Value
          value: "500"  # Scale if TTFT P95 > 500ms
  
  behavior:
    scaleUp:
      stabilizationWindowSeconds: 60
      policies:
        - type: Pods
          value: 1
          periodSeconds: 120
    scaleDown:
      stabilizationWindowSeconds: 600  # 10 min (LLM slow to start)
      policies:
        - type: Pods
          value: 1
          periodSeconds: 300
```

### Pros
- ✅ **Custom metrics**: Scale on queue depth, TTFT, KV cache
- ✅ **Proactive scaling**: React before latency degrades
- ✅ **No operator conflict**: Uses native K8s HPA (operator doesn't fight it)
- ✅ **Unified approach**: Same pattern for Gateway and LLM
- ✅ **Industry standard**: Prometheus Adapter is widely used

### Cons
- ⚠️ **More components**: Prometheus Adapter needed
- ⚠️ **Setup complexity**: Recording rules + adapter config
- ⚠️ **HPA ownership**: Must ensure NIM Operator doesn't create conflicting HPA

---

## Option C: KEDA for All Components

### Architecture

```
┌─────────────────────────────────────────────────────────────┐
│                    Autoscaling Strategy                      │
├─────────────────────────────────────────────────────────────┤
│                                                             │
│  ┌─────────────┐     KEDA ScaledObject                      │
│  │   Gateway   │◄────(active_streams, CPU)                  │
│  │ Deployment  │     Prometheus Metrics                     │
│  └─────────────┘                                            │
│                                                             │
│  ┌─────────────┐     KEDA ScaledObject                      │
│  │  LLM NIM    │◄────(num_requests_waiting, TTFT)           │
│  │ Deployment* │     Prometheus Metrics                     │
│  └─────────────┘     *Potential conflict with NIM Operator  │
│                                                             │
└─────────────────────────────────────────────────────────────┘
```

### The Ownership Conflict Problem

```
┌─────────────────────────────────────────────────────────────┐
│  NIM Operator creates deployment with ownerReference        │
│  KEDA creates HPA targeting that deployment                 │
│  Both try to control replicas → CONFLICT!                   │
│                                                             │
│  Scenarios:                                                 │
│  1. Operator reconciles replica count → resets KEDA changes │
│  2. KEDA scales up → Operator scales back down              │
│  3. HPA flapping between two controllers                    │
└─────────────────────────────────────────────────────────────┘
```

### Conflict Resolution Strategies

#### Strategy C1: Disable NIM Operator Replica Management
Set `scale.enabled: false` and fixed `replicas: 1` in NIMService.

```yaml
apiVersion: apps.nvidia.com/v1alpha1
kind: NIMService
spec:
  replicas: 1  # Fixed, KEDA will handle scaling
  scale:
    enabled: false  # Disable operator HPA
```

**Risk**: Operator may still reconcile replica count periodically.

#### Strategy C2: Target a Secondary Resource
Instead of targeting the Deployment, KEDA targets a different resource.

**Risk**: Complex, doesn't solve core problem.

### LLM: KEDA with Custom Metrics

| Feature | Configuration |
|---------|---------------|
| Scaler | Prometheus |
| Metrics | `num_requests_waiting`, TTFT P95 |
| Min/Max | 1-2 replicas |
| Scale Up | Queue > 0 OR TTFT > 500ms |
| Scale Down | Cooldown 600s |

### Pros
- ✅ **Custom metrics**: Scale on queue depth, TTFT
- ✅ **Unified tooling**: Same KEDA for Gateway and LLM
- ✅ **Scale-to-zero**: Possible (not recommended for LLM)
- ✅ **Simple setup**: No Prometheus Adapter needed

### Cons
- ⚠️ **Ownership conflict**: NIM Operator may fight KEDA
- ⚠️ **Risk of flapping**: Two controllers managing same resource
- ⚠️ **Less predictable**: Behavior depends on operator reconciliation timing
- ⚠️ **Debugging harder**: Issues may be intermittent

### Configuration

```yaml
# KEDA ScaledObject for LLM (with conflict risk!)
apiVersion: keda.sh/v1alpha1
kind: ScaledObject
metadata:
  name: llm-scaledobject
  namespace: voice-workflow
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: meta-llama3-8b-instruct
  minReplicaCount: 1
  maxReplicaCount: 2
  cooldownPeriod: 600
  triggers:
    # Primary: Queue depth (best signal!)
    - type: prometheus
      metadata:
        serverAddress: "http://kube-prometheus-stack-prometheus.prometheus.svc.cluster.local:9090"
        metricName: "num_requests_waiting"
        query: "sum(num_requests_waiting{model_name=~'.*llama.*'})"
        threshold: "1"
    # Secondary: TTFT P95
    - type: prometheus
      metadata:
        metricName: "nim_ttft_p95_ms"
        query: "histogram_quantile(0.95, sum(rate(time_to_first_token_seconds_bucket[5m])) by (le)) * 1000"
        threshold: "500"
```

---

## Comparison Matrix

| Criteria | Option A (NIM HPA) | Option B (Prom Adapter) | Option C (KEDA) |
|----------|-------------------|------------------------|-----------------|
| **Complexity** | Low | Medium | Medium |
| **Conflict Risk** | None | Low | **Medium** |
| **Custom Metrics** | ❌ No | ✅ Yes | ✅ Yes |
| **Proactive Scaling** | ❌ No | ✅ Yes | ✅ Yes |
| **Best Metric** | CPU | `num_requests_waiting` | `num_requests_waiting` |
| **Portability** | High | High | Medium |
| **NVIDIA Support** | Official | Community | Community |
| **Scale-to-Zero** | No | No | Yes (not needed) |
| **Setup Time** | 30 min | 1-2 hours | 1-2 hours |
| **Industry Standard** | No | ✅ Yes | Growing |

### Key Metric Comparison

| Scaling Signal | Option A | Option B | Option C | Quality |
|----------------|----------|----------|----------|---------|
| CPU Utilization | ✅ | ✅ | ✅ | ⭐ Poor for LLM |
| `num_requests_waiting` | ❌ | ✅ | ✅ | ⭐⭐⭐ Best! |
| `time_to_first_token` | ❌ | ✅ | ✅ | ⭐⭐ Good |
| `gpu_cache_usage_perc` | ❌ | ✅ | ✅ | ⭐⭐ Good |
| GPU Utilization | ❌ | ✅ | ✅ | ⭐ OK |

---

## Experiment Design

### Branch Structure

```
main
├── feature/hpa-option-a-nim-native     # NIM Operator HPA (CPU-based)
├── feature/hpa-option-b-prom-adapter   # Prometheus Adapter + K8s HPA
└── feature/hpa-option-c-keda           # KEDA for all (with conflict handling)
```

### Test Protocol

For each option, run the following tests:

1. **Baseline Load** (1 user, 60s)
   - Verify HPA maintains 1 replica

2. **Ramp Up Test** (1→50 users, 5 min)
   - Observe scaling trigger time
   - Measure latency during scaling

3. **Sustained Load** (50 users, 10 min)
   - Verify stable replica count
   - Monitor for flapping

4. **Scale Down Test** (50→0 users, 15 min)
   - Verify cooldown behavior
   - Measure scale-down time

### Success Criteria

| Metric | Target |
|--------|--------|
| Scale-up trigger time | < 2 min |
| Scale-down trigger time | > 5 min (prevent flapping) |
| Latency during scaling | < 2x baseline |
| Scaling conflicts | 0 |
| Pod restarts | 0 |

### Key Metrics to Monitor During Tests

```promql
# Queue depth (Option B & C scaling trigger)
num_requests_waiting{model_name=~".*llama.*"}

# TTFT P95 (should stay < 500ms)
histogram_quantile(0.95, sum(rate(time_to_first_token_seconds_bucket[5m])) by (le)) * 1000

# Current replicas
kube_deployment_spec_replicas{deployment="meta-llama3-8b-instruct"}

# HPA target vs current
kube_horizontalpodautoscaler_status_current_replicas
kube_horizontalpodautoscaler_spec_target_metric
```

---

## Recommendation

### For Production: Option B (Prometheus Adapter + K8s HPA)

**Rationale**:
1. **Best scaling signal**: `num_requests_waiting` is the most accurate signal for LLM capacity
2. **Proactive scaling**: Reacts before latency degrades
3. **No operator conflict**: Native K8s HPA works alongside NIM Operator
4. **Industry standard**: Prometheus Adapter is widely adopted
5. **Unified pattern**: Same approach works for Gateway and LLM

### For Simplicity: Option A (NIM Operator Native HPA)

Use Option A if:
- You want minimal setup complexity
- CPU-based scaling is acceptable
- You prioritize NVIDIA official support over custom metrics

### For KEDA-Only Environments: Option C

Consider KEDA for LLM only if:
- You're committed to KEDA for all workloads
- You accept the operator conflict risk
- You can disable NIM Operator's replica management

---

## Replicability Checklist

### Prerequisites (All Options)

```bash
# 1. Kubernetes cluster with GPU nodes
kubectl get nodes -l nvidia.com/gpu.present=true

# 2. NVIDIA Device Plugin
kubectl get pods -n kube-system | grep nvidia-device-plugin

# 3. Prometheus + Grafana
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm install kube-prometheus-stack prometheus-community/kube-prometheus-stack -n prometheus

# 4. DCGM Exporter (for GPU metrics)
# Usually installed by GPU Operator
kubectl get pods -n gpu-operator | grep dcgm

# 5. NIM Operator
kubectl get pods -n nim-operator
```

### Option A: NIM Operator Native HPA

```bash
# Just update NIMService with scale.enabled: true
kubectl apply -f k8s/infra/nim-llm.yaml

# Verify HPA was created by operator
kubectl get hpa -n voice-workflow
```

### Option B: Prometheus Adapter + K8s HPA (RECOMMENDED)

```bash
# 1. Install Prometheus Adapter
helm install prometheus-adapter prometheus-community/prometheus-adapter \
    --namespace prometheus \
    --set prometheus.url=http://kube-prometheus-stack-prometheus.prometheus.svc.cluster.local \
    --set prometheus.port=9090

# 2. Create PrometheusRules for recording rules
kubectl apply -f k8s/monitoring/nim-recording-rules.yaml

# 3. Create native K8s HPA
kubectl apply -f k8s/autoscaling/nim-hpa.yaml

# 4. Verify custom metrics are available
kubectl get --raw /apis/custom.metrics.k8s.io/v1beta1 | jq '.resources[].name' | grep nim
```

### Option C: KEDA

```bash
# 1. Install KEDA (if not already)
kubectl get pods -n keda

# 2. Disable NIM Operator HPA to prevent conflict
# Edit NIMService: scale.enabled: false

# 3. Apply KEDA ScaledObjects
kubectl apply -f k8s/autoscaling/keda-scaledobject-llm.yaml

# 4. Verify KEDA created HPA
kubectl get hpa -n voice-workflow | grep keda
```

---

## Next Steps

1. **Create experiment branches**
2. **Implement Option A** (NIM Native HPA)
3. **Implement Option B** (KEDA unified)
4. **Run comparative tests**
5. **Document findings**
6. **Merge winning approach to main**

---

## References

- [NVIDIA NIM Operator Documentation](https://docs.nvidia.com/nim-operator/)
- [KEDA Documentation](https://keda.sh/docs/)
- [Kubernetes HPA Documentation](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/)
- [Prometheus Adapter for Custom Metrics](https://github.com/kubernetes-sigs/prometheus-adapter)

