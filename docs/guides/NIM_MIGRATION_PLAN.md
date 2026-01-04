# NIM Migration Plan: Riva SDK → Riva NIMs

## Overview

This document outlines a step-by-step migration from the traditional Riva SDK deployment to NVIDIA Inference Microservices (NIMs) for ASR and TTS. The migration follows an incremental approach with testing checkpoints after each phase.

**Goal**: Zero downtime migration with validation at every step.

**Branch**: `feature/nim-migration`

> 📖 **For detailed rationale and decision analysis, see [ADR-001: NIM Migration](../decisions/ADR-001-nim-migration.md)**

---

## Decision Summary

### Why Migrate to NIMs?

| Factor | Riva SDK (Current) | Riva NIMs (Target) | Winner |
|--------|-------------------|-------------------|--------|
| **Deployment Time** | 20-40 min (model optimization) | 5-10 min (pre-built) | ✅ NIM |
| **Scaling** | ASR+TTS coupled | Independent | ✅ NIM |
| **Model Quality** | Parakeet 600M (EN-only) | Parakeet 1.1B (25 languages) | ✅ NIM |
| **Consistency** | Different from LLM | Same pattern as LLM NIM | ✅ NIM |

**Decision**: Migrate to NIMs for simpler deployment, better models, and multi-language support.

See [ADR-001](../decisions/ADR-001-nim-migration.md) for:
- Full comparison of Riva SDK vs NIMs
- Model comparison (Parakeet 600M vs 1.1B)
- Code change examples
- Risk analysis and mitigation strategies

### Key Points

- ✅ **API Compatible**: NIMs use same gRPC API - `riva.client` SDK works unchanged
- ✅ **Hindi Ready**: Parakeet 1.1B supports 25 languages including Hindi
- ✅ **Rollback Safe**: Keep old Riva running during migration, rollback = config change

---

## Current Architecture (Before)

```
┌────────────────────────────────────────────────────────────────┐
│                    voice-workflow namespace                     │
├────────────────────────────────────────────────────────────────┤
│                                                                 │
│  ┌──────────────────┐    ┌───────────────────────────────────┐ │
│  │  Voice Gateway   │───▶│      Riva Server (GPU 1)          │ │
│  │                  │    │  ┌─────────┐    ┌─────────┐       │ │
│  │                  │    │  │   ASR   │    │   TTS   │       │ │
│  │                  │    │  │Parakeet │    │FastPitch│       │ │
│  │                  │    │  │  600M   │    │+HiFiGAN │       │ │
│  │                  │    │  └─────────┘    └─────────┘       │ │
│  │                  │    └───────────────────────────────────┘ │
│  │                  │                                          │
│  │                  │    ┌───────────────────────────────────┐ │
│  │                  │───▶│      LLM NIM (GPU 0)              │ │
│  │                  │    │    Llama 3.1 8B                   │ │
│  └──────────────────┘    └───────────────────────────────────┘ │
│                                                                 │
└────────────────────────────────────────────────────────────────┘
```

**Issues with Current Setup**:
- Monolithic Riva server (ASR + TTS coupled)
- 20-40 minute first deployment (model optimization)
- Cannot scale ASR independently from TTS
- Older model (Parakeet 600M, English-only)

---

## Target Architecture (After)

```
┌────────────────────────────────────────────────────────────────┐
│                    voice-workflow namespace                     │
├────────────────────────────────────────────────────────────────┤
│                                                                 │
│  ┌──────────────────┐    ┌───────────────────────────────────┐ │
│  │  Voice Gateway   │───▶│      ASR NIM (GPU 1)              │ │
│  │                  │    │   Parakeet 1.1B Multilingual      │ │
│  │                  │    │   25 languages, RNNT              │ │
│  │                  │    └───────────────────────────────────┘ │
│  │                  │                                          │
│  │                  │    ┌───────────────────────────────────┐ │
│  │                  │───▶│      TTS NIM (GPU 2)              │ │
│  │                  │    │   Magpie TTS Multilingual         │ │
│  │                  │    └───────────────────────────────────┘ │
│  │                  │                                          │
│  │                  │    ┌───────────────────────────────────┐ │
│  │                  │───▶│      LLM NIM (GPU 0)              │ │
│  │                  │    │    Llama 3.1 8B                   │ │
│  └──────────────────┘    └───────────────────────────────────┘ │
│                                                                 │
└────────────────────────────────────────────────────────────────┘
```

**Benefits**:
- Independent scaling of ASR, TTS, LLM
- Faster startup (pre-optimized containers)
- Better model (1.1B params, 25 languages)
- Consistent deployment pattern (all NIMs)
- Easier updates (just change container tag)

