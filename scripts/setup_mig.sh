#!/bin/bash
# ============================================================================
# MIG Configuration Script for Voice Workflow
# ============================================================================
#
# This script configures MIG (Multi-Instance GPU) for the voice-workflow:
#   - GPU 0: LLM NIM (full GPU) - 80GB for Llama 3.1 8B
#   - GPU 1: ASR + TTS NIMs (2x 3g.40gb MIG instances) - 40GB each
#   - GPU 2: Free for LLM scaling (full GPU)
#
# Prerequisites:
#   - kubectl configured with cluster access
#   - SSH access to GPU worker node
#   - GPU Operator installed with MIG manager enabled
#   - NGC credentials configured (ngc-api secret)
#
# Usage:
#   ./scripts/setup_mig.sh                    # Interactive mode
#   ./scripts/setup_mig.sh --yes              # Non-interactive (auto-confirm)
#   ./scripts/setup_mig.sh --dry-run          # Preview commands only
#   ./scripts/setup_mig.sh --rollback         # Revert to non-MIG config
#   ./scripts/setup_mig.sh --status           # Show current MIG status
#
# GPU Layout (node001):
#   GPU 0: LLM NIM (full 80GB) - Llama 3.1 8B needs ~73GB
#   GPU 1: ASR + TTS NIMs (2x 3g.40gb MIG instances)
#   GPU 2: LLM Scaling (full 80GB) - Available for HPA
#
# Technical Note:
#   MIG config uses devices: [index] to target specific GPUs.
#   device-filter uses PCI Device IDs (same for all A100s: 0x20B510DE)
#
# See: docs/guides/MIG_IMPLEMENTATION_PLAN.md
# ============================================================================

set -euo pipefail

# Configuration
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
NAMESPACE="voice-workflow"
GPU_NODE="node001"
MIG_CONFIG_NAME="voice-workflow-mixed"
GPU_OPERATOR_NS="gpu-operator"

# GPU Configuration
# NOTE: We use devices: [index] in MIG config, NOT device-filter with UUIDs
# because all A100s have the same PCI Device ID (0x20B510DE)
GPU_0_INDEX=0  # LLM NIM (full GPU)
GPU_1_INDEX=1  # ASR + TTS NIMs (MIG 2x 3g.40gb)
GPU_2_INDEX=2  # LLM scaling (full GPU for HPA)

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

# Parse arguments
DRY_RUN=false
AUTO_CONFIRM=false
ROLLBACK=false
STATUS_ONLY=false

while [[ $# -gt 0 ]]; do
    case $1 in
        --dry-run)
            DRY_RUN=true
            shift
            ;;
        --yes|-y)
            AUTO_CONFIRM=true
            shift
            ;;
        --rollback)
            ROLLBACK=true
            shift
            ;;
        --status)
            STATUS_ONLY=true
            shift
            ;;
        --help|-h)
            echo "Usage: $0 [--dry-run] [--yes] [--rollback] [--status]"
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

run_cmd() {
    if [[ "$DRY_RUN" == "true" ]]; then
        echo -e "${YELLOW}[DRY-RUN]${NC} $*"
        return 0
    else
        eval "$@"
    fi
}

confirm() {
    if [[ "$AUTO_CONFIRM" == "true" ]]; then
        return 0
    fi
    read -p "$1 (y/N) " response
    [[ "$response" =~ ^[Yy]$ ]]
}

