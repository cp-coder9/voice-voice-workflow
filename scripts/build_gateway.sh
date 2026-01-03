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

# Check required env var
if [ -z "$REGISTRY" ]; then
    echo "❌ Error: REGISTRY environment variable is not set."
    echo "Please export it: export REGISTRY=docker.io/yourusername"
    exit 1
fi

FULL_IMAGE="${REGISTRY}/${IMAGE_NAME}:${IMAGE_TAG}"

echo "=== Building Voice Gateway ==="
echo "📦 Image: $FULL_IMAGE"

# Navigate to service directory
cd "$PROJECT_ROOT/services/voice-gateway"

# Detect container runtime
if command -v docker >/dev/null 2>&1; then
    CMD=docker
elif command -v podman >/dev/null 2>&1; then
    CMD=podman
else
    echo "❌ No docker or podman found."
    exit 1
fi

# Build Docker Image
echo "🐳 Building Docker image..."
$CMD build --no-cache -t "$FULL_IMAGE" .

echo "✅ Build Complete: $FULL_IMAGE"

# Push to registry
echo "🚀 Pushing to registry..."
$CMD push "$FULL_IMAGE"

echo "✅ Push Complete: $FULL_IMAGE"

