#!/bin/bash
# =============================================================================
# Deploy Voice Workflow - Standard Configuration (No MIG)
# =============================================================================
# Deploys ASR, TTS, and LLM NIMs each on a dedicated full GPU.
#
# ** STANDARD DEPLOYMENT (NO MIG) **
# Each NIM gets its own full GPU:
#   - GPU 0: ASR NIM (full 80GB, uses ~10GB)
#   - GPU 1: TTS NIM (full 80GB, uses ~14GB)
#   - GPU 2: LLM NIM (full 80GB, uses ~73GB)
#
# Prerequisites:
#   - kubectl configured with cluster access
#   - NIM Operator installed (nimservices.apps.nvidia.com CRD)
#   - NGC_API_KEY environment variable set
#   - 3x GPUs available (nvidia.com/gpu)
#
# Usage:
#   ./scripts/deploy_standard.sh              # Deploy all services
#   ./scripts/deploy_standard.sh --asr-only   # Deploy only ASR NIM
#   ./scripts/deploy_standard.sh --tts-only   # Deploy only TTS NIM
#   ./scripts/deploy_standard.sh --llm-only   # Deploy only LLM NIM
#   ./scripts/deploy_standard.sh --status     # Show deployment status
#
# See: docs/guides/DEPLOYMENT.md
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

# Manifests (standard - full GPU)
ASR_MANIFEST="$PROJECT_ROOT/k8s/infra/asr-nim.yaml"
TTS_MANIFEST="$PROJECT_ROOT/k8s/infra/tts-nim.yaml"
LLM_MANIFEST="$PROJECT_ROOT/k8s/infra/nim-llm.yaml"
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
        --status)
            STATUS_ONLY=true
            shift
            ;;
        --help|-h)
            echo "Usage: $0 [--asr-only|--tts-only|--llm-only|--status]"
            echo ""
            echo "Options:"
            echo "  --asr-only   Deploy only ASR NIM"
            echo "  --tts-only   Deploy only TTS NIM"
            echo "  --llm-only   Deploy only LLM NIM"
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
    echo "  Voice Workflow - Standard Deployment Status"
    echo "═══════════════════════════════════════════════════════════"
    
    echo ""
    log_info "GPU Resources on Node:"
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
GPU:.spec.containers[*].resources.limits.nvidia\.com/gpu,\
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
echo "  Voice Workflow - Standard Deployment (No MIG)"
echo "═══════════════════════════════════════════════════════════"
echo ""
echo "Configuration:"
echo "  GPU 0: ASR NIM (full 80GB, uses ~10GB)"
echo "  GPU 1: TTS NIM (full 80GB, uses ~14GB)"
echo "  GPU 2: LLM NIM (full 80GB, uses ~73GB)"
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

log_step "Checking GPU resources on node..."
GPU_COUNT=$(kubectl get node ${GPU_NODE} -o jsonpath='{.status.allocatable.nvidia\.com/gpu}' 2>/dev/null || echo "0")
if [[ "$GPU_COUNT" == "0" ]] || [[ -z "$GPU_COUNT" ]]; then
    log_error "No GPU resources (nvidia.com/gpu) found on ${GPU_NODE}."
    exit 1
fi
log_success "GPU resources available: ${GPU_COUNT} GPUs"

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
echo "🏗️  Phase 2: Deploy Infrastructure"
echo "────────────────────────────────────────────────────────────"

log_step "Deploying namespace and storage..."
kubectl apply -f "$INFRA_MANIFEST"
log_success "Namespace and PVCs created"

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
# Phase 3: Deploy ASR NIM
# =============================================================================
if [[ "$DEPLOY_ASR" == "true" ]]; then
    echo "────────────────────────────────────────────────────────────"
    echo "🎤 Phase 3: Deploy ASR NIM"
    echo "────────────────────────────────────────────────────────────"
    
    log_step "Deploying ASR NIM..."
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
# Phase 4: Deploy TTS NIM
# =============================================================================
if [[ "$DEPLOY_TTS" == "true" ]]; then
    echo "────────────────────────────────────────────────────────────"
    echo "🔊 Phase 4: Deploy TTS NIM"
    echo "────────────────────────────────────────────────────────────"
    
    log_step "Deploying TTS NIM..."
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
# Phase 5: Deploy LLM NIM
# =============================================================================
if [[ "$DEPLOY_LLM" == "true" ]]; then
    echo "────────────────────────────────────────────────────────────"
    echo "🧠 Phase 5: Deploy LLM NIM"
    echo "────────────────────────────────────────────────────────────"
    
    log_step "Deploying LLM NIM..."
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
GPU:.spec.containers[*].resources.limits.nvidia\.com/gpu,\
STATUS:.status.phase"

# =============================================================================
# Summary
# =============================================================================
echo ""
echo "═══════════════════════════════════════════════════════════"
echo "  Standard Deployment Complete!"
echo "═══════════════════════════════════════════════════════════"
echo ""
echo "GPU Allocation:"
echo "  GPU 0: ASR NIM (full GPU, ~10GB used)"
echo "  GPU 1: TTS NIM (full GPU, ~14GB used)"
echo "  GPU 2: LLM NIM (full GPU, ~73GB used)"
echo ""
echo "Next Steps:"
echo ""
echo "  1. Deploy Gateway:"
echo "     ./scripts/deploy_gateway.sh"
echo ""
echo "  2. Check status:"
echo "     ./scripts/deploy_standard.sh --status"
echo ""
echo "  3. Run E2E test:"
echo "     kubectl port-forward svc/voice-gateway-gateway 50051:50051 -n ${NAMESPACE}"
echo "     cd services/voice-gateway && python -m tests.test_mic_client --quick"
echo ""

