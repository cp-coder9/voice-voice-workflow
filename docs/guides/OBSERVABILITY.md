# Observability Guide

Monitoring latency, GPU usage, and performance for the Voice-to-Voice pipeline.

## Quick Start

```bash
# 1. Deploy voice-gateway (already has metrics enabled)
./scripts/deploy_gateway.sh

# 2. Setup observability (creates ServiceMonitor)
./scripts/setup_observability.sh

# 3. Start port-forwards on server
kubectl port-forward -n prometheus svc/kube-prometheus-stack-grafana 3000:80 --address 0.0.0.0 &
kubectl port-forward -n prometheus svc/kube-prometheus-stack-prometheus 9090:9090 --address 0.0.0.0 &

# 4. Access dashboards
#    - Direct (on server): http://localhost:3000
#    - Remote (from Mac): SSH tunnel then http://localhost:3001
#    - Login: admin / prom-operator
```

### Remote Access (from Mac)

```bash
# On Mac - create SSH tunnel (use different local ports if 3000/9090 are busy)
ssh -L 3001:localhost:3000 -L 9091:localhost:9090 user@server-ip

# Then open in browser:
#   Grafana:    http://localhost:3001
#   Prometheus: http://localhost:9091
```

## Architecture Overview

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                              Kubernetes Cluster                               │
│                                                                              │
│  ┌────────────────────────────────────────────────────────────────────────┐ │
│  │                    Voice Workflow Namespace                             │ │
│  │                                                                         │ │
│  │  ┌──────────────────┐  ┌──────────────────┐  ┌──────────────────┐      │ │
│  │  │  Voice Gateway   │  │    ASR NIM       │  │    TTS NIM       │      │ │
│  │  │  :50051 (gRPC)   │  │  :50051 (gRPC)   │  │  :50051 (gRPC)   │      │ │
│  │  │  :8080 (metrics) │  │  :9000 (HTTP)    │  │  :9000 (HTTP)    │      │ │
│  │  └──────────────────┘  └──────────────────┘  └──────────────────┘      │ │
│  │           │                     │                     │                │ │
│  │           └─────────────────────┼─────────────────────┘                │ │
│  │                                 │                                       │ │
│  │                    ┌────────────┴───────────┐                          │ │
│  │                    │      LLM NIM           │                          │ │
│  │                    │  :8000 (HTTP/v1)       │                          │ │
│  │                    └────────────────────────┘                          │ │
│  └────────────────────────────────────────────────────────────────────────┘ │
│                                                                              │
│  ┌────────────────────────────────────────────────────────────────────────┐ │
│  │  Prometheus Namespace (kube-prometheus-stack)                           │ │
│  │                                                                         │ │
│  │  ┌─────────────────┐   ┌─────────────────┐   ┌─────────────────┐       │ │
│  │  │   Prometheus    │◄──│  DCGM Exporter  │   │    Grafana      │       │ │
│  │  │   :9090         │   │  (GPU metrics)  │   │    :3000        │       │ │
│  │  └─────────────────┘   └─────────────────┘   └─────────────────┘       │ │
│  └────────────────────────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────────────────────────┘
```

## Metrics Available

### Voice Gateway Metrics (port 8080)

| Metric | Type | Description |
|--------|------|-------------|
| `voice_gateway_asr_latency_seconds` | Histogram | ASR transcription latency |
| `voice_gateway_llm_ttft_seconds` | Histogram | LLM Time to First Token |
| `voice_gateway_llm_total_seconds` | Histogram | LLM total generation time |
| `voice_gateway_tts_latency_seconds` | Histogram | TTS synthesis latency |
| `voice_gateway_tts_characters_total` | Histogram | Characters per TTS call |
| `voice_gateway_e2e_latency_seconds` | Histogram | End-to-end latency |
| `voice_gateway_requests_total` | Counter | Total requests (by status) |
| `voice_gateway_active_streams` | Gauge | Current active streams |
| `voice_gateway_*_errors_total` | Counters | Error counts by type |

> **Note**: Token metrics (prompt/completion counts) come from **NIM only** - see NIM Token Metrics below.

### NIM Token Metrics (port 8000/v1/metrics)

Token counts are measured by NIM using the actual Llama tokenizer (source of truth):

| Metric | Type | Description |
|--------|------|-------------|
| `request_generation_tokens` | Histogram | Completion tokens per request |
| `request_prompt_tokens` | Histogram | Prompt tokens per request |
| `generation_tokens_total` | Counter | Total completion tokens |
| `prompt_tokens_total` | Counter | Total prompt tokens |
| `time_to_first_token_seconds` | Histogram | TTFT from NIM |

Pre-computed recording rules (in Prometheus):
- `nim:completion_tokens:p50/p95/p99` - Completion token percentiles
- `nim:prompt_tokens:p50/p95` - Prompt token percentiles
- `nim:tokens_per_second:rate` - Token throughput
- `nim:max_tokens_utilization:percent` - % of max_tokens used

### GPU Metrics (DCGM Exporter)

Since **DCGM is already integrated** in your cluster, these metrics are available:

| Metric | Description |
|--------|-------------|
| `DCGM_FI_DEV_GPU_UTIL` | GPU utilization (%) |
| `DCGM_FI_DEV_MEM_COPY_UTIL` | Memory copy utilization (%) |
| `DCGM_FI_DEV_FB_USED` | Framebuffer memory used (MB) |
| `DCGM_FI_DEV_FB_FREE` | Framebuffer memory free (MB) |
| `DCGM_FI_DEV_POWER_USAGE` | Power usage (W) |
| `DCGM_FI_DEV_GPU_TEMP` | GPU temperature (°C) |
| `DCGM_FI_PROF_GR_ENGINE_ACTIVE` | Graphics engine active time |
| `DCGM_FI_PROF_SM_ACTIVE` | SM active time |

### NIM LLM Metrics (port 8000/v1/metrics)

NIM exposes application-level metrics critical for autoscaling and optimization:

#### Autoscaling Metrics

| Metric | Description | Autoscaling Use |
|--------|-------------|-----------------|
| `num_requests_waiting` | Requests queued | **Primary HPA trigger** |
| `num_requests_running` | Active requests | Load indicator |
| `gpu_cache_usage_perc` | KV Cache usage | Memory pressure |
| `time_to_first_token_seconds` | TTFT histogram | Latency SLA |

#### Token Metrics (for max_tokens optimization)

| Metric | Type | Description | Optimization Use |
|--------|------|-------------|------------------|
| `generation_tokens_total` | Counter | Total completion tokens generated | Throughput tracking |
| `prompt_tokens_total` | Counter | Total prompt tokens processed | System prompt overhead |
| `request_generation_tokens` | Histogram | Completion tokens per request | **Tune max_tokens** |
| `request_prompt_tokens` | Histogram | Prompt tokens per request | Prompt optimization |

See [HPA Design Analysis](HPA_DESIGN_ANALYSIS.md) for autoscaling implementation.

---

## Setup Instructions

### Prerequisites

Your cluster should have:
- **kube-prometheus-stack** deployed in `prometheus` namespace
- **DCGM Exporter** (from GPU Operator) for GPU metrics
- **Voice Gateway** deployed in `voice-workflow` namespace

### 1. Verify Prometheus Stack is Running

```bash
# Check Prometheus pods
kubectl get pods -n prometheus | grep -E "prometheus|grafana"

