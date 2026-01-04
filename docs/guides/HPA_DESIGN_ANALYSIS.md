# HPA Design: Custom Metrics Autoscaling with Prometheus Adapter

## Quick Start

```bash
# Deploy all autoscaling infrastructure in one command
./scripts/setup_autoscaling.sh

# Verify deployment
kubectl get hpa -n voice-workflow
kubectl get --raw /apis/custom.metrics.k8s.io/v1beta1 | jq '.resources[].name'
```

---

## Executive Summary

This document defines the **custom metrics autoscaling approach** for the Voice-to-Voice workflow using Prometheus Adapter.

| Component | Autoscaling Method | Primary Metric | Secondary Metric |
|-----------|-------------------|----------------|------------------|
| **LLM NIM** | Prometheus Adapter + K8s HPA | `num_requests_waiting` (queue depth) | GPU utilization |
| **Voice Gateway** | Prometheus Adapter + K8s HPA | `voice_gateway_active_streams` | CPU utilization |
| **ASR/TTS NIMs** | Fixed replicas (1 GPU each) | N/A | N/A |

**Key Decision**: Use Prometheus Adapter for custom metrics, enabling proactive scaling based on queue depth and application metrics.

---

## Why Custom Metrics?

### The Problem with CPU-Based Scaling

```
┌─────────────────────────────────────────────────────────────────┐
│  Scaling Signal Comparison for LLM Inference                     │
├──────────────────────┬──────────────────────────────────────────┤
│  CPU Utilization     │  ❌ Poor signal - LLM is GPU-bound        │
│  GPU Utilization     │  🟡 OK but lags behind actual load        │
│  num_requests_waiting│  ✅ Best! Proactive, direct signal        │
│  TTFT P95            │  ✅ Good for latency SLAs                 │
└──────────────────────┴──────────────────────────────────────────┘

Why Queue Depth Works:
• waiting > 0 means GPU can't keep up
• Scales BEFORE latency degrades
• Direct measure of capacity vs demand
```

### Key NIM Metrics for Scaling

From the NIM `/v1/metrics` endpoint:

| Metric | Description | Scaling Signal |
|--------|-------------|----------------|
| `num_requests_waiting` | Requests queued | **Best trigger!** Queue > 0 = scale up |
| `num_requests_running` | Active requests | Load indicator |
| `gpu_cache_usage_perc` | KV Cache usage | Memory pressure |
| `time_to_first_token_seconds` | TTFT histogram | Latency degradation |

---

## Architecture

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
│  Key Metrics:                                      │ (3) Register        │
│  • num_requests_waiting (queue depth!)             ▼                     │
│  • num_requests_running                   ┌──────────────────┐           │
│  • voice_gateway_active_streams           │ Custom Metrics   │           │
│  • gpu_cache_usage_perc                   │ API              │           │
│                                           │ /apis/custom...  │           │
│                                           └────────┬─────────┘           │
│                                                    │ (4) Query           │
│                                                    ▼                     │
│  ┌─────────────┐                        ┌──────────────────┐            │
│  │ Deployment  │◀───────────────────────│ HPA Controller   │            │
│  │ (NIM/GW)    │     (5) Scale          │                  │            │
│  └─────────────┘                        └──────────────────┘            │
│                                                                          │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## Implementation

### Step 1: ServiceMonitor for NIM

Create `k8s/observability/nim-servicemonitor.yaml`:

```yaml
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: nim-llm-monitor
  namespace: prometheus
  labels:
    release: kube-prometheus-stack
spec:
  selector:
    matchLabels:
      app.kubernetes.io/name: meta-llama3-8b-instruct
  namespaceSelector:
    matchNames:
      - voice-workflow
  endpoints:
    - port: service-port
      path: /v1/metrics
      interval: 15s
```

### Step 2: Recording Rules (PrometheusRule)

Create `k8s/observability/prometheus-rules.yaml`:

