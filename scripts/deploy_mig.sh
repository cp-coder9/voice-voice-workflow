#!/bin/bash
# =============================================================================
# Deploy Voice Workflow with MIG Configuration
# =============================================================================
# Deploys ASR and TTS NIMs on MIG instances, LLM on full GPU.
#
# ** ASSUMPTION: MIG IS ALREADY PROVISIONED **
# This script assumes MIG is already configured on the GPU node:
#   - GPU 0: MIG Enabled with 2x 3g.40gb instances
#     - MIG Instance 0: For ASR NIM
#     - MIG Instance 1: For TTS NIM
#   - GPU 1: MIG Disabled (full GPU for LLM)
#   - GPU 2: MIG Disabled (full GPU for scaling/future use)
#
# Prerequisites:
#   - kubectl configured with cluster access
#   - NIM Operator installed (nimservices.apps.nvidia.com CRD)
#   - NGC_API_KEY environment variable set
#   - MIG configured on node (see docs/guides/MIG_SETUP.md)
#
# Usage:
#   ./scripts/deploy_mig.sh              # Deploy all services
#   ./scripts/deploy_mig.sh --asr-only   # Deploy only ASR NIM
#   ./scripts/deploy_mig.sh --tts-only   # Deploy only TTS NIM
#   ./scripts/deploy_mig.sh --llm-only   # Deploy only LLM NIM
#   ./scripts/deploy_mig.sh --skip-llm   # Deploy ASR + TTS only
#   ./scripts/deploy_mig.sh --status     # Show deployment status
#
# See: docs/guides/MIG_IMPLEMENTATION_PLAN.md
# =============================================================================
set -e

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

NAMESPACE="voice-workflow"
GPU_NODE="node001"

# Manifests
ASR_MANIFEST="$PROJECT_ROOT/k8s/infra/asr-nim-mig.yaml"
TTS_MANIFEST="$PROJECT_ROOT/k8s/infra/tts-nim-mig.yaml"
LLM_MANIFEST="$PROJECT_ROOT/k8s/infra/nim-llm.yaml"  # LLM always uses full GPU (no MIG)
INFRA_MANIFEST="$PROJECT_ROOT/k8s/infra/00-namespace-pvc.yaml"
REDIS_MANIFEST="$PROJECT_ROOT/k8s/infra/redis.yaml"

# Parse arguments
DEPLOY_ASR=true
DEPLOY_TTS=true
DEPLOY_LLM=true
STATUS_ONLY=false

while [[ $# -gt 0 ]]; do
    case $1 in
        --asr-only)
            DEPLOY_TTS=false
            DEPLOY_LLM=false
            shift
            ;;
        --tts-only)
            DEPLOY_ASR=false
            DEPLOY_LLM=false
            shift
            ;;
        --llm-only)
            DEPLOY_ASR=false
            DEPLOY_TTS=false
            shift
            ;;
        --skip-llm)
            DEPLOY_LLM=false
            shift
            ;;
        --status)
            STATUS_ONLY=true
            shift
            ;;
        --help|-h)
            echo "Usage: $0 [--asr-only|--tts-only|--llm-only|--skip-llm|--status]"
            echo ""
            echo "Options:"
            echo "  --asr-only   Deploy only ASR NIM on MIG"
            echo "  --tts-only   Deploy only TTS NIM on MIG"
            echo "  --llm-only   Deploy only LLM NIM on full GPU"
            echo "  --skip-llm   Deploy ASR + TTS only"
            echo "  --status     Show deployment status"
            exit 0
            ;;
        *)
            echo "Unknown option: $1"
            exit 1
            ;;
    esac
done

# Helper functions
log_info() {
    echo -e "${BLUE}[INFO]${NC} $1"
}

log_success() {
    echo -e "${GREEN}[SUCCESS]${NC} $1"
}

log_warn() {
    echo -e "${YELLOW}[WARN]${NC} $1"
}

log_error() {
    echo -e "${RED}[ERROR]${NC} $1"
}

log_step() {
    echo -e "${CYAN}[STEP]${NC} $1"
}