# ============================================================================
# Status Function
# ============================================================================
show_status() {
    echo ""
    echo "═══════════════════════════════════════════════════════════"
    echo "  MIG Status"
    echo "═══════════════════════════════════════════════════════════"
    
    echo ""
    log_info "GPU MIG Mode:"
    ssh ${GPU_NODE} "nvidia-smi --query-gpu=index,name,mig.mode.current --format=csv" 2>/dev/null || echo "Cannot connect to ${GPU_NODE}"
    
    echo ""
    log_info "MIG Instances:"
    ssh ${GPU_NODE} "nvidia-smi mig -lgi 2>/dev/null" || echo "No MIG instances (MIG disabled)"
    
    echo ""
    log_info "Node MIG Label:"
    kubectl get node ${GPU_NODE} -o jsonpath='{.metadata.labels.nvidia\.com/mig\.config}' 2>/dev/null || echo "No MIG label set"
    echo ""
    
    echo ""
    log_info "GPU Pods:"
    kubectl get pods -n ${NAMESPACE} -o custom-columns="NAME:.metadata.name,GPU:.spec.containers[*].resources.limits.nvidia\.com/gpu,MIG:.spec.containers[*].resources.limits.nvidia\.com/mig-3g\.40gb" 2>/dev/null || echo "No pods"
    
    echo ""
    log_info "Allocatable Resources on ${GPU_NODE}:"
    kubectl get node ${GPU_NODE} -o jsonpath='{.status.allocatable}' 2>/dev/null | jq -r 'to_entries | .[] | select(.key | startswith("nvidia")) | "\(.key): \(.value)"' || echo "Cannot get resources"
}

# ============================================================================
# Rollback Function
# ============================================================================
rollback_mig() {
    echo ""
    echo "═══════════════════════════════════════════════════════════"
    echo "  MIG Rollback - Reverting to Full GPUs"
    echo "═══════════════════════════════════════════════════════════"
    
    if ! confirm "This will disable MIG and revert ASR/TTS to use full GPUs. Continue?"; then
        log_warn "Rollback cancelled."
        exit 0
    fi
    
    log_step "Scaling down all GPU workloads..."
    run_cmd "kubectl scale deployment asr-nim tts-nim meta-llama3-8b-instruct voice-gateway-gateway --replicas=0 -n ${NAMESPACE} 2>/dev/null || true"
    sleep 15
    
    log_step "Stopping GPU client pods for MIG mode change..."
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.dcgm-exporter=false --overwrite
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.dcgm=false --overwrite
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.device-plugin=false --overwrite
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.gpu-feature-discovery=false --overwrite
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.operator-validator=false --overwrite
    
    log_info "Waiting for GPU pods to terminate (30s)..."
    sleep 30
    
    log_step "Stopping nvidia-persistenced..."
    ssh ${GPU_NODE} "sudo systemctl stop nvidia-persistenced 2>/dev/null" || log_warn "Could not stop nvidia-persistenced"
    sleep 5
    
    log_step "Reverting ClusterPolicy to use default MIG config..."
    run_cmd "kubectl patch clusterpolicy cluster-policy --type='json' \
        -p='[{\"op\": \"replace\", \"path\": \"/spec/migManager/config/name\", \"value\": \"default-mig-parted-config\"}]'"
    
    log_step "Reverting MIG configuration to all-disabled..."
    run_cmd "kubectl label node ${GPU_NODE} nvidia.com/mig.config=all-disabled --overwrite"
    
    log_info "Waiting for MIG manager to disable MIG (120s)..."
    sleep 120
    
    log_step "Verifying MIG status..."
    ssh ${GPU_NODE} "nvidia-smi --query-gpu=index,mig.mode.current --format=csv" 2>/dev/null || true
    
    log_step "Restarting GPU client pods..."
    ssh ${GPU_NODE} "sudo systemctl start nvidia-persistenced 2>/dev/null" || true
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.dcgm-exporter=true --overwrite
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.dcgm=true --overwrite
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.device-plugin=true --overwrite
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.gpu-feature-discovery=true --overwrite
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.operator-validator=true --overwrite
    
    log_info "Waiting for GPU clients to restart (60s)..."
    sleep 60
    
    log_step "Updating ASR NIM manifest to use full GPU..."
    ASR_MANIFEST="${PROJECT_ROOT}/k8s/infra/asr-nim.yaml"
    TTS_MANIFEST="${PROJECT_ROOT}/k8s/infra/tts-nim.yaml"
    
    if grep -q 'nvidia.com/mig-3g.40gb' "$ASR_MANIFEST"; then
        sed -i 's/nvidia\.com\/mig-3g\.40gb: "1"/nvidia.com\/gpu: "1"/g' "$ASR_MANIFEST"
        log_success "Reverted $ASR_MANIFEST to use full GPU"
    fi
    
    if grep -q 'nvidia.com/mig-3g.40gb' "$TTS_MANIFEST"; then
        sed -i 's/nvidia\.com\/mig-3g\.40gb: "1"/nvidia.com\/gpu: "1"/g' "$TTS_MANIFEST"
        log_success "Reverted $TTS_MANIFEST to use full GPU"
    fi
    
    log_step "Applying reverted manifests..."
    run_cmd "kubectl apply -f ${ASR_MANIFEST}"
    run_cmd "kubectl apply -f ${TTS_MANIFEST}"
    
    log_step "Scaling up all services..."
    run_cmd "kubectl scale deployment meta-llama3-8b-instruct --replicas=1 -n ${NAMESPACE}"
    sleep 30
    run_cmd "kubectl scale deployment asr-nim tts-nim --replicas=1 -n ${NAMESPACE}"
    run_cmd "kubectl scale deployment voice-gateway-gateway --replicas=1 -n ${NAMESPACE}"
    
    log_step "Optionally delete custom ConfigMap..."
    echo "  kubectl delete configmap custom-mig-parted-config -n ${GPU_OPERATOR_NS}"
    
    log_success "Rollback complete!"
}