```yaml
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata:
  name: voice-workflow-autoscaling
  namespace: prometheus
  labels:
    release: kube-prometheus-stack
spec:
  groups:
    - name: nim.autoscaling
      interval: 15s
      rules:
        # Queue depth - PRIMARY scaling signal for LLM
        - record: nim:requests_waiting:total
          expr: sum(num_requests_waiting{model_name="meta/llama-3.1-8b-instruct"}) or vector(0)
        
        # Running requests - load indicator
        - record: nim:requests_running:total
          expr: sum(num_requests_running{model_name="meta/llama-3.1-8b-instruct"}) or vector(0)
        
        # GPU utilization for NIM pods - SECONDARY signal
        - record: nim:gpu_utilization:avg
          expr: avg(DCGM_FI_DEV_GPU_UTIL{namespace="voice-workflow"}) or vector(0)
        
        # KV Cache saturation (for monitoring/alerts)
        - record: nim:kv_cache_percent
          expr: (gpu_cache_usage_perc{model_name="meta/llama-3.1-8b-instruct"} * 100) or vector(0)
        
        # TTFT P95 in milliseconds (for SLA monitoring)
        - record: nim:ttft_p95_ms
          expr: histogram_quantile(0.95, sum(rate(time_to_first_token_seconds_bucket[5m])) by (le)) * 1000
    
    - name: gateway.autoscaling
      interval: 15s
      rules:
        # Active streams - for gateway scaling
        - record: gateway:active_streams:total
          expr: sum(voice_gateway_active_streams) or vector(0)
        
        # Request rate
        - record: gateway:requests_rate:5m
          expr: sum(rate(voice_gateway_requests_total[5m])) or vector(0)
```

### Step 3: Install Prometheus Adapter

```bash
# Add helm repo
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts

# Install adapter with custom rules
helm upgrade --install prometheus-adapter prometheus-community/prometheus-adapter \
    --namespace prometheus \
    --set prometheus.url=http://kube-prometheus-stack-prometheus.prometheus.svc.cluster.local \
    --set prometheus.port=9090 \
    -f k8s/observability/prometheus-adapter-values.yaml
```

Create `k8s/observability/prometheus-adapter-values.yaml`:

```yaml
prometheus:
  url: http://kube-prometheus-stack-prometheus.prometheus.svc.cluster.local
  port: 9090

rules:
  custom:
    # NIM queue depth (PRIMARY for LLM scaling)
    - seriesQuery: 'nim:requests_waiting:total'
      resources:
        overrides:
          namespace: {resource: "namespace"}
      name:
        as: "nim_requests_waiting"
      metricsQuery: '<<.Series>>'
    
    # NIM GPU utilization (SECONDARY for LLM scaling)
    - seriesQuery: 'nim:gpu_utilization:avg'
      resources:
        overrides:
          namespace: {resource: "namespace"}
      name:
        as: "nim_gpu_utilization"
      metricsQuery: '<<.Series>>'
    
    # Gateway active streams
    - seriesQuery: 'gateway:active_streams:total'
      resources:
        overrides:
          namespace: {resource: "namespace"}
      name:
        as: "gateway_active_streams"
      metricsQuery: '<<.Series>>'
```

### Step 4: Verify Custom Metrics API

```bash
# Check adapter is running
kubectl get pods -n prometheus | grep prometheus-adapter

# Verify custom metrics are available
kubectl get --raw /apis/custom.metrics.k8s.io/v1beta1 | jq '.resources[].name'

# Test specific metric
kubectl get --raw "/apis/custom.metrics.k8s.io/v1beta1/namespaces/voice-workflow/metrics/nim_requests_waiting" | jq
```

---

## HPA Configuration

### LLM NIM HPA

