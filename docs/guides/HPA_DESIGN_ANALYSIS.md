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
| **ASR/TTS (Riva)** | Fixed replicas | N/A | N/A |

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
    # PRIMARY: Queue depth - scale when requests are waiting
    # This is the BEST signal for LLM autoscaling (proactive)
    - type: External
      external:
        metric:
          name: nim_requests_waiting
        target:
          type: Value
          value: "1"  # Scale up if ANY requests waiting
    
    # SECONDARY: GPU utilization - for sustained load
    - type: External
      external:
        metric:
          name: nim_gpu_utilization
        target:
          type: Value
          value: "70"  # Scale up if GPU > 70%
  
  behavior:
    scaleUp:
      stabilizationWindowSeconds: 60
      policies:
        - type: Pods
          value: 1
          periodSeconds: 120  # Max 1 pod every 2 min
    scaleDown:
      stabilizationWindowSeconds: 600  # 10 min (LLM slow to start)
      policies:
        - type: Pods
          value: 1
          periodSeconds: 300  # Max 1 pod down every 5 min
```

| Setting | Value | Rationale |
|---------|-------|-----------|
| minReplicas | 1 | Always-on for low latency |
| maxReplicas | 2 | Limited by GPU availability (GPU 0 + GPU 2) |
| Primary metric | `nim_requests_waiting > 1` | Proactive - scales BEFORE latency degrades |
| Secondary metric | GPU > 70% | Catch sustained load even if queue clears quickly |
| Scale-down window | 600s | LLM takes ~3-5 min to start |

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
    name: voice-gateway
  
  minReplicas: 1
  maxReplicas: 5
  
  metrics:
    # PRIMARY: Active streams
    - type: External
      external:
        metric:
          name: gateway_active_streams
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
| Primary metric | `active_streams > 10` per pod | Direct load indicator |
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
│  │ IF num_requests_waiting > 0 (queue building) → SCALE UP    │ │
│  │ OR IF gpu_utilization > 70% (sustained load) → SCALE UP    │ │
│  │                                                            │ │
│  │ THEN wait 10 min stable before scaling DOWN                │ │
│  └────────────────────────────────────────────────────────────┘ │
│                                                                  │
│  Gateway Scaling:                                                │
│  ┌────────────────────────────────────────────────────────────┐ │
│  │ IF active_streams > 10 per pod → SCALE UP                  │ │
│  │ OR IF cpu_utilization > 70%    → SCALE UP                  │ │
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
| Voice Gateway | `voice-gateway` | Helm | K8s HPA (custom metrics) |
| LLM NIM | `meta-llama3-8b-instruct` | NIM Operator | K8s HPA (custom metrics) |
| ASR/TTS | `riva-api` | Helm | Fixed replicas |

**Note**: For LLM NIM, ensure `scale.enabled: false` in NIMService to avoid conflicts between NIM Operator and K8s HPA.

---

## Implementation Checklist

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
kubectl get --raw /apis/custom.metrics.k8s.io/v1beta1 | jq '.resources[].name' | grep nim

# 6. Apply HPAs
kubectl apply -f k8s/autoscaling/nim-hpa.yaml
kubectl apply -f k8s/autoscaling/gateway-hpa.yaml

# 7. Verify HPAs
kubectl get hpa -n voice-workflow

# Expected output:
# NAME                 REFERENCE                           TARGETS   MINPODS   MAXPODS
# nim-llm-hpa          Deployment/meta-llama3-8b-instruct  0/1       1         2
# voice-gateway-hpa    Deployment/voice-gateway            2/10      1         5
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

## References

- [Kubernetes HPA Documentation](https://kubernetes.io/docs/tasks/run-application/horizontal-pod-autoscale/)
- [Prometheus Adapter](https://github.com/kubernetes-sigs/prometheus-adapter)
- [NVIDIA NIM Metrics](https://docs.nvidia.com/nim/)
- [k8s-gpu-monitoring-lab Module 3a](../../../k8s-gpu-monitoring-lab/03a_NIM_Application_Metrics.ipynb) - NIM metrics deep dive
- [k8s-gpu-monitoring-lab Module 4](../../../k8s-gpu-monitoring-lab/04_Autoscaling_HPA.ipynb) - HPA implementation
