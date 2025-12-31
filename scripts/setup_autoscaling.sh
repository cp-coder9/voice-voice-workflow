#!/bin/bash
# =============================================================================
# Setup Autoscaling with Prometheus Adapter
# =============================================================================
# This script configures HPA with custom metrics for the Voice-to-Voice workflow.
#
# Prerequisites:
#   - Kubernetes cluster with voice-workflow namespace
#   - kube-prometheus-stack installed in prometheus namespace
#   - Helm v3.x installed
#
# Usage:
#   ./scripts/setup_autoscaling.sh
#
# See docs/guides/HPA_DESIGN_ANALYSIS.md for full details.
# =============================================================================

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

echo "=============================================="
echo "Setting up Autoscaling with Prometheus Adapter"
echo "=============================================="

# -----------------------------------------------------------------------------
# Step 1: Apply Prometheus Recording Rules
# -----------------------------------------------------------------------------
echo ""
echo "[Step 1/5] Applying Prometheus recording rules..."

kubectl apply -f "$PROJECT_ROOT/k8s/observability/prometheus-rules.yaml"
echo "  ✓ PrometheusRule 'voice-workflow-autoscaling' created"

# -----------------------------------------------------------------------------
# Step 2: Apply NIM ServiceMonitor (for NIM metrics scraping)
# -----------------------------------------------------------------------------
echo ""
echo "[Step 2/5] Applying NIM ServiceMonitor..."

kubectl apply -f "$PROJECT_ROOT/k8s/observability/nim-servicemonitor.yaml"
echo "  ✓ ServiceMonitor 'nim-llm-monitor' created"

# -----------------------------------------------------------------------------
# Step 3: Install Prometheus Adapter
# -----------------------------------------------------------------------------
echo ""
echo "[Step 3/5] Installing Prometheus Adapter..."

# Add helm repo if not present
helm repo add prometheus-community https://prometheus-community.github.io/helm-charts 2>/dev/null || true
helm repo update >/dev/null

# Install/upgrade Prometheus Adapter
helm upgrade --install prometheus-adapter prometheus-community/prometheus-adapter \
    --namespace prometheus \
    -f "$PROJECT_ROOT/k8s/observability/prometheus-adapter-values.yaml" \
    --wait

echo "  ✓ Prometheus Adapter installed"

# Wait for adapter to be ready
echo "  → Waiting for Prometheus Adapter to be ready..."
kubectl rollout status deployment/prometheus-adapter -n prometheus --timeout=120s

# -----------------------------------------------------------------------------
# Step 4: Verify Custom Metrics API
# -----------------------------------------------------------------------------
echo ""
echo "[Step 4/5] Verifying Custom Metrics API..."

# Wait a bit for the adapter to register metrics
sleep 10

# Check if custom metrics API is available
if kubectl get --raw /apis/custom.metrics.k8s.io/v1beta1 &>/dev/null; then
    echo "  ✓ Custom Metrics API is available"
    
    # List available metrics
    METRICS=$(kubectl get --raw /apis/custom.metrics.k8s.io/v1beta1 2>/dev/null | jq -r '.resources[].name' 2>/dev/null || echo "")
    if [ -n "$METRICS" ]; then
        echo "  → Available custom metrics:"
        echo "$METRICS" | sed 's/^/      - /'
    fi
else
    echo "  ⚠ Custom Metrics API not yet available (may need more time)"
fi

# -----------------------------------------------------------------------------
# Step 5: Apply HPAs
# -----------------------------------------------------------------------------
echo ""
echo "[Step 5/5] Applying HPA configurations..."

# Apply Gateway HPA
kubectl apply -f "$PROJECT_ROOT/k8s/autoscaling/gateway-hpa.yaml"
echo "  ✓ Gateway HPA created"

# Apply NIM HPA (only if NIM deployment exists)
if kubectl get deployment meta-llama3-8b-instruct -n voice-workflow &>/dev/null; then
    kubectl apply -f "$PROJECT_ROOT/k8s/autoscaling/nim-hpa.yaml"
    echo "  ✓ NIM LLM HPA created"
else
    echo "  ⚠ NIM deployment not found, skipping NIM HPA"
fi

# Show HPA status
echo ""
echo "HPA Status:"
kubectl get hpa -n voice-workflow

# -----------------------------------------------------------------------------
# Summary
# -----------------------------------------------------------------------------
echo ""
echo "=============================================="
echo "Autoscaling Setup Complete!"
echo "=============================================="
echo ""
echo "Deployed components:"
echo "  ✓ PrometheusRule (recording rules for HPA metrics)"
echo "  ✓ NIM ServiceMonitor (scrapes NIM /v1/metrics)"
echo "  ✓ Prometheus Adapter (exposes custom metrics to K8s API)"
echo "  ✓ HPAs (Gateway + NIM autoscaling)"
echo ""
echo "Verify:"
echo "  kubectl get hpa -n voice-workflow -w          # Watch HPA status"
echo "  kubectl get --raw /apis/custom.metrics.k8s.io/v1beta1 | jq '.resources[].name'"
echo ""
echo "Troubleshooting:"
echo "  - Prometheus rules: http://localhost:9090/rules (port-forward first)"
echo "  - Adapter logs: kubectl logs -n prometheus -l app.kubernetes.io/name=prometheus-adapter"
echo ""
echo "See docs/guides/HPA_DESIGN_ANALYSIS.md for full documentation."