Create `k8s/autoscaling/nim-hpa.yaml`:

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
    # PRIMARY: GPU Utilization (from DCGM Exporter)
    # Pattern from k8s-gpu-monitoring-lab - scales when GPU is busy
    - type: Pods
      pods:
        metric:
          name: dcgm_gpu_utilization
        target:
          type: AverageValue
          averageValue: "50"  # Scale when GPU util > 50%
    
    # SECONDARY: Queue depth (from NIM metrics)
    # Proactive scaling - scales when requests are waiting
    - type: Pods
      pods:
        metric:
          name: num_requests_waiting
        target:
          type: AverageValue
          averageValue: "1"  # Scale up if ANY requests waiting
  
  behavior:
    # Scale UP behavior - be responsive
    scaleUp:
      stabilizationWindowSeconds: 60   # 1 min stabilization
      policies:
        - type: Pods
          value: 1
          periodSeconds: 60            # Max 1 pod every 1 min
    
    # Scale DOWN behavior - be conservative (LLM slow to start)
    scaleDown:
      stabilizationWindowSeconds: 300  # 5 min stabilization
      policies:
        - type: Percent
          value: 50
          periodSeconds: 60
```

| Setting | Value | Rationale |
|---------|-------|-----------|
| minReplicas | 1 | Always-on for low latency |
| maxReplicas | 2 | Limited by GPU availability (GPU 0 + GPU 2) |
| Primary metric | `dcgm_gpu_utilization > 50%` | Scales based on actual GPU load |
| Secondary metric | `num_requests_waiting > 1` | Proactive - scales when queue builds |
| Scale-down window | 300s | 5 min stabilization before scale-down |

### Voice Gateway HPA

Create `k8s/autoscaling/gateway-hpa.yaml`:

```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: voice-gateway-hpa
  namespace: voice-workflow
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: voice-gateway-gateway
  
  minReplicas: 1
  maxReplicas: 5
  
  metrics:
    # PRIMARY: Active streams (using raw metric from voice-gateway)
    - type: Pods
      pods:
        metric:
          name: voice_gateway_active_streams
        target:
          type: AverageValue
          averageValue: "10"  # ~10 streams per replica
    
    # FALLBACK: CPU utilization
    - type: Resource
      resource:
        name: cpu
        target:
          type: Utilization
          averageUtilization: 70
  
  behavior:
    scaleUp:
      stabilizationWindowSeconds: 30
      policies:
        - type: Pods
          value: 2
          periodSeconds: 60
    scaleDown:
      stabilizationWindowSeconds: 300
      policies:
        - type: Pods
          value: 1
          periodSeconds: 120
```

| Setting | Value | Rationale |
|---------|-------|-----------|
| minReplicas | 1 | Cost-effective baseline |
| maxReplicas | 5 | Handle traffic spikes |
| Primary metric | `voice_gateway_active_streams > 10` per pod | Direct load indicator |
| Fallback metric | CPU > 70% | In case streams metric unavailable |
| Scale-up window | 30s | Fast response to load |
| Scale-down window | 300s | Prevent flapping |

---

## Scaling Logic

```
┌─────────────────────────────────────────────────────────────────┐
│                    SCALING DECISION FLOW                         │
├─────────────────────────────────────────────────────────────────┤
│                                                                  │
│  LLM NIM Scaling:                                                │
│  ┌────────────────────────────────────────────────────────────┐ │
│  │ IF dcgm_gpu_utilization > 50% (GPU busy)   → SCALE UP      │ │
│  │ OR IF num_requests_waiting > 1 (queue building) → SCALE UP │ │
│  │                                                            │ │
│  │ THEN wait 5 min stable before scaling DOWN                 │ │
│  └────────────────────────────────────────────────────────────┘ │
│                                                                  │
│  Gateway Scaling:                                                │
│  ┌────────────────────────────────────────────────────────────┐ │
│  │ IF voice_gateway_active_streams > 10 per pod → SCALE UP    │ │
│  │ OR IF cpu_utilization > 70%                  → SCALE UP    │ │
│  │                                                            │ │
│  │ THEN wait 5 min stable before scaling DOWN                 │ │
│  └────────────────────────────────────────────────────────────┘ │
│                                                                  │
└─────────────────────────────────────────────────────────────────┘
```

---

## Deployment Ownership

| Component | Deployment | Owner | HPA Controller |
|-----------|------------|-------|----------------|
| Voice Gateway | `voice-gateway-gateway` | Helm | K8s HPA (custom metrics) |
| LLM NIM | `meta-llama3-8b-instruct` | NIM Operator | K8s HPA (custom metrics) |
| ASR NIM | `asr-nim` | NIM Operator | Fixed replicas |
| TTS NIM | `tts-nim` | NIM Operator | Fixed replicas |

**Note**: For LLM NIM, ensure `scale.enabled: false` in NIMService to avoid conflicts between NIM Operator and K8s HPA.

---

## Implementation Checklist

**Automated Setup (Recommended):**
```bash
# Run the setup script to deploy all autoscaling infrastructure
./scripts/setup_autoscaling.sh