---

## NIM Operator

All NIMs are managed using the **NVIDIA NIM Operator** via `NIMService` CRD. This provides:
- Consistent deployment pattern across all NIMs
- Built-in health checks and lifecycle management
- Integration with Kubernetes autoscaling
- Simplified storage and secret management

### NIM Container Information

| Service | Container Image | Port (gRPC) | Port (HTTP) |
|---------|-----------------|-------------|-------------|
| ASR | `nvcr.io/nim/nvidia/parakeet-1-1b-rnnt-multilingual:latest` | 50051 | 9000 |
| TTS | `nvcr.io/nim/nvidia/fastpitch-hifigan-tts:latest` | 50051 | 9000 |
| LLM | `nvcr.io/nim/meta/llama-3.1-8b-instruct:1.3.3` | 8000 | 8000 |

### Existing NIM Operator Resources

```bash
# Check NIM Operator CRDs
kubectl get crd | grep nim
# nimcaches.apps.nvidia.com
# nimpipelines.apps.nvidia.com  
# nimservices.apps.nvidia.com

# Check existing NIMServices
kubectl get nimservices -n voice-workflow
```

### Required Secrets (already exist)

| Secret | Purpose |
|--------|---------|
| `ngc-api` | NGC API key for model download |
| `nvcrimagepullsecret` | Docker registry auth for nvcr.io |

---

## Migration Phases

### Pre-Migration Checklist

- [ ] Verify current system is working (run E2E test)
- [ ] Document current performance baseline
- [ ] Ensure NGC_API_KEY is set
- [ ] Check GPU availability (need GPU 1 for ASR, GPU 2 for TTS)
- [ ] Back up current Helm values
- [ ] **[Optional but Recommended]** Setup MIG for autoscaling

```bash
# Verify current setup
kubectl get pods -n voice-workflow
kubectl port-forward -n voice-workflow svc/voice-gateway-gateway 50051:50051 &
# Run test client
cd voice-client && uv run test_mic_client.py

# Save baseline metrics
kubectl top pods -n voice-workflow
```

---

## Phase 1: Deploy ASR NIM (Parallel to Existing Riva)

**Goal**: Deploy ASR NIM alongside existing Riva without disrupting current system.

**Duration**: ~1 hour

### Step 1.1: Create ASR NIM using NIM Operator

We use the `NIMService` CRD (same pattern as existing LLM NIM).

Create `k8s/infra/asr-nim.yaml`:

```yaml
# ASR NIM Service - Using NIM Operator
apiVersion: apps.nvidia.com/v1alpha1
kind: NIMService
metadata:
  name: asr-nim
  namespace: voice-workflow
  labels:
    app: asr-nim
    component: speech
spec:
  # Container image
  image:
    repository: nvcr.io/nim/nvidia/parakeet-1-1b-rnnt-multilingual
    tag: latest
    pullPolicy: IfNotPresent
    pullSecrets:
      - nvcrimagepullsecret
  
  # NGC authentication (existing secret)
  authSecret: ngc-api
  
  replicas: 1
  
  # Environment variables
  env:
    - name: NIM_GRPC_API_PORT
      value: "50051"
    - name: NIM_HTTP_API_PORT
      value: "9000"
    - name: NIM_TAGS_SELECTOR
      value: "mode=str"  # Streaming mode for real-time ASR
    - name: NIM_CACHE_PATH
      value: "/opt/nim/.cache"
  
  # Service exposure
  expose:
    service:
      type: ClusterIP
      port: 50051
  
  # GPU resources
  resources:
    limits:
      nvidia.com/gpu: "1"
    requests:
      memory: "8Gi"
      cpu: "2"
  
  # Storage - uses existing PVC bound to PV on node001
  storage:
    pvc:
      name: asr-nim-cache-pvc
  
  # Health probes
  readinessProbe:
    httpGet:
      path: /v1/health/ready
      port: 9000
    initialDelaySeconds: 60
    periodSeconds: 10
  
  startupProbe:
    httpGet:
      path: /v1/health/ready
      port: 9000
    initialDelaySeconds: 30
    periodSeconds: 10
    failureThreshold: 60  # Allow 10 min for model loading
```

**Note**: PVC `asr-nim-cache-pvc` should be bound to a PV on `node001` (where GPUs are).

### Step 1.2: Deploy ASR NIM

Use the deployment script (handles secrets, validation, and monitoring):

