#!/bin/bash
set -e

# Get script directory and project root
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# =============================================================================
# Configuration via Environment Variables
# =============================================================================
# REGISTRY   - Container registry (e.g., docker.io/sagdesai)
# IMAGE_TAG  - Image tag (default: latest)
# =============================================================================
IMAGE_NAME="voice-gateway"
IMAGE_TAG="${IMAGE_TAG:-latest}"

NAMESPACE="voice-workflow"
RELEASE_NAME="voice-gateway"
CHART_PATH="$PROJECT_ROOT/helm/voice-workflow"

# Check required env var
if [ -z "$REGISTRY" ]; then
    echo "❌ Error: REGISTRY environment variable is not set."
    echo "Please export it: export REGISTRY=docker.io/yourusername"
    exit 1
fi

FULL_IMAGE="${REGISTRY}/${IMAGE_NAME}:${IMAGE_TAG}"

echo "=== Deploying Voice Gateway ==="
echo "📦 Image: $FULL_IMAGE"

# Ensure dependencies are up to date
helm repo add nvidia https://helm.ngc.nvidia.com/nvidia 2>/dev/null || true
helm dependency update "$CHART_PATH" 2>/dev/null || true

# Deploy with the image from env vars
echo "🚀 Installing Gateway Helm Chart..."
helm upgrade --install $RELEASE_NAME "$CHART_PATH" \
    --namespace $NAMESPACE \
    --set gateway.image="$FULL_IMAGE" \
    --wait --timeout 5m

echo "✅ Gateway Deployed: $FULL_IMAGE"
echo "Monitor with: kubectl logs -n $NAMESPACE -l app=voice-gateway -f"