# Verify HPAs
kubectl get hpa -n voice-workflow
```

**Manual Setup:**
```bash
# 1. Create ServiceMonitor for NIM metrics
kubectl apply -f k8s/observability/nim-servicemonitor.yaml

# 2. Create recording rules
kubectl apply -f k8s/observability/prometheus-rules.yaml

# 3. Wait for rules to load (check Prometheus UI)
# http://localhost:9090/rules → should see nim.autoscaling group

# 4. Install Prometheus Adapter
helm upgrade --install prometheus-adapter prometheus-community/prometheus-adapter \
    --namespace prometheus \
    -f k8s/observability/prometheus-adapter-values.yaml

# 5. Verify custom metrics API (wait ~30s for adapter)
kubectl get --raw /apis/custom.metrics.k8s.io/v1beta1 | jq '.resources[].name'

# 6. Apply HPAs
kubectl apply -f k8s/autoscaling/nim-hpa.yaml
kubectl apply -f k8s/autoscaling/gateway-hpa.yaml

# 7. Verify HPAs
kubectl get hpa -n voice-workflow

# Expected output:
# NAME                 REFERENCE                            TARGETS   MINPODS   MAXPODS
# nim-llm-hpa          Deployment/meta-llama3-8b-instruct   0/50      1         2
# voice-gateway-hpa    Deployment/voice-gateway-gateway     2/10      1         5
```

---

## Monitoring

### Key PromQL Queries

```promql
# Queue depth (primary LLM scaling signal)
nim:requests_waiting:total

# Running requests
nim:requests_running:total

# GPU utilization
nim:gpu_utilization:avg

# KV Cache usage (%)
nim:kv_cache_percent

# TTFT P95 (ms)
nim:ttft_p95_ms

# Gateway active streams
gateway:active_streams:total

# HPA status
kube_horizontalpodautoscaler_status_current_replicas{namespace="voice-workflow"}
kube_horizontalpodautoscaler_status_desired_replicas{namespace="voice-workflow"}
```

### Grafana Dashboard Panels

1. **Queue Depth** - `nim:requests_waiting:total` (alert if > 0 sustained)
2. **GPU Utilization** - `nim:gpu_utilization:avg` (target: 50-70%)
3. **TTFT P95** - `nim:ttft_p95_ms` (SLA: < 500ms)
4. **Current vs Desired Replicas** - Detect scaling lag
5. **Active Streams** - `gateway:active_streams:total`

---

## Testing Autoscaling

### Load Test to Trigger Scaling

```bash
# Run load test with 50+ concurrent users
cd services/voice-gateway/tests/load
python -m load_test --scenario heavy --duration 300

# In another terminal, watch HPA
kubectl get hpa -n voice-workflow -w