```bash
# Make sure NGC_API_KEY is exported
export NGC_API_KEY='nvapi-...'

# Run the deployment script
./scripts/deploy_asr_nim.sh
```

The script will:
1. ✅ Check prerequisites (kubectl, NGC_API_KEY, cluster connectivity)
2. ✅ Create/update required secrets (ngc-api-key, nvcr.io-secret)
3. ✅ Check GPU availability
4. ✅ Apply the Kubernetes manifests
5. ✅ Wait for deployment with real-time status
6. ✅ Verify the deployment is healthy

**Manual alternative** (if you prefer):

```bash
# Create secrets
kubectl create secret generic ngc-api-key --from-literal=NGC_API_KEY="$NGC_API_KEY" -n voice-workflow
kubectl create secret docker-registry nvcr.io-secret --docker-server=nvcr.io --docker-username='$oauthtoken' --docker-password="$NGC_API_KEY" -n voice-workflow

# Deploy ASR NIM
kubectl apply -f k8s/infra/asr-nim.yaml

# Wait for pod to be ready (may take 5-10 minutes first time)
kubectl wait --for=condition=ready pod -l app=asr-nim -n voice-workflow --timeout=600s

# Check logs
kubectl logs -n voice-workflow -l app=asr-nim -f
```

### Step 1.3: Verify ASR NIM Health

```bash
# Port forward to ASR NIM
kubectl port-forward -n voice-workflow svc/asr-nim 50052:50051 &

# Test with grpcurl (if installed)
grpcurl -plaintext localhost:50052 list

# Or test with Python
python -c "
import riva.client
auth = riva.client.Auth(uri='localhost:50052')
asr = riva.client.ASRService(auth)
print('ASR NIM connected successfully!')
"
```

### ✅ Phase 1 Checkpoint

| Test | Expected | Command |
|------|----------|---------|
| ASR NIM pod running | Running | `kubectl get pods -l app=asr-nim -n voice-workflow` |
| gRPC health check | Healthy | `grpcurl -plaintext localhost:50052 grpc.health.v1.Health/Check` |
| Old Riva still working | Working | Run E2E test with current gateway |

**DO NOT PROCEED** until all checkpoints pass.

---

## Phase 2: Update Gateway to Use ASR NIM

**Goal**: Switch gateway's ASR client to use the new ASR NIM.

**Duration**: ~30 minutes

### Step 2.1: Update Gateway Configuration

Modify `helm/voice-workflow/values.yaml`:

```yaml
# Add new ASR endpoint configuration
gateway:
  config:
    # Change from riva-server to asr-nim
    asr:
      endpoint: "asr-nim:50051"  # NEW: ASR NIM
      # endpoint: "riva-api:50051"  # OLD: Riva Server
    tts:
      endpoint: "riva-api:50051"  # Keep TTS on old Riva for now
    llm:
      endpoint: "nim-llm:8000"
```

### Step 2.2: Update ASR Client Code

Modify `services/voice-gateway/src/clients/asr.py` if endpoint is hardcoded:

```python
# The ASR client should already use config/env vars
# Verify it reads from environment:
import os

ASR_ENDPOINT = os.getenv("ASR_ENDPOINT", "riva-api:50051")

class ASRClient:
    def __init__(self, endpoint: str = None, ...):
        self.endpoint = endpoint or ASR_ENDPOINT
        self.auth = riva.client.Auth(uri=self.endpoint)
        # ... rest of init
```

### Step 2.3: Update ConfigMap

Add to `helm/voice-workflow/templates/configmap.yaml`:

```yaml
data:
  ASR_ENDPOINT: {{ .Values.gateway.config.asr.endpoint | default "riva-api:50051" }}
  TTS_ENDPOINT: {{ .Values.gateway.config.tts.endpoint | default "riva-api:50051" }}
```

### Step 2.4: Deploy Updated Gateway

```bash
# Rebuild gateway image (if code changed)
./scripts/build_gateway.sh

# Upgrade Helm release
helm upgrade voice-gateway helm/voice-workflow \
  --namespace voice-workflow \
  --set gateway.config.asr.endpoint=asr-nim:50051

# Restart gateway to pick up new config
kubectl rollout restart deployment/voice-gateway-gateway -n voice-workflow
kubectl rollout status deployment/voice-gateway-gateway -n voice-workflow
```

### Step 2.5: Test ASR via Gateway

```bash
# Port forward gateway
kubectl port-forward -n voice-workflow svc/voice-gateway-gateway 50051:50051 &

# Run manual test
cd voice-client && uv run test_mic_client.py

# Run automated ASR test
cd services/voice-gateway && uv run pytest tests/test_asr.py -v
```