# Expected output:
# kube-prometheus-stack-grafana-xxx              3/3     Running
# prometheus-kube-prometheus-stack-prometheus-0  2/2     Running
```

### 2. Verify DCGM Exporter is Running

```bash
# Check DCGM exporter pods (from GPU Operator)
kubectl get pods -n gpu-operator -l app=nvidia-dcgm-exporter

# Verify DCGM ServiceMonitor exists
kubectl get servicemonitors -n gpu-operator | grep dcgm
```

DCGM should already be configured. The ServiceMonitor was created with label `release: kube-prometheus-stack`.

### 3. Create ServiceMonitor for Voice Gateway

**Option A: Using the setup script (recommended)**
```bash
./scripts/setup_observability.sh
```

**Option B: Manual apply**
```bash
kubectl apply -f k8s/observability/voice-gateway-servicemonitor.yaml
```

**Option C: Via Helm** (ServiceMonitor is enabled by default)
```bash
./scripts/deploy_gateway.sh
```

### 4. Verify ServiceMonitor is Discovered

```bash
# List all ServiceMonitors
kubectl get servicemonitors -A | grep -E "voice|dcgm"

# Check Prometheus targets
kubectl port-forward -n prometheus svc/kube-prometheus-stack-prometheus 9090:9090
# Open http://localhost:9090/targets and look for voice-gateway-monitor
```

### 5. Access Grafana and Prometheus

#### Option A: Direct Access (on server)

```bash
# Start port-forwards on server (bind to 0.0.0.0 for remote access)
kubectl port-forward -n prometheus svc/kube-prometheus-stack-grafana 3000:80 --address 0.0.0.0 &
kubectl port-forward -n prometheus svc/kube-prometheus-stack-prometheus 9090:9090 --address 0.0.0.0 &
```

#### Option B: Remote Access from Mac via SSH Tunnel

If accessing the server remotely (e.g., from Mac), use SSH tunneling:

**Step 1: Start port-forwards on server**
```bash
# On server (run these in background or separate terminal)
kubectl port-forward -n prometheus svc/kube-prometheus-stack-grafana 3000:80 --address 0.0.0.0 &
kubectl port-forward -n prometheus svc/kube-prometheus-stack-prometheus 9090:9090 --address 0.0.0.0 &
```

**Step 2: Create SSH tunnel from Mac**
```bash
# On Mac terminal - tunnel both Grafana and Prometheus
ssh -L 3001:localhost:3000 -L 9091:localhost:9090 user@server-ip