# Watch for:
# 1. nim_requests_waiting increases (queue building)
# 2. HPA TARGETS column shows current > threshold
# 3. REPLICAS increases from 1 to 2
```

### Expected Behavior

| Phase | Users | Queue Depth | GPU % | LLM Pods | Gateway Pods |
|-------|-------|-------------|-------|----------|--------------|
| Idle | 0 | 0 | 0-5% | 1 | 1 |
| Light | 10 | 0-1 | 30-50% | 1 | 1 |
| Medium | 30 | 2-5 | 60-80% | 1→2 | 1-2 |
| Heavy | 50+ | 5+ | 80-100% | 2 | 2-3 |
| Cool-down | 0 | 0 | 0-5% | 2→1 (after 10m) | 1 |

---

## Load Test Benchmark Results (December 2025)

### Test Configuration

| Parameter | Value |
|-----------|-------|
| Hardware | 3x NVIDIA A100 80GB GPUs |
| LLM | LLaMA 3.1 8B (NIM) |
| HPA Config | LLM: 1-2 pods, Gateway: 1-5 pods |
| Test Audio | 3 WAV files, 4.7-5.5s each, 16kHz |

### HPA Cold Start vs Pre-Warmed Performance

| Scenario | Start State | Throughput | P50 | P95 | P99 | Success Rate |
|----------|-------------|------------|-----|-----|-----|--------------|
| **Baseline (1 user)** | 1 LLM, 1 GW | 0.33 req/s | 233ms | 532ms | 532ms | 100% |
| **Light (5 users)** | 1→2 LLM, 1→3 GW | 1.46 req/s | 245ms | 545ms | 567ms | 100% |
| **Medium (20 users)** | 2 LLM, 5 GW | 6.38 req/s | 376ms | 799ms | 989ms | 100% |
| **Heavy (50 users) - Cold** | 1→2 LLM, 1→5 GW | 10.42 req/s | 1,422ms | 1,959ms | 2,181ms | 100% |
| **Heavy (50 users) - Pre-warmed** | 2 LLM, 5 GW ready | 10.43 req/s | 1,438ms | 1,950ms | 2,167ms | 100% |

### Scaling Events Observed (Heavy Load Test)

```
Timeline:
┌─────────────────────────────────────────────────────────────────────┐
│ 0:00   Load starts (1 LLM pod, 1 Gateway pod)                       │
│ 0:15   GPU hits 99%, streams at 21/pod, CPU at 660%                 │
│ 1:00   HPA triggers scale-up                                         │
│        • LLM: 1 → 2 pods (new pod starts loading model)             │
│        • Gateway: 1 → 3 pods                                         │
│ 2:00   Gateway: 3 → 5 pods (max reached)                            │
│ 3:30   2nd LLM pod READY (model loaded, ~3 min startup)             │
│        • GPU util drops from 99% → 50% (load distributed)           │
│        • Queue depth drops significantly                             │
│ 6:00   Load test ends, metrics drop to 0                            │
│ 11:00+ Pods scale down after stabilization window                   │
└─────────────────────────────────────────────────────────────────────┘
```

### Key Observations

#### 1. HPA Does NOT Improve Peak Performance

```
┌─────────────────────────────────────────────────────────────────────┐
│  IMPORTANT: Cold Start vs Pre-Warmed performance is IDENTICAL       │
│                                                                      │
│  Heavy (Cold Start):    10.42 req/s, P50: 1,422ms                   │
│  Heavy (Pre-Warmed):    10.43 req/s, P50: 1,438ms                   │
│                                                                      │
│  Why? Same max capacity (2 LLM pods) = Same performance ceiling     │
└─────────────────────────────────────────────────────────────────────┘
```

**Reason**: HPA scales to `maxReplicas` (2 LLM, 5 Gateway). Whether you start there or scale up to it, the maximum throughput is determined by:
- **LLM is the bottleneck**: 2 GPUs can process ~10-11 req/s regardless of gateway count
- **Gateway scales faster but doesn't help**: Adding more gateway pods beyond 2-3 provides no benefit when LLM is saturated

#### 2. Cold Start Penalty (LLM Model Loading)

| Component | Startup Time | Impact |
|-----------|--------------|--------|
| Gateway pod | ~5 seconds | Minimal - fast to scale |
| LLM pod | **3-5 minutes** | Significant - model must load into GPU memory |

During the 3-5 minute LLM startup window:
- Existing LLM pod handles all traffic (GPU at 99%)
- Queue builds up (15+ requests waiting)
- Latency temporarily elevated (2-3 seconds)

#### 3. What HPA Actually Provides

```
┌─────────────────────────────────────────────────────────────────────┐
│  HPA VALUE PROPOSITION:                                              │
│                                                                      │
│  ✅ COST SAVINGS (Primary Benefit)                                   │
│     • Fixed 2 LLM + 5 GW: ~$156/day                                 │
│     • HPA (scales down during idle): ~$81/day                       │
│     • Savings: ~48% ($75/day, $27,375/year)                         │
│                                                                      │
│  ✅ RELIABILITY (Secondary Benefit)                                  │
│     • Prevents failures when load exceeds single-pod capacity       │
│     • 100% success rate even under heavy load (vs errors without)   │
│                                                                      │
│  ❌ NOT FOR PERFORMANCE IMPROVEMENT                                  │
│     • Same max capacity = same peak performance                     │
│     • Latency doesn't improve beyond what max pods can achieve      │
└─────────────────────────────────────────────────────────────────────┘
```

### How to Actually Improve Latency

If latency improvement is the goal, consider these alternatives:

| Approach | Impact | Trade-off |
|----------|--------|-----------|
| **More GPUs** (maxReplicas: 3) | +50% throughput, -30% latency | Higher cost |
| **Faster GPU** (H100 vs A100) | 2x throughput | 2x cost per GPU |
| **Smaller model** (3B vs 8B) | 3x faster inference | Lower accuracy |
| **Shorter prompts** (max_tokens: 100) | -70% latency | Shorter responses |
| **Predictive scaling** (KEDA cron) | Eliminate cold start | Requires traffic patterns |

### Predictive Scaling Example

To eliminate cold start penalty for predictable traffic:

```yaml
# Scale up BEFORE business hours
apiVersion: keda.sh/v1alpha1
kind: ScaledObject
metadata:
  name: nim-predictive-scaler
