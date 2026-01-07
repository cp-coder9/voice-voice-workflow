# Versioning

How versions are managed across the voice-voice-workflow project.

## Single Source of Truth

**`services/voice-gateway/pyproject.toml`** is the authoritative source for the application version.

```toml
[project]
name = "voice-gateway"
version = "1.4.0"  # ← Source of truth
```

The version is read at runtime via `importlib.metadata`, with environment variable fallback:

```python
# In main.py
from importlib.metadata import version as get_version, PackageNotFoundError

def get_app_version() -> str:
    try:
        return get_version("voice-gateway")  # Reads pyproject.toml
    except PackageNotFoundError:
        return os.getenv("APP_VERSION", "dev")  # Fallback
```

---

## Version Locations

| Location | Purpose | Update Method |
|----------|---------|---------------|
| `services/voice-gateway/pyproject.toml` | **Source of truth** | Manual |
| `services/voice-gateway/src/main.py` | Runtime (Prometheus metrics) | ← Auto-reads from pyproject.toml |
| `helm/voice-workflow/Chart.yaml` | Helm chart version | Manual (match pyproject.toml) |
| `helm/voice-workflow/values.yaml` | Docker image tag | Manual |
| `CHANGELOG.md` | Release history | Manual |
| `README.md` | Version badge (optional) | Manual |
| `docs/STATUS.md` | Current status display | Manual |
| `docs/ROADMAP.md` | Current version header | Manual |

---

## Release Checklist

When releasing a new version (e.g., `1.4.0`):

### 1. Update version in source of truth

```bash
# Edit pyproject.toml
sed -i 's/version = ".*"/version = "1.4.0"/' services/voice-gateway/pyproject.toml
```

### 2. Update Helm chart

```bash
# Edit Chart.yaml
sed -i 's/^version: .*/version: 1.4.0/' helm/voice-workflow/Chart.yaml
sed -i 's/^appVersion: .*/appVersion: "1.4.0"/' helm/voice-workflow/Chart.yaml

# Edit values.yaml image tag
sed -i 's/:v[0-9.]*/:v1.4.0/' helm/voice-workflow/values.yaml
```

### 3. Update documentation

```bash
# CHANGELOG.md - Add release entry
# README.md - Update badge (optional)
# docs/STATUS.md - Update header
# docs/ROADMAP.md - Update header
```

### 4. Build and push image

```bash
# Extract version from pyproject.toml
VERSION=$(grep '^version' services/voice-gateway/pyproject.toml | cut -d'"' -f2)

# Build with version ARG
cd services/voice-gateway
docker build --build-arg APP_VERSION=$VERSION -t docker.io/sagdesai/voice-gateway:v$VERSION .

# Push
docker push docker.io/sagdesai/voice-gateway:v$VERSION
```

### 5. Deploy

```bash
helm upgrade voice-gateway helm/voice-workflow -n voice-workflow \
  --set gateway.image=docker.io/sagdesai/voice-gateway:v1.4.0
```

### 6. Tag release

```bash
git add -A
git commit -m "Release v1.4.0 - <description>"
git tag -a v1.4.0 -m "v1.4.0 - <description>"
git push origin main --tags
```

---

## Version Verification

After deployment, verify version in Prometheus metrics:

```bash
# Port forward to gateway metrics
kubectl port-forward -n voice-workflow svc/voice-gateway-gateway 8080:8080

# Check version in metrics
curl -s localhost:8080/metrics | grep voice_gateway_info
# voice_gateway_info{version="1.4.0",llm_model="qwen/qwen-2.5-7b-instruct",...} 1
```

---

## Semantic Versioning

We follow [Semantic Versioning](https://semver.org/):

| Change Type | Version Bump | Example |
|-------------|--------------|---------|
| Breaking API changes | Major (X.0.0) | gRPC protocol changes |
| New features (backwards-compatible) | Minor (1.X.0) | Conversation memory |
| Bug fixes | Patch (1.4.X) | Fix session timeout |

---

## Related

- [CHANGELOG.md](../../CHANGELOG.md) - Version history
- [DEPLOYMENT.md](../guides/DEPLOYMENT.md) - Deployment guide
- [CONFIGURATION.md](CONFIGURATION.md) - Environment variables