# Example:
ssh -L 3001:localhost:3000 -L 9091:localhost:9090 sagdesai@10.41.88.111
```

> **Note**: Use different local ports (3001, 9091) if 3000/9090 are already in use on your Mac.

**Step 3: Access dashboards in Mac browser**

| Service | URL | Credentials |
|---------|-----|-------------|
| Grafana | http://localhost:3001 | `admin` / `prom-operator` |
| Prometheus | http://localhost:9091 | (none required) |

#### Grafana Credentials

```bash
# Get Grafana admin password
kubectl get secret -n prometheus kube-prometheus-stack-grafana \
  -o jsonpath='{.data.admin-password}' | base64 -d
# Default: prom-operator
```

### 6. Import Dashboards

#### Dashboard A: NVIDIA DCGM (GPU Metrics) - ID: 12239

1. In Grafana: **☰ Menu** → **Dashboards** → **New** → **Import**
2. Enter Dashboard ID: **`12239`**
3. Click **Load**
4. Select **Prometheus** as data source
5. Click **Import**

This provides:
- GPU utilization
- GPU memory usage  
- Power consumption
- Temperature
- Per-GPU breakdown

#### Dashboard B: Voice Gateway Performance

**Option 1: Import JSON file**

1. Copy dashboard JSON from server to Mac:
   ```bash
   scp user@server:~/voice-voice-workflow/helm/voice-workflow/dashboards/voice-gateway-dashboard.json ~/Desktop/
   ```
2. In Grafana: **☰ Menu** → **Dashboards** → **New** → **Import**
3. Click **Upload dashboard JSON file**
4. Select the downloaded file
5. Select **Prometheus** as data source
6. Click **Import**

**Option 2: Paste JSON directly**

1. In Grafana: **☰ Menu** → **Dashboards** → **New** → **Import**
2. Copy contents from `helm/voice-workflow/dashboards/voice-gateway-dashboard.json`
3. Paste into the **Import via dashboard JSON model** text area
4. Click **Load**
5. Select **Prometheus** as data source
6. Click **Import**

**Option 3: Create manually** with these panels:

**Panel 1: E2E Latency (P50, P95, P99)**
```promql
# P50
histogram_quantile(0.5, sum(rate(voice_gateway_e2e_latency_seconds_bucket[5m])) by (le))

# P95
histogram_quantile(0.95, sum(rate(voice_gateway_e2e_latency_seconds_bucket[5m])) by (le))

