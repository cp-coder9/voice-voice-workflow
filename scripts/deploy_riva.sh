#!/bin/bash
set -e

# Get script directory and project root
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

NAMESPACE="voice-workflow"
RELEASE_NAME="riva-server"
CHART_PATH="$PROJECT_ROOT/helm/riva-api"
VALUES_PATH="$PROJECT_ROOT/k8s/infra/riva-values.yaml"

echo "=== Deploying NVIDIA Riva (ASR/TTS) from Local Chart ==="

# 1. Check Prerequisites
if [ -z "$NGC_API_KEY" ]; then
    echo "❌ Error: NGC_API_KEY environment variable is not set."
    exit 1
fi

if [ ! -d "$CHART_PATH" ]; then
    echo "❌ Error: Riva Chart not found at $CHART_PATH"
    echo "Please ensure you have placed the 'riva-api' folder in 'helm/'"
    exit 1
fi

# 2. Clear stale PV claimRefs (for re-deployments)
echo "🔄 Clearing stale PV claimRefs (if any)..."
for PV in riva-voice-pv asr-nim-pv; do
    if kubectl get pv "$PV" &>/dev/null; then
        PV_STATUS=$(kubectl get pv "$PV" -o jsonpath='{.status.phase}')
        if [ "$PV_STATUS" = "Released" ]; then
            echo "   Clearing claimRef on $PV (was Released)"
            kubectl patch pv "$PV" -p '{"spec":{"claimRef": null}}'
        fi
    fi
done

# 3. Create Secrets Manually with Helm ownership labels
# The Helm chart might not create all necessary secrets, or might create them incorrectly.
# We manually create them with Helm labels so Helm can adopt them.

echo "🔑 Creating Secrets..."

# Helper function to add Helm ownership labels to secrets
add_helm_labels() {
    kubectl label secret "$1" -n $NAMESPACE \
        app.kubernetes.io/managed-by=Helm --overwrite 2>/dev/null || true
    kubectl annotate secret "$1" -n $NAMESPACE \
        meta.helm.sh/release-name=$RELEASE_NAME \
        meta.helm.sh/release-namespace=$NAMESPACE --overwrite 2>/dev/null || true
}

# Image Pull Secret (for pulling containers)
kubectl create secret docker-registry nvcr.io-secret \
    --docker-server=nvcr.io \
    --docker-username='$oauthtoken' \
    --docker-password=$NGC_API_KEY \
    -n $NAMESPACE \
    --dry-run=client -o yaml | kubectl apply -f -
add_helm_labels "nvcr.io-secret"

# Model Pull Secret (for init container to download models)
kubectl create secret generic modelpullsecret \
    --from-literal=apikey=$NGC_API_KEY \
    -n $NAMESPACE \
    --dry-run=client -o yaml | kubectl apply -f -
add_helm_labels "modelpullsecret"

# Model Deploy Key (for decrypting models)
# The chart expects this to be base64 encoded if passed via values, but creating it manually avoids chart issues.
# We create it with the RAW value 'tlt_encode' which kubectl will encode.
kubectl create secret generic riva-model-deploy-key \
    --from-literal=key=tlt_encode \
    -n $NAMESPACE \
    --dry-run=client -o yaml | kubectl apply -f -
add_helm_labels "riva-model-deploy-key"


# 4. Deploy Riva
echo "🚀 Installing Riva Helm Chart from $CHART_PATH..."

# We pass dummy/empty values for the secrets in the Helm command because we already created them.
# This prevents the chart from trying to create malformed secrets.
# We still set modelRepoGenerator.modelDeployKey to satisfy any required checks, but point to our existing secret.

MODEL_DEPLOY_KEY=$(echo -n "tlt_encode" | base64 -w0)

helm upgrade --install $RELEASE_NAME $CHART_PATH \
    --namespace $NAMESPACE \
    --values "$VALUES_PATH" \
    --set ngcCredentials.password=$NGC_API_KEY \
    --set ngcCredentials.email="sagdesai@nvidia.com" \
    --set modelRepoGenerator.modelDeployKey=$MODEL_DEPLOY_KEY \
    --wait --timeout 30m

echo "✅ Riva Deployment Initiated."
echo "Note: The first deployment takes 20-40 minutes to download and optimize models."
echo "Monitor with: kubectl logs -n $NAMESPACE -l app.kubernetes.io/name=riva-api -f"
