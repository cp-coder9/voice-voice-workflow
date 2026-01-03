# Deployment Guide

Complete guide for deploying the Voice-to-Voice Workflow on Kubernetes.

## Prerequisites

- **Kubernetes**: Cluster with NVIDIA GPU support
- **Helm**: v3.x installed
- **NGC API Key**: Get from [NGC](https://ngc.nvidia.com/)
- **uv**: Python package manager (for building)

```bash
# Install uv
curl -LsSf https://astral.sh/uv/install.sh | sh

# Export NGC API Key
export NGC_API_KEY='nvapi-...'
```

## Deployment Steps

### Step 1: Deploy Infrastructure

Deploy namespace, PVCs, and LLM NIM:

```bash
./scripts/deploy_infra.sh
```

This creates:
- `voice-workflow` namespace
- Persistent volumes for model caching
- NGC secrets for image pulling
- LLM NIM deployment (Llama 3.1 8B)

**Wait time**: 5-15 minutes for NIM to download and start.

### Step 2: Deploy Riva (ASR/TTS)

```bash
./scripts/deploy_riva.sh
```

This deploys:
- Riva ASR (Parakeet 0.6B)
- Riva TTS (FastPitch + HiFiGAN)

**Wait time**: 20-40 minutes (first deployment downloads and optimizes models).

### Step 3: Build and Deploy Gateway

```bash
# Set your container registry and image tag
export REGISTRY=docker.io/sagdesai    # Required: your container registry
export IMAGE_TAG=latest               # Optional: defaults to 'latest'

# Build and push container image
./scripts/build_gateway.sh

# Deploy to Kubernetes (uses same REGISTRY and IMAGE_TAG)
./scripts/deploy_gateway.sh
```

> **Note**: Both scripts read `REGISTRY` and `IMAGE_TAG` from environment variables.
> The image will be: `$REGISTRY/voice-gateway:$IMAGE_TAG`

### Step 4: Verify Deployment

```bash
# Check all pods
kubectl get pods -n voice-workflow

# Expected output:
# NAME                                       READY   STATUS    AGE
# meta-llama3-8b-instruct-xxx                1/1     Running   ...
# riva-api-xxx                               1/1     Running   ...
# tritongroup0-xxx                           1/1     Running   ...
# voice-gateway-gateway-xxx                  1/1     Running   ...

# Check gateway logs
kubectl logs -n voice-workflow -l app=voice-gateway
```

### Step 5: Setup Observability (Recommended)

Enable Prometheus metrics scraping for full dashboard visibility:

```bash
./scripts/setup_observability.sh
```

This creates:
- **Voice Gateway ServiceMonitor** - Scrapes gateway metrics (latency, requests, errors)
- **NIM LLM ServiceMonitor** - Scrapes token metrics (prompt/completion tokens, TTFT)
- **Prometheus recording rules** - Pre-computed metrics for dashboards

> **Important**: Without this step, Grafana dashboards will show blank/zero values for NIM token metrics.

**Manual setup** (if script fails):
```bash
kubectl apply -f k8s/observability/voice-gateway-servicemonitor.yaml
kubectl apply -f k8s/observability/nim-servicemonitor.yaml
kubectl apply -f k8s/observability/prometheus-rules.yaml
```

**Verify metrics are being scraped**:
```bash
# Check ServiceMonitors exist
kubectl get servicemonitor -n prometheus | grep -E "voice|nim"

# Expected output:
# nim-llm-monitor          ...
# voice-gateway-monitor    ...
```

---

## Reference

### Kubernetes Resources

| Resource | Name | Purpose |
|----------|------|---------|
| Deployment | `voice-gateway-gateway` | Gateway pods |
| Service | `voice-gateway-gateway` | ClusterIP (50051) |
| ConfigMap | `voice-gateway-config` | Runtime config |
| PDB | `voice-gateway-gateway-pdb` | Disruption protection |
| Secret | `voice-gateway-secrets` | Credentials (optional) |

### Resource Requirements

| Component | CPU Request | CPU Limit | Memory Request | Memory Limit | GPU |
|-----------|-------------|-----------|----------------|--------------|-----|
| Gateway | 50m | 500m | 128Mi | 512Mi | - |
| LLM NIM | - | - | - | - | 1 |
| Riva | - | - | - | - | 1 |

### Health Checks

| Probe | Type | Port | Delay | Period |
|-------|------|------|-------|--------|
| Liveness | TCP | 50051 | 15s | 30s |
| Readiness | TCP | 50051 | 5s | 10s |

---

## Troubleshooting

### Pods not starting

```bash
# Check pod events
kubectl describe pod -n voice-workflow -l app=voice-gateway

# Check resource availability
kubectl top nodes
```

### Gateway can't connect to Riva/NIM

```bash
# Verify services exist
kubectl get svc -n voice-workflow

# Test connectivity from gateway pod
kubectl exec -n voice-workflow -l app=voice-gateway -- \
  python -c "import socket; s=socket.socket(); s.connect(('riva-api', 50051))"
```

### PDB blocking drains

```bash
# Check PDB status
kubectl get pdb -n voice-workflow

# If needed, scale up before drain
kubectl scale deployment/voice-gateway-gateway --replicas=2 -n voice-workflow
```

---

## Optional: Autoscaling (HPA)

For production deployments, enable Horizontal Pod Autoscaling using custom metrics.

**Full Documentation**: See [HPA Design Analysis](HPA_DESIGN_ANALYSIS.md) for complete implementation details.

**Quick Overview**:
| Component | Scaling Metric | Range |
|-----------|---------------|-------|
| LLM NIM | `num_requests_waiting` (queue depth) | 1-2 pods |
| Voice Gateway | `voice_gateway_active_streams` | 1-5 pods |

```bash
# Deploy all autoscaling infrastructure (recommended)
./scripts/setup_autoscaling.sh

# Or manually:
# 1. Apply Prometheus recording rules
kubectl apply -f k8s/observability/prometheus-rules.yaml

# 2. Apply NIM ServiceMonitor
kubectl apply -f k8s/observability/nim-servicemonitor.yaml

# 3. Install Prometheus Adapter
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm upgrade --install prometheus-adapter prometheus-community/prometheus-adapter \
    --namespace prometheus \
    -f k8s/observability/prometheus-adapter-values.yaml

# 4. Apply HPAs
kubectl apply -f k8s/autoscaling/nim-hpa.yaml
kubectl apply -f k8s/autoscaling/gateway-hpa.yaml

# 5. Verify
kubectl get hpa -n voice-workflow
```

---

## Optional: Deploy Observability Stack (New Clusters Only)

> **Skip this section** if your cluster already has Prometheus and Grafana installed.
> Step 5 above configures an *existing* Prometheus to scrape metrics.
> This section installs Prometheus/Grafana *from scratch*.

If you don't have Prometheus and Grafana, deploy kube-prometheus-stack:

### Install kube-prometheus-stack

```bash
# Add Helm repo
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo update

# Create namespace
kubectl create namespace prometheus

# Install with GPU monitoring enabled
helm install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
  -n prometheus \
  --set prometheus.prometheusSpec.serviceMonitorSelectorNilUsesHelmValues=false \
  --set grafana.adminPassword=prom-operator
```

### Create DCGM ServiceMonitor (for GPU metrics)

```bash
cat <<EOF | kubectl apply -f -
apiVersion: monitoring.coreos.com/v1
kind: ServiceMonitor
metadata:
  name: dcgm-exporter
  namespace: gpu-operator
  labels:
    release: kube-prometheus-stack
spec:
  selector:
    matchLabels:
      app: nvidia-dcgm-exporter
  namespaceSelector:
    matchNames:
      - gpu-operator
  endpoints:
    - port: gpu-metrics
      path: /metrics
EOF
```

### Verify Installation

```bash
# Check pods
kubectl get pods -n prometheus

# Expected:
# kube-prometheus-stack-grafana-xxx              3/3     Running
# prometheus-kube-prometheus-stack-prometheus-0  2/2     Running
```

See [Observability Guide](OBSERVABILITY.md) for dashboard setup and metrics details.

---

## Useful Commands

```bash
# View all resources
kubectl get all -n voice-workflow

# Watch pod logs
kubectl logs -n voice-workflow -l app=voice-gateway -f

# Check ConfigMap
kubectl get configmap voice-gateway-config -n voice-workflow -o yaml

# Restart gateway
kubectl rollout restart deployment/voice-gateway-gateway -n voice-workflow

# Scale gateway
kubectl scale deployment/voice-gateway-gateway --replicas=2 -n voice-workflow
```

---

## Configuration

For detailed configuration options, see [Configuration Reference](../reference/CONFIGURATION.md).

**Quick config change:**
```bash
# Edit values.yaml, then redeploy
vim helm/voice-workflow/values.yaml
./scripts/deploy_gateway.sh
kubectl rollout restart deployment/voice-gateway-gateway -n voice-workflow
```