# ============================================================================
# Main Script
# ============================================================================

if [[ "$STATUS_ONLY" == "true" ]]; then
    show_status
    exit 0
fi

if [[ "$ROLLBACK" == "true" ]]; then
    rollback_mig
    exit 0
fi

echo ""
echo "═══════════════════════════════════════════════════════════"
echo "  MIG Configuration for Voice Workflow"
echo "═══════════════════════════════════════════════════════════"
echo ""
echo "Target Configuration:"
echo "  GPU 0: LLM NIM        → Full GPU (MIG disabled)"
echo "  GPU 1: ASR + TTS NIMs → 2x 3g.40gb MIG instances (40GB each)"
echo "  GPU 2: LLM Scaling    → Full GPU (MIG disabled)"
echo ""

if [[ "$DRY_RUN" == "true" ]]; then
    log_warn "DRY-RUN MODE - No changes will be made"
    echo ""
fi

# ============================================================================
# Phase 1: Pre-flight Checks
# ============================================================================
echo "────────────────────────────────────────────────────────────"
echo "📋 Phase 1: Pre-flight Checks"
echo "────────────────────────────────────────────────────────────"

log_step "Checking SSH access to ${GPU_NODE}..."
if ! ssh ${GPU_NODE} "echo 'SSH OK'" &>/dev/null; then
    log_error "Cannot SSH to ${GPU_NODE}. Check SSH configuration."
    exit 1
fi
log_success "SSH access OK"

log_step "Checking sudo access on ${GPU_NODE}..."
if ! ssh ${GPU_NODE} "sudo -n true" &>/dev/null; then
    log_warn "Passwordless sudo not configured on ${GPU_NODE}"
    log_warn "MIG mode change requires stopping nvidia-persistenced (needs sudo)"
    log_warn "Options:"
    echo "  1. Configure passwordless sudo for your user on ${GPU_NODE}"
    echo "  2. Run 'ssh ${GPU_NODE}' and manually run: sudo systemctl stop nvidia-persistenced"
    echo "  3. Reboot ${GPU_NODE} after applying MIG config (cleanest option)"
    echo ""
    if ! confirm "Continue anyway? (manual intervention may be needed)"; then
        exit 1
    fi
else
    log_success "Sudo access OK"
fi

log_step "Checking GPU status on ${GPU_NODE}..."
if ! ssh ${GPU_NODE} "nvidia-smi --query-gpu=index,name,mig.mode.current --format=csv" 2>/dev/null; then
    log_error "Cannot access GPU on ${GPU_NODE}. Check NVIDIA drivers."
    exit 1
fi

echo ""
log_step "Checking GPU Operator MIG Manager..."
if ! kubectl get pods -n ${GPU_OPERATOR_NS} -l app=nvidia-mig-manager --no-headers 2>/dev/null | grep -q Running; then
    log_error "MIG Manager not running. Is GPU Operator installed?"
    exit 1
fi
log_success "MIG Manager is running"

echo ""
log_step "Current workloads:"
kubectl get pods -n ${NAMESPACE} -o custom-columns="NAME:.metadata.name,STATUS:.status.phase,GPU:.spec.containers[*].resources.limits.nvidia\.com/gpu" 2>/dev/null || true