# P99
histogram_quantile(0.99, sum(rate(voice_gateway_e2e_latency_seconds_bucket[5m])) by (le))
```

**Panel 2: Component Latency Breakdown**
```promql
# ASR P95
histogram_quantile(0.95, sum(rate(voice_gateway_asr_latency_seconds_bucket[5m])) by (le))

# LLM TTFT P95
histogram_quantile(0.95, sum(rate(voice_gateway_llm_ttft_seconds_bucket[5m])) by (le))

# TTS P95
histogram_quantile(0.95, sum(rate(voice_gateway_tts_latency_seconds_bucket[5m])) by (le))
```

**Panel 3: Request Rate & Errors**
```promql
# Request rate
sum(rate(voice_gateway_requests_total[5m])) by (status)

# Error rate
sum(rate(voice_gateway_asr_errors_total[5m])) + 
sum(rate(voice_gateway_llm_errors_total[5m])) + 
sum(rate(voice_gateway_tts_errors_total[5m]))
```

**Panel 4: Active Streams**
```promql
voice_gateway_active_streams
```

**Panel 5: GPU Utilization (from DCGM)**
```promql
DCGM_FI_DEV_GPU_UTIL{gpu="0"}
```

**Panel 6: GPU Memory Usage**
```promql
DCGM_FI_DEV_FB_USED{gpu="0"} / (DCGM_FI_DEV_FB_USED{gpu="0"} + DCGM_FI_DEV_FB_FREE{gpu="0"}) * 100
```

---

## Creating Custom Grafana Dashboard

### Step-by-Step:

1. **Open Grafana** → **Create** → **Dashboard**

2. **Add Panel: E2E Latency**
   - Visualization: Time series
   - Query A: `histogram_quantile(0.5, sum(rate(voice_gateway_e2e_latency_seconds_bucket[5m])) by (le))`
   - Legend: P50
   - Query B: P95 (same with 0.95)
   - Query C: P99 (same with 0.99)
   - Unit: seconds

3. **Add Panel: Latency Waterfall**
   - Visualization: Bar gauge or Stat
   - Show P95 for ASR, LLM TTFT, TTS
   - Unit: seconds

4. **Add Panel: Request Rate**
   - Visualization: Time series
   - Query: `sum(rate(voice_gateway_requests_total[1m])) by (status)`
   - Unit: requests/sec

5. **Add Panel: GPU Stats**
   - Visualization: Gauge
   - Query: `DCGM_FI_DEV_GPU_UTIL`
   - Unit: percent

6. **Save Dashboard**
   - Export JSON for version control

---

## Autoscaling Metrics (HPA)

For autoscaling, we use Prometheus Adapter to expose custom metrics to the Kubernetes HPA controller.

### Recording Rules

These pre-computed metrics are used by HPA (defined in `k8s/observability/prometheus-rules.yaml`):

| Recording Rule | Source Metric | Purpose |
|----------------|---------------|---------|
| `nim:requests_waiting:total` | `num_requests_waiting` | LLM queue depth (primary scaling signal) |
| `nim:gpu_utilization:avg` | `DCGM_FI_DEV_GPU_UTIL` | GPU utilization (secondary signal) |
| `gateway:active_streams:total` | `voice_gateway_active_streams` | Gateway scaling |

### Autoscaling Dashboard Panels

Add these panels to monitor HPA behavior:

**Panel: Queue Depth (LLM Scaling Trigger)**
```promql
nim:requests_waiting:total
```
- Alert threshold: > 0 sustained
- Expected: 0 under normal load, spikes during traffic bursts

**Panel: HPA Replicas**
```promql
# Current replicas
kube_horizontalpodautoscaler_status_current_replicas{namespace="voice-workflow"}

# Desired replicas
kube_horizontalpodautoscaler_status_desired_replicas{namespace="voice-workflow"}
```

**Panel: Active Streams (Gateway Scaling)**
```promql
gateway:active_streams:total
```

### Verify Custom Metrics API

```bash
# Check Prometheus Adapter is running
kubectl get pods -n prometheus | grep prometheus-adapter

# List available custom metrics
kubectl get --raw /apis/custom.metrics.k8s.io/v1beta1 | jq '.resources[].name'

