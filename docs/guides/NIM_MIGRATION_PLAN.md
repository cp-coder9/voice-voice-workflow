# NIM Migration Plan: Riva SDK → Riva NIMs

## Overview

This document outlines a step-by-step migration from the traditional Riva SDK deployment to NVIDIA Inference Microservices (NIMs) for ASR and TTS. The migration follows an incremental approach with testing checkpoints after each phase.

**Goal**: Zero downtime migration with validation at every step.

**Branch**: `feature/nim-migration`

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

## NIM Container Information

| Service | Container Image | Port (gRPC) | Port (HTTP) |
|---------|-----------------|-------------|-------------|
| ASR | `nvcr.io/nim/nvidia/parakeet-1_1b-rnnt-multilingual-asr:latest` | 50051 | 9000 |
| TTS | `nvcr.io/nim/nvidia/magpie-tts-multilingual:latest` | 50051 | 9000 |
| LLM | `nvcr.io/nim/meta/llama-3.1-8b-instruct:latest` | 8000 | 8000 |

---

## Migration Phases

### Pre-Migration Checklist

- [ ] Verify current system is working (run E2E test)
- [ ] Document current performance baseline
- [ ] Ensure NGC_API_KEY is set
- [ ] Check GPU availability (need GPU 1 for ASR, GPU 2 for TTS)
- [ ] Back up current Helm values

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

### Step 1.1: Create ASR NIM Kubernetes Manifests

Create `k8s/infra/asr-nim.yaml`:

```yaml
# ASR NIM Deployment
apiVersion: apps/v1
kind: Deployment
metadata:
  name: asr-nim
  namespace: voice-workflow
  labels:
    app: asr-nim
spec:
  replicas: 1
  selector:
    matchLabels:
      app: asr-nim
  template:
    metadata:
      labels:
        app: asr-nim
    spec:
      containers:
      - name: asr-nim
        image: nvcr.io/nim/nvidia/parakeet-1_1b-rnnt-multilingual-asr:latest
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
          claimName: asr-nim-cache-pvc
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
  name: asr-nim
  namespace: voice-workflow
spec:
  selector:
    app: asr-nim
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
  name: asr-nim-cache-pvc
  namespace: voice-workflow
spec:
  accessModes:
    - ReadWriteOnce
  storageClassName: local-storage
  resources:
    requests:
      storage: 30Gi
```

### Step 1.2: Deploy ASR NIM

```bash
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

## GPU Assignment Plan

| GPU | Before Migration | After Migration |
|-----|------------------|-----------------|
| GPU 0 | LLM NIM (Llama 3.1 8B) | LLM NIM (Llama 3.1 8B) |
| GPU 1 | Riva Server (ASR + TTS) | ASR NIM (Parakeet 1.1B) |
| GPU 2 | Available (LLM replica) | TTS NIM (Magpie) |

**Note**: If you only have 2 GPUs, ASR and TTS NIMs can potentially share GPU 1 using MIG or time-sharing.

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

| Phase | Duration | Cumulative |
|-------|----------|------------|
| Pre-migration | 30 min | 30 min |
| Phase 1 (ASR NIM deploy) | 1 hr | 1.5 hr |
| Phase 2 (Gateway→ASR NIM) | 30 min | 2 hr |
| Phase 3 (TTS NIM deploy) | 1 hr | 3 hr |
| Phase 4 (Gateway→TTS NIM) | 30 min | 3.5 hr |
| Phase 5 (Cleanup & validation) | 1 hr | 4.5 hr |

**Total**: ~4-5 hours (can be spread across days)

---

## Files to Create/Modify

### New Files
- [ ] `k8s/infra/asr-nim.yaml` - ASR NIM deployment
- [ ] `k8s/infra/tts-nim.yaml` - TTS NIM deployment
- [ ] `scripts/deploy_asr_nim.sh` - ASR NIM deploy script
- [ ] `scripts/deploy_tts_nim.sh` - TTS NIM deploy script

### Modified Files
- [ ] `helm/voice-workflow/values.yaml` - Add ASR/TTS endpoints
- [ ] `helm/voice-workflow/templates/configmap.yaml` - Add endpoint env vars
- [ ] `services/voice-gateway/src/clients/asr.py` - Use configurable endpoint
- [ ] `services/voice-gateway/src/clients/tts.py` - Use configurable endpoint
- [ ] `services/voice-gateway/src/main.py` - Read endpoint config
- [ ] `README.md` - Update architecture diagram
- [ ] `docs/ROADMAP.md` - Add NIM migration phase

### Files to Remove (Phase 5)
- [ ] `helm/riva-api/` - Old Riva Helm chart (archive, don't delete)
- [ ] `k8s/infra/riva-values.yaml` - Old Riva values (archive)
- [ ] `scripts/deploy_riva.sh` - Old Riva deploy script (archive)

---

## Next Steps

1. **Start Phase 1**: Create and deploy ASR NIM manifests
2. **Test thoroughly** before each phase transition
3. **Document** any issues encountered
4. **Update** this plan as needed

Ready to start? Run:
```bash
git checkout feature/nim-migration
# Start with Phase 1...
```

