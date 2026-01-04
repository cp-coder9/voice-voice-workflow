#!/bin/bash
# =============================================================================
# Deploy ASR NIM (Parakeet 1.1B Multilingual) - Using NIM Operator
# =============================================================================
# Part of NIM Migration - Phase 1
#
# This script uses the NIM Operator (NIMService CRD) for deployment.
# IDEMPOTENT - safe to run multiple times.
# Deploys ASR NIM ALONGSIDE existing Riva (no disruption).
#
# Prerequisites:
#   - kubectl configured with cluster access
#   - NIM Operator installed (nimservices.apps.nvidia.com CRD)
#   - Secrets: ngc-api, nvcrimagepullsecret (already exist)
#   - PVC: asr-nim-cache-pvc bound to PV on node001
#
# Usage: 
#   ./scripts/deploy_asr_nim.sh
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
MANIFEST_PATH="$PROJECT_ROOT/k8s/infra/asr-nim.yaml"

echo "=============================================="
echo "  ASR NIM Deployment (Phase 1)"
echo "  Parakeet 1.1B Multilingual - 25 Languages"
echo "  Using NIM Operator (NIMService CRD)"
echo "=============================================="
echo ""

# =============================================================================
# Step 1: Prerequisites Check
# =============================================================================
echo -e "${YELLOW}[1/5] Checking prerequisites...${NC}"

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
# Step 2: Check PVC Status
# =============================================================================
echo -e "${YELLOW}[2/5] Checking storage...${NC}"

if kubectl get pvc asr-nim-cache-pvc -n "$NAMESPACE" &> /dev/null; then
    PVC_STATUS=$(kubectl get pvc asr-nim-cache-pvc -n "$NAMESPACE" -o jsonpath='{.status.phase}')
    PVC_VOLUME=$(kubectl get pvc asr-nim-cache-pvc -n "$NAMESPACE" -o jsonpath='{.spec.volumeName}')
    echo "   ✅ PVC 'asr-nim-cache-pvc' exists (Status: $PVC_STATUS, Volume: $PVC_VOLUME)"
else
    echo -e "${YELLOW}   ⚠️  PVC 'asr-nim-cache-pvc' not found - NIMService will create it${NC}"
fi

echo ""

# =============================================================================
# Step 3: Check GPU Availability
# =============================================================================
echo -e "${YELLOW}[3/5] Checking GPU availability...${NC}"

GPU_COUNT=$(kubectl get nodes -o jsonpath='{.items[*].status.allocatable.nvidia\.com/gpu}' | tr ' ' '\n' | awk '{s+=$1} END {print s}')
GPU_USED=$(kubectl get pods -A -o jsonpath='{range .items[*]}{.spec.containers[*].resources.limits.nvidia\.com/gpu}{"\n"}{end}' 2>/dev/null | awk '{s+=$1} END {print s}')
echo "   Total GPUs: ${GPU_COUNT:-0}"
echo "   GPUs in use: ${GPU_USED:-0}"
echo "   Available: $((${GPU_COUNT:-0} - ${GPU_USED:-0}))"

if [ "$((${GPU_COUNT:-0} - ${GPU_USED:-0}))" -lt 1 ]; then
    echo -e "${YELLOW}   ⚠️  Warning: No free GPUs. Deployment may be pending.${NC}"
fi

echo ""

# =============================================================================
# Step 4: Deploy NIMService
# =============================================================================
echo -e "${YELLOW}[4/5] Deploying ASR NIMService...${NC}"

# Check if already exists
if kubectl get nimservice asr-nim -n "$NAMESPACE" &> /dev/null; then
    echo "   ⚠️  NIMService 'asr-nim' already exists - updating..."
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
    STATUS=$(kubectl get nimservice asr-nim -n "$NAMESPACE" -o jsonpath='{.status.state}' 2>/dev/null || echo "Pending")
    echo -ne "\r   Status: $STATUS (${i}/60)    "
    
    if [ "$STATUS" == "Ready" ]; then
        echo ""
        echo -e "${GREEN}   ✅ ASR NIM is Ready!${NC}"
        break
    fi
    
    if [ "$STATUS" == "Failed" ]; then
        echo ""
        echo -e "${RED}   ❌ ASR NIM deployment failed.${NC}"
        kubectl get nimservice asr-nim -n "$NAMESPACE" -o yaml | grep -A 10 "status:"
        exit 1
    fi
    
    sleep 10
done

echo ""

# =============================================================================
# Step 5: Verification
# =============================================================================
echo -e "${YELLOW}[5/5] Verifying deployment...${NC}"

# Get NIMService info
NIM_STATUS=$(kubectl get nimservice asr-nim -n "$NAMESPACE" -o jsonpath='{.status.state}')
NIM_ENDPOINT=$(kubectl get nimservice asr-nim -n "$NAMESPACE" -o jsonpath='{.status.model.clusterEndpoint}')

echo "   NIMService: asr-nim"
echo "   Status: $NIM_STATUS"
echo "   Endpoint: $NIM_ENDPOINT"

# Get pod info
POD_NAME=$(kubectl get pods -l app.kubernetes.io/name=asr-nim -n "$NAMESPACE" -o jsonpath='{.items[0].metadata.name}' 2>/dev/null || echo "N/A")
echo "   Pod: $POD_NAME"

echo ""
echo "=============================================="
echo -e "${GREEN}  ✅ ASR NIM Deployment Complete!${NC}"
echo "=============================================="
echo ""
echo "Next steps:"
echo ""
echo "  1. Verify ASR NIM is healthy:"
echo "     kubectl get nimservice asr-nim -n $NAMESPACE"
echo ""
echo "  2. Check pod logs:"
echo "     kubectl logs -l app.kubernetes.io/name=asr-nim -n $NAMESPACE -f"
echo ""
echo "  3. Test ASR NIM (port-forward first):"
echo "     kubectl port-forward svc/asr-nim 50052:50051 -n $NAMESPACE &"
echo ""
echo "  4. Verify existing Riva still works:"
echo "     Run E2E test to confirm no disruption"
echo ""
echo "  5. When ready, proceed to Phase 2:"
echo "     Update gateway to use ASR NIM"
echo "     See: docs/guides/NIM_MIGRATION_PLAN.md"
echo ""