# Query specific metric
kubectl get --raw "/apis/custom.metrics.k8s.io/v1beta1/namespaces/voice-workflow/metrics/nim_requests_waiting" | jq
```

See [HPA Design Analysis](HPA_DESIGN_ANALYSIS.md) for full autoscaling implementation.

---

## Filler Audio Metrics

The dashboard includes a **"🎙️ Filler Audio (Latency Masking)"** section to monitor how often filler audio masks slow responses.

### Key Metrics

| Metric | Type | Description |
|--------|------|-------------|
| `voice_gateway_filler_sent_total` | Counter | Filler clips sent (labeled by phrase) |
| `voice_gateway_filler_skipped_total` | Counter | Fillers skipped (response was fast) |
| `voice_gateway_filler_cache_size_bytes` | Gauge | Pre-generated cache size in memory |

### Dashboard Panels

| Panel | Description | Alert Thresholds |
|-------|-------------|------------------|
| **Filler Rate/min** | Fillers sent per minute | 🟢 <5, 🟡 5-15, 🔴 >15 |
| **Filler Sent (Total)** | Cumulative count | - |
| **Cache Size** | Memory used by pre-generated fillers | - |
| **Filler Rate %** | % of requests needing filler (>600ms) | 🟢 <30%, 🟡 30-60%, 🔴 >60% |
| **Filler by Phrase** | Usage breakdown by phrase over time | - |

### Interpreting Filler Metrics

- **High Filler Rate (>60%)**: System is consistently slow. Investigate LLM TTFT.
- **Low Filler Rate (<10%)**: System is fast enough. Consider lowering timeout.
- **Uneven Phrase Distribution**: Expected due to random selection, but watch for one phrase dominating.

---

## Token Usage & Optimization Metrics

> **Source of Truth**: All token metrics come from **NIM only** (via ServiceMonitor `nim-llm-monitor`).
> NIM uses the actual Llama tokenizer for accurate counts. Gateway does NOT count tokens.

The dashboard includes a comprehensive **"🪙 Token Usage & Optimization (Source: NIM Metrics)"** section to help tune `max_tokens` and monitor LLM token efficiency.

### Why Token Metrics Matter

| Issue | Impact | What to Monitor |
|-------|--------|-----------------|
| `max_tokens` too high | Slower responses, wasted GPU memory | P99 completion tokens vs limit |
| System prompt too long | Slow TTFT, high prompt token cost | Avg prompt tokens |
| Low throughput | GPU bottleneck | Tokens/second |
| KV Cache pressure | OOM errors, slowdowns | Cache utilization % |

### Token Metrics Panels

The dashboard includes these panels for token optimization:

#### Overview Stats Row

| Panel | Metric | Description |
|-------|--------|-------------|
| **Avg Completion Tokens** | P50 of `request_generation_tokens` | Typical response length |
| **Avg Prompt Tokens** | P50 of `request_prompt_tokens` | System prompt + user input overhead |
| **Tokens/sec** | Rate of `generation_tokens_total` | Token generation throughput |
| **max_tokens Utilization %** | (P50 tokens / 512) × 100 | How much of max_tokens limit is used |
| **Max Tokens (P99)** | P99 of completion tokens | Actual maximum needed |
| **Tokens (1h total)** | Sum of all tokens | For cost/capacity tracking |

#### Time Series Charts

| Panel | Purpose | Key Insight |
|-------|---------|-------------|
| **Completion Tokens Distribution** | Shows P50/P95/P99 vs max_tokens (512) | If P99 << 512, can lower further |
| **Token Throughput** | Prompt vs Completion tokens/sec over time | Identify bottlenecks |
| **Prompt Tokens per Request** | Track system prompt overhead | Large prompts = slow TTFT |
| **KV Cache Usage** | Memory pressure indicator | High cache = risk of OOM |
| **Token Usage Over Time (Stacked)** | Cumulative prompt + completion | Capacity planning |

### Token Recording Rules

These pre-computed metrics are defined in `k8s/observability/prometheus-rules.yaml`:

```yaml
# Token optimization recording rules
- name: token.optimization
  interval: 30s
  rules:
    - record: nim:tokens_per_second:rate      # Token throughput
    - record: nim:completion_tokens:p50       # Avg completion tokens
    - record: nim:completion_tokens:p99       # Max completion tokens (for tuning)
    - record: nim:prompt_tokens:p50           # Avg prompt tokens
    - record: nim:max_tokens_utilization:percent  # % of max_tokens used
    - record: nim:tokens_total:1h             # Hourly token count
    - record: nim:prompt_completion_ratio     # Prompt vs completion ratio
