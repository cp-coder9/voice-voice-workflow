#!/bin/bash
# =============================================================================
# Deploy TTS NIM (FastPitch + HiFiGAN) - Using NIM Operator
# =============================================================================
# Part of NIM Migration - Phase 3
#
# This script uses the NIM Operator (NIMService CRD) for deployment.
# IDEMPOTENT - safe to run multiple times.
#
# ⚠️  WARNING: This will remove the old Riva deployment to free up GPU!
#              TTS will be briefly unavailable during migration.
#
# Prerequisites:
#   - kubectl configured with cluster access
#   - NIM Operator installed (nimservices.apps.nvidia.com CRD)
#   - Secrets: ngc-api, nvcrimagepullsecret (already exist)
#   - ASR NIM already deployed and gateway using it
#
# Usage: 
#   ./scripts/deploy_tts_nim.sh
#
# See: docs/guides/NIM_MIGRATION_PLAN.md
# =============================================================================
set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

NAMESPACE="voice-workflow"
MANIFEST_PATH="$PROJECT_ROOT/k8s/infra/tts-nim.yaml"

echo "=============================================="
echo "  TTS NIM Deployment (Phase 3)"
echo "  FastPitch + HiFiGAN TTS"
echo "  Using NIM Operator (NIMService CRD)"
echo "=============================================="
echo ""

# =============================================================================
# Step 1: Prerequisites Check
# =============================================================================
echo -e "${YELLOW}[1/7] Checking prerequisites...${NC}"

# Check kubectl
if ! command -v kubectl &> /dev/null; then
    echo -e "${RED}❌ Error: kubectl is not installed or not in PATH.${NC}"
    exit 1
fi
echo "   ✅ kubectl is available"

# Check cluster connectivity
if ! kubectl cluster-info &> /dev/null; then
    echo -e "${RED}❌ Error: Cannot connect to Kubernetes cluster.${NC}"
    exit 1
fi
echo "   ✅ Cluster is accessible"

# Check NIM Operator CRD exists
if ! kubectl get crd nimservices.apps.nvidia.com &> /dev/null; then
    echo -e "${RED}❌ Error: NIM Operator not installed (nimservices.apps.nvidia.com CRD not found).${NC}"
    exit 1
fi
echo "   ✅ NIM Operator installed"

# Check manifest exists
if [ ! -f "$MANIFEST_PATH" ]; then
    echo -e "${RED}❌ Error: Manifest not found at $MANIFEST_PATH${NC}"
    exit 1
fi
echo "   ✅ Manifest file exists"

# Check required secrets
if ! kubectl get secret ngc-api -n "$NAMESPACE" &> /dev/null; then
    echo -e "${RED}❌ Error: Secret 'ngc-api' not found in namespace $NAMESPACE${NC}"
    exit 1
fi
echo "   ✅ Secret 'ngc-api' exists"

if ! kubectl get secret nvcrimagepullsecret -n "$NAMESPACE" &> /dev/null; then
    echo -e "${RED}❌ Error: Secret 'nvcrimagepullsecret' not found in namespace $NAMESPACE${NC}"
    exit 1
fi
echo "   ✅ Secret 'nvcrimagepullsecret' exists"

echo ""

# =============================================================================
# Step 2: Check GPU Availability
# =============================================================================
echo -e "${YELLOW}[2/7] Checking GPU availability...${NC}"

GPU_COUNT=$(kubectl get nodes -o jsonpath='{.items[*].status.allocatable.nvidia\.com/gpu}' | tr ' ' '\n' | awk '{s+=$1} END {print s}')
GPU_USED=$(kubectl get pods -A -o jsonpath='{range .items[*]}{.spec.containers[*].resources.limits.nvidia\.com/gpu}{"\n"}{end}' 2>/dev/null | awk '{s+=$1} END {print s}')
echo "   Total GPUs: ${GPU_COUNT:-0}"
echo "   GPUs in use: ${GPU_USED:-0}"
echo "   Available: $((${GPU_COUNT:-0} - ${GPU_USED:-0}))"

# Check if we need to remove old Riva
RIVA_EXISTS=$(kubectl get deployment riva-api -n "$NAMESPACE" 2>/dev/null && echo "yes" || echo "no")

if [ "$((${GPU_COUNT:-0} - ${GPU_USED:-0}))" -lt 1 ] && [ "$RIVA_EXISTS" == "yes" ]; then
    echo ""
    echo -e "${YELLOW}   ⚠️  No free GPUs. Will remove old Riva deployment to free GPU.${NC}"
    REMOVE_RIVA=true
else
    REMOVE_RIVA=false
fi

echo ""

# =============================================================================
# Step 3: Remove Old Riva (if needed)
# =============================================================================
echo -e "${YELLOW}[3/7] Handling old Riva deployment...${NC}"

if [ "$REMOVE_RIVA" == "true" ]; then
    echo -e "${YELLOW}   ⚠️  Removing old Riva deployment (TTS briefly unavailable)...${NC}"
    
    # Scale down Riva to free GPU
    kubectl scale deployment riva-api -n "$NAMESPACE" --replicas=0 2>/dev/null || true
    
    # Wait for pod to terminate
    echo "   Waiting for Riva pod to terminate..."
    kubectl wait --for=delete pod -l app.kubernetes.io/name=riva-api -n "$NAMESPACE" --timeout=60s 2>/dev/null || true
    
    echo -e "${GREEN}   ✅ Old Riva stopped - GPU freed${NC}"