# ============================================================================
# Phase 2: Create Backup
# ============================================================================
echo ""
echo "────────────────────────────────────────────────────────────"
echo "💾 Phase 2: Creating Backups"
echo "────────────────────────────────────────────────────────────"

BACKUP_DIR="${PROJECT_ROOT}/backups/pre-mig-$(date +%Y%m%d-%H%M%S)"
if [[ "$DRY_RUN" != "true" ]]; then
    mkdir -p "$BACKUP_DIR"
    log_info "Backing up to: ${BACKUP_DIR}"
    
    kubectl get nimservice -n ${NAMESPACE} -o yaml > "${BACKUP_DIR}/nimservices.yaml" 2>/dev/null || true
    kubectl get deployment -n ${NAMESPACE} -o yaml > "${BACKUP_DIR}/deployments.yaml" 2>/dev/null || true
    kubectl get configmap default-mig-parted-config -n ${GPU_OPERATOR_NS} -o yaml > "${BACKUP_DIR}/mig-config-original.yaml" 2>/dev/null || true
    
    log_success "Backups created"
else
    log_info "Would create backup in: ${BACKUP_DIR}"
fi

# ============================================================================
# Phase 3: Scale Down Workloads
# ============================================================================
echo ""
echo "────────────────────────────────────────────────────────────"
echo "🔽 Phase 3: Scaling Down GPU Workloads"
echo "────────────────────────────────────────────────────────────"

if ! confirm "Scale down all GPU workloads? This will cause downtime."; then
    log_warn "Aborted by user."
    exit 1
fi

log_step "Scaling down deployments..."
run_cmd "kubectl scale deployment asr-nim --replicas=0 -n ${NAMESPACE} 2>/dev/null || true"
run_cmd "kubectl scale deployment tts-nim --replicas=0 -n ${NAMESPACE} 2>/dev/null || true"
run_cmd "kubectl scale deployment meta-llama3-8b-instruct --replicas=0 -n ${NAMESPACE} 2>/dev/null || true"
run_cmd "kubectl scale deployment voice-gateway-gateway --replicas=0 -n ${NAMESPACE} 2>/dev/null || true"

if [[ "$DRY_RUN" != "true" ]]; then
    log_info "Waiting for pods to terminate (30s)..."
    sleep 30
    
    # Verify GPUs are free
    GPU_PROCS=$(ssh ${GPU_NODE} "nvidia-smi --query-compute-apps=pid --format=csv,noheader" 2>/dev/null | wc -l)
    if [[ "$GPU_PROCS" -gt 0 ]]; then
        log_warn "GPUs still have processes. Waiting additional 30s..."
        sleep 30
    fi
fi

log_success "Workloads scaled down"

# ============================================================================
# Phase 4: Update MIG Configuration
# ============================================================================
echo ""
echo "────────────────────────────────────────────────────────────"
echo "⚙️  Phase 4: Updating MIG Configuration"
echo "────────────────────────────────────────────────────────────"

# NOTE: The default-mig-parted-config is owned by ClusterPolicy and gets reconciled.
# We need to create a CUSTOM ConfigMap and update ClusterPolicy to use it.

CUSTOM_MIG_CONFIG="custom-mig-parted-config"

log_step "Creating custom MIG ConfigMap (won't be overwritten by GPU Operator)..."
if [[ "$DRY_RUN" != "true" ]]; then
    # Check if custom config already exists with our profile
    if kubectl get configmap ${CUSTOM_MIG_CONFIG} -n ${GPU_OPERATOR_NS} &>/dev/null; then
        if kubectl get configmap ${CUSTOM_MIG_CONFIG} -n ${GPU_OPERATOR_NS} -o jsonpath='{.data.config\.yaml}' | grep -q "voice-workflow-mixed"; then
            log_info "Custom MIG config already exists with voice-workflow-mixed profile"
        else
            log_warn "Custom config exists but missing our profile. Recreating..."
            kubectl delete configmap ${CUSTOM_MIG_CONFIG} -n ${GPU_OPERATOR_NS}
        fi
    fi
    
    # Create/update custom ConfigMap if needed
    if ! kubectl get configmap ${CUSTOM_MIG_CONFIG} -n ${GPU_OPERATOR_NS} &>/dev/null; then
        log_step "Creating custom MIG config with voice-workflow-mixed profile..."
        
        # NOTE: device-filter uses PCI Device IDs (e.g., 0x20B510DE), NOT GPU UUIDs!
        # All A100s have the same PCI Device ID, so we use devices: [index] instead
        # to target specific GPUs.
        
        cat > /tmp/mig-config.yaml << 'MIGCONFIG'