### ✅ Phase 2 Checkpoint

| Test | Expected | Command |
|------|----------|---------|
| Gateway pod running | Running | `kubectl get pods -l app=voice-gateway -n voice-workflow` |
| ASR transcription works | Transcript returned | Manual mic test |
| E2E voice flow works | Full response | `uv run test_mic_client.py` |
| Latency acceptable | ASR P50 < 1s | Check Grafana dashboard |

**DO NOT PROCEED** until all checkpoints pass.

---

## Phase 3: Deploy TTS NIM (Parallel to Existing Riva)

**Goal**: Deploy TTS NIM alongside existing Riva.

**Duration**: ~1 hour

### Step 3.1: Create TTS NIM Kubernetes Manifests

Create `k8s/infra/tts-nim.yaml`:

```yaml
# TTS NIM Deployment
apiVersion: apps/v1
kind: Deployment
metadata:
  name: tts-nim
  namespace: voice-workflow
  labels:
    app: tts-nim
spec:
  replicas: 1
  selector:
    matchLabels:
      app: tts-nim
  template:
    metadata:
      labels:
        app: tts-nim
    spec:
      containers:
      - name: tts-nim
        image: nvcr.io/nim/nvidia/magpie-tts-multilingual:latest
        env:
        - name: NGC_API_KEY
          valueFrom:
            secretKeyRef:
              name: ngc-api-key
              key: NGC_API_KEY
        - name: NIM_GRPC_API_PORT
          value: "50051"
        - name: NIM_HTTP_API_PORT
          value: "9000"
        ports:
        - containerPort: 50051
          name: grpc
        - containerPort: 9000
          name: http
        resources:
          limits:
            nvidia.com/gpu: 1
            memory: "16Gi"
          requests:
            memory: "8Gi"
        volumeMounts:
        - name: nim-cache
          mountPath: /opt/nim/cache
        - name: shm
          mountPath: /dev/shm
        readinessProbe:
          exec:
            command: ["/bin/grpc_health_probe", "-addr=:50051"]
          initialDelaySeconds: 30
          periodSeconds: 10
        livenessProbe:
          exec:
            command: ["/bin/grpc_health_probe", "-addr=:50051"]
          initialDelaySeconds: 60
          periodSeconds: 30
      volumes:
      - name: nim-cache
        persistentVolumeClaim:
          claimName: tts-nim-cache-pvc
      - name: shm
        emptyDir:
          medium: Memory
          sizeLimit: 8Gi
      imagePullSecrets:
      - name: nvcr.io-secret
      nodeSelector:
        nvidia.com/gpu.product: NVIDIA-A100-SXM4-80GB
---
apiVersion: v1
kind: Service
metadata:
  name: tts-nim
  namespace: voice-workflow
spec:
  selector:
    app: tts-nim
  ports:
  - name: grpc
    port: 50051
    targetPort: 50051
  - name: http
    port: 9000
    targetPort: 9000
  type: ClusterIP
---
apiVersion: v1
kind: PersistentVolumeClaim
metadata:
  name: tts-nim-cache-pvc
  namespace: voice-workflow
spec:
  accessModes:
    - ReadWriteOnce
  storageClassName: local-storage
  resources:
    requests:
      storage: 20Gi
```

### Step 3.2: Deploy TTS NIM

```bash
# Deploy TTS NIM
kubectl apply -f k8s/infra/tts-nim.yaml

# Wait for pod to be ready
kubectl wait --for=condition=ready pod -l app=tts-nim -n voice-workflow --timeout=600s

# Check logs
kubectl logs -n voice-workflow -l app=tts-nim -f
```

### Step 3.3: Verify TTS NIM Health

```bash
# Port forward to TTS NIM
kubectl port-forward -n voice-workflow svc/tts-nim 50053:50051 &

# Test with Python
python -c "
import riva.client
auth = riva.client.Auth(uri='localhost:50053')
tts = riva.client.SpeechSynthesisService(auth)
print('TTS NIM connected successfully!')
"
```

### ✅ Phase 3 Checkpoint

| Test | Expected | Command |
|------|----------|---------|
| TTS NIM pod running | Running | `kubectl get pods -l app=tts-nim -n voice-workflow` |
| gRPC health check | Healthy | `grpcurl -plaintext localhost:50053 grpc.health.v1.Health/Check` |
| Current E2E still works | Working | `uv run test_mic_client.py` |

**DO NOT PROCEED** until all checkpoints pass.

---

## Phase 4: Update Gateway to Use TTS NIM

**Goal**: Switch gateway's TTS client to use the new TTS NIM.