else
    if [ "$RIVA_EXISTS" == "yes" ]; then
        echo "   Old Riva exists but GPU is available - keeping it for now"
    else
        echo "   ✅ No old Riva deployment found"
    fi
fi

echo ""

# =============================================================================
# Step 4: Create Storage Directory on Node (if needed)
# =============================================================================
echo -e "${YELLOW}[4/7] Setting up storage...${NC}"

# Check if PV already exists
if kubectl get pv tts-nim-pv &> /dev/null; then
    echo "   ✅ PV 'tts-nim-pv' already exists"
else
    echo "   Creating storage directory on node001..."
    # Create directory on node001 via a temporary pod or ssh
    kubectl debug node/node001 -it --image=busybox -- mkdir -p /mnt/nim-models/tts-nim 2>/dev/null || \
    echo -e "${YELLOW}   ⚠️  Could not create directory automatically - ensure /mnt/nim-models/tts-nim exists on node001${NC}"
fi

# Check if PVC already exists
if kubectl get pvc tts-nim-cache-pvc -n "$NAMESPACE" &> /dev/null; then
    PVC_STATUS=$(kubectl get pvc tts-nim-cache-pvc -n "$NAMESPACE" -o jsonpath='{.status.phase}')
    echo "   ✅ PVC 'tts-nim-cache-pvc' already exists (Status: $PVC_STATUS)"
else
    echo "   PVC will be created with the manifest"
fi

echo ""

# =============================================================================
# Step 5: Deploy NIMService
# =============================================================================
echo -e "${YELLOW}[5/7] Deploying TTS NIMService...${NC}"

# Check if already exists
if kubectl get nimservice tts-nim -n "$NAMESPACE" &> /dev/null; then
    echo "   ⚠️  NIMService 'tts-nim' already exists - updating..."
fi

kubectl apply -f "$MANIFEST_PATH"
echo "   ✅ NIMService applied"

echo ""
echo "   Waiting for NIMService to be ready..."
echo "   (First deployment may take 5-10 minutes for model download)"
echo ""

# Watch NIMService status
echo "   NIMService status:"
for i in {1..60}; do
    STATUS=$(kubectl get nimservice tts-nim -n "$NAMESPACE" -o jsonpath='{.status.state}' 2>/dev/null || echo "Pending")
    echo -ne "\r   Status: $STATUS (${i}/60)    "
    
    if [ "$STATUS" == "Ready" ]; then
        echo ""
        echo -e "${GREEN}   ✅ TTS NIM is Ready!${NC}"
        break
    fi
    
    if [ "$STATUS" == "Failed" ]; then
        echo ""
        echo -e "${RED}   ❌ TTS NIM deployment failed.${NC}"
        kubectl get nimservice tts-nim -n "$NAMESPACE" -o yaml | grep -A 10 "status:"
        exit 1
    fi
    
    sleep 10
done

echo ""

# =============================================================================
# Step 6: Verification
# =============================================================================
echo -e "${YELLOW}[6/7] Verifying deployment...${NC}"

# Get NIMService info
NIM_STATUS=$(kubectl get nimservice tts-nim -n "$NAMESPACE" -o jsonpath='{.status.state}')
NIM_ENDPOINT=$(kubectl get nimservice tts-nim -n "$NAMESPACE" -o jsonpath='{.status.model.clusterEndpoint}')

echo "   NIMService: tts-nim"
echo "   Status: $NIM_STATUS"
echo "   Endpoint: $NIM_ENDPOINT"

# Get pod info
POD_NAME=$(kubectl get pods -l app.kubernetes.io/name=tts-nim -n "$NAMESPACE" -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || echo "N/A")
echo "   Pod: $POD_NAME"

echo ""

# =============================================================================
# Step 7: Summary and Next Steps
# =============================================================================
echo -e "${YELLOW}[7/7] Summary...${NC}"

echo ""
echo "   Current services:"
kubectl get pods -n "$NAMESPACE" -o wide | grep -E "NAME|asr-nim|tts-nim|llama|gateway"

echo ""
echo "=============================================="
echo -e "${GREEN}  ✅ TTS NIM Deployment Complete!${NC}"
echo "=============================================="
echo ""
echo "Next steps:"
echo ""
echo "  1. Verify TTS NIM is healthy:"
echo "     kubectl get nimservice tts-nim -n $NAMESPACE"
echo ""
echo "  2. Check pod logs:"
echo "     kubectl logs -l app.kubernetes.io/name=tts-nim -n $NAMESPACE -f"
echo ""
echo "  3. Update gateway to use TTS NIM (Phase 4):"
echo "     - Update values.yaml: ttsUri: \"tts-nim:50051\""
echo "     - Redeploy gateway"
echo ""
echo "  4. Run E2E test to verify:"
echo "     kubectl port-forward svc/voice-gateway-gateway 50051:50051 -n $NAMESPACE"
echo "     cd voice-client && uv run test_mic_client.py"
echo ""
echo "See: docs/guides/NIM_MIGRATION_PLAN.md"
echo ""