version: v1
mig-configs:
  # Default configs (required)
  all-disabled:
    - devices: all
      mig-enabled: false

  all-enabled:
    - devices: all
      mig-enabled: true
      mig-devices: {}

  all-3g.40gb:
    - devices: all
      mig-enabled: true
      mig-devices:
        "3g.40gb": 2

  all-2g.20gb:
    - devices: all
      mig-enabled: true
      mig-devices:
        "2g.20gb": 3

  all-1g.10gb:
    - devices: all
      mig-enabled: true
      mig-devices:
        "1g.10gb": 7

  # ============================================================================
  # Voice Workflow Mixed Configuration
  # ============================================================================
  # GPU 0: LLM NIM (full GPU) - needs ~73GB for Llama 3.1 8B
  # GPU 1: ASR + TTS NIMs (2x 3g.40gb MIG) - ASR ~10GB, TTS ~14GB
  # GPU 2: LLM Scaling (full GPU) - available for HPA
  #
  # IMPORTANT: Use devices: [index] to target specific GPUs
  # device-filter uses PCI Device IDs which are same for all A100s
  # ============================================================================
  voice-workflow-mixed:
    # GPU 0: LLM NIM - Full GPU (MIG disabled)
    - devices: [0]
      mig-enabled: false
    
    # GPU 1: ASR + TTS - MIG enabled with 2x 3g.40gb (40GB each)
    - devices: [1]
      mig-enabled: true
      mig-devices:
        "3g.40gb": 2
    
    # GPU 2: LLM Scaling - Full GPU (MIG disabled)
    - devices: [2]
      mig-enabled: false
MIGCONFIG
        
        log_step "Creating custom ConfigMap: ${CUSTOM_MIG_CONFIG}..."
        kubectl create configmap ${CUSTOM_MIG_CONFIG} \
            -n ${GPU_OPERATOR_NS} \
            --from-file=config.yaml=/tmp/mig-config.yaml
        
        log_success "Custom MIG ConfigMap created"
    fi
    
    # Check current ClusterPolicy config
    CURRENT_CONFIG=$(kubectl get clusterpolicy cluster-policy -o jsonpath='{.spec.migManager.config.name}')
    log_info "Current ClusterPolicy MIG config: ${CURRENT_CONFIG}"
    
    if [[ "$CURRENT_CONFIG" != "${CUSTOM_MIG_CONFIG}" ]]; then
        log_step "Patching ClusterPolicy to use custom ConfigMap..."
        kubectl patch clusterpolicy cluster-policy --type='json' \
            -p="[{\"op\": \"replace\", \"path\": \"/spec/migManager/config/name\", \"value\": \"${CUSTOM_MIG_CONFIG}\"}]"
        
        log_success "ClusterPolicy patched to use ${CUSTOM_MIG_CONFIG}"
        
        log_info "Waiting for MIG manager to restart with new config (30s)..."
        sleep 30
        
        # MIG manager pod will be restarted by the operator
        log_step "Verifying MIG manager pod status..."
        kubectl get pods -n ${GPU_OPERATOR_NS} -l app=nvidia-mig-manager
    else
        log_info "ClusterPolicy already using custom ConfigMap"
    fi
    
    # Verify the config is properly loaded
    log_step "Verifying custom config is mounted in MIG manager..."
    sleep 10
    MIG_POD=$(kubectl get pods -n ${GPU_OPERATOR_NS} -l app=nvidia-mig-manager -o jsonpath='{.items[0].metadata.name}')
    if kubectl exec -n ${GPU_OPERATOR_NS} ${MIG_POD} -- cat /mig-parted-config/config.yaml 2>/dev/null | grep -q "voice-workflow-mixed"; then
        log_success "Custom config verified in MIG manager pod"
    else
        log_warn "Config not yet propagated. Restarting MIG manager pod..."
        kubectl delete pod -n ${GPU_OPERATOR_NS} -l app=nvidia-mig-manager
        log_info "Waiting for MIG manager to restart (60s)..."
        sleep 60
    fi