**Duration**: ~30 minutes

### Step 4.1: Update Gateway Configuration

```yaml
# helm/voice-workflow/values.yaml
gateway:
  config:
    asr:
      endpoint: "asr-nim:50051"
    tts:
      endpoint: "tts-nim:50051"  # NEW: TTS NIM
    llm:
      endpoint: "nim-llm:8000"
```

### Step 4.2: Update TTS Client Code (if needed)

Verify `services/voice-gateway/src/clients/tts.py` uses config:

```python
import os

TTS_ENDPOINT = os.getenv("TTS_ENDPOINT", "riva-api:50051")

class TTSClient:
    def __init__(self, endpoint: str = None, ...):
        self.endpoint = endpoint or TTS_ENDPOINT
        self.auth = riva.client.Auth(uri=self.endpoint)
```

### Step 4.3: Deploy Updated Gateway

```bash
# Upgrade Helm release with new TTS endpoint
helm upgrade voice-gateway helm/voice-workflow \
  --namespace voice-workflow \
  --set gateway.config.asr.endpoint=asr-nim:50051 \
  --set gateway.config.tts.endpoint=tts-nim:50051

# Restart gateway
kubectl rollout restart deployment/voice-gateway-gateway -n voice-workflow
kubectl rollout status deployment/voice-gateway-gateway -n voice-workflow
```

### Step 4.4: Full E2E Test

```bash
# Run comprehensive E2E test
kubectl port-forward -n voice-workflow svc/voice-gateway-gateway 50051:50051 &
cd voice-client && uv run test_mic_client.py

# Run load test (light scenario)
cd services/voice-gateway/tests/load
python load_test.py --scenario light --duration 60
```

### ✅ Phase 4 Checkpoint

| Test | Expected | Command |
|------|----------|---------|
| Full E2E works | Voice response | Manual mic test |
| TTS audio quality | Clear speech | Listen to output |
| Load test passes | 100% success | Light load test |
| Latency acceptable | E2E P50 < 2s | Check Grafana |

**DO NOT PROCEED** until all checkpoints pass.

---

## Phase 5: Cleanup & Validation

**Goal**: Remove old Riva deployment and validate final system.

**Duration**: ~1 hour

### Step 5.1: Verify All Services Running

```bash
kubectl get pods -n voice-workflow

# Expected output:
# NAME                           READY   STATUS    
# asr-nim-xxx                    1/1     Running   
# tts-nim-xxx                    1/1     Running   
# nim-llm-xxx                    1/1     Running   
# voice-gateway-gateway-xxx     1/1     Running   
# riva-server-xxx               1/1     Running   <- Still running (will remove)
```

### Step 5.2: Run Full Load Test

```bash
cd services/voice-gateway/tests/load

# Run baseline test
python load_test.py --scenario baseline --duration 120

# Run medium test  
python load_test.py --scenario medium --duration 120

# Compare results with pre-migration baseline
```

### Step 5.3: Remove Old Riva Server

```bash
# Only after all tests pass!

# Uninstall Riva Helm release
helm uninstall riva-server -n voice-workflow

# Delete Riva PVCs (optional, if not needed)
kubectl delete pvc -l app.kubernetes.io/name=riva-api -n voice-workflow

# Verify old pods are gone
kubectl get pods -n voice-workflow
```

### Step 5.4: Update Documentation

- Update README.md with new architecture
- Update deployment scripts
- Archive old Riva Helm chart

### Step 5.5: Final Validation

```bash
# Full regression test
cd voice-client && uv run test_mic_client.py

# Load test all scenarios
cd services/voice-gateway/tests/load
python load_test.py --scenario heavy --duration 300

# Verify metrics in Grafana
# Check: ASR latency, TTS latency, E2E latency, GPU utilization
```

### ✅ Phase 5 Final Checkpoint

| Test | Expected | Status |
|------|----------|--------|
| Old Riva pods removed | 0 pods | |
| ASR NIM running | 1/1 Ready | |
| TTS NIM running | 1/1 Ready | |
| E2E manual test | Working | |
| Load test (heavy) | 100% success | |
| Latency improved or same | P50 < 2s | |
| GPU memory usage | < 80% per GPU | |

---

## Rollback Plan

If any phase fails, rollback to previous state:

### Rollback from Phase 2 (ASR NIM)
```bash
# Revert gateway config to use old Riva
helm upgrade voice-gateway helm/voice-workflow \
  --namespace voice-workflow \
  --set gateway.config.asr.endpoint=riva-api:50051

kubectl rollout restart deployment/voice-gateway-gateway -n voice-workflow
```

