#!/usr/bin/env bash
set -euo pipefail

NAMESPACE="${NAMESPACE:-observability}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

require_cmd() {
  local cmd="$1"
  if ! command -v "${cmd}" >/dev/null 2>&1; then
    echo "missing required command: ${cmd}" >&2
    exit 1
  fi
}

require_cmd helm
require_cmd kubectl
require_cmd sudo

echo "Using repo root: ${REPO_ROOT}"

helm repo add prometheus-community https://prometheus-community.github.io/helm-charts >/dev/null 2>&1 || true
helm repo add grafana https://grafana.github.io/helm-charts >/dev/null 2>&1 || true
helm repo add open-telemetry https://open-telemetry.github.io/opentelemetry-helm-charts >/dev/null 2>&1 || true
helm repo update

kubectl create namespace "${NAMESPACE}" --dry-run=client -o yaml | kubectl apply -f -

helm upgrade --install loki grafana/loki \
  -n "${NAMESPACE}" \
  --values "${REPO_ROOT}/observability/loki-values.yaml" \
  --wait --timeout 5m

helm upgrade --install tempo grafana/tempo \
  -n "${NAMESPACE}" \
  --values "${REPO_ROOT}/observability/tempo-values.yaml" \
  --wait --timeout 5m

helm upgrade --install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
  -n "${NAMESPACE}" \
  --values "${REPO_ROOT}/observability/kube-prometheus-stack-values.yaml" \
  --wait --timeout 10m

helm upgrade --install otel-gateway open-telemetry/opentelemetry-collector \
  --version 0.150.1 \
  -n "${NAMESPACE}" \
  --values "${REPO_ROOT}/observability/otel-collector-gateway-values.yaml" \
  --wait --timeout 5m

# Grafana's dashboard sidecar loads any ConfigMap labelled grafana_dashboard=1.
# Entries are <file in observability/dashboards>:<ConfigMap name>.
# Server-side apply: node-exporter-full.json (470 KB) is too big for the
# 256 KiB last-applied annotation a client-side apply writes.
for dash in \
  kubernetes-multi-cluster:grafana-dashboard-k8s-multi-cluster \
  hosts:grafana-dashboard-hosts \
  node-journals:grafana-dashboard-node-journals \
  nvidia-dcgm:dcgm-exporter-dashboard \
  node-exporter-full:grafana-dashboard-node-exporter-full; do
  kubectl -n "${NAMESPACE}" create configmap "${dash#*:}" \
    --from-file="${REPO_ROOT}/observability/dashboards/${dash%%:*}.json" \
    --dry-run=client -o yaml |
    kubectl label --local -f - grafana_dashboard=1 -o yaml |
    kubectl apply --server-side --force-conflicts -f -
done

# Slack route for host alerts. Needs the alertmanager-slack Secret, which
# goodman_reunion's observability-178 Argo CD app deploys.
kubectl apply -f "${REPO_ROOT}/observability/alertmanager/host-slack.yaml"
kubectl apply -f "${REPO_ROOT}/observability/alertmanager/java-patch-slack.yaml"
kubectl apply -f "${REPO_ROOT}/observability/alertmanager/chkrootkit-slack.yaml"

sudo install -m 0755 "${REPO_ROOT}/observability/otel-forward.py" /usr/local/bin/otel-forward.py
sudo install -m 0644 "${REPO_ROOT}/observability/otel-forward.service" /etc/systemd/system/otel-forward.service
sudo systemctl daemon-reload
sudo systemctl enable --now otel-forward

kubectl -n "${NAMESPACE}" get pods
sudo systemctl is-enabled otel-forward
sudo systemctl is-active otel-forward