spec:
  scaleTargetRef:
    name: meta-llama3-8b-instruct
  triggers:
  - type: cron
    metadata:
      timezone: America/Los_Angeles
      start: 0 7 * * 1-5    # 7 AM weekdays (1 hour before peak)
      end: 0 19 * * 1-5     # 7 PM weekdays
      desiredReplicas: "2"  # Pre-warm 2nd LLM pod
```

### Summary: When to Use HPA vs Fixed Replicas

| Scenario | Recommendation | Rationale |
|----------|---------------|-----------|
| Variable traffic (typical) | **HPA** | Cost savings during idle |
| Consistent high traffic | Fixed at max | Avoid cold start penalty |
| Predictable patterns | HPA + KEDA cron | Best of both worlds |
| Latency-critical SLA | Fixed at max + faster GPU | Eliminate all variability |

---

## References

- [Kubernetes HPA Documentation](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/)
- [Prometheus Adapter](https://github.com/kubernetes-sigs/prometheus-adapter)
- [NVIDIA NIM Metrics](https://docs.nvidia.com/nim/)
- [k8s-gpu-monitoring-lab Module 3a](../../../k8s-gpu-monitoring-lab/03a_NIM_Application_Metrics.ipynb) - NIM metrics deep dive
- [k8s-gpu-monitoring-lab Module 4](../../../k8s-gpu-monitoring-lab/04_Autoscaling_HPA.ipynb) - HPA implementation