### Rollback from Phase 4 (TTS NIM)
```bash
# Revert gateway config to use old Riva for TTS
helm upgrade voice-gateway helm/voice-workflow \
  --namespace voice-workflow \
  --set gateway.config.tts.endpoint=riva-api:50051

kubectl rollout restart deployment/voice-gateway-gateway -n voice-workflow
```

### Full Rollback
```bash
# Delete NIMs
kubectl delete -f k8s/infra/asr-nim.yaml
kubectl delete -f k8s/infra/tts-nim.yaml

# Restore original gateway config
helm upgrade voice-gateway helm/voice-workflow \
  --namespace voice-workflow \
  --reuse-values

kubectl rollout restart deployment/voice-gateway-gateway -n voice-workflow
```

---

## GPU Resource Analysis & Sharing Options

### Actual GPU Memory Requirements

| Service | Model | VRAM Required | Full A100 (80GB) |
|---------|-------|---------------|------------------|
| ASR NIM | Parakeet 1.1B RNNT | ~5-6 GB | 7% utilization |
| TTS NIM | Magpie Multilingual | ~3-4 GB | 5% utilization |
| LLM NIM | Llama 3.1 8B | ~16-20 GB | 25% utilization |

**Key Insight**: ASR + TTS combined need only ~10 GB. Using a full 80GB A100 per service is **extremely wasteful** (12% utilization).

### GPU Sharing Options

| Option | Description | Pros | Cons | Recommended |
|--------|-------------|------|------|-------------|
| **MIG** | Hardware partition A100 into isolated instances | Best isolation, guaranteed resources | Requires MIG-capable GPU, fixed partitions | ✅ Best for production |
| **Time-Slicing** | K8s shares GPU via time multiplexing | Simple setup, flexible | No memory isolation, potential contention | ✅ Good for dev/staging |
| **Separate GPUs** | One GPU per service | Simplest, no contention | Wasteful (12% utilization) | ❌ Not recommended |
| **Co-location** | Run ASR+TTS in same pod | Most efficient | Coupled scaling, complex | ⚠️ Consider for v2 |

### Recommended: MIG Configuration

For A100 80GB, create MIG instances:

```bash
# Example MIG setup (run on GPU node)
sudo nvidia-smi mig -cgi 19,19,19 -C  # Creates 3x ~20GB instances
# Or for more granularity:
sudo nvidia-smi mig -cgi 9,9,9,9,9,9,9 -C  # Creates 7x ~10GB instances
```

| MIG Instance | Size | Assignment |
|--------------|------|------------|
| mig-3g.40gb | 40GB | LLM NIM (Llama 3.1 8B) |
| mig-1g.10gb | 10GB | ASR NIM (Parakeet 1.1B) |
| mig-1g.10gb | 10GB | TTS NIM (Magpie) |

### Recommended: Time-Slicing (Simpler Alternative)

If MIG is not configured, use Kubernetes GPU time-slicing:

```yaml
# ConfigMap for NVIDIA device plugin (time-slicing)
apiVersion: v1
kind: ConfigMap
metadata:
  name: nvidia-device-plugin-config
  namespace: kube-system
data:
  config: |
    version: v1
    sharing:
      timeSlicing:
        resources:
        - name: nvidia.com/gpu
          replicas: 4  # Allow 4 pods to share each GPU
```

### GPU Assignment Plan

#### Option C: Separate GPUs (Current Plan ✅)
| GPU | Before Migration | After Migration |
|-----|------------------|-----------------|
| GPU 0 | LLM NIM (Llama 3.1 8B) | LLM NIM (Llama 3.1 8B) |
| GPU 1 | Riva Server (ASR + TTS) | ASR NIM (Parakeet 1.1B) |
| GPU 2 | Available (LLM replica) | TTS NIM (Magpie) |

**Why this for now**: Simple, easy to debug, easy rollback. Optimize later with MIG.

#### Option A: MIG with Shared GPU (Future Optimization)
| GPU | Configuration | Services | Autoscaling |
|-----|---------------|----------|-------------|
| GPU 0 | Full (80GB) | LLM NIM | 1 replica (can use GPU 2 for more) |
| GPU 1 | 7x 1g.10gb | ASR NIM + TTS NIM | ASR: 1-3, TTS: 1-3 |
| GPU 2 | Free | Available | LLM replica or future |

**Result**: 2 GPUs used, 1 GPU free, full autoscaling for ASR/TTS!