else
    log_info "Would create custom ConfigMap: ${CUSTOM_MIG_CONFIG}"
    log_info "Would patch ClusterPolicy to use custom ConfigMap"
fi

# ============================================================================
# Phase 5: Stop GPU Clients (Required for MIG Mode Change)
# ============================================================================
echo ""
echo "────────────────────────────────────────────────────────────"
echo "🛑 Phase 5: Stopping GPU Clients for MIG Mode Change"
echo "────────────────────────────────────────────────────────────"

# MIG mode change requires GPU reset, which fails if ANY process has GPU open.
# We must stop: dcgm-exporter, device-plugin, gpu-feature-discovery, nvidia-persistenced

log_info "Why this is needed:"
echo "  MIG mode change requires a GPU reset"
echo "  GPU reset fails if any process has the GPU open"
echo "  Services like DCGM, device-plugin keep GPUs open"
echo "  Once MIG is enabled, all services work normally again"
echo ""

if [[ "$DRY_RUN" != "true" ]]; then
    log_step "Stopping Kubernetes GPU client pods..."
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.dcgm-exporter=false --overwrite
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.dcgm=false --overwrite
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.device-plugin=false --overwrite
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.gpu-feature-discovery=false --overwrite
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.operator-validator=false --overwrite
    
    log_info "Waiting for GPU pods to terminate (45s)..."
    sleep 45
    
    log_step "Remaining GPU Operator pods on ${GPU_NODE}:"
    kubectl get pods -n ${GPU_OPERATOR_NS} -o wide --field-selector spec.nodeName=${GPU_NODE} 2>/dev/null | grep -v mig-manager || true
    
    log_step "Stopping nvidia-persistenced on ${GPU_NODE}..."
    ssh ${GPU_NODE} "sudo systemctl stop nvidia-persistenced 2>/dev/null" || log_warn "Could not stop nvidia-persistenced (may need sudo)"
    
    log_info "Waiting additional 10s for GPU release..."
    sleep 10
    
    log_step "Checking if GPUs are free..."
    GPU_PROCS=$(ssh ${GPU_NODE} "nvidia-smi --query-compute-apps=pid --format=csv,noheader 2>/dev/null" | wc -l)
    if [[ "$GPU_PROCS" -gt 0 ]]; then
        log_warn "GPUs still have $GPU_PROCS processes. Listing them:"
        ssh ${GPU_NODE} "nvidia-smi --query-compute-apps=pid,name --format=csv"
        log_warn "MIG mode change may fail. Consider rebooting ${GPU_NODE} if needed."
    else
        log_success "GPUs appear to be free"
    fi
else
    log_info "Would stop GPU client pods via node labels"
    log_info "Would stop nvidia-persistenced systemd service"
fi

# ============================================================================
# Phase 6: Apply MIG Configuration
# ============================================================================
echo ""
echo "────────────────────────────────────────────────────────────"
echo "🏷️  Phase 6: Applying MIG Configuration to Node"
echo "────────────────────────────────────────────────────────────"

log_step "Labeling node ${GPU_NODE} with MIG config '${MIG_CONFIG_NAME}'..."
run_cmd "kubectl label node ${GPU_NODE} nvidia.com/mig.config=${MIG_CONFIG_NAME} --overwrite"