# =============================================================================
# Status Function
# =============================================================================
show_status() {
    echo ""
    echo "═══════════════════════════════════════════════════════════"
    echo "  Voice Workflow - MIG Deployment Status"
    echo "═══════════════════════════════════════════════════════════"
    
    echo ""
    log_info "MIG Resources on Node:"
    kubectl get node ${GPU_NODE} -o jsonpath='{.status.allocatable}' 2>/dev/null | \
        jq -r 'to_entries | .[] | select(.key | contains("nvidia")) | "\(.key): \(.value)"' || \
        echo "Cannot get node resources"
    
    echo ""
    log_info "NIMServices:"
    kubectl get nimservice -n ${NAMESPACE} 2>/dev/null || echo "No NIMServices found"
    
    echo ""
    log_info "Redis (Session Storage - ADR-003):"
    kubectl get deployment redis -n ${NAMESPACE} 2>/dev/null || echo "Redis not deployed"
    
    echo ""
    log_info "Pods:"
    kubectl get pods -n ${NAMESPACE} -o wide 2>/dev/null || echo "No pods found"
    
    echo ""
    log_info "GPU Allocation:"
    kubectl get pods -n ${NAMESPACE} -o custom-columns="\
NAME:.metadata.name,\
FULL-GPU:.spec.containers[*].resources.limits.nvidia\.com/gpu,\
MIG-3g40gb:.spec.containers[*].resources.limits.nvidia\.com/mig-3g\.40gb,\
STATUS:.status.phase" 2>/dev/null || echo "No pods"
    
    echo ""
}

if [[ "$STATUS_ONLY" == "true" ]]; then
    show_status
    exit 0
fi

# =============================================================================
# Main Deployment
# =============================================================================
echo ""
echo "═══════════════════════════════════════════════════════════"
echo "  Voice Workflow - MIG Deployment"
echo "═══════════════════════════════════════════════════════════"
echo ""
echo "Configuration:"
echo "  GPU 0: MIG Enabled (2x 3g.40gb instances)"
echo "    - Instance 0: ASR NIM (~10GB)"
echo "    - Instance 1: TTS NIM (~14GB)"
echo "  GPU 1: Full GPU for LLM NIM (~73GB)"
echo "  GPU 2: Full GPU (available for scaling)"
echo ""
echo "Deployment Plan:"
echo "  ASR NIM: $DEPLOY_ASR"
echo "  TTS NIM: $DEPLOY_TTS"
echo "  LLM NIM: $DEPLOY_LLM"
echo ""

# =============================================================================
# Phase 1: Prerequisites Check
# =============================================================================
echo "────────────────────────────────────────────────────────────"
echo "📋 Phase 1: Prerequisites Check"
echo "────────────────────────────────────────────────────────────"

log_step "Checking kubectl..."
if ! command -v kubectl &> /dev/null; then
    log_error "kubectl is not installed or not in PATH."
    exit 1
fi
log_success "kubectl is available"

log_step "Checking cluster connectivity..."
if ! kubectl cluster-info &> /dev/null; then
    log_error "Cannot connect to Kubernetes cluster."
    exit 1
fi
log_success "Cluster is accessible"

log_step "Checking NIM Operator..."
if ! kubectl get crd nimservices.apps.nvidia.com &> /dev/null; then
    log_error "NIM Operator not installed (nimservices.apps.nvidia.com CRD not found)."
    exit 1
fi
log_success "NIM Operator installed"

log_step "Checking MIG resources on node..."
MIG_COUNT=$(kubectl get node ${GPU_NODE} -o jsonpath='{.status.allocatable.nvidia\.com/mig-3g\.40gb}' 2>/dev/null || echo "0")
if [[ "$MIG_COUNT" == "0" ]] || [[ -z "$MIG_COUNT" ]]; then
    log_error "No MIG resources (nvidia.com/mig-3g.40gb) found on ${GPU_NODE}."
    log_error "MIG must be configured before running this script."
    log_error "See: docs/guides/MIG_SETUP.md"
    exit 1