```

### Key PromQL Queries for Token Analysis

```promql
# Average completion tokens per request (tune max_tokens based on this)
histogram_quantile(0.5, sum(rate(request_generation_tokens_bucket{namespace="voice-workflow"}[5m])) by (le))

# P99 completion tokens (your actual max - if << 2048, lower max_tokens)
histogram_quantile(0.99, sum(rate(request_generation_tokens_bucket{namespace="voice-workflow"}[5m])) by (le))

# Token throughput (tokens/sec)
sum(rate(generation_tokens_total{namespace="voice-workflow"}[1m]))

# max_tokens utilization percentage
(histogram_quantile(0.5, sum(rate(request_generation_tokens_bucket[5m])) by (le)) / 2048) * 100

# Prompt to completion ratio (high = verbose prompts)
sum(rate(prompt_tokens_total[5m])) / sum(rate(generation_tokens_total[5m]))
```

### Token Optimization Recommendations

#### 1. Tune `max_tokens` Based on Observed Usage

Current default: `2048` tokens (in `values.yaml`)

| If P99 Completion Tokens | Recommended max_tokens | Benefit |
|--------------------------|------------------------|---------|
| < 200 | 256 | 8x faster termination check |
| < 500 | 512 | 4x faster termination check |
| < 1000 | 1024 | 2x faster termination check |

```yaml
# In helm/voice-workflow/values.yaml
config:
  llm:
    maxTokens: "512"  # Lower if P99 completion tokens < 500
```

#### 2. Optimize System Prompt

Large system prompts increase TTFT. For voice applications:

| Prompt Size | TTFT Impact | Recommendation |
|-------------|-------------|----------------|
| < 200 tokens | Minimal | ✅ Ideal for voice |
| 200-500 tokens | +100-200ms | ⚠️ Consider trimming |
| > 500 tokens | +300ms+ | ❌ Too verbose for voice |

#### 3. Monitor Token Efficiency Ratio

```promql
# Prompt to completion ratio (lower is better for voice)
sum(rate(prompt_tokens_total[5m])) / sum(rate(generation_tokens_total[5m]))
```

| Ratio | Meaning | Action |
|-------|---------|--------|
| < 1.0 | Generating more than prompting | ✅ Good |
| 1.0-2.0 | Equal prompt/completion | ⚠️ Check system prompt |
| > 2.0 | Prompt-heavy | ❌ Trim system prompt |

#### 4. Token-Based Alerts (Optional)

Add to `prometheus-rules.yaml`:

```yaml
- alert: HighPromptTokenUsage
  expr: nim:prompt_tokens:p50 > 400
  for: 5m
  annotations:
    summary: "System prompt may be too verbose"

- alert: LowTokenThroughput
  expr: nim:tokens_per_second:rate < 50
  for: 5m
  annotations:
    summary: "Token generation throughput is low (GPU bottleneck?)"

- alert: HighMaxTokensWaste
  expr: nim:max_tokens_utilization:percent < 10
  for: 30m
  annotations:
    summary: "max_tokens (512) is oversized - consider lowering"
```

---

## Alerting Examples

### Prometheus Alerting Rules

```yaml
# voice-gateway-alerts.yaml
apiVersion: monitoring.coreos.com/v1
kind: PrometheusRule
metadata:
  name: voice-gateway-alerts
  namespace: voice-workflow