if [[ "$DRY_RUN" != "true" ]]; then
    log_info "Waiting for MIG manager to apply configuration (120s)..."
    echo "  This may take 2 minutes as MIG manager:"
    echo "    1. Enables MIG mode on GPU 1"
    echo "    2. Resets GPUs"
    echo "    3. Creates MIG instances (2x 3g.40gb)"
    echo ""
    
    for i in {1..24}; do
        sleep 5
        echo -n "."
    done
    echo ""
    
    log_step "Checking MIG config state..."
    MIG_STATE=$(kubectl get node ${GPU_NODE} -o jsonpath='{.metadata.labels.nvidia\.com/mig\.config\.state}' 2>/dev/null)
    echo "MIG config state: ${MIG_STATE}"
    
    if [[ "$MIG_STATE" == "success" ]]; then
        log_success "MIG configuration applied successfully!"
    else
        log_warn "MIG state is '${MIG_STATE}'. Checking logs..."
        kubectl logs -n ${GPU_OPERATOR_NS} -l app=nvidia-mig-manager --tail=20 2>/dev/null | grep -E "error|Error|success|Success" | tail -10
    fi
    
    echo ""
    log_step "Verifying MIG status on ${GPU_NODE}..."
    ssh ${GPU_NODE} "nvidia-smi mig -lgi 2>/dev/null" || log_warn "MIG instances not yet created"
    
    echo ""
    log_step "Checking GPU MIG mode..."
    ssh ${GPU_NODE} "nvidia-smi --query-gpu=index,mig.mode.current --format=csv"
    
    echo ""
    log_step "Checking allocatable MIG resources..."
    kubectl get node ${GPU_NODE} -o jsonpath='{.status.allocatable}' 2>/dev/null | jq -r 'to_entries | .[] | select(.key | contains("mig")) | "\(.key): \(.value)"' || true
fi

# ============================================================================
# Phase 7: Restart GPU Clients
# ============================================================================
echo ""
echo "────────────────────────────────────────────────────────────"
echo "🔄 Phase 7: Restarting GPU Clients"
echo "────────────────────────────────────────────────────────────"

if [[ "$DRY_RUN" != "true" ]]; then
    log_step "Restarting nvidia-persistenced..."
    ssh ${GPU_NODE} "sudo systemctl start nvidia-persistenced 2>/dev/null" || log_warn "Could not start nvidia-persistenced"
    
    log_step "Re-enabling Kubernetes GPU client pods..."
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.dcgm-exporter=true --overwrite
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.dcgm=true --overwrite
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.device-plugin=true --overwrite
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.gpu-feature-discovery=true --overwrite
    kubectl label node ${GPU_NODE} nvidia.com/gpu.deploy.operator-validator=true --overwrite
    
    log_info "Waiting for GPU client pods to start (60s)..."
    sleep 60
    
    log_step "GPU Operator pods status:"
    kubectl get pods -n ${GPU_OPERATOR_NS} -o wide --field-selector spec.nodeName=${GPU_NODE} 2>/dev/null || true
else
    log_info "Would restart nvidia-persistenced"
    log_info "Would re-enable GPU client pods via node labels"
fi

# ============================================================================
# Phase 8: Update NIM Manifests
# ============================================================================
echo ""
echo "────────────────────────────────────────────────────────────"
echo "📝 Phase 8: Updating NIM Manifests for MIG"
echo "────────────────────────────────────────────────────────────"

ASR_MANIFEST="${PROJECT_ROOT}/k8s/infra/asr-nim.yaml"
TTS_MANIFEST="${PROJECT_ROOT}/k8s/infra/tts-nim.yaml"

log_step "Updating ASR NIM manifest to use MIG resource..."
if [[ "$DRY_RUN" != "true" ]]; then
    if grep -q 'nvidia.com/gpu' "$ASR_MANIFEST"; then
        sed -i 's/nvidia\.com\/gpu: "1"/nvidia.com\/mig-3g.40gb: "1"/g' "$ASR_MANIFEST"
        log_success "Updated $ASR_MANIFEST"
    elif grep -q 'nvidia.com/mig-3g.40gb' "$ASR_MANIFEST"; then
        log_info "ASR manifest already configured for MIG"
    fi
else
    log_info "Would update $ASR_MANIFEST: nvidia.com/gpu → nvidia.com/mig-3g.40gb"
fi

log_step "Updating TTS NIM manifest to use MIG resource..."
if [[ "$DRY_RUN" != "true" ]]; then
    if grep -q 'nvidia.com/gpu' "$TTS_MANIFEST"; then
        sed -i 's/nvidia\.com\/gpu: "1"/nvidia.com\/mig-3g.40gb: "1"/g' "$TTS_MANIFEST"
        log_success "Updated $TTS_MANIFEST"
    elif grep -q 'nvidia.com/mig-3g.40gb' "$TTS_MANIFEST"; then
        log_info "TTS manifest already configured for MIG"
    fi