fi
log_success "MIG resources available: ${MIG_COUNT}x 3g.40gb instances"

log_step "Checking NGC_API_KEY..."
if [ -z "$NGC_API_KEY" ]; then
    log_error "NGC_API_KEY environment variable is not set."
    echo "Please export it: export NGC_API_KEY='nvapi-...'"
    exit 1
fi
log_success "NGC_API_KEY is set"

echo ""

# =============================================================================
# Phase 2: Deploy Infrastructure
# =============================================================================
echo "────────────────────────────────────────────────────────────"
echo "🏗️  Phase 3: Deploy Infrastructure"
echo "────────────────────────────────────────────────────────────"

log_step "Deploying namespace and storage..."
# Use 'create' for PVs/PVCs (they're static, don't need patching)
# This avoids "forbidden: only dynamically provisioned pvc can be resized" errors
kubectl create -f "$INFRA_MANIFEST" 2>/dev/null || log_info "Infrastructure already exists (skipping)"
log_success "Namespace and PVCs ready"

log_step "Creating NGC secrets..."
# NGC API Secret
kubectl create secret generic ngc-api \
    --from-literal=NGC_API_KEY=$NGC_API_KEY \
    -n $NAMESPACE \
    --dry-run=client -o yaml | kubectl apply -f -

# Image Pull Secret
kubectl create secret docker-registry nvcrimagepullsecret \
    --docker-server=nvcr.io \
    --docker-username='$oauthtoken' \
    --docker-password=$NGC_API_KEY \
    -n $NAMESPACE \
    --dry-run=client -o yaml | kubectl apply -f -
log_success "Secrets created"

# ADR-003: Deploy Redis for conversation memory
log_step "Deploying Redis for session storage (ADR-003)..."
kubectl apply -f "$REDIS_MANIFEST"
log_success "Redis deployed"

# Wait for Redis to be ready
log_info "Waiting for Redis to be ready..."
kubectl wait --for=condition=available --timeout=60s deployment/redis -n $NAMESPACE 2>/dev/null || \
    log_warn "Redis may still be starting up"

echo ""

# =============================================================================
# Phase 3: Deploy ASR NIM (MIG)
# =============================================================================
if [[ "$DEPLOY_ASR" == "true" ]]; then
    echo "────────────────────────────────────────────────────────────"
    echo "🎤 Phase 3: Deploy ASR NIM (MIG Instance)"
    echo "────────────────────────────────────────────────────────────"
    
    log_step "Deploying ASR NIM on MIG 3g.40gb..."
    kubectl apply -f "$ASR_MANIFEST"
    log_success "ASR NIMService applied"
    
    log_info "Waiting for ASR NIM to be ready (may take 5-10 minutes)..."
    for i in {1..60}; do
        STATUS=$(kubectl get nimservice asr-nim -n "$NAMESPACE" -o jsonpath='{.status.state}' 2>/dev/null || echo "Pending")
        echo -ne "\r   Status: $STATUS (${i}/60)    "
        
        if [ "$STATUS" == "Ready" ]; then
            echo ""
            log_success "ASR NIM is Ready!"
            break
        fi
        
        if [ "$STATUS" == "Failed" ]; then
            echo ""
            log_error "ASR NIM deployment failed."
            kubectl get nimservice asr-nim -n "$NAMESPACE" -o yaml | grep -A 10 "status:"
            exit 1
        fi
        
        sleep 10
    done
    echo ""
fi

