# Deployment Guide

Complete guide for deploying the Voice-to-Voice Workflow on Kubernetes using NVIDIA NIMs.

## Prerequisites

- **Kubernetes**: Cluster with NVIDIA GPU support (A100 recommended)
- **NIM Operator**: Installed on cluster (`kubectl get crd nimservices.apps.nvidia.com`)
- **Helm**: v3.x installed
- **NGC API Key**: Get from [NGC](https://ngc.nvidia.com/)
- **uv**: Python package manager (for building gateway)

```bash
# Install uv
curl -LsSf https://astral.sh/uv/install.sh | sh

# Export NGC API Key
export NGC_API_KEY='nvapi-...'
```

## Architecture Overview

```
┌─────────────┐     ┌─────────────┐     ┌─────────────┐
│   ASR NIM   │     │   LLM NIM   │     │   TTS NIM   │
│ Parakeet    │     │ Llama 3.1   │     │  Magpie     │
│   1.1B      │     │    8B       │     │   TTS       │
│  (GPU 1)    │     │  (GPU 0)    │     │  (GPU 2)    │
└──────┬──────┘     └──────┬──────┘     └──────┬──────┘
       │                   │                   │
       └───────────────────┼───────────────────┘
                           │
                    ┌──────┴──────┐
                    │   Gateway   │
                    │  (No GPU)   │
                    └─────────────┘
```

## Deployment Steps

### Step 1: Deploy Storage and Namespace

```bash
kubectl apply -f k8s/infra/00-namespace-pvc.yaml
```

This creates:
- `voice-workflow` namespace
- Persistent volumes for NIM model caching on GPU node
- Storage claims for ASR, TTS, and LLM NIMs

### Step 2: Create NGC Secrets

```bash
# Create NGC API secret
kubectl create secret generic ngc-api \
  --from-literal=NGC_API_KEY="$NGC_API_KEY" \
  -n voice-workflow

# Create image pull secret
kubectl create secret docker-registry nvcrimagepullsecret \
  --docker-server=nvcr.io \
  --docker-username='$oauthtoken' \
  --docker-password="$NGC_API_KEY" \
  -n voice-workflow
```

### Step 3: Deploy NIMs

#### Option A: Using Scripts (Recommended)

```bash
# Deploy ASR NIM (Parakeet 1.1B - 25 languages)
./scripts/deploy_asr_nim.sh

# Deploy TTS NIM (Magpie Multilingual)
./scripts/deploy_tts_nim.sh

# Deploy LLM NIM
kubectl apply -f k8s/infra/nim-llm.yaml
```

#### Option B: Manual Deployment

```bash
kubectl apply -f k8s/infra/asr-nim.yaml
kubectl apply -f k8s/infra/tts-nim.yaml
kubectl apply -f k8s/infra/nim-llm.yaml
```

**Wait time**: 
- LLM NIM: 5-10 minutes (model download)
- ASR NIM: 5-10 minutes
- TTS NIM: 10-20 minutes (TensorRT engine build on first run)

### Step 4: Build and Deploy Gateway

```bash
# Set your container registry
export REGISTRY=docker.io/yourusername
export IMAGE_TAG=v1.0.0

# Build and push container image
./scripts/build_gateway.sh

# Deploy to Kubernetes
./scripts/deploy_gateway.sh
```

### Step 5: Verify Deployment

```bash
# Check all pods
kubectl get pods -n voice-workflow

# Expected output:
# NAME                                       READY   STATUS    AGE
# asr-nim-xxx                                1/1     Running   ...
# tts-nim-xxx                                1/1     Running   ...
# meta-llama3-8b-instruct-xxx                1/1     Running   ...
# voice-gateway-gateway-xxx                  1/1     Running   ...

# Check NIMService status
kubectl get nimservice -n voice-workflow

# Check gateway logs
kubectl logs -n voice-workflow -l app=voice-gateway
```

### Step 6: Setup Observability (Recommended)

```bash
./scripts/setup_observability.sh
```

This creates ServiceMonitors and recording rules for Prometheus.

---

## Service Endpoints

| Service | Endpoint | Port | Protocol |
|---------|----------|------|----------|
| ASR NIM | `asr-nim` | 50051 | gRPC |
| TTS NIM | `tts-nim` | 50051 | gRPC |
| LLM NIM | `meta-llama3-8b-instruct` | 8000 | HTTP |
| Gateway | `voice-gateway-gateway` | 50051 | gRPC |

---

## Resource Requirements

| Component | CPU Request | Memory Request | GPU | VRAM |
|-----------|-------------|----------------|-----|------|
| ASR NIM | 2 | 8Gi | 1 | ~6GB |
| TTS NIM | 2 | 8Gi | 1 | ~8GB |
| LLM NIM | - | - | 1 | ~20GB |
| Gateway | 50m | 128Mi | - | - |

**Total**: 3x NVIDIA A100 GPUs recommended

---

## Troubleshooting

### NIMs not starting

```bash
# Check NIMService status
kubectl get nimservice -n voice-workflow

# Check pod events
kubectl describe pod -l app.kubernetes.io/name=asr-nim -n voice-workflow

# Check logs
kubectl logs -l app.kubernetes.io/name=asr-nim -n voice-workflow
```

### GPU not available

```bash
# Check GPU resources
kubectl describe node <gpu-node> | grep nvidia.com/gpu

# Check GPU pods
kubectl get pods -A -o wide | grep nvidia
```

### TTS NIM slow to start

TTS NIM builds TensorRT engines on first run. This can take 15-30 minutes.

```bash
# Check TTS logs for build progress
kubectl logs -l app.kubernetes.io/name=tts-nim -n voice-workflow -f
```

### Gateway can't connect to NIMs

```bash
# Verify services exist
kubectl get svc -n voice-workflow

# Test connectivity
kubectl exec -n voice-workflow -l app=voice-gateway -- \
  python -c "import socket; s=socket.socket(); s.connect(('asr-nim', 50051))"
```

---

## Optional: Autoscaling (HPA)

For production deployments, enable Horizontal Pod Autoscaling:

```bash
./scripts/setup_autoscaling.sh
```

See [HPA Design Analysis](HPA_DESIGN_ANALYSIS.md) for details.

---

## Useful Commands

```bash
# View all resources
kubectl get all -n voice-workflow

# Watch pod logs
kubectl logs -n voice-workflow -l app=voice-gateway -f

# Check NIMService status
kubectl get nimservice -n voice-workflow -o wide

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
vim helm/voice-workflow/values.yaml
./scripts/deploy_gateway.sh
kubectl rollout restart deployment/voice-gateway-gateway -n voice-workflow
```