spec:
  groups:
    - name: voice-gateway
      rules:
        # High E2E latency alert
        - alert: VoiceGatewayHighLatency
          expr: histogram_quantile(0.95, sum(rate(voice_gateway_e2e_latency_seconds_bucket[5m])) by (le)) > 3
          for: 5m
          labels:
            severity: warning
          annotations:
            summary: "Voice Gateway P95 latency is high"
            description: "P95 E2E latency is {{ $value }}s (threshold: 3s)"
        
        # High error rate alert
        - alert: VoiceGatewayHighErrorRate
          expr: |
            (sum(rate(voice_gateway_requests_total{status="error"}[5m])) / 
             sum(rate(voice_gateway_requests_total[5m]))) > 0.05
          for: 5m
          labels:
            severity: critical
          annotations:
            summary: "Voice Gateway error rate > 5%"
            description: "Error rate is {{ $value | humanizePercentage }}"
        
        # GPU memory exhaustion
        - alert: GPUMemoryHigh
          expr: |
            (DCGM_FI_DEV_FB_USED / (DCGM_FI_DEV_FB_USED + DCGM_FI_DEV_FB_FREE)) > 0.9
          for: 5m
          labels:
            severity: warning
          annotations:
            summary: "GPU memory usage > 90%"
            description: "GPU {{ $labels.gpu }} memory at {{ $value | humanizePercentage }}"
```

---

## Debugging Tips

### Check if metrics are being collected

```bash
# Port-forward to gateway
kubectl port-forward -n voice-workflow svc/voice-gateway-gateway 8080:8080

# View raw metrics
curl http://localhost:8080/metrics

# Check specific metric
curl http://localhost:8080/metrics | grep voice_gateway_e2e_latency
```

### Check Prometheus targets

```bash
# Port-forward to Prometheus
kubectl port-forward -n prometheus svc/kube-prometheus-stack-prometheus 9090:9090

# Open browser: http://localhost:9090/targets
# Look for voice-gateway-monitor and dcgm-exporter targets
```

### Verify DCGM metrics

```bash
# Direct query to DCGM exporter
kubectl exec -n gpu-operator $(kubectl get pods -n gpu-operator -l app=nvidia-dcgm-exporter -o jsonpath='{.items[0].metadata.name}') -- wget -qO- localhost:9400/metrics | head -50
```

---

## Performance Impact

The metrics implementation is designed for **zero latency impact**:

| Component | Overhead | Notes |
|-----------|----------|-------|
| Timer measurements | ~1μs | `time.perf_counter()` |
| Histogram observation | ~5μs | Lock-free in-memory |
| Metrics HTTP server | 0 | Separate thread, separate port |
| Prometheus scrape | 0 | Doesn't affect gRPC |

Total overhead per request: **< 20μs** (negligible vs 500ms+ E2E latency)

---

## Changing LLM Models

When switching to a different LLM model (e.g., from Qwen to Llama), update these configurations:

### 1. Update Grafana Dashboard Variable

The dashboard uses a configurable variable for LLM pod matching:

1. Open Grafana dashboard "Voice Gateway - Scaling, GPU & Performance"
2. Click the **Settings** gear icon (top right)
3. Go to **Variables** → **llm_pod_pattern**
4. Update the pattern to match your new LLM pod name, or select from presets:
   - `qwen.*` - Qwen models
   - `meta-llama.*|llama.*` - Llama models
   - `mistral.*` - Mistral models
   - `qwen.*|meta-llama.*|llama.*` - All common models (default)

**Or** use the dropdown at the top of the dashboard to switch patterns on-the-fly.

### 2. Update NIM ServiceMonitor

The ServiceMonitor must match your LLM service labels:

```bash
# Check your LLM service labels
kubectl get svc -n voice-workflow -l app.kubernetes.io/part-of=nim-service -o yaml | grep "app.kubernetes.io/name"

# Update the ServiceMonitor selector to match
kubectl edit servicemonitor -n prometheus nim-llm-monitor
# Change: matchLabels.app.kubernetes.io/name to your model name
# Example: qwen-2-5-7b-instruct or meta-llama3-8b-instruct
```

**Or** use a flexible selector that works for any LLM:
```yaml
selector:
  matchLabels:
    app.kubernetes.io/part-of: nim-service
  matchExpressions:
  - key: app.kubernetes.io/name
    operator: NotIn
    values: [asr-nim, tts-nim]
