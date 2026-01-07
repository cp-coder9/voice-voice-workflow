# Deployment Guide

Complete guide for deploying the Voice-to-Voice Workflow on Kubernetes using NVIDIA NIMs.

## Prerequisites

- **Kubernetes**: Cluster with NVIDIA GPU support (A100 recommended)
- **NIM Operator**: Installed on cluster (`kubectl get crd nimservices.apps.nvidia.com`)
- **Helm**: v3.x installed
- **NGC API Key**: Get from [NGC](https://ngc.nvidia.com/)
- **uv**: Python package manager (for building gateway)
- **Storage Directories**: Created on GPU node (one-time setup, see below)
- **Redis**: Deployed for conversation memory (deployed automatically by scripts)

```bash
# Install uv
curl -LsSf https://astral.sh/uv/install.sh | sh

# Export NGC API Key
export NGC_API_KEY='nvapi-...'
```

---

## One-Time Node Setup (Required)

Before first deployment, create local storage directories on the GPU node. This is a **one-time setup** - directories persist across deployments.

```bash
# SSH to GPU node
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

> **Why?** The deployment uses local PersistentVolumes which require pre-existing directories on the node. Unlike cloud storage, local PVs don't create directories automatically.

---

## Deployment Options

### Option A: MIG Deployment (Recommended for Production)

**Best for**: Production environments where LLM scaling is needed.

ASR + TTS share one GPU via MIG, freeing a GPU for LLM scaling.

```
┌─────────────────────────────────────────────────────────────┐
│ GPU 0: MIG (2x 3g.40gb)                                      │
│        ├── Instance 0: ASR NIM (~10GB)                       │
│        └── Instance 1: TTS NIM (~14GB)                       │
│ GPU 1: LLM NIM (full GPU, ~73GB)                             │
│ GPU 2: FREE (available for LLM scaling)                      │
└─────────────────────────────────────────────────────────────┘
```

**⚠️ Requires MIG to be pre-configured.** See [MIG_SETUP.md](MIG_SETUP.md) first.

```bash
# Deploy all services with MIG
./scripts/deploy_mig.sh

# Deploy gateway
./scripts/deploy_gateway.sh
```

### Option B: Standard Deployment

**Best for**: Development, testing, or when MIG is not available.

Each NIM gets a dedicated full GPU.

```
┌─────────────────────────────────────────────────────────────┐
│ GPU 0: ASR NIM (full GPU, ~10GB used)                        │
│ GPU 1: TTS NIM (full GPU, ~14GB used)                        │
│ GPU 2: LLM NIM (full GPU, ~73GB used)                        │
└─────────────────────────────────────────────────────────────┘
```

```bash
# Deploy all services (standard)
./scripts/deploy_standard.sh

# Deploy gateway
./scripts/deploy_gateway.sh
```

---

## Quick Start (Standard Deployment)

### Step 1: Deploy Infrastructure and NIMs

```bash
./scripts/deploy_standard.sh
```

This script:
1. Creates namespace and PVCs
2. Creates NGC secrets
3. Deploys ASR, TTS, and LLM NIMs
4. Waits for all services to be ready

### Step 2: Deploy Gateway

```bash
# Set your container registry
export REGISTRY=docker.io/yourusername
export IMAGE_TAG=v1.0.0

# Build and push container image
./scripts/build_gateway.sh

# Deploy to Kubernetes
./scripts/deploy_gateway.sh
```

### Step 3: Verify Deployment

```bash
# Check status
./scripts/deploy_standard.sh --status

# Or manually
kubectl get nimservice -n voice-workflow
kubectl get pods -n voice-workflow
```

---

## Deployment Scripts Reference

| Script | Description | GPU Configuration |
|--------|-------------|-------------------|
| `deploy_mig.sh` | Deploy with MIG | ASR+TTS on MIG, LLM on full GPU |
| `deploy_standard.sh` | Deploy without MIG | Each NIM on full GPU |
| `deploy_gateway.sh` | Deploy voice gateway | No GPU required |
| `deploy_infra.sh` | Deploy only infrastructure | N/A |

### Script Options

```bash
# Standard Deployment
./scripts/deploy_standard.sh              # Deploy all
./scripts/deploy_standard.sh --asr-only   # Deploy only ASR
./scripts/deploy_standard.sh --tts-only   # Deploy only TTS
./scripts/deploy_standard.sh --llm-only   # Deploy only LLM
./scripts/deploy_standard.sh --status     # Show status

# MIG Deployment
./scripts/deploy_mig.sh                   # Deploy all
./scripts/deploy_mig.sh --skip-llm        # Deploy ASR + TTS only
./scripts/deploy_mig.sh --status          # Show status
```

---

## Manual Deployment

If you prefer manual control:

### Step 1: Deploy Storage and Namespace

```bash
kubectl apply -f k8s/infra/00-namespace-pvc.yaml
```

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

### Step 3: Deploy Redis (ADR-003)

Redis is required for conversation memory. See [ADR-003](../decisions/ADR-003-conversation-memory.md).

```bash
kubectl apply -f k8s/infra/redis.yaml

# Wait for Redis to be ready
kubectl wait --for=condition=available deployment/redis -n voice-workflow --timeout=60s
```

### Step 4: Deploy NIMs

**Standard (full GPUs):**
```bash
kubectl apply -f k8s/infra/asr-nim.yaml
kubectl apply -f k8s/infra/tts-nim.yaml
kubectl apply -f k8s/infra/nim-llm.yaml
```

**MIG (requires MIG pre-configured):**
```bash
kubectl apply -f k8s/infra/asr-nim-mig.yaml
kubectl apply -f k8s/infra/tts-nim-mig.yaml
kubectl apply -f k8s/infra/nim-llm.yaml
```

**Wait time**: 
- LLM NIM: 5-10 minutes (model download)
- ASR NIM: 5-10 minutes
- TTS NIM: 10-30 minutes (TensorRT engine build on first run)

---

## Service Endpoints

| Service | Endpoint | Port | Protocol | Purpose |
|---------|----------|------|----------|---------|
| ASR NIM | `asr-nim` | 50051 | gRPC | Speech-to-text |
| TTS NIM | `tts-nim` | 50051 | gRPC | Text-to-speech |
| LLM NIM | `meta-llama3-8b-instruct` | 8000 | HTTP | Language model |
| Gateway | `voice-gateway-gateway` | 50051 | gRPC | Voice orchestration |
| Redis | `redis` | 6379 | TCP | Session storage (ADR-003) |

---

## Resource Requirements

### Standard Deployment (3 GPUs)

| Component | CPU | Memory | GPU | VRAM Used |
|-----------|-----|--------|-----|-----------|
| ASR NIM | 2 | 8Gi | 1 (full) | ~10GB |
| TTS NIM | 2 | 8Gi | 1 (full) | ~14GB |
| LLM NIM | - | - | 1 (full) | ~73GB |
| Gateway | 50m | 128Mi | - | - |
| Redis | 50m | 64Mi | - | - |

### MIG Deployment (2 GPUs + 1 MIG)

| Component | CPU | Memory | GPU Resource | VRAM Used |
|-----------|-----|--------|--------------|-----------|
| ASR NIM | 2 | 8Gi | `mig-3g.40gb` | ~10GB |
| TTS NIM | 2 | 8Gi | `mig-3g.40gb` | ~14GB |
| LLM NIM | - | - | 1 (full) | ~73GB |
| Gateway | 50m | 128Mi | - | - |
| Redis | 50m | 64Mi | - | - |

---

## Troubleshooting

### Pod stuck in ContainerCreating (FailedMount)

**Error**: `path "/mnt/nim-models/tts-nim" does not exist`

The local storage directory doesn't exist on the node. This is a one-time setup issue.

```bash
# Check pod events
kubectl describe pod -l app=tts-nim -n voice-workflow | grep -A5 Events

# Fix: Create directory on GPU node
ssh node001
sudo mkdir -p /mnt/nim-models/tts-nim
sudo chmod 777 /mnt/nim-models/tts-nim

# Restart the pod
kubectl delete pod -l app=tts-nim -n voice-workflow
```

See [One-Time Node Setup](#one-time-node-setup-required) for all required directories.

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

### MIG resources not visible

```bash
# Check MIG instances on node
ssh node001 "nvidia-smi mig -lgi"

# Check allocatable MIG resources
kubectl get node node001 -o jsonpath='{.status.allocatable}' | jq | grep mig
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
kubectl exec -n voice-workflow -it deploy/voice-gateway-gateway -- \
  python -c "import socket; s=socket.socket(); s.connect(('asr-nim', 50051))"
```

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

## Related Documentation

- [MIG Setup Guide](MIG_SETUP.md) - Configure MIG on GPU node
- [MIG Deployment Guide](MIG_IMPLEMENTATION_PLAN.md) - MIG deployment details
- [Client Setup](CLIENT_SETUP.md) - Testing with voice client
- [Configuration Reference](../reference/CONFIGURATION.md) - Detailed configuration options
