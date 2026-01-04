#!/bin/bash
set -e

# Get script directory and project root
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"

# Configuration
NAMESPACE="voice-workflow"
NODE_HOSTNAME="node001"
LOCAL_PATH="/mnt/nim-models/voice-workflow"
NIM_DEPLOYMENT="meta-llama3-8b-instruct"

echo "=== Voice-to-Voice Workflow Infrastructure Deployment ==="

# 1. Prerequisites Check
if [ -z "$NGC_API_KEY" ]; then
    echo "❌ Error: NGC_API_KEY environment variable is not set."
    echo "Please export it: export NGC_API_KEY='nvapi-...'"
    exit 1
fi

echo "✅ NGC_API_KEY found"

# 2. Node Preparation (Warning only)
echo "⚠️  Ensure directory exists on $NODE_HOSTNAME: $LOCAL_PATH"
echo "Run this on the node if not done:"
echo "sudo mkdir -p $LOCAL_PATH && sudo chmod 777 $LOCAL_PATH"
echo "Press Enter to continue..."
read

# 3. Clear stale PV claimRefs (for re-deployments)
# This allows PVCs to bind to PVs that were previously released
echo "🔄 Clearing stale PV claimRefs (if any)..."
for PV in nim-voice-pv riva-voice-pv asr-nim-pv tts-nim-pv; do
    if kubectl get pv "$PV" &>/dev/null; then
        PV_STATUS=$(kubectl get pv "$PV" -o jsonpath='{.status.phase}')
        if [ "$PV_STATUS" = "Released" ]; then
            echo "   Clearing claimRef on $PV (was Released)"
            kubectl patch pv "$PV" -p '{"spec":{"claimRef": null}}'
        fi
    fi
done

# 4. Deploy Namespace & Storage
echo "🚀 Deploying Namespace & Storage..."
kubectl apply -f "$PROJECT_ROOT/k8s/infra/00-namespace-pvc.yaml"

# 5. Create Secrets
echo "🔑 Creating Secrets..."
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

# 6. Deploy NIM
echo "🤖 Deploying LLM NIM..."
kubectl apply -f "$PROJECT_ROOT/k8s/infra/nim-llm.yaml"

# 7. Wait for NIM Operator to create the Deployment
echo "⏳ Waiting for NIM Operator to create deployment..."
RETRY_COUNT=0
MAX_RETRIES=30
while ! kubectl get deployment "$NIM_DEPLOYMENT" -n "$NAMESPACE" &>/dev/null; do
    RETRY_COUNT=$((RETRY_COUNT + 1))
    if [ $RETRY_COUNT -ge $MAX_RETRIES ]; then
        echo "❌ Timeout waiting for NIM Operator to create deployment."
        echo "Check NIMService status: kubectl get nimservice -n $NAMESPACE"
        exit 1
    fi
    echo "   Waiting for deployment to be created... ($RETRY_COUNT/$MAX_RETRIES)"
    sleep 5
done
echo "✅ Deployment created by NIM Operator"

# 8. Monitor rollout
echo "✅ Deployment initiated."
echo "Waiting for NIM to be ready (this can take 5-15 mins)..."
kubectl -n $NAMESPACE rollout status deployment/$NIM_DEPLOYMENT --timeout=1200s

echo "🎉 NIM is Ready!"
echo "Service URL: http://$NIM_DEPLOYMENT.$NAMESPACE.svc.cluster.local:8000/v1"