# =============================================================================
# Phase 4: Deploy TTS NIM (MIG)
# =============================================================================
if [[ "$DEPLOY_TTS" == "true" ]]; then
    echo "────────────────────────────────────────────────────────────"
    echo "🔊 Phase 4: Deploy TTS NIM (MIG Instance)"
    echo "────────────────────────────────────────────────────────────"
    
    log_step "Deploying TTS NIM on MIG 3g.40gb..."
    kubectl apply -f "$TTS_MANIFEST"
    log_success "TTS NIMService applied"
    
    log_info "Waiting for TTS NIM to be ready (may take 10-30 minutes for TensorRT build)..."
    for i in {1..90}; do
        STATUS=$(kubectl get nimservice tts-nim -n "$NAMESPACE" -o jsonpath='{.status.state}' 2>/dev/null || echo "Pending")
        echo -ne "\r   Status: $STATUS (${i}/90)    "
        
        if [ "$STATUS" == "Ready" ]; then
            echo ""
            log_success "TTS NIM is Ready!"
            break
        fi
        
        if [ "$STATUS" == "Failed" ]; then
            echo ""
            log_error "TTS NIM deployment failed."
            kubectl get nimservice tts-nim -n "$NAMESPACE" -o yaml | grep -A 10 "status:"
            exit 1
        fi
        
        sleep 20
    done
    echo ""
fi

# =============================================================================
# Phase 5: Deploy LLM NIM (Full GPU)
# =============================================================================
if [[ "$DEPLOY_LLM" == "true" ]]; then
    echo "────────────────────────────────────────────────────────────"
    echo "🧠 Phase 5: Deploy LLM NIM (Full GPU)"
    echo "────────────────────────────────────────────────────────────"
    
    log_step "Deploying LLM NIM on full GPU..."
    kubectl apply -f "$LLM_MANIFEST"
    log_success "LLM NIMService applied"
    
    log_info "Waiting for LLM NIM to be ready (may take 5-10 minutes)..."
    for i in {1..60}; do
        STATUS=$(kubectl get nimservice meta-llama3-8b-instruct -n "$NAMESPACE" -o jsonpath='{.status.state}' 2>/dev/null || echo "Pending")
        echo -ne "\r   Status: $STATUS (${i}/60)    "
        
        if [ "$STATUS" == "Ready" ]; then
            echo ""
            log_success "LLM NIM is Ready!"
            break
        fi
        
        if [ "$STATUS" == "Failed" ]; then
            echo ""
            log_error "LLM NIM deployment failed."
            kubectl get nimservice meta-llama3-8b-instruct -n "$NAMESPACE" -o yaml | grep -A 10 "status:"
            exit 1
        fi
        
        sleep 10
    done
    echo ""
fi

# =============================================================================
# Phase 6: Final Verification
# =============================================================================
echo "────────────────────────────────────────────────────────────"
echo "✅ Phase 6: Final Verification"
echo "────────────────────────────────────────────────────────────"

log_step "NIMService Status:"
kubectl get nimservice -n ${NAMESPACE}

echo ""
log_step "Pod Status:"
kubectl get pods -n ${NAMESPACE} -o wide

echo ""
log_step "GPU Allocation:"
kubectl get pods -n ${NAMESPACE} -o custom-columns="\
NAME:.metadata.name,\
FULL-GPU:.spec.containers[*].resources.limits.nvidia\.com/gpu,\
MIG-3g40gb:.spec.containers[*].resources.limits.nvidia\.com/mig-3g\.40gb,\
STATUS:.status.phase"

# =============================================================================
# Summary
# =============================================================================
echo ""
echo "═══════════════════════════════════════════════════════════"
echo "  MIG Deployment Complete!"
echo "═══════════════════════════════════════════════════════════"
echo ""
echo "GPU Allocation (Target):"
echo "  GPU 0 MIG 0: ASR NIM (3g.40gb, ~10GB used)"
echo "  GPU 0 MIG 1: TTS NIM (3g.40gb, ~14GB used)"
echo "  GPU 1: LLM NIM (full GPU, ~73GB used)"
echo "  GPU 2: FREE (available for scaling)"
echo ""
echo "Next Steps:"
echo ""
echo "  1. Deploy Gateway:"
echo "     ./scripts/deploy_gateway.sh"
echo ""
echo "  2. Check status:"
echo "     ./scripts/deploy_mig.sh --status"
echo ""
echo "  3. Run E2E test:"
echo "     kubectl port-forward svc/voice-gateway-gateway 50051:50051 -n ${NAMESPACE}"
echo "     cd services/voice-gateway && python -m tests.test_mic_client --quick"
echo ""

