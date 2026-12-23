# homelab-observability

![Stack Status](https://img.shields.io/badge/stack-operational-brightgreen)
![Metrics](https://img.shields.io/badge/metrics-flowing-brightgreen)
![Logs](https://img.shields.io/badge/logs-flowing-brightgreen)
![Traces](https://img.shields.io/badge/traces-ready-blue)
![Clusters](https://img.shields.io/badge/clusters-3-blue)
![Grafana](https://img.shields.io/badge/grafana-10.x-orange)
![OTel](https://img.shields.io/badge/opentelemetry-0.149.0-blue)
![License](https://img.shields.io/badge/license-MIT-lightgrey)

Central observability platform for all homelab Kubernetes clusters. Metrics, logs, and traces from multiple clusters now flow into a single Grafana instance on `192.168.1.176`, with `192.168.1.230`, `192.168.1.177`, and `192.168.1.176` acting as sources.

---

## Architecture

```mermaid
flowchart TD
    subgraph jan2026["jan2026 — 192.168.1.230"]
        A1[OTel Agent DaemonSet
collects: metrics · logs · traces
stamps: k8s.cluster.name=jan2026]
    end

    subgraph zephyrus["zephyrus — 192.168.1.176"]
        A2[OTel Agent DaemonSet
collects: metrics · logs · traces
stamps: k8s.cluster.name=zephyrus]

        GW[OTel Gateway
receives OTLP gRPC :4317
fans out by signal type]
        PROM[Prometheus
metrics storage]
        LOKI[Loki
log storage]
        TEMPO[Tempo
trace storage]
        GRAF[Grafana :30300
unified UI]
    end

    subgraph inspiron["inspiron-k3s — 192.168.1.177"]
        A3[OTel Agent DaemonSet
collects: metrics · logs · traces
stamps: k8s.cluster.name=inspiron-k3s]
    end

    A1 -- OTLP gRPC --> NAT["192.168.1.176:4317
systemd TCP proxy → NodePort 30317"]
    A2 -- OTLP gRPC --> NAT
    A3 -- OTLP gRPC --> NAT
    NAT --> GW
    GW -- remote-write --> PROM
    GW -- OTLP HTTP /otlp --> LOKI
    GW -- OTLP HTTP :4318 --> TEMPO
    PROM --> GRAF
    LOKI --> GRAF
    TEMPO --> GRAF
```

### Hub: 192.168.1.176 (ron-goodman) — reunion Kind cluster

| Component | Chart | Namespace | Status |
|---|---|---|---|
| OTel Collector (gateway) | open-telemetry/opentelemetry-collector | observability | Target state: running on `192.168.1.176` |
| Prometheus + Grafana | prometheus-community/kube-prometheus-stack | observability | Target state: running on `192.168.1.176` |
| Loki | grafana/loki | observability | Target state: running on `192.168.1.176` |
| Tempo | grafana/tempo | observability | Target state: running on `192.168.1.176` |

### Source Clusters

| Cluster | Host | Login | OTel Agent | ArgoCD |
|---|---|---|---|---|
| jan2026 | 192.168.1.230 | rongoodman | Enabled and exporting to `192.168.1.176` | https://goodmanreunion.duckdns.org/argocd |
| inspiron-k3s | 192.168.1.177 (Dell Inspiron 3668, k3s) | rawhideron | Enabled and exporting to `192.168.1.176` | — |
| zephyrus | 192.168.1.176 | ron-goodman | Enabled and exporting to `192.168.1.176` | — |
| zephyrus-k3s | 192.168.1.176 (k3s, same host) | ron-goodman | Enabled and exporting to `192.168.1.176` | — |

---

## Accessing the UIs

### Grafana — primary UI for all signals

| URL | Credentials |
|---|---|
| http://192.168.1.176:30300 | admin / *(retrieve with `kubectl get secret -n observability grafana-admin-credentials -o jsonpath='{.data.admin-password}' \| base64 -d`)* |

Grafana has Prometheus, Loki, and Tempo pre-wired as datasources. This is the main
interface for querying metrics, browsing logs, and viewing traces. Loki and Tempo
have no standalone UI — use Grafana for everything.

**Changing the admin password:**

```bash
observability/change-grafana-password.sh <new-password>
```

This updates the `grafana-admin-credentials` secret in-cluster and restarts Grafana to pick it up.

**Recommended dashboards** (import via Dashboards → New → Import):

| ID | Name | Datasource | Description |
|---|---|---|---|
| 315 | Kubernetes cluster overview | Prometheus | Pod counts, deployments, namespaces, and resource usage across the cluster |
| 1860 | Node Exporter Full | Prometheus | Already provisioned (see [Host metrics: node_exporter](#host-metrics-node_exporter)); pick job `host-node-exporter` for the physical hosts |
| 15141 | Loki Kubernetes Logs | Loki | Browse and search container logs by namespace, pod, and stream |


### Prometheus (always accessible)

Open: http://192.168.1.176:9090

Forwarded by the `otel-forward` systemd proxy (NodePort 30900 → host port 9090).

**Example queries** (one at a time in the Query box):

```promql
# CPU usage % across all nodes
100 - (avg by(instance) (rate(node_cpu_seconds_total{mode="idle"}[5m])) * 100)

# Memory usage %
(1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes) * 100

# Disk usage %
(1 - node_filesystem_avail_bytes{mountpoint="/"} / node_filesystem_size_bytes{mountpoint="/"}) * 100

# Kubernetes metrics from source clusters (OTel-forwarded)
k8s_node_cpu_usage_nanocores{k8s_cluster_name="jan2026"}
k8s_node_cpu_usage_nanocores{k8s_cluster_name="inspiron-k3s"}
k8s_node_cpu_usage_nanocores{k8s_cluster_name="zephyrus"}

# See all cluster names with data
count by(k8s_cluster_name) (k8s_node_cpu_usage_nanocores)
```

### Alertmanager (always accessible)

Open: http://192.168.1.176:9093

Forwarded by the `otel-forward` systemd proxy (NodePort 30903 → host port 9093).

### Loki (API only)

```bash
kubectl port-forward svc/loki -n observability 3100:3100 --address 0.0.0.0
```

Open: http://192.168.1.176:3100

---

## Grafana Setup

### Recommended dashboards

Import via **Dashboards → New → Import → enter ID → Load**

| ID | Description |
|---|---|
| 315 | Kubernetes cluster overview |
| 1860 | Node Exporter Full (host metrics). Already provisioned; pick job `host-node-exporter` |
| 15141 | Kubernetes pods / Loki log viewer |

### Cluster filter variable

**Kubernetes / Multi-cluster (OTel)** (`/d/k8s-multi-cluster`) is provisioned
from `observability/dashboards/kubernetes-multi-cluster.json` by
`rebuild-hub.sh` (a ConfigMap labelled `grafana_dashboard=1`). It has Cluster →
Node / Namespace → Pod dropdowns and only uses kubeletstats metrics, which
every source cluster ships. To apply a change to the JSON without a full
rebuild, run the `create configmap … | kubectl apply` step from `rebuild-hub.sh`.

The built-in kube-prometheus-stack and imported dashboards (315, 1860) can't
switch clusters: they use Prometheus-native metrics (`kube_*`,
`container_*_seconds_total`, `node_*`) that only the hub's own scrapes produce,
and their hidden `cluster` variable reads a `cluster` label nothing sets.

**Hosts (OTel)** (`/d/homelab-hosts`, from `observability/dashboards/hosts.json`)
is the per-machine view: CPU, load, memory, filesystems, disks, NICs and TCP
connections for every host running the standalone host agent (currently pop-os
and the Zephyrus hub; the Dell's is installed but disabled, see inspiron-k3s). Every kind/k3s cluster runs on one of those machines.
The in-cluster agents' `system_*` metrics are left out: they report
host-wide CPU/memory once per node and only the agent pod's own network,
and their filesystem numbers are the kind node container's, not the host's.

**Node Journals** (`/d/node-journals`, from `observability/dashboards/node-journals.json`)
shows systemd journals from Loki. The top section covers the kind cluster nodes
(zephyrus, jan2026), with Cluster and Service dropdowns plus Node, Severity and
Search filters: line, error and warning counts, lines per node, errors per node
and service, and the log lines themselves. Severity matches the text of each
line (klog `E`/`W`/`F` prefixes, logrus `level=`), not journald's priority,
because kubelet and containerd log everything at `info`. Node is a text box
(regex) because the node name isn't a Loki index label. The collapsed **Host
journals** row shows the physical hosts' journals from the host agent, filtered
with Host and Unit (for example `k3s.service`).

**Node Exporter Full** (`/d/rYdddlPWk`, from
`observability/dashboards/node-exporter-full.json`, grafana.com 1860) shows the
same machines from node_exporter. Set **Job** to `host-node-exporter` for the
physical hosts; the `node-exporter` job is the in-cluster DaemonSet, which only
sees the hub's kind node containers. Dashboards that mix OTel `system_*` and
node_exporter `node_*` series count each host twice, so filter on one of them.

**NVIDIA DCGM Exporter Dashboard** (`/d/Oxed_c6Wz`, from
`observability/dashboards/nvidia-dcgm.json`, ConfigMap `dcgm-exporter-dashboard`)
shows the Zephyrus RTX 3070 from dcgm-exporter: temperature, power, SM clock,
utilisation, framebuffer memory and tensor-core activity. It is grafana.com
12239 with every `${DS_PROMETHEUS}` replaced by the `prometheus` datasource uid:
that placeholder is only resolved by the UI import, never by the sidecar.

To add the same selector to another dashboard:

| Field | Value |
|---|---|
| Name | `cluster` |
| Type | Query |
| Data source | Prometheus |
| Query | `label_values(k8s_node_cpu_usage, k8s_cluster_name)` |

Namespace drill-down variable:
```
label_values(k8s_namespace_name{k8s_cluster_name="$cluster"}, k8s_namespace_name)
```

---

## Installation

### Prerequisites

- Kind cluster running on each machine
- `kubectl`, `helm` installed
- Helm repos added (see commands below)

### Hub (192.168.1.176)

```bash
cd /home/ron-goodman/Projects/homelab-observability

helm repo add prometheus-community https://prometheus-community.github.io/helm-charts
helm repo add grafana https://grafana.github.io/helm-charts
helm repo add open-telemetry https://open-telemetry.github.io/opentelemetry-helm-charts
helm repo update

kubectl create namespace observability

helm upgrade --install loki grafana/loki \
  -n observability --values observability/loki-values.yaml --wait --timeout 5m

helm upgrade --install tempo grafana/tempo \
  -n observability --values observability/tempo-values.yaml --wait --timeout 5m

helm upgrade --install kube-prometheus-stack prometheus-community/kube-prometheus-stack \
  -n observability --values observability/kube-prometheus-stack-values.yaml --wait --timeout 10m

helm upgrade --install otel-gateway open-telemetry/opentelemetry-collector \
  --version 0.150.1 \
  -n observability --values observability/otel-collector-gateway-values.yaml --wait --timeout 3m
```

Then install the host-side `otel-forward` service so `192.168.1.176:4317`, `:30300`, `:9090`, and `:9093` are forwarded into the Kind cluster across reboots:

```bash
sudo install -m 0755 observability/otel-forward.py /usr/local/bin/otel-forward.py
sudo install -m 0644 observability/otel-forward.service /etc/systemd/system/otel-forward.service
sudo systemctl daemon-reload
sudo systemctl enable --now otel-forward
```

### Source cluster: jan2026 (192.168.1.230)

```bash
helm repo add open-telemetry https://open-telemetry.github.io/opentelemetry-helm-charts
helm repo update
kubectl create namespace otel-agent --dry-run=client -o yaml | kubectl apply -f -
helm upgrade --install otel-agent open-telemetry/opentelemetry-collector \
  --version 0.150.1 \
  -n otel-agent \
  --values observability/otel-collector-agent-values.yaml \
  --values observability/otel-collector-agent-kind-journald-values.yaml \
  --set "extraEnvs[0].value=jan2026" --wait --timeout 3m
```

### Source cluster: zephyrus (192.168.1.176)

```bash
helm repo add open-telemetry https://open-telemetry.github.io/opentelemetry-helm-charts
helm repo update
kubectl create namespace otel-agent --dry-run=client -o yaml | kubectl apply -f -
helm upgrade --install otel-agent open-telemetry/opentelemetry-collector \
  --version 0.150.1 \
  -n otel-agent \
  --values observability/otel-collector-agent-values.yaml \
  --values observability/otel-collector-agent-kind-journald-values.yaml \
  --set "extraEnvs[0].value=zephyrus" --wait --timeout 3m
```

### Kind node journals (journald)

Kind nodes are Docker containers with their own systemd and journald, writing to
the volatile `/run/log/journal` inside each node container. The host agent can't
see those journals, so the kind agents read them too, using
`otel-collector-agent-kind-journald-values.yaml`. The journald receiver chroots
into the node's root (a read-only `/` hostPath at `/hostfs`) and runs the node's
own `journalctl`, because the collector image has none. This means the agent runs
as root and tolerates the control-plane taint. The read cursor is kept in
`/var/lib/otel-agent` on each node, so a restarted agent resumes where it left off.

The live copies are goodman_reunion's ArgoCD apps (`k8s/otel-agent-178-app.yaml`
for zephyrus, `k8s/otel-agent-app.yaml` for jan2026). The k3s clusters don't use
this overlay: their node is the physical host, whose journal the host agent ships.

Query in Grafana → Explore → Loki:

```logql
{service_namespace="node-journal"}                                    # every kind node, every cluster
{service_namespace="node-journal", k8s_cluster_name="zephyrus", service_name="kubelet"}
{service_namespace="node-journal"} | k8s_node_name="reunion-worker" |= "error"
```

`service_name` is the process (`kubelet`, `containerd`, `systemd`, ...). The node
name (`k8s_node_name`, `host_name`) and every journald field (`journald_SYSTEMD_UNIT`, ...)
are structured metadata. Host journals from the host agent have `host_name` but no
`service_namespace`.

### Source cluster: inspiron-k3s (192.168.1.177)

Dell Inspiron 3668 (hostname `rawhideron-Inspiron-3668`, login `rawhideron`), single-node k3s hosting the Rancher server (`rancher.goodmanreunion.duckdns.org`) and SonarQube. Until 2026-10-19 its agent used the cluster name `rawhideron` (the machine's login, from when it was the hub at 192.168.1.153) and had been crash-looping since it was installed.

```bash
# k3s's kubeconfig is root-only, so run helm with sudo and give it the chart repo URL
sudo helm --kubeconfig /etc/rancher/k3s/k3s.yaml upgrade --install otel-agent opentelemetry-collector \
  --repo https://open-telemetry.github.io/opentelemetry-helm-charts --version 0.150.1 \
  --create-namespace -n otel-agent \
  --values observability/otel-collector-agent-values.yaml \
  --set "extraEnvs[0].value=inspiron-k3s" --wait --timeout 3m

# Host metrics for the Hosts dashboard. Metrics only: shipping the 3.2 GB journal
# from its spinning disk drove this 8 GB machine into swap on 2026-10-19.
# Installed but currently disabled; enable with: sudo systemctl enable --now otel-collector
METRICS_ONLY=1 bash observability/host-agent/install.sh
```

### Source cluster: zephyrus-k3s (k3s on 192.168.1.176)

k3s runs directly on the hub host, where `otel-forward` already owns
`0.0.0.0:4317`. `otel-collector-agent-k3s-values.yaml` drops every hostPort (a
k3s hostPort 4317 would DNAT the other clusters' exports away from the hub),
mounts only `/var/log/pods` (containerd) and sets the cluster name.

```bash
K=/etc/rancher/k3s/k3s.yaml
kubectl --kubeconfig $K create namespace otel-agent --dry-run=client -o yaml | kubectl --kubeconfig $K apply -f -
helm upgrade --install otel-agent open-telemetry/opentelemetry-collector \
  --kubeconfig $K --version 0.150.1 -n otel-agent \
  --values observability/otel-collector-agent-values.yaml \
  --values observability/otel-collector-agent-k3s-values.yaml --wait --timeout 3m
```

k3s's kubelet reports no node-level network stats, so the multi-cluster
dashboard's Node network panel shows the sum of pod traffic for it.

### Adding a bare-metal or VM host

Use this for any machine that is not running a Kubernetes cluster — it installs a
standalone `otelcol-contrib` agent that collects host metrics and journald logs and
ships them to the hub gateway at `192.168.1.176:4317`. Hosts that do run kind or
k3s clusters should get it too (pop-os and the Zephyrus hub have it): the
in-cluster agents can't see the machine's real disks and NICs, and the Hosts
dashboard lists only machines running this agent. On a host with a slow disk or
little free RAM, install it with `METRICS_ONLY=1` to skip journald shipping.

**1. Copy the host-agent files to the target machine:**

```bash
scp -r observability/host-agent <user>@<host-ip>:/tmp/host-agent
```

**2. Run the installer on the target machine:**

```bash
ssh <user>@<host-ip> "bash /tmp/host-agent/install.sh"
```

The installer will:
- Download `otelcol-contrib` 0.149.0 to `/usr/local/bin/`
- Install the config to `/etc/otelcol-contrib/config.yaml`
- Install and enable the `otel-collector` systemd service

**3. Verify it is running:**

```bash
ssh <user>@<host-ip> "systemctl is-active otel-collector"
```

**4. Confirm metrics are reaching Prometheus** (run on 192.168.1.176):

```bash
kubectl exec -n observability prometheus-kube-prometheus-stack-prometheus-0 -c prometheus -- \
  promtool query instant http://localhost:9090 \
  'system_cpu_time_seconds_total{host_name="<hostname>"}'
```

**Collected signals:**

| Signal | Receiver | Detail |
|---|---|---|
| Metrics | `hostmetrics` | CPU, memory, disk, filesystem, network, load — 30 s interval |
| Logs | `journald` | All units, priority info and above |

Metrics land in Prometheus tagged with `host_name` and `host_ip`, both
auto-detected from the OS at runtime via the `resourcedetection` processor.
No edits to the config are needed before deploying to a new host.

### Host metrics: node_exporter

Each physical host also runs Prometheus `node_exporter` 1.12.1 as a systemd
service (`node_exporter`, as the non-root `node_exporter` user, port 9100),
outside any kind/k3s cluster. It is the host-level truth for alerting and the
Node Exporter Full dashboard. The binary is about 20 MB of RAM, and the
default collectors include cpu, meminfo, loadavg, diskstats, netdev and
filesystem. Docker, kind, containerd and k3s mounts and overlay/squashfs
filesystems are left out (see `node_exporter.service`).

| Host | IP | `host_name` label |
|---|---|---|
| Zephyrus hub | 192.168.1.176 (also .178) | `ron-goodman-ROG-Zephyrus-G15-GA503QR-GA503QR` |
| Dell Inspiron | 192.168.1.177 | `rawhideron-Inspiron-3668` |
| pop-os | 192.168.1.230 | `pop-os` |

**Install or upgrade** (re-running replaces an existing install):

```bash
scp -r observability/node-exporter <user>@<host-ip>:/tmp/node-exporter
ssh <user>@<host-ip> "bash /tmp/node-exporter/install.sh && rm -rf /tmp/node-exporter"
```

**Scraping:** Prometheus scrapes the job `host-node-exporter` from
`prometheus.prometheusSpec.additionalScrapeConfigs` in
`kube-prometheus-stack-values.yaml`. Each target sets `host_name` to the
same value the OTel host agent uses. To add a host, add a target there and
re-run the kube-prometheus-stack `helm upgrade`.

**Alerts** (`additionalPrometheusRulesMap.host-node-exporter`):

| Alert | Fires when |
|---|---|
| `HostDown` | target not answering for 5 m (critical) |
| `HostHighCpu` | CPU busy > 90 % for 15 m |
| `HostLowMemory` | MemAvailable < 10 % for 10 m |
| `HostDiskUsageHigh` | any real filesystem > 85 % used for 10 m (vfat excluded) |
| `HostDiskUsageCritical` | any non-tmpfs filesystem > 90 % used for 10 m (includes `/boot/efi`, `/recovery`). **Posted to Slack** |

**Slack:** `observability/alertmanager/host-slack.yaml` (an `AlertmanagerConfig`,
applied by `rebuild-hub.sh`) sends `HostDiskUsageCritical` to the Slack channel
that the Trivy CVE alerts use. It posts when a disk goes over 90%, again
daily while it stays over, and once more when it drops back under. The webhook is the
`alertmanager-slack` Secret (key `webhook-url`), which goodman_reunion seals and
deploys (`k8s-observability-178/alertmanager-slack-sealed.yaml`). The other
`Host*` alerts show only in Alertmanager (http://192.168.1.176:9093). To send
one to Slack, add its name to the route's `alertname` matcher (`matchType: "=~"`)
and give the rule the label `namespace: observability`.

**Java patch check (230):** `observability/java-patch-check/` installs a daily
systemd timer (`install.sh`) that checks the Java 230 actually runs: the Ubuntu
`openjdk-*` packages in `/etc/java-patch-check.env` against apt's candidate, and
every JVM running in a pod on 230 against the latest Temurin GA build of its
feature release. Pod JVMs are found through `/proc` (`kubepods` cgroup, the JDK's
`release` file), so no `kubectl exec` is needed and Red Hat JDKs such as
Keycloak's are compared by their upstream version. Each workload is labelled
`namespace/name`. It writes `java_patch_*` metrics to node_exporter's textfile
directory. `JavaPatchAvailable` fires per package or workload that is behind and
clears once the patched package or image is running; `JavaPatchCheckFailing`
fires when a lookup fails or the check hasn't run in 2 days.
`observability/alertmanager/java-patch-slack.yaml` posts both to the same Slack
channel. Run it now with `sudo systemctl start java-patch-check` and read
`/var/lib/node_exporter/textfile/java_patch.prom`.

**Rootkit scan (230 and 178):** `chkrootkit.timer` scans each host daily and compares the
result with the reviewed `/var/log/chkrootkit/log.expected`.
`observability/chkrootkit-check/` adds a drop-in (`install.sh`) that checks each
result right after the scan and writes `chkrootkit_*` metrics to node_exporter's
textfile directory. It drops only differences it can verify: the BPFDoor warning
when the process is the host's own unmodified `chronyd`, files that belong to a
package and match its checksums (new kernels), interfaces that are not
promiscuous, and "infected ports" that are only part of an IPv6 address. 178's
baseline lists `basename`, `date`, `dirname`, `echo` and `env` as INFECTED:
Ubuntu 26.04's Rust coreutils contain the word "bash", which chkrootkit looks
for. They were compared with Ubuntu's package on 2026-12-23 and are checked
against it on every scan. `ChkrootkitUrgent` fires for infected binaries, hidden processes,
promiscuous interfaces, known rootkits and BPFDoor on any other process;
`ChkrootkitReview` for any other difference; `ChkrootkitCheckFailing` when a scan
did not finish or none ran for 2 days. The rules and Slack route are in
`observability/alertmanager/chkrootkit-slack.yaml` and post to the same Slack
channel. Scan now with `sudo systemctl start chkrootkit` (about 90 seconds).

**Firewall:** UFW is inactive on every host, so 9100 is reachable from the
LAN; it serves read-only metrics. Scrapes come from the hub (the kind pods
are NATed to the Zephyrus's address). When UFW is rolled out, allow only the hub:

```bash
sudo ufw allow from 192.168.1.176 to any port 9100 proto tcp
sudo ufw allow from 192.168.1.178 to any port 9100 proto tcp
```

**Check:** Grafana's filesystem usage per host should match `df -h`:

```promql
(node_filesystem_size_bytes{job="host-node-exporter",mountpoint="/"}
  - node_filesystem_free_bytes{job="host-node-exporter",mountpoint="/"}) / 2^30
```

---

## Repository Structure

```
homelab-observability/
├── observability/
│   ├── otel-collector-gateway-values.yaml   # Hub OTel gateway (deployment)
│   ├── otel-collector-agent-values.yaml     # Source cluster agents (DaemonSet)
│   ├── otel-collector-agent-kind-journald-values.yaml  # Kind overlay: node journald
│   ├── dashboards/                          # Grafana dashboards (ConfigMaps from rebuild-hub.sh)
│   ├── otel-forward.py                      # Host-side TCP proxy for Kind NodePorts
│   ├── otel-forward.service                 # systemd unit for the host-side proxy
│   ├── change-grafana-password.sh           # Rotate the Grafana admin password
│   ├── kube-prometheus-stack-values.yaml    # Prometheus + Grafana
│   ├── loki-values.yaml                     # Log storage
│   ├── tempo-values.yaml                    # Trace storage
│   ├── host-agent/                          # Standalone agent for bare-metal/VM hosts
│   │   ├── otel-collector-config.yaml       # Collector config (hostmetrics + journald)
│   │   ├── otel-collector.service           # systemd unit
│   │   └── install.sh                       # Installer script
│   ├── alertmanager/host-slack.yaml         # Slack route for HostDiskUsageCritical
│   ├── alertmanager/java-patch-slack.yaml   # Slack route for JavaPatchAvailable/CheckFailing
│   ├── alertmanager/chkrootkit-slack.yaml   # Rules and Slack route for the rootkit scan
│   ├── chkrootkit-check/                    # daily rootkit scan on 230 and 178, as metrics
│   ├── java-patch-check/                    # daily check that 230's Java is patched (timer + textfile)
│   └── node-exporter/                       # Prometheus node_exporter on each physical host
│       ├── node_exporter.service            # systemd unit (non-root, mount excludes)
│       └── install.sh                       # Installer script
└── docs/
    ├── observability-plan.md                # Original design plan
    ├── access-guide.md                      # UI access reference
    └── rebuild-guide.md                     # Recreate the hub and agents
```

---

## Signals

| Signal | Collector | Storage | Status |
|---|---|---|---|
| Metrics | kubeletstats + hostmetrics receivers | Prometheus | ✅ Flowing — `k8s_cluster_name` label set |
| Logs | filelog receiver (container logs) | Loki | ✅ Flowing — all namespaces |
| Logs | journald receiver (kind node journals) | Loki | ✅ `service_namespace="node-journal"` |
| Traces | OTLP receiver | Tempo | 🔵 Ready — requires app instrumentation |

> Traces will populate once application services (e.g. `attendees-api`) are instrumented with the OpenTelemetry SDK to emit OTLP spans.

---

## Networking Notes

Kind nodes run as Docker containers on an internal bridge (172.18.x.x), not directly
reachable from other LAN machines. The hub exposes the OTel gateway via:

1. **NodePort 30317** on Kind node container `reunion-worker2` (resolved dynamically at service start)
2. **Host TCP proxy** on `192.168.1.176` forwards `:4317`, `:30300`, `:9090`, and `:9093` to the active Kind node IP
3. **systemd service** `otel-forward` keeps the forwarding in place across reboots