else
    log_info "Would update $TTS_MANIFEST: nvidia.com/gpu → nvidia.com/mig-3g.40gb"
fi

log_step "Applying updated NIM manifests..."
run_cmd "kubectl apply -f ${ASR_MANIFEST}"
run_cmd "kubectl apply -f ${TTS_MANIFEST}"

# ============================================================================
# Phase 9: Restore Services
# ============================================================================
echo ""
echo "────────────────────────────────────────────────────────────"
echo "🔼 Phase 9: Restoring Voice Workflow Services"
echo "────────────────────────────────────────────────────────────"

log_step "Scaling up LLM NIM (GPU 0)..."
run_cmd "kubectl scale deployment meta-llama3-8b-instruct --replicas=1 -n ${NAMESPACE}"

if [[ "$DRY_RUN" != "true" ]]; then
    log_info "Waiting for LLM NIM to be ready (may take 5-10 minutes)..."
    kubectl wait --for=condition=available deployment/meta-llama3-8b-instruct -n ${NAMESPACE} --timeout=600s 2>/dev/null || {
        log_warn "LLM NIM not ready yet. Check: kubectl get pods -n ${NAMESPACE}"
    }
fi

log_step "Scaling up Gateway..."
run_cmd "kubectl scale deployment voice-gateway-gateway --replicas=1 -n ${NAMESPACE}"

# ============================================================================
# Phase 10: Verification
# ============================================================================
echo ""
echo "────────────────────────────────────────────────────────────"
echo "✅ Phase 10: Final Verification"
echo "────────────────────────────────────────────────────────────"

if [[ "$DRY_RUN" != "true" ]]; then
    log_info "Waiting for all pods to stabilize (60s)..."
    sleep 60
    
    echo ""
    log_step "Final pod status:"
    kubectl get pods -n ${NAMESPACE} -o wide
    
    echo ""
    log_step "GPU Allocation:"
    kubectl get pods -n ${NAMESPACE} -o custom-columns="NAME:.metadata.name,GPU:.spec.containers[*].resources.limits.nvidia\.com/gpu,MIG:.spec.containers[*].resources.limits.nvidia\.com/mig-3g\.40gb"
    
    echo ""
    log_step "MIG Status on ${GPU_NODE}:"
    ssh ${GPU_NODE} "nvidia-smi mig -lgi 2>/dev/null" || echo "No MIG instances"
    
    echo ""
    log_step "GPU Processes:"
    ssh ${GPU_NODE} "nvidia-smi --query-compute-apps=pid,name,gpu_uuid --format=csv" 2>/dev/null || true
fi

# ============================================================================
# Summary
# ============================================================================
echo ""
echo "═══════════════════════════════════════════════════════════"
echo "  MIG Configuration Complete!"
echo "═══════════════════════════════════════════════════════════"
echo ""
echo "Expected GPU Allocation:"
echo "  GPU 0: LLM NIM (meta-llama3-8b-instruct) - Full GPU"
echo "  GPU 1 MIG 0: ASR NIM (asr-nim) - 3g.40gb instance"
echo "  GPU 1 MIG 1: TTS NIM (tts-nim) - 3g.40gb instance"
echo "  GPU 2: FREE for LLM HPA scaling"
echo ""
echo "Next Steps:"
echo "  1. Verify pods are running:"
echo "     kubectl get pods -n ${NAMESPACE}"
echo ""
echo "  2. Run E2E test:"
echo "     cd ${PROJECT_ROOT}/services/voice-gateway"
echo "     python -m tests.test_mic_client --quick"
echo ""
echo "  3. Run load test to verify performance:"
echo "     python -m tests.load_test --scenario medium --duration 120"
echo ""
echo "  4. Check MIG status:"
echo "     ./scripts/setup_mig.sh --status"
echo ""
echo "Rollback (if needed):"
echo "  ./scripts/setup_mig.sh --rollback"
echo ""
if [[ "$DRY_RUN" != "true" ]]; then
    echo "Backups saved to: ${BACKUP_DIR}"
fi
echo ""
