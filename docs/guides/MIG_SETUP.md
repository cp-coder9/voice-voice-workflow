# MIG Setup Guide (GPU Operator)

**Status**: Active  
**Last Updated**: 2026-01-16

This guide explains how to configure MIG (Multi-Instance GPU) using the NVIDIA GPU Operator for Kubernetes-based deployments.

---

## Table of Contents

1. [Overview](#overview)
2. [Prerequisites](#prerequisites)
3. [Part 1: Enable MIG](#part-1-enable-mig)
4. [Part 2: Disable MIG (Rollback)](#part-2-disable-mig-rollback)
5. [Troubleshooting](#troubleshooting)
6. [References](#references)

---

## Overview

MIG (Multi-Instance GPU) allows partitioning a single A100/H100 GPU into multiple isolated instances. For Voice Workflow, we use MIG to consolidate ASR and TTS on a single GPU:

```
┌─────────────────────────────────────────────────────────────┐
│                 3x NVIDIA A100 80GB PCIe                     │
├─────────────────────────────────────────────────────────────┤
│ GPU 0: MIG Enabled (2x 3g.40gb instances)                    │
│        ┌─────────────────┬─────────────────┐                │
│        │  3g.40gb (40GB) │  3g.40gb (40GB) │                │
│        │  ASR NIM        │  TTS NIM        │                │
│        │  (~10GB used)   │  (~14GB used)   │                │
│        └─────────────────┴─────────────────┘                │
├─────────────────────────────────────────────────────────────┤
│ GPU 1: Full GPU (MIG Disabled) - LLM NIM                     │
├─────────────────────────────────────────────────────────────┤
│ GPU 2: Full GPU (MIG Disabled) - FREE for scaling            │
└─────────────────────────────────────────────────────────────┘
```

**Benefits:**
- ASR + TTS share one GPU → frees GPU 2 for LLM scaling
- Better resource utilization (from 40% to 67%)
- Hardware-level isolation between ASR and TTS

---

## Prerequisites

- NVIDIA A100 or H100 GPU (MIG-capable)
- NVIDIA GPU Operator installed in cluster
- `kubectl` access with cluster-admin privileges
- SSH access to GPU node (for reboot)
- Cluster downtime window (MIG mode change requires GPU reset)

### Verify GPU Operator is Installed

```bash
kubectl get pods -n gpu-operator
```

You should see pods like:
- `gpu-operator-*`
- `nvidia-device-plugin-daemonset-*`
- `nvidia-mig-manager-*`
- `nvidia-dcgm-exporter-*`

---

# Part 1: Enable MIG

## Step 1: Create MIG Configuration ConfigMap

Create a file `mig-config.yaml` with your desired MIG configurations:

```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: custom-mig-config
  namespace: gpu-operator
data:
  config.yaml: |
    version: v1
    mig-configs:
      # Disable MIG on all devices
      all-disabled:
        - devices: all
          mig-enabled: false

      # Custom config: MIG on GPU 0 only, full GPUs for 1,2
      custom-config:
        - devices: [0]
          mig-enabled: true
          mig-devices:
            "3g.40gb": 2
        - devices: [1,2]
          mig-enabled: false
```

Apply the ConfigMap:

```bash
kubectl apply -f mig-config.yaml
```

### Available MIG Profiles (A100 80GB)

| Profile | Memory | SMs | Max Instances | Use Case |
|---------|--------|-----|---------------|----------|
| 1g.10gb | 10 GB  | 14  | 7             | Small inference |
| 2g.20gb | 20 GB  | 28  | 3             | Medium models |
| **3g.40gb** | **40 GB** | **42** | **2** | **ASR + TTS** ✅ |
| 4g.40gb | 40 GB  | 56  | 1             | Single large model |
| 7g.80gb | 80 GB  | 98  | 1             | Full GPU equivalent |

---

## Step 2: Update ClusterPolicy for MIG

### 2a. Set MIG Strategy to "mixed"

The `mixed` strategy allows different MIG configurations per GPU:

```bash
kubectl patch clusterpolicies.nvidia.com/cluster-policy \
  --type='json' \
  -p='[{"op":"replace", "path":"/spec/mig/strategy", "value":"mixed"}]'
```

### 2b. Point MIG Manager to Custom Config

```bash
kubectl patch clusterpolicies.nvidia.com/cluster-policy \
  --type='json' \
  -p='[{"op":"replace", "path":"/spec/migManager/config/name", "value":"custom-mig-config"}]'
```

### Verify ClusterPolicy Settings

```bash
# Check MIG strategy
kubectl get clusterpolicies.nvidia.com cluster-policy -o jsonpath='{.spec.mig}' | jq .

# Check MIG manager config
kubectl get clusterpolicies.nvidia.com cluster-policy -o jsonpath='{.spec.migManager.config}' | jq .
```

Expected output:
```json
{
  "strategy": "mixed"
}
{
  "default": "all-disabled",
  "name": "custom-mig-config"
}
```

---

## Step 3: Label the Node with MIG Configuration

Apply the desired MIG config to your GPU node:

```bash
kubectl label nodes <node-name> nvidia.com/mig.config=custom-config --overwrite
```

For example:
```bash
kubectl label nodes node001 nvidia.com/mig.config=custom-config --overwrite
```

---

## Step 4: Verify MIG Configuration State

Check if MIG was applied successfully:

```bash
kubectl get node <node-name> -o=jsonpath='{.metadata.labels}' | jq . | grep mig
```

**Success** looks like:
```json
"nvidia.com/mig.config": "custom-config",
"nvidia.com/mig.config.state": "success",
"nvidia.com/mig-3g.40gb.count": "2"
```

**If state shows "pending"**, wait 1-2 minutes for the MIG manager to apply the configuration.

**If state shows "failed"**, see [Troubleshooting](#troubleshooting).

---

## Step 5: Verify MIG Instances

### Check via nvidia-smi

```bash
kubectl exec -n gpu-operator -it $(kubectl get pods -n gpu-operator -l app=nvidia-mig-manager -o jsonpath='{.items[0].metadata.name}') -- nvidia-smi -L
```

Expected output:
```
GPU 0: NVIDIA A100 80GB PCIe (UUID: GPU-xxx)
  MIG 3g.40gb     Device  0: (UUID: MIG-xxx)
  MIG 3g.40gb     Device  1: (UUID: MIG-xxx)
GPU 1: NVIDIA A100 80GB PCIe (UUID: GPU-xxx)
GPU 2: NVIDIA A100 80GB PCIe (UUID: GPU-xxx)
```

### Check Kubernetes Resources

```bash
kubectl get node <node-name> -o jsonpath='{.status.allocatable}' | jq . | grep -E "nvidia|mig"
```

Should show:
```json
"nvidia.com/gpu": "2",
"nvidia.com/mig-3g.40gb": "2"
```

---

## Step 6: Deploy Workloads with MIG

Deploy NIMs that request MIG resources:

```bash
# Deploy ASR and TTS with MIG
kubectl apply -f k8s/infra/asr-nim-mig.yaml
kubectl apply -f k8s/infra/tts-nim-mig.yaml

# Deploy LLM on full GPU
kubectl apply -f k8s/infra/nim-llm.yaml
```

Or use the deployment script:
```bash
./scripts/deploy_mig.sh
```

---

# Part 2: Disable MIG (Rollback)

Follow these steps in order to disable MIG and return to full GPUs.

## Step 1: Delete All Workloads Using MIG

First, remove all pods that are using MIG or GPU resources:

```bash
# Delete voice-workflow deployments
kubectl delete nimservice --all -n voice-workflow
kubectl delete deployment --all -n voice-workflow

# Or delete the entire namespace
# kubectl delete namespace voice-workflow

# Verify no pods using GPU/MIG
kubectl get pods --all-namespaces -o json | jq -r '.items[] | select(.spec.containers[].resources.requests["nvidia.com/gpu"] != null or .spec.containers[].resources.requests["nvidia.com/mig-3g.40gb"] != null) | "\(.metadata.namespace)/\(.metadata.name)"'
```

---

## Step 2: Label Node with "all-disabled" Config

```bash
kubectl label nodes <node-name> nvidia.com/mig.config=all-disabled --overwrite
```

For example:
```bash
kubectl label nodes node001 nvidia.com/mig.config=all-disabled --overwrite
```

---

## Step 3: Check MIG Configuration State

```bash
kubectl get node <node-name> -o=jsonpath='{.metadata.labels}' | jq . | grep mig.config
```

- If `"nvidia.com/mig.config.state": "success"` → MIG is disabled, skip to Step 6
- If `"nvidia.com/mig.config.state": "pending"` → Wait 1-2 minutes, check again
- If `"nvidia.com/mig.config.state": "failed"` → Continue to Step 4

---

## Step 4: Drain the Node (if MIG disable failed)

The MIG manager cannot reset GPUs if processes are holding them. Drain the node:

```bash
kubectl drain <node-name> --ignore-daemonsets --delete-emptydir-data
```

For example:
```bash
kubectl drain node001 --ignore-daemonsets --delete-emptydir-data
```

### If Drain Gets Stuck (PodDisruptionBudgets)

The drain may get stuck if pods have PodDisruptionBudgets (PDBs). You'll see errors like:
```
Cannot evict pod as it would violate the pod's disruption budget
```

**Force delete the blocking pods:**

```bash
# Common blocking pods (adjust names based on your cluster)
kubectl delete pod -n knative-serving -l app=activator --force --grace-period=0
kubectl delete pod -n knative-serving -l app=webhook --force --grace-period=0
kubectl delete pod -n knative-serving -l app=3scale-kourier-gateway --force --grace-period=0
kubectl delete pod -n kube-system -l k8s-app=calico-typha --force --grace-period=0
```

> **Warning**: Force deleting pods may cause brief service interruption. The pods will be rescheduled on other nodes.

---

## Step 5: Reboot the GPU Node

SSH into the node and reboot:

```bash
ssh <node-name>
sudo reboot
```

Or use IPMI/iDRAC if available.

**Wait for node to come back online** (2-5 minutes):

```bash
kubectl get nodes -w
```

### Restart MIG Manager After Reboot

After node reboot, the MIG manager pod may be stale (showing `Unknown` status). Delete it to trigger a fresh pod:

```bash
# Check MIG manager status
kubectl get pods -n gpu-operator | grep mig

# If status is Unknown, delete the stale pod
kubectl delete pod -n gpu-operator -l app=nvidia-mig-manager --force --grace-period=0

# Wait for new pod
kubectl get pods -n gpu-operator -l app=nvidia-mig-manager -w
```

---

## Step 6: Verify MIG is Disabled

```bash
kubectl get node <node-name> -o=jsonpath='{.metadata.labels}' | jq . | grep mig
```

Should show:
```json
"nvidia.com/mig.config": "all-disabled",
"nvidia.com/mig.config.state": "success"
```

And NO `mig-*g.*gb` entries.

### Verify via nvidia-smi

```bash
kubectl exec -n gpu-operator -it $(kubectl get pods -n gpu-operator -l app=nvidia-device-plugin -o jsonpath='{.items[0].metadata.name}') -- nvidia-smi -L
```

Should show GPUs without MIG slices:
```
GPU 0: NVIDIA A100 80GB PCIe (UUID: GPU-xxx)
GPU 1: NVIDIA A100 80GB PCIe (UUID: GPU-xxx)
GPU 2: NVIDIA A100 80GB PCIe (UUID: GPU-xxx)
```

---

## Step 7: Uncordon the Node

If you drained the node in Step 4:

```bash
kubectl uncordon <node-name>
```

For example:
```bash
kubectl uncordon node001
```

---

## Step 8: (Optional) Revert ClusterPolicy

If you don't plan to use MIG again, revert to single strategy:

```bash
kubectl patch clusterpolicies.nvidia.com/cluster-policy \
  --type='json' \
  -p='[{"op":"replace", "path":"/spec/mig/strategy", "value":"single"}]'
```

---

## Step 9: Deploy Standard Workloads

Deploy NIMs without MIG:

```bash
kubectl apply -f k8s/infra/asr-nim.yaml
kubectl apply -f k8s/infra/tts-nim.yaml
kubectl apply -f k8s/infra/nim-llm.yaml
```

Or use the deployment script:
```bash
./scripts/deploy_standard.sh
```

---

# Troubleshooting

## MIG config state shows "failed"

**Cause**: GPUs are in use by another process.

**Solution**:
1. Check MIG manager logs:
   ```bash
   kubectl logs -n gpu-operator -l app=nvidia-mig-manager --tail=100
   ```

2. Look for "In use by another client" error

3. Delete GPU operator pods to release GPU handles:
   ```bash
   kubectl delete pod -n gpu-operator -l app=nvidia-dcgm-exporter
   kubectl delete pod -n gpu-operator -l app=nvidia-device-plugin
   kubectl delete pod -n gpu-operator -l app=gpu-feature-discovery
   ```

4. Restart MIG manager:
   ```bash
   kubectl delete pod -n gpu-operator -l app=nvidia-mig-manager
   ```

5. If still failing, drain and reboot the node (Steps 4-5 in rollback)

---

## MIG resources not visible in Kubernetes

**Cause**: GPU device plugin hasn't detected MIG instances.

**Solution**:
```bash
# Restart GPU device plugin
kubectl delete pod -n gpu-operator -l app=nvidia-device-plugin-daemonset

# Wait 1-2 minutes, then check
kubectl get node <node-name> -o jsonpath='{.status.allocatable}' | jq | grep mig
```

---

## Pods stuck in Pending (no MIG resources)

**Cause**: MIG configuration not applied or wrong resource request.

**Solution**:
1. Check if MIG instances exist:
   ```bash
   kubectl get node <node-name> -o=jsonpath='{.metadata.labels}' | jq . | grep mig
   ```

2. Verify pod resource requests match available MIG profile:
   ```bash
   kubectl describe pod <pod-name> -n voice-workflow
   ```

---

## "Unable to determine MIG mode" error

**Cause**: GPU driver issue.

**Solution**:
```bash
# On the GPU node
ssh <node-name>
sudo systemctl restart nvidia-persistenced
```

---

## Drain stuck due to PodDisruptionBudgets

**Cause**: Pods with PDBs (Knative, Calico, etc.) cannot be evicted gracefully.

**Solution**:
```bash
# Identify blocking pods
kubectl get pdb --all-namespaces

# Force delete blocking pods (they will reschedule on other nodes)
kubectl delete pod -n <namespace> <pod-name> --force --grace-period=0
```

Common blocking pods:
- `knative-serving`: activator, webhook, 3scale-kourier-gateway
- `kube-system`: calico-typha

---

## MIG manager pod stuck in Unknown after reboot

**Cause**: Stale pod reference after node reboot.

**Solution**:
```bash
kubectl delete pod -n gpu-operator -l app=nvidia-mig-manager --force --grace-period=0
```

---

# References

- [NVIDIA MIG User Guide](https://docs.nvidia.com/datacenter/tesla/mig-user-guide/)
- [NVIDIA GPU Operator - MIG Support](https://docs.nvidia.com/datacenter/cloud-native/gpu-operator/latest/gpu-sharing.html)
- [NVIDIA RAG Blueprint - MIG Deployment](https://github.com/NVIDIA-AI-Blueprints/rag/blob/develop/docs/mig-deployment.md)
- [A100 MIG Profiles](https://docs.nvidia.com/datacenter/tesla/mig-user-guide/#supported-profiles)