#### Option B: Time-Slicing (Alternative)
| GPU | Services | Notes |
|-----|----------|-------|
| GPU 0 | LLM NIM | Dedicated (high memory) |
| GPU 1 | ASR NIM + TTS NIM | Shared via time-slicing (no isolation) |
| GPU 2 | Free | Available |

### Decision Matrix

| Criteria | MIG | Time-Slicing | Separate GPUs |
|----------|-----|--------------|---------------|
| Setup Complexity | High | Medium | Low |
| Resource Efficiency | ✅ Best | ✅ Good | ❌ Poor |
| Isolation | ✅ Full | ⚠️ Partial | ✅ Full |
| Latency Impact | None | Possible | None |
| GPU Count Needed | 1 | 1-2 | 3 |

### Current Recommendation

**Phase 1 (This Migration)**: Use **Option C (Separate GPUs)** for simplicity.

**Phase 2 (Future Optimization)**: Migrate to **Option A (MIG)** for better resource usage.

**Rationale for phased approach**: 
- Simpler debugging during migration (one change at a time)
- Validates NIM functionality before adding MIG complexity
- Easier rollback if issues arise
- MIG optimization can be done as separate PR after migration is stable

**After this migration completes**: Tag release as `v1.0.0` (major version - NIM architecture)

### MIG + Autoscaling Setup

With MIG, you can pre-create multiple GPU instances and let HPA scale pods into them:

```
GPU 0: Full GPU (80GB)  → LLM NIM (needs memory for batching)
GPU 1: 7x 1g.10gb       → ASR NIM (1-3) + TTS NIM (1-3) + 1 spare
GPU 2: Free (80GB)      → LLM replica or future services
```

**Total capacity:** 
- ASR: 3 replicas max (using MIG instances 1-3)
- TTS: 3 replicas max (using MIG instances 4-6)
- 1 spare MIG instance for headroom
- 1 full GPU free for scaling

**Setup MIG:**
```bash
# On GPU node (requires sudo and GPU reset)
sudo ./scripts/setup_mig.sh

# Restart device plugin to discover MIG devices
kubectl rollout restart daemonset nvidia-device-plugin-daemonset -n kube-system

# Verify MIG resources available
kubectl describe node <gpu-node> | grep nvidia.com/mig
```

**HPA Example for ASR NIM with MIG:**
```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: asr-nim-hpa
  namespace: voice-workflow
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: asr-nim
  minReplicas: 1
  maxReplicas: 4  # Limited by MIG instances created
  metrics:
  - type: Pods
    pods:
      metric:
        name: nvidia_gpu_utilization
      target:
        type: AverageValue
        averageValue: "70"
```

---

## Expected Improvements

| Metric | Before (Riva SDK) | After (NIMs) | Improvement |
|--------|-------------------|--------------|-------------|
| First deploy time | 20-40 min | 5-10 min | 4-8x faster |
| ASR model | Parakeet 600M (EN) | Parakeet 1.1B (25 langs) | 2x params, multilingual |
| TTS model | FastPitch (EN) | Magpie (multilingual) | More natural, multilingual |
| Independent scaling | No (coupled) | Yes | ✅ |
| Container updates | Rebuild models | Pull new tag | Simpler |

---

## Timeline Estimate

| Phase | Duration | Cumulative | Description |
|-------|----------|------------|-------------|
| Pre-migration | 30 min | 30 min | Verify system, backup values |
| Phase 1 | 1 hr | 1.5 hr | Deploy ASR NIM (parallel) |
| Phase 2 | 30 min | 2 hr | Gateway → ASR NIM |
| Phase 3 | 1 hr | 3 hr | Deploy TTS NIM (parallel) |
| Phase 4 | 30 min | 3.5 hr | Gateway → TTS NIM |
| Phase 5 | 1 hr | 4.5 hr | Cleanup old Riva |
| **Phase 6** | 15 min | **4.75 hr** | **Tag v1.0.0 release** |

**Total**: ~5 hours (can be spread across days)

**Future (Post v1.0.0)**:
| Phase | Duration | Description |
|-------|----------|-------------|
| MIG Optimization | 2 hr | Setup MIG, consolidate to 2 GPUs |

---

## Files to Create/Modify

### New Files
- [x] `k8s/infra/asr-nim.yaml` - ASR NIMService ✅ Created (uses NIM Operator)
- [ ] `k8s/infra/tts-nim.yaml` - TTS NIMService (Phase 3)
- [x] `scripts/deploy_asr_nim.sh` - ASR NIM deploy script ✅ Created
- [ ] `scripts/deploy_tts_nim.sh` - TTS NIM deploy script (Phase 3)
- [ ] `scripts/setup_mig.sh` - MIG configuration script (Future Phase - not created yet)