```

### Quick Reference: Model Change Checklist

| Component | What to Update | Where |
|-----------|---------------|-------|
| **Grafana Dashboard** | `llm_pod_pattern` variable | Dashboard Settings → Variables |
| **NIM ServiceMonitor** | `selector.matchLabels` | `kubectl edit servicemonitor -n prometheus nim-llm-monitor` |
| **GPU Queries** | Automatic (uses variable) | No action needed |

---

## Troubleshooting

### Dashboard shows blank/zero values for NIM token metrics

**Symptom**: Token Usage section in Grafana shows all zeros:
- Avg Completion Tokens: 0
- Avg Prompt Tokens: 0
- Tokens/sec: 0

**Cause**: NIM ServiceMonitor not applied - Prometheus isn't scraping NIM metrics.

**Solution**:
```bash
# Apply NIM ServiceMonitor
kubectl apply -f k8s/observability/nim-servicemonitor.yaml

# Verify it was created
kubectl get servicemonitor -n prometheus | grep nim
# Expected: nim-llm-monitor

# Wait 30-60 seconds, then verify Prometheus is scraping
kubectl port-forward -n prometheus svc/kube-prometheus-stack-prometheus 9090:9090 &
curl -s "localhost:9090/api/v1/targets" | jq '.data.activeTargets[] | select(.scrapePool | test("nim")) | {health: .health}'
# Expected: {"health": "up"}
```

**Note**: NIM exposes metrics at `/v1/metrics` (not `/metrics`), which the ServiceMonitor is configured for.

### ServiceMonitor created but target not appearing in Prometheus

**Check 1**: Verify ServiceMonitor has correct labels
```bash
kubectl get servicemonitor -n prometheus nim-llm-monitor -o yaml | grep -A5 "labels:"
# Must have: release: kube-prometheus-stack
```

**Check 2**: Verify service has matching labels
```bash
# List LLM services and their labels
kubectl get svc -n voice-workflow -l app.kubernetes.io/part-of=nim-service --show-labels

# The ServiceMonitor selector must match the LLM service name
# If using qwen: app.kubernetes.io/name=qwen-2-5-7b-instruct
# If using llama: app.kubernetes.io/name=meta-llama3-8b-instruct
```

**Check 3**: Wait for Prometheus to reload config (~30-60 seconds)

### GPU Utilization by Workload shows "No data"

**Symptom**: GPU panels in Grafana show "No data":
- GPU Utilization by Workload: No data
- LLM GPU Temp: No data

**Cause**: The dashboard `llm_pod_pattern` variable doesn't match your LLM pod name.

**Solution**:
1. Check your actual LLM pod name:
   ```bash
   kubectl get pods -n voice-workflow | grep -v "asr\|tts\|gateway\|redis"
   ```

2. Update the dashboard variable:
   - Open dashboard Settings → Variables → `llm_pod_pattern`
   - Set pattern to match your pod (e.g., `qwen.*` for Qwen models)
   - Or use the dropdown at the top of the dashboard

3. Verify the query returns data:
   ```bash
   kubectl port-forward -n prometheus svc/kube-prometheus-stack-prometheus 9090:9090 &
   curl -s "localhost:9090/api/v1/query?query=DCGM_FI_DEV_GPU_UTIL{namespace=\"voice-workflow\"}" | jq '.data.result[].metric.pod'
   ```

### PersistentVolumeClaim stuck in Pending on re-deployment

**Symptom**: After deleting and re-deploying, PVCs won't bind.

**Cause**: PersistentVolumes have stale `claimRef` from previous deployment.

**Solution**: The deployment scripts now handle this automatically. If running manually:
```bash
# Clear stale claimRef
kubectl patch pv nim-voice-pv -p '{"spec":{"claimRef": null}}'
kubectl patch pv asr-nim-pv -p '{"spec":{"claimRef": null}}'
kubectl patch pv tts-nim-pv -p '{"spec":{"claimRef": null}}'
```

### Metrics endpoint returns "Not Found"

**For NIM**: Metrics are at `/v1/metrics`, not `/metrics`
```bash
# Correct endpoint
curl localhost:8000/v1/metrics
```

**For Voice Gateway**: Metrics are on port 8080
```bash
curl localhost:8080/metrics
```