### Modified Files
- [ ] `helm/voice-workflow/values.yaml` - Add ASR/TTS endpoints (Phase 2)
- [ ] `helm/voice-workflow/templates/configmap.yaml` - Add endpoint env vars (Phase 2)
- [ ] `services/voice-gateway/src/clients/asr.py` - Use configurable endpoint (Phase 2)
- [ ] `services/voice-gateway/src/clients/tts.py` - Use configurable endpoint (Phase 4)
- [ ] `services/voice-gateway/src/main.py` - Read endpoint config (Phase 2)
- [ ] `README.md` - Update architecture diagram (Phase 5)
- [ ] `docs/ROADMAP.md` - Add NIM migration phase (Phase 5)

### Files to Remove (Phase 5)
- [ ] `helm/riva-api/` - Old Riva Helm chart (archive, don't delete)
- [ ] `k8s/infra/riva-values.yaml` - Old Riva values (archive)
- [ ] `scripts/deploy_riva.sh` - Old Riva deploy script (archive)

---

---

## Phase 6: Release Tag & Documentation

**Goal**: Tag the release and update documentation.

**Duration**: ~15 minutes

### Step 6.1: Final Validation

```bash
# Run full E2E test
kubectl port-forward -n voice-workflow svc/voice-gateway-gateway 50051:50051 &
cd voice-client && uv run test_mic_client.py

# Run load test
cd services/voice-gateway/tests/load
python load_test.py --scenario medium --duration 120
```

### Step 6.2: Commit All Changes

```bash
cd /home/sagdesai/voice-voice-workflow
git add .
git commit -m "feat: Complete NIM migration for ASR and TTS

- Migrated ASR from Riva SDK to Parakeet 1.1B NIM
- Migrated TTS from Riva SDK to Magpie TTS NIM
- Added deployment scripts for ASR/TTS NIMs
- Updated gateway to use separate ASR/TTS endpoints
- Removed old Riva deployment
- Updated documentation

BREAKING CHANGE: Riva SDK replaced with NIMs"
```

### Step 6.3: Create Release Tag

```bash
# Create annotated tag for major release
git tag -a v1.0.0 -m "v1.0.0 - NIM Architecture

Major release: Migrated from Riva SDK to NVIDIA NIMs

Features:
- ASR: Parakeet 1.1B Multilingual (25 languages)
- TTS: Magpie Multilingual
- LLM: Llama 3.1 8B (unchanged)
- Independent scaling for ASR/TTS
- Faster deployment (no model optimization phase)

Breaking Changes:
- Riva SDK deployment removed
- Separate endpoints for ASR and TTS

See docs/guides/NIM_MIGRATION_PLAN.md for details."

# Push tag to remote
git push origin v1.0.0
git push origin feature/nim-migration
```

### Step 6.4: Merge to Main

```bash
# Create PR and merge
git checkout main
git merge feature/nim-migration
git push origin main
```

### ✅ Phase 6 Final Checklist

| Task | Status |
|------|--------|
| All E2E tests pass | [ ] |
| Load test shows acceptable latency | [ ] |
| All changes committed | [ ] |
| Tag v1.0.0 created | [ ] |
| Branch merged to main | [ ] |
| Documentation updated | [ ] |

---

## Future Phase: MIG Optimization (Post v1.0.0)

**Goal**: Optimize GPU usage with MIG for better resource utilization and autoscaling.

**When to do this**: After v1.0.0 is stable in production.

**Benefits**:
- Run ASR + TTS on single GPU (free up GPU 2)
- Enable autoscaling 1-3 replicas for each service
- Better resource utilization (10GB vs 80GB per service)

**See**: [GPU Resource Analysis](#gpu-resource-analysis--sharing-options) section and `scripts/setup_mig.sh`

### MIG Migration Steps (Future)

1. Schedule maintenance window (requires GPU workload restart)
2. Run `scripts/setup_mig.sh` on GPU node
3. Update ASR/TTS deployments to use `nvidia.com/mig-1g.10gb`
4. Configure HPA for ASR/TTS with MIG
5. Tag release as `v1.1.0`

---

## Next Steps

1. **Start Phase 1**: Deploy ASR NIM
   ```bash
   ./scripts/deploy_asr_nim.sh
   ```
2. **Test thoroughly** before each phase transition
3. **Document** any issues encountered
4. **Update** this plan as needed

Ready to start? Run:
```bash
git checkout feature/nim-migration
./scripts/deploy_asr_nim.sh
```

