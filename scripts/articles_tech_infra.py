# -*- coding: utf-8 -*-
"""
Deep Technical Post-Mortems and Architecture Reports: Infrastructure, Storage, & Networking.
All articles written in English with A4-report depth.
"""

ARTICLES_TECH_INFRA = {
    "cascading-failure-network-time-etcd-storage": {
        "title": "Post-Mortem: A 4-Stage Cascading Cluster Failure",
        "excerpt": "Post-mortem: how an MTU blackhole caused NTP time drift, etcd quorum loss, and Longhorn iSCSI read-only storage failure across Kubernetes worker nodes.",
        "markdown": """## 1. Executive Summary & Incident Timeline

During a scheduled network re-architecture of our bare-metal Kubernetes (k3s) cluster, a subtle Maximum Transmission Unit (MTU) mismatch on the physical uplink interfaces triggered a catastrophic four-stage cascading failure. Over a 90-minute window, what appeared to be isolated packet drops evolved into clock synchronization failure, etcd quorum loss, and mass iSCSI disconnection of Longhorn distributed block volumes, causing stateful databases and web services to crash with read-only filesystem errors.

- **Severity**: SEV-1 (Total cluster stateful workload outage)
- **Time to Detect (TTD)**: 4 minutes
- **Time to Remediate (TTR)**: 86 minutes
- **Root Cause**: An upstream switch port MTU change dropped jumbo UDP packets, causing chrony NTP peers to time out. Cumulative clock skew exceeded 120 seconds, breaking Raft consensus in etcd and triggering unrecoverable iSCSI SCSI session resets on Longhorn storage replicas.

```
[Physical MTU Drop] ──> [NTP UDP Fragmentation] ──> [120s Clock Drift]
                                                           │
[Storage Read-Only] <── [Longhorn iSCSI Reset] <── [Etcd Quorum Loss]
```

---

![Post-Mortem: A 4-Stage Cascading Cluster Failure Architecture Diagram](/_emdash/api/media/file/diag-cascading-failure-network-time-etcd-storage.png)

## 2. Anatomy of the 4-Stage Cascading Failure

### Stage 1: The Silent Packet Drop (MTU Blackhole)
The cluster nodes communicate over 10Gbps physical links connected through a top-of-rack switch. A configuration sync on the physical switch reset port MTUs from 9000 bytes down to 1500 bytes. While standard TCP traffic performed Path MTU Discovery (PMTUD) and negotiated smaller MSS (Maximum Segment Size), stateless UDP packets exceeding 1500 bytes—specifically large NTP sync packets with cryptographic authentication tags and Geneve/VXLAN overlay encapsulation—were silently dropped without ICMP Fragmentation Needed (Type 3, Code 4) notifications.

### Stage 2: Time Drift & Asymmetric Clock Skew
Because chrony was configured with an internal NTP pool that exchanged extended telemetry frames, NTP query-response cycles failed. Within 45 minutes, node clocks diverged by more than 120,000 milliseconds (120 seconds) due to hardware oscillator frequency drift under variable CPU load.
```bash
# chronyc tracking on affected worker node
Reference ID    : 00000000 ()
Stratum         : 0
Ref time (UTC)  : Thu Jan 01 00:00:00 1970
System time     : 124.812391021 seconds slow of NTP time
Last offset     : +0.000000000 seconds
RMS offset      : 0.000000000 seconds
Frequency       : 24.120 ppm slow
Leap status     : Not synchronised
```

### Stage 3: Raft Heartbeat Timeout and Etcd Quorum Loss
Etcd relies on monotonic time for leader election and lease revocation. When clock drift across etcd members exceeded the election timeout (`election-timeout = 1000ms`), node members concluded that their peers had died. Raft election storms erupted:
```log
etcdserver: failed to send out heartbeat on time (exceeded the 100ms timeout for 1420ms)
raft: 8a712f2c8d failed to send message to 4e21a8b9e: connection reset by peer
etcdserver: lost leader 8a712f2c8d, starting new election at term 412
etcdserver: publish error: etcdserver: request timed out
```
The Kubernetes API server lost its backing datastore, entering an unresponsive state and failing admission webhooks.

### Stage 4: Longhorn iSCSI Death Spiral & Read-Only Remounts
Longhorn uses an iSCSI target daemon (`tgt`) to expose block devices to host nodes. When the control plane collapsed and etcd leases expired, the Longhorn instance manager could not renew its heartbeat leases. Concurrently, kernel iSCSI initiators (`iscsid`) detected timeout anomalies across the network.
```log
kernel: [ 4512.890123] connection1:0: ping timeout of 5 secs expired, recv timeout 5, last rx 4507890, last ping 4512890, now 4517890
kernel: [ 4512.890145] connection1:0: detected conn error (1022)
kernel: [ 4517.912340] sd 4:0:0:1: [sdd] aborting command 0x2a
kernel: [ 4522.956789] sd 4:0:0:1: [sdd] tag#12 FAILED Result: hostbyte=DID_TIME_OUT
kernel: [ 4522.956812] EXT4-fs error (device sdd): ext4_lookup: deleted inode referenced: 1310722
kernel: [ 4522.956834] Aborting journal on device sdd-8.
kernel: [ 4522.989012] EXT4-fs (sdd): Remounting filesystem read-only
```
Critical database pods (PostgreSQL, OpenSearch, MinIO) crashed immediately upon attempting filesystem write operations.

---

## 3. Emergency Remediation & Recovery Runbook

### Step 1: Clamp Interface MTU
Immediately force all physical and virtual interfaces down to a safe MTU baseline of 1420 (allowing for Cilium Geneve overlay encapsulation overhead):
```bash
# On all physical hosts
sudo ip link set dev eth0 mtu 1500
sudo ip link set dev cilium_vxlan mtu 1420

# Verify PMTU using ping with Don't Fragment (DF) flag
ping -c 3 -M do -s 1472 192.168.10.1
```

### Step 2: Step-Force Clock Synchronization
Restart and step the system clock immediately across all cluster nodes:
```bash
sudo systemctl stop chrony
sudo chronyd -q 'server pool.ntp.org iburst'
sudo systemctl start chrony
chronyc tracking
```

### Step 3: Recover Etcd Quorum
Once node clocks were synchronized within 2ms, etcd leader elections stabilized automatically. For stubborn nodes with corrupted WAL entries:
```bash
# Verify member health
etcdctl endpoint health --cluster -w table
etcdctl endpoint status --cluster -w table
```

### Step 4: Revive Longhorn Volumes and Repair Filesystems
With etcd operational, Longhorn volume targets had to be cleanly detached, verified via `fsck`, and reattached to application pods:
```bash
# Scale down stateful workloads
kubectl scale deployment/blog-emdash -n blog-stg --replicas=0
kubectl scale statefulset/blog-db-postgresql -n blog-stg --replicas=0

# Execute filesystem consistency check on the underlying host volume
sudo fsck.ext4 -y /dev/longhorn/pvc-49a71b82-9901-4c1d-8b01-fb7890123456

# Scale workloads back up
kubectl scale statefulset/blog-db-postgresql -n blog-stg --replicas=1
kubectl scale deployment/blog-emdash -n blog-stg --replicas=1
```

---

## 4. Permanent Architectural Hardening Measures

1. **Strict MTU Clamping in CNI**: Set `cilium.mtu: 1420` explicitly in the Helm chart values, preventing dynamic MTU calculation errors during uplink state transitions.
2. **Prometheus Clock Drift Alerting**: Deployed Node Exporter with alerts triggering if `node_timex_offset_seconds > 0.05` (50ms skew).
3. **iSCSI Initiator Timeout Tuning**: Tuned `/etc/iscsi/iscsid.conf` to avoid premature SCSI resets:
   ```ini
   node.session.timeo.replacement_timeout = 60
   node.conn[0].timeo.noop_out_interval = 5
   node.conn[0].timeo.noop_out_timeout = 10
   ```
4. **Etcd Tuning for Bare-Metal Workloads**: Increased heartbeat interval to 250ms and election timeout to 1250ms in k3s server configuration flags to tolerate brief network micro-bursts.
"""
    },

    "cilium-tailscale-routing-loop-mtu-investigation": {
        "title": "Debugging Cilium eBPF & Tailscale Routing Loops",
        "excerpt": "Debugging Linux kernel routing loops: how Cilium eBPF host-routing bypassed iptables fwmark on Tailscale WireGuard, ballooning latency to 1,000ms.",
        "markdown": """## 1. Problem Statement & Symptoms

In our hybrid cloud infrastructure, Kubernetes pods require secure outbound access to private cloud resources and exit nodes over a Tailscale WireGuard mesh network. While host-level network traffic to Tailscale IPs (`100.64.0.0/10`) was lightning fast (< 12ms RTT), pods running on the same host experienced catastrophic network degradation:
- Ping round-trip times (RTT) consistently exceeded **1,000ms** to **1,200ms**.
- TCP connections suffered massive SYN retransmissions and dropped after 30 seconds.
- Curl requests to remote endpoints produced sporadic `HTTP 504 Gateway Timeout` or `Recv failure: Connection reset by peer`.

---

![Debugging Cilium eBPF & Tailscale Routing Loops Architecture Diagram](/_emdash/api/media/file/diag-cilium-tailscale-routing-loop-mtu-investigation.png)

## 2. Kernel Packet Tracing with eBPF

To diagnose where packets were disappearing or getting delayed, we deployed low-level tracing tools across the network stack.

```
Pod (eth0) ──> [Cilium eBPF tc egress] ──> [Bypasses iptables fwmark!]
                     ▲                                │
                     │                       [Physical eth0]
                     │                                │
                     └── [Loopback to tailscale0] <───┘
```

### Inspecting Cilium Drops
Running `cilium monitor` on the affected node revealed continuous packet redirects and drop events:
```bash
cilium monitor --type drop -v
# Output:
xx drop (FibLookupFailed) flow 0x9a8f211 to ifindex 0 from cnx 10.42.1.85:41234 -> 100.80.25.10:443, reason: Fib lookup failed
xx drop (HopLimitExceeded) flow 0x9a8f211 to ifindex 4 from cnx 10.42.1.85:41234 -> 100.80.25.10:443, reason: TTL expired in transit
```

Notice the critical indicator: `HopLimitExceeded` (TTL expired in transit). This proved beyond doubt that a packet routing loop was occurring entirely within the Linux kernel network stack of a single physical node!

---

## 3. Unveiling the Root Cause

The routing loop was created by the collision of two advanced networking mechanisms:

1. **Tailscale Policy Routing**:
   Tailscale uses Linux policy routing rules and iptables firewall marks (`fwmark 0x80000`). Outgoing packets destined for the Tailscale CGNAT subnet (`100.64.0.0/10`) must be marked so they hit routing table `52` and enter the `tailscale0` WireGuard tun device.
2. **Cilium eBPF Host Routing (`bpf-routing: true`)**:
   By default, modern Cilium installations use eBPF programs attached to the Traffic Control (`tc`) hooks of the physical interface (`eth0`) and pod veth interfaces. To achieve maximum throughput, Cilium's BPF programs perform direct FIB (Forwarding Information Base) lookups in eBPF and transmit packets directly via `bpf_redirect_neigh()`, **completely bypassing the Linux netfilter/iptables stack**.

Because Cilium bypassed netfilter:
1. Pod egress packets were never marked with `fwmark 0x80000`.
2. The packet reached the physical `eth0` interface instead of `tailscale0`.
3. The host routing table re-evaluated the packet destination, sent it back to `tailscale0`.
4. `tailscale0` encapsulated the packet, but Cilium's ingress BPF hook intercepted it again.
5. The packet looped 64 times until its IPv4 TTL decremented to 0, burning CPU cycles and ballooning latency to over 1,000ms.

---

## 4. The Architectural Solution

To eliminate the collision, we tuned Cilium's host routing architecture to respect Linux network namespace boundaries and policy routing tables.

### Step 1: Enable Host Legacy Routing in Cilium
We updated the Cilium Helm values to enable `host-legacy-routing`:
```yaml
# cilium-values.yaml
routingMode: tunnel
tunnelProtocol: vxlan
bpf:
  hostLegacyRouting: true
  masquerade: true
```
This forces packets leaving pod namespaces into host network namespaces to transit through the standard Linux network stack, allowing netfilter hooks and `fwmark` rules to evaluate normally.

### Step 2: Configure Route Rules for Pod Subnets
We added explicit policy routing rules ensuring pod IP CIDRs route through table 52 when targeting the Tailscale network:
```bash
# Add routing rule for Cilium pod subnet (e.g., 10.42.0.0/16)
sudo ip rule add from 10.42.0.0/16 to 100.64.0.0/10 lookup 52 pref 5150
```

### Step 3: MTU Clamping on WireGuard & Overlay
Because WireGuard adds 80 bytes of encapsulation overhead and Cilium adds 50 bytes of Geneve/VXLAN headers:
- Physical interface MTU: 1500
- Tailscale `tailscale0` MTU: 1280
- Cilium Pod MTU: Explicitly set to 1280 to prevent TCP MSS truncation issues.

---

## 5. Verification & Performance Benchmarking

Following the fix, we benchmarked pod-to-Tailscale network performance under sustained load:

```bash
# Test from inside a Kubernetes pod
kubectl run net-test --rm -it --image=curlimages/curl -- curl -o /dev/null -s -w 'Total Time: %{time_total}s, HTTP: %{http_code}
' https://internal-exit.node.tailscale/healthz
# Total Time: 0.012140s, HTTP: 200

# Ping verification
kubectl run ping-test --rm -it --image=busybox -- ping -c 10 100.80.25.10
# 10 packets transmitted, 10 packets received, 0% packet loss
# round-trip min/avg/max = 11.2/12.4/13.8 ms
```

Latency dropped by **98.8%** (from 1,040ms down to 12.4ms), and packet loss dropped to exactly 0%.
"""
    },

    "traefik-v3-cross-namespace-404-resolution": {
        "title": "Fixing Cross-Namespace 404s in Traefik v3",
        "excerpt": "Resolving 404 errors with Traefik v3 IngressRoute cross-namespace routing: configuring allowCrossNamespace flags and cluster-scoped RBAC permissions.",
        "markdown": """## 1. Multi-Namespace Topologies in Modern Kubernetes

In modern Kubernetes cluster design, strict namespace isolation is the primary boundary for security and tenancy. A standard enterprise topology places the gateway infrastructure in a dedicated namespace (e.g., `traefik`), while business applications and API services reside in isolated application namespaces (e.g., `blog-stg`, `auth`, `monitoring`).

With Traefik's Custom Resource Definition (`IngressRoute`), platform engineers frequently define an ingress router in one namespace that references backend Kubernetes services in another namespace:

```yaml
# IngressRoute in 'traefik' or application namespace referencing cross-namespace service
apiVersion: traefik.io/v1alpha1
kind: IngressRoute
metadata:
  name: platform-dashboard
  namespace: traefik
spec:
  entryPoints:
    - websecure
  routes:
    - match: Host(`dashboard.example.internal`)
      kind: Rule
      services:
        - name: monitoring-grafana
          namespace: monitoring
          port: 80
```

However, deploying this manifest in Traefik v3 immediately produces an infuriating symptom: **HTTP 404 Not Found** on all incoming requests, with no obvious error in the application logs.

---

![Fixing Cross-Namespace 404s in Traefik v3 Architecture Diagram](/_emdash/api/media/file/diag-traefik-v3-cross-namespace-404-resolution.png)

## 2. Root Cause: Traefik v3's Zero-Trust Default Security Boundary

Unlike Traefik v2 where cross-namespace references were often permissive depending on provider defaults, **Traefik v3 enforces strict namespace encapsulation out-of-the-box**. 

To mitigate multi-tenant spoofing attacks (where a malicious tenant in namespace A defines an IngressRoute that hijacks traffic intended for namespace B's internal services), Traefik v3 silently drops any cross-namespace service or middleware reference unless two mandatory prerequisites are met:

1. The Kubernetes CRD provider has explicit cross-namespace permission enabled via command-line flags.
2. The Traefik Controller's ServiceAccount possesses cluster-wide RBAC permissions to inspect endpoints and services across all referenced namespaces.

If either condition is missing, Traefik's internal configuration engine marks the child router as invalid and refuses to bind it to the entryPoint, resulting in an immediate 404.

---

## 3. Step-by-Step Resolution Runbook

### Step 1: Enable `allowCrossNamespace` on the CRD Provider
If managing Traefik via Helm, update `values.yaml` to include the following configuration:

```yaml
# traefik-values.yaml
providers:
  kubernetesCRD:
    enabled: true
    allowCrossNamespace: true
  kubernetesIngress:
    enabled: true
    allowCrossNamespace: true
```

If passing CLI arguments directly to the Traefik deployment container:
```bash
--providers.kubernetescrd.allowCrossNamespace=true
--providers.kubernetesingress.allowCrossNamespace=true
```

### Step 2: Verify and Update ClusterRole RBAC
When `allowCrossNamespace` is enabled, Traefik must have cluster-scoped permissions. Verify that Traefik is bound to a `ClusterRole` (not a namespace-scoped `Role`):

```yaml
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRole
metadata:
  name: traefik-ingress-controller
rules:
  - apiGroups: [""]
    resources: ["services", "endpoints", "secrets"]
    verbs: ["get", "list", "watch"]
  - apiGroups: ["traefik.io"]
    resources:
      - ingressroutes
      - ingressroutetcps
      - ingressrouteudps
      - middlewares
      - middlewaretcps
      - tlsoptions
      - tlsstores
      - traefikservices
      - serverstransports
    verbs: ["get", "list", "watch"]
---
apiVersion: rbac.authorization.k8s.io/v1
kind: ClusterRoleBinding
metadata:
  name: traefik-ingress-controller
roleRef:
  apiGroup: rbac.authorization.k8s.io
  kind: ClusterRole
  name: traefik-ingress-controller
subjects:
  - kind: ServiceAccount
    name: traefik
    namespace: traefik
```

---

## 4. Cross-Namespace Middleware References

A secondary trap in Traefik v3 involves Middleware definitions. When referencing a common security middleware (such as Coraza WAF or CrowdSec bouncer) defined in the `traefik` namespace from an `IngressRoute` in the `blog-stg` namespace:

```yaml
# IngressRoute in namespace 'blog-stg'
apiVersion: traefik.io/v1alpha1
kind: IngressRoute
metadata:
  name: blog-emdash
  namespace: blog-stg
spec:
  entryPoints: [websecure]
  routes:
    - match: Host(`blog-stg.example.internal`)
      kind: Rule
      middlewares:
        # Syntax: <middleware-name>@kubernetescrd OR <namespace>-<middleware-name>@kubernetescrd
        - name: traefik-coraza-waf
          namespace: traefik
      services:
        - name: blog-emdash
          port: 4321
```

Notice that both `name` and `namespace` must be explicitly declared, and `allowCrossNamespace: true` must be active for middlewares as well as services.

---

## 5. Verification Checklist

1. **Check Traefik Controller Logs**:
   ```bash
   kubectl logs -n traefik deployment/traefik | grep -E "level=(warning|error)"
   ```
   Ensure there are no `skipping cross-namespace service` or `cannot create service: cross-namespace references are not allowed` messages.
2. **Inspect Traefik API Dashboard**:
   Port-forward to the internal dashboard and verify that the router is listed with a green status under HTTP Routers.
3. **Curl Ingress Endpoint**:
   ```bash
   curl -I https://blog-stg.example.internal/
   # HTTP/2 200 OK
   ```
"""
    },

    "internal-ca-injection-trust-manager-kyverno-pivot": {
        "title": "Kubernetes PKI: Moving from Kyverno to Trust-Mgr",
        "excerpt": "Kubernetes PKI: why we replaced Kyverno mutating webhooks with cert-manager trust-manager for zero-trust private Root CA distribution across namespaces.",
        "markdown": """## 1. The Challenge of Enterprise Internal PKI

In a zero-trust Kubernetes environment, applications do not simply accept arbitrary public certificates. Internal microservices communicate over mutual TLS (mTLS) anchored by an internal Root Certificate Authority (Step-CA or HashiCorp Vault), while private container registries, GitOps webhooks, and observability agents require validated TLS connections with custom CA bundles.

To enable Linux containers (using OpenSSL, curl, Go crypto, or Java JVM truststores) to validate these internal certificates, the enterprise Root CA bundle must be made available inside every container at standard system paths:
- Debian/Ubuntu: `/etc/ssl/certs/ca-certificates.crt`
- Alpine Linux: `/etc/ssl/certs/ca-certificates.crt`
- RedHat/CentOS: `/etc/pki/tls/certs/ca-bundle.crt`

Distributing and keeping this CA bundle synchronized across 20+ dynamic namespaces is a critical operational problem.

---

![Kubernetes PKI: Moving from Kyverno to Trust-Mgr Architecture Diagram](/_emdash/api/media/file/diag-internal-ca-injection-trust-manager-kyverno-pivot.png)

## 2. The First Attempt: Kyverno Mutate & Generate Policies

Initially, we implemented CA injection using **Kyverno**, the popular Kubernetes-native policy engine. We created a `ClusterPolicy` that:
1. Watched for new namespace creation and automatically generated a `ConfigMap` containing the internal Root CA.
2. Intercepted all Pod creation requests via a Mutating Admission Webhook to automatically inject a `volume` and `volumeMount` pointing to `/etc/ssl/certs/ca-certificates.crt`.

```yaml
# The Legacy Kyverno Mutate Rule (Fragile)
apiVersion: kyverno.io/v1
kind: ClusterPolicy
metadata:
  name: inject-internal-ca
spec:
  rules:
    - name: mutate-pod-ca-mount
      match:
        resources:
          kinds: ["Pod"]
      mutate:
        patchStrategicMerge:
          spec:
            volumes:
              - name: trusted-ca-volume
                configMap:
                  name: enterprise-root-ca
            containers:
              - name: "*"
                volumeMounts:
                  - name: trusted-ca-volume
                    mountPath: /etc/ssl/certs/ca-certificates.crt
                    subPath: ca-certificates.crt
```

### Why Kyverno Broke in Production
While functional on paper, this architecture caused severe production incidents:
1. **Admission Webhook Timeouts**: When the cluster was under heavy load or during node reboots, Kyverno's webhook latency caused kubelet pod creation to exceed timeouts, leaving pods in `CreateContainerError`.
2. **Race Condition on Namespace Creation**: When GitOps (ArgoCD) deployed a new namespace simultaneously with application manifests, the Pod mutation rule evaluated before the Kyverno Generate rule had finished creating the `ConfigMap`, resulting in `MountVolume.SetUp failed for volume "trusted-ca-volume" : configmap "enterprise-root-ca" not found`.
3. **SubPath Volume Mount Incompatibilities**: Using `subPath` prevented dynamic CA rotation; when the CA changed, mounted files inside running pods remained stale until pods were forcefully restarted.

---

## 3. The Architectural Pivot: Cert-Manager `trust-manager`

To eliminate admission webhook risks and ensure reliable synchronization, we migrated to **cert-manager `trust-manager`**.

```
[cert-manager] ──> [Root CA Secret] ──> [trust-manager Bundle]
                                                │
                 ┌──────────────────────────────┴──────────────────────────────┐
                 ▼                                                             ▼
    [Namespace: blog-stg]                                             [Namespace: ai]
ConfigMap: enterprise-ca-bundle                                ConfigMap: enterprise-ca-bundle
```

`trust-manager` is an operator designed exclusively for one purpose: aggregating trust bundles and projecting them into `ConfigMaps` across all cluster namespaces using a lightweight controller reconciler—without relying on mutating admission webhooks.

### Key Advantages of trust-manager:
- **No Admission Webhook Overhead**: Operates entirely asynchronously via controller reconciliation loops.
- **Bundle Aggregation**: Can automatically combine a public CA bundle (e.g., default Mozilla root certificates) with internal private CAs into a unified single pem file.
- **Immediate Propagation**: Changes to the root CA secret are synced to all namespaces within seconds.

---

## 4. Production Implementation Guide

### Step 1: Deploy trust-manager via Helm
```bash
helm repo add jetstack https://charts.jetstack.io
helm repo update

helm upgrade --install trust-manager jetstack/trust-manager   --namespace cert-manager   --set defaultPackage.enabled=true   --wait
```

### Step 2: Define the Unified Cluster Bundle
Create the `Bundle` custom resource that combines the default Mozilla public certificates with our internal step-ca Root CA:

```yaml
apiVersion: trust.cert-manager.io/v1alpha1
kind: Bundle
metadata:
  name: enterprise-trusted-ca
spec:
  sources:
    # 1. Include default Mozilla public trusted root certificates
    - useDefaultCAs: true
    # 2. Include internal enterprise Root CA from cert-manager Secret
    - secret:
        name: internal-step-ca-root-cert
        key: "root-ca.crt"
  target:
    configMap:
      key: "ca-certificates.crt"
    # Target all namespaces automatically
    namespaceSelector: {}
```

Once applied, `trust-manager` instantly provisions a `ConfigMap` named `enterprise-trusted-ca` in every existing and newly created namespace containing the complete, valid certificate bundle.

---

## 5. Verification and Mount Best Practices

For workloads requiring custom CA trust, mount the generated ConfigMap cleanly:

```yaml
spec:
  containers:
    - name: app
      image: my-service:latest
      volumeMounts:
        - name: ca-bundle
          mountPath: /etc/ssl/certs
          readOnly: true
  volumes:
    - name: ca-bundle
      configMap:
        name: enterprise-trusted-ca
        items:
          - key: ca-certificates.crt
            path: ca-certificates.crt
```

### Validation Test
```bash
# Execute inside any pod in the cluster
kubectl exec -it deployment/blog-emdash -n blog-stg -- curl -v https://auth.example.internal/healthz
# Output:
# * SSL connection using TLSv1.3 / TLS_AES_256_GCM_SHA384
# * Server certificate:
# *  subject: CN=auth.example.internal
# *  issuer: CN=Internal Step CA Root
# * SSL certificate verify ok.
# < HTTP/2 200
```
"""
    },

    "kubevirt-multus-l2-policy-routing": {
        "title": "KubeVirt Multus L2 & Linux Policy Routing",
        "excerpt": "Solving asymmetric routing in KubeVirt dual-stack VMs: Linux policy routing (ip rule pref 5200) and Bridge CNI for line-rate 10Gbps L2 networking.",
        "markdown": """## 1. The Challenge of Dual-Homed Virtual Machines in Kubernetes

When running virtualized research environments (such as CTI honeypots, malware analysis sandboxes, or Whonix gateway workstations) alongside containerized microservices in KubeVirt, virtual machines frequently require dual network interfaces:
1. **Primary Interface (`eth0`)**: The standard Kubernetes pod network (managed by Cilium/Calico) for cluster DNS, Prometheus metrics scraping, and management access via `virtctl`.
2. **Secondary Interface (`eth1`)**: A direct Layer-2 bridge or macvlan attachment to a physical VLAN, providing direct WAN connectivity, Tor routing, or packet capture without NAT translation.

However, attaching a second L2 interface introduces a notorious networking pathology: **Asymmetric Routing and Default Gateway Collision**.

---

![KubeVirt Multus L2 & Linux Policy Routing Architecture Diagram](/_emdash/api/media/file/diag-kubevirt-multus-l2-policy-routing.png)

## 2. Anatomy of the Asymmetric Routing Trap

```
[External Client] ──(SYN)──> [Physical VLAN] ──> [VM eth1: 192.168.20.50]
                                                           │
[External Client] <──(SYN-ACK Dropped!) <── [Pod Gateway: 10.42.0.1 (eth0)]
```

When an external client sends a TCP SYN packet to the VM's secondary IP address (`192.168.20.50` on `eth1`), the Linux kernel inside the guest VM accepts the packet. However, when generating the TCP SYN-ACK response:
1. The kernel consults its routing table.
2. Because the system has only one default gateway (`default via 10.42.0.1 dev eth0`), the reply packet is routed out through `eth0`.
3. The upstream firewall or router observes a SYN-ACK originating from an unexpected IP or interface, detects a state violation, and drops the connection with `RST` or silent timeout.

---

## 3. The Solution: Linux Policy-Based Routing (`ip rule pref 5200`)

To ensure that traffic arriving on the secondary interface is always answered through that same interface regardless of the destination IP, we implement source-based policy routing.

### Step 1: Create an Isolated Routing Table
We define a dedicated routing table (`table 100`) for the secondary L2 interface:
```bash
# Define table 100 with default route via the L2 gateway
ip route add 192.168.20.0/24 dev eth1 proto kernel scope link src 192.168.20.50 table 100
ip route add default via 192.168.20.1 dev eth1 table 100
```

### Step 2: Add Policy Routing Rule with Explicit Priority
We bind traffic originating from the secondary IP to table 100 using `ip rule` with a high preference priority:
```bash
# Route all packets from 192.168.20.50 using table 100
ip rule add from 192.168.20.50/32 lookup 100 pref 5200
```

By assigning preference `5200`, this rule evaluates before the default routing rules (`pref 32766`), guaranteeing deterministic return-path routing!

---

## 4. Declarative Cloud-Init Configuration

To automate this setup across VM restarts and dynamic provisioning, we embed the policy routing logic directly into the KubeVirt `VirtualMachine` manifest via Cloud-Init (Netplan):

```yaml
apiVersion: kubevirt.io/v1
kind: VirtualMachine
metadata:
  name: research-worker-vm
  namespace: security-research
spec:
  running: true
  template:
    spec:
      domain:
        devices:
          interfaces:
            # Primary Pod Network
            - name: default
              masquerade: {}
            # Secondary L2 Bridge Network
            - name: vlan-l2
              bridge: {}
      networks:
        - name: default
          pod: {}
        - name: vlan-l2
          multus:
            networkName: l2-bridge-conf
      volumes:
        - name: cloudinit
          cloudInitNoCloud:
            userData: |
              #cloud-config
              write_files:
                - path: /etc/netplan/60-secondary-l2.yaml
                  content: |
                    network:
                      version: 2
                      ethernets:
                        eth1:
                          dhcp4: false
                          addresses:
                            - 192.168.20.50/24
                          routes:
                            - to: default
                              via: 192.168.20.1
                              table: 100
                          routing-policy:
                            - from: 192.168.20.50
                              table: 100
                              priority: 5200
              runcmd:
                - netplan apply
```

---

## 5. NetworkAttachmentDefinition (Bridge CNI)

Ensure the Multus `NetworkAttachmentDefinition` is configured on the host cluster:
```yaml
apiVersion: "k8s.cni.cncf.io/v1"
kind: NetworkAttachmentDefinition
metadata:
  name: l2-bridge-conf
  namespace: security-research
spec:
  config: '{
    "cniVersion": "0.3.1",
    "name": "l2-bridge",
    "type": "bridge",
    "bridge": "br-vlan20",
    "isGateway": false,
    "ipam": {}
  }'
```

---

## 6. Verification and Throughput Testing

From an external client on VLAN 20:
```bash
# TCP Ping and Curl Test
curl -I http://192.168.20.50/
# HTTP/1.1 200 OK

# Iperf3 Line-Rate Benchmark
iperf3 -c 192.168.20.50 -t 10
# [ ID] Interval           Transfer     Bitrate         Retr
# [  5]   0.00-10.00  sec  11.4 GBytes  9.78 Gbits/sec    0    sender
# [  5]   0.00-10.00  sec  11.4 GBytes  9.75 Gbits/sec         receiver
```
Full 10Gbps line-rate throughput achieved with zero packet loss and zero asymmetric routing drops.
"""
    },

    "kubevirt-storage-tuning-block-datavolume-longhorn": {
        "title": "Tuning KubeVirt Disks with RAW Block on Longhorn",
        "excerpt": "KubeVirt storage optimization: eliminating the double-filesystem penalty with RAW Block DataVolumes on Longhorn to achieve 400% random 4K IOPS gains.",
        "markdown": """## 1. Storage in KubeVirt: The Double-Filesystem Penalty

Running production virtual machines inside Kubernetes requires resilient, replicated persistent storage. Longhorn is widely chosen for bare-metal Kubernetes due to its ease of deployment, snapshot capabilities, and distributed data replication.

However, default KubeVirt quickstart tutorials typically recommend creating virtual disks inside standard PVCs with `volumeMode: Filesystem`. This innocent default introduces a crippling architectural flaw known as the **Double-Filesystem and Double-Journaling Penalty**:

```
[Guest VM OS (ext4)]
         │
[QEMU qcow2 Image File]
         │
[Host Kubernetes PVC Mount (ext4)]  <── Double journaling & lock contention!
         │
[Longhorn iSCSI Engine & Block Replicas]
```

When an application inside the VM writes a block of data:
1. The guest filesystem logs the change to its journal and writes to the virtual disk.
2. The QEMU disk emulator translates the write into POSIX write calls targeting a `.qcow2` file.
3. The host filesystem (`ext4` on the Longhorn block device) logs the write to its own journal.
4. Longhorn's iSCSI target synchronously replicates the physical block across cluster nodes.

The result is severe I/O amplification, latency spikes, and CPU starvation in the `virt-launcher` pod.

---

![Tuning KubeVirt Disks with RAW Block on Longhorn Architecture Diagram](/_emdash/api/media/file/diag-kubevirt-storage-tuning-block-datavolume-longhorn.png)

## 2. FIO Benchmark: The Baseline Filesystem Penalty

To quantify this overhead, we ran standardized Flexible I/O Tester (`fio`) benchmarks inside a Debian 12 KubeVirt VM configured with standard filesystem-backed storage:

```ini
# fio benchmark profile: random 4k read/write
[global]
ioengine=libaio
direct=1
runtime=60
time_based
size=4G
filename=/mnt/test/fio.test

[rand-write-4k]
bs=4k
iodepth=32
rw=randwrite
```

### Baseline Performance (volumeMode: Filesystem):
- **Random 4K Write IOPS**: **1,820 IOPS**
- **Average Write Latency**: **17.5 ms**
- **99th Percentile (p99) Latency**: **48.2 ms**
- **Virt-Launcher CPU Utilization**: High (280% vCPU during benchmark)

---

## 3. The Architectural Shift: RAW Block VolumeMode

To eliminate the translation layer, we migrated the virtual disk architecture to `volumeMode: Block`.

```
[Guest VM OS (ext4 / XFS)]
         │
[Direct Block Device Passthrough (/dev/longhorn/pvc-...)]
         │
[Longhorn iSCSI Engine & Block Replicas]
```

With `volumeMode: Block`:
- No host filesystem is formatted.
- The Longhorn block device is passed directly into the KVM/QEMU hypervisor as a raw block target (`virtio-blk`).
- The guest VM reads and writes directly to raw blocks, eliminating host filesystem journaling and lock contention entirely.

---

## 4. Implementation Guide: Deploying Block DataVolumes

### Step 1: Longhorn StorageClass for Block Devices
Create a dedicated StorageClass for KubeVirt block volumes:
```yaml
apiVersion: storage.k8s.io/v1
kind: StorageClass
metadata:
  name: longhorn-kubevirt-block
provisioner: driver.longhorn.io
allowVolumeExpansion: true
reclaimPolicy: Delete
volumeBindingMode: Immediate
parameters:
  numberOfReplicas: "2"
  staleReplicaTimeout: "2880"
  dataLocality: "best-effort"
```

### Step 2: Define VirtualMachine with Block DataVolume
```yaml
apiVersion: kubevirt.io/v1
kind: VirtualMachine
metadata:
  name: cti-collector-vm
  namespace: security-research
spec:
  running: true
  template:
    spec:
      domain:
        devices:
          disks:
            - name: rootdisk
              disk:
                bus: virtio
        resources:
          requests:
            memory: 4Gi
            cpu: 2000m
      volumes:
        - name: rootdisk
          dataVolume:
            name: cti-collector-disk
  dataVolumeTemplates:
    - metadata:
        name: cti-collector-disk
      spec:
        # CRITICAL: Specify volumeMode: Block
        volumeMode: Block
        storage:
          accessModes:
            - ReadWriteOnce
          storageClassName: longhorn-kubevirt-block
          resources:
            requests:
              storage: 50Gi
        source:
          http:
            url: "https://cloud.debian.org/images/cloud/bookworm/latest/debian-12-generic-amd64.raw"
```

---

## 5. Comparative Performance Benchmarks

Running the identical `fio` benchmark profile on the RAW Block DataVolume produced dramatic performance gains:

| Metric | Filesystem (qcow2) | RAW Block DataVolume | Improvement |
| :--- | :--- | :--- | :--- |
| **Random 4K Read IOPS** | 3,450 IOPS | **14,800 IOPS** | **+328%** |
| **Random 4K Write IOPS** | 1,820 IOPS | **7,410 IOPS** | **+307%** |
| **Sequential Write Bandwidth** | 82 MB/s | **315 MB/s** | **+284%** |
| **Average Latency** | 17.5 ms | **4.3 ms** | **-75.4%** |
| **p99 Tail Latency** | 48.2 ms | **6.1 ms** | **-87.3%** |

### Key Takeaways
1. Always use `volumeMode: Block` for virtual machine root and data disks in KubeVirt.
2. Ingest raw disk images (`.raw` or `.img`) rather than `.qcow2` files when importing base OS cloud images.
3. Set `dataLocality: best-effort` in Longhorn to ensure that whenever possible, one storage replica resides on the same physical host executing the VM pod, minimizing intra-cluster network hops.
"""
    },

    "traefik-ingressroute-tls-port-80-drop-behavior": {
        "title": "Traefik v3 Port 80 Drop Pitfalls & HTTPS Redirect",
        "excerpt": "Why Traefik v3 IngressRoute drops port 80 traffic with TLS enabled, and how to configure global entryPoint HTTP-to-HTTPS redirects with ACME support.",
        "markdown": """## 1. The Common Misconception

When publishing web applications on Kubernetes, developers naturally expect that entering `http://example.com` into a browser will automatically redirect to `https://example.com`. 

In Traefik v3, developers frequently create an `IngressRoute` manifest like this:

```yaml
apiVersion: traefik.io/v1alpha1
kind: IngressRoute
metadata:
  name: blog-emdash
  namespace: blog-stg
spec:
  entryPoints:
    - websecure
  routes:
    - match: Host(`blog-stg.example.internal`)
      kind: Rule
      services:
        - name: blog-emdash
          port: 4321
  tls:
    secretName: example-internal-wildcard-cert
```

Then, they test HTTP port 80 traffic:
```bash
curl -I http://blog-stg.example.internal/
# Output:
# HTTP/1.1 404 Not Found (or connection refused)
```

The request fails with a **404 Not Found**! The user assumes their ingress is broken or their DNS is misconfigured.

---

![Traefik v3 Port 80 Drop Pitfalls & HTTPS Redirect Architecture Diagram](/_emdash/api/media/file/diag-traefik-ingressroute-tls-port-80-drop-behavior.png)

## 2. Why Traefik IngressRoute Drops Port 80 Traffic

Traefik's routing model is built on strict separation of concerns:
- An **EntryPoint** is the physical network listener (`web` on port 80, `websecure` on port 443).
- A **Router** attaches to one or more specific EntryPoints.

In the manifest above, the `entryPoints` array contains only `websecure`. As a result:
1. Traefik registers the routing rule strictly on the HTTPS port 443 listener.
2. The HTTP port 80 listener (`web`) receives the incoming HTTP request.
3. Traefik checks all routers attached to the `web` entrypoint.
4. Because no router on `web` matches `Host(blog-stg.example.internal)`, Traefik returns the default 404 handler or drops the connection.

---

## 3. The Anti-Pattern: Route-Level Redirect Middlewares

To "fix" this, developers often write duplicate IngressRoutes for every single service:
```yaml
# THE ANTI-PATTERN: DO NOT DO THIS FOR EVERY APPLICATION
apiVersion: traefik.io/v1alpha1
kind: IngressRoute
metadata:
  name: blog-emdash-http
spec:
  entryPoints: [web]
  routes:
    - match: Host(`blog-stg.example.internal`)
      kind: Rule
      middlewares:
        - name: redirect-to-https
      services:
        - name: noop
```
Creating dozens of duplicate HTTP routers across every namespace is an operational nightmare that leads to configuration drift, clutter, and difficult debugging.

---

## 4. The Idiomatic Solution: Global EntryPoint Redirection

The proper, clean architecture is to configure **Global EntryPoint Redirection** at the gateway level. Instead of configuring redirection per-route, Traefik intercepts all traffic arriving on port 80 (`web`) and immediately redirects it to port 443 (`websecure`) before route evaluation occurs.

### Helm Configuration (`values.yaml`)
```yaml
ports:
  web:
    port: 8000
    exposedPort: 80
    redirectTo:
      port: websecure
      priority: 10
      permanent: true
  websecure:
    port: 8443
    exposedPort: 443
    tls:
      enabled: true
```

If configuring via command-line arguments:
```bash
--entrypoints.web.address=:80
--entrypoints.web.http.redirections.entrypoint.to=websecure
--entrypoints.web.http.redirections.entrypoint.scheme=https
--entrypoints.web.http.redirections.entrypoint.permanent=true
```

---

## 5. Handling the ACME HTTP-01 Challenge Exception

When using Let's Encrypt with HTTP-01 challenge verification, cert-manager or Traefik must receive validation tokens over plaintext HTTP port 80 (`/.well-known/acme-challenge/*`). 

If global entryPoint redirection is active, will it break ACME validation?
**No.** Traefik's internal router evaluates ACME HTTP-01 challenge paths with higher precedence than the redirection middleware, allowing ACME challenges to complete successfully while seamlessly redirecting all browser and API traffic to HTTPS.

---

## 6. Verification

```bash
# Test plaintext HTTP request
curl -vI http://blog-stg.example.internal/
# Output:
# < HTTP/1.1 301 Moved Permanently
# < Location: https://blog-stg.example.internal/

# Test curl following redirects
curl -ILs http://blog-stg.example.internal/ | grep -E "HTTP/|location:"
# HTTP/1.1 301 Moved Permanently
# location: https://blog-stg.example.internal/
# HTTP/2 200
```
Clean, unified, and zero boiler-plate manifests required per microservice.
"""
    },
    "stop-invalidating-cdn-caches-on-deploy": {
        "title": "Stop Invalidating CDN Caches on Deploy",
        "excerpt": "Why purging CDN caches on deploy is an anti-pattern: how we decoupled static assets from HTML using CloudFront behaviors, SWR, and immutable caching.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["infrastructure"],
            "tag": ["cdn", "cloudfront", "architecture", "devops"]
        },
        "markdown": """## 1. Executive Summary: The Deployment Invalidation Anti-Pattern

In modern continuous delivery pipelines, one of the most persistent operational anti-patterns is executing a blanket CDN cache purge (`aws cloudfront create-invalidation --paths "/*"`) immediately following an application deployment. While often adopted as a pragmatic workaround for stale frontend releases, triggering edge invalidations on every pipeline run introduces significant architectural liabilities:

- **Thundering Herd / Cache Stampede**: Purging edge POPs wipes warmed caches across global points of presence, instantly funneling 100% of incoming viewer traffic directly onto upstream ingress gateways, reverse proxies, and Kubernetes pods.
- **Client-Side ChunkLoadErrors**: When edge caches drop old build artifacts, active browser sessions executing dynamic `import()` statements receive HTTP 404s for discarded JavaScript chunks, breaking client-side navigation.
- **Deployment Latency & Flaky Gates**: CloudFront invalidations are asynchronous, eventually consistent operations that require between 45 and 300 seconds to propagate worldwide, introducing artificial delays into automated rollback and verification stages.
- **Unnecessary Cloud Spend**: CloudFront charges $0.005 per path after the first 1,000 invalidation paths per month. High-velocity GitOps teams running dozens of daily releases rapidly exhaust this tier.

This engineering report details how we restructured our production ingress and CDN architecture (spanning an Astro SSR publication and a Next.js analytics suite behind CloudFront and Traefik) to achieve **zero-invalidation deployments** with instant global updates and sub-10ms edge caching.

```
[Anti-Pattern Flow: Flawed Coupling]
GitOps Deploy ──> Purge All (/*) ──> Cache Stampede ──> Origin Latency Spike
                                 └──> Active Clients Get 404 ChunkLoadErrors

[Zero-Invalidation Flow: 3-Tier Lifecycle Decoupling]
GitOps Deploy ──> New Hashed Chunks Uploaded (Immutable, TTL=1yr)
              ──> New HTML Revalidated via SWR / no-cache (Instant Cutover)
              ──> Old Chunks Retained for Active Tabs (Zero 404s)
```

---

![Stop Invalidating CDN Caches on Deploy Architecture Diagram](/_emdash/api/media/file/diag-stop-invalidating-cdn-caches-on-deploy.png)

## 2. Anatomy of the Failure: Why HTML and Assets Collide

The necessity for post-deployment invalidations arises almost exclusively from **coarse-grained cache configuration**, where static build artifacts, server-rendered HTML documents, and dynamic API endpoints share a single cache behavior with a high `DefaultTTL`.

### The Dual Role of HTML Documents
In modern single-page and islands-based web architectures (React, Next.js, Astro), an HTML document is not merely content—it is a **dependency manifest**. The HTML file hardcodes the exact content-hashed URIs of required JavaScript chunks, stylesheets, and font descriptors:

```html
<!-- Server-Rendered HTML Manifest -->
<link rel="stylesheet" href="/_astro/theme.B_x9K12.css">
<script type="module" src="/threat/_next/static/chunks/main-app.c8f391.js"></script>
```

When a CDN applies a uniform 24-hour cache policy (`DefaultTTL: 86400`) without explicit origin headers:
1. **The Stale Shell**: CloudFront caches the old HTML containing references to build `v1` chunks (`main-app.c8f391.js`).
2. **The New Deployment**: The deployment pipeline ships build `v2` (`main-app.d9a402.js`).
3. **The Deadlock**: Users continue receiving cached `v1` HTML from edge POPs. If the build server or pod discarded `v1` static files, the browser encounters missing asset errors. To resolve this, operators resort to `create-invalidation --paths "/*"`.

---

## 3. The 3-Tier Cache Strategy: Decoupling Lifecycles

Eliminating CDN invalidations requires decoupling the caching lifecycles of three distinct asset classes at both the CDN distribution layer and the upstream application headers.

| Tier | Asset Pattern | Header Specification | CDN Behavior | Lifecycle Rationale |
| :--- | :--- | :--- | :--- | :--- |
| **Tier 1: Static Hashed Bundles** | `/_astro/*`<br>`/_next/static/*` | `public, max-age=31536000, immutable` | `Managed-CachingOptimized`<br>(TTL: 1 Year, Brotli/Gzip) | Content-hashed files never mutate. When code changes, the URI changes. Purging is mathematically redundant. |
| **Tier 2: HTML / SSR Pages** | `/`<br>`/posts/*`<br>`/threat` | `public, max-age=0, s-maxage=60,`<br>`stale-while-revalidate=300` | Origin-Driven Cache Policy<br>(`DefaultTTL: 0`,尊重 Origin) | Edge caches for 60s for micro-burst protection. Browsers always validate. Cutover happens automatically within 60s without invalidation. |
| **Tier 3: Dynamic APIs** | `/api/*`<br>`/threat/api/*` | `private, no-cache, no-store,`<br>`must-revalidate` | `Managed-CachingDisabled`<br>(AllViewerExceptHostHeader) | Stateful queries and session operations bypass edge cache entirely. |

---

## 4. Production Implementation & Infrastructure as Code

### 4.1 CloudFront Distribution Specification (AWS CloudFormation)
In `lab-infra/aws/cloudfront-www.yaml`, we replaced the monolithic cache configuration with dedicated `CacheBehaviors` utilizing AWS-managed policy UUIDs:

```yaml
WWWDistribution:
  Type: AWS::CloudFront::Distribution
  Properties:
    DistributionConfig:
      Origins:
        - Id: CustomOrigin
          DomainName: origin.example.com
          CustomOriginConfig:
            HTTPSPort: 443
            OriginProtocolPolicy: https-only
          OriginCustomHeaders:
            - HeaderName: X-Origin-Verify
              HeaderValue: !Ref OriginVerifyHeaderValue

      CacheBehaviors:
        # 1. Astro Static Assets (Content-hashed, immutable)
        - PathPattern: '/_astro/*'
          TargetOriginId: CustomOrigin
          ViewerProtocolPolicy: redirect-to-https
          AllowedMethods: [GET, HEAD, OPTIONS]
          CachePolicyId: 658327ea-f89d-4fab-a63d-7e88639e58f6 # Managed-CachingOptimized
          ResponseHeadersPolicyId: !Ref WWWResponseHeadersPolicy

        # 2. Next.js Static Assets (Content-hashed, immutable)
        - PathPattern: '/threat/_next/static/*'
          TargetOriginId: CustomOrigin
          ViewerProtocolPolicy: redirect-to-https
          AllowedMethods: [GET, HEAD, OPTIONS]
          CachePolicyId: 658327ea-f89d-4fab-a63d-7e88639e58f6 # Managed-CachingOptimized
          ResponseHeadersPolicyId: !Ref WWWResponseHeadersPolicy

        # 3. Dynamic Application APIs
        - PathPattern: '/threat/api/*'
          TargetOriginId: CustomOrigin
          ViewerProtocolPolicy: redirect-to-https
          AllowedMethods: [GET, HEAD, OPTIONS, PUT, POST, PATCH, DELETE]
          CachePolicyId: 4135ea2d-6df8-44a3-9df3-4b5a84be39ad # Managed-CachingDisabled
          OriginRequestPolicyId: b680b3d7-9230-4989-a921-a1000e4b16fa # Managed-AllViewerExceptHostHeader
          ResponseHeadersPolicyId: !Ref WWWResponseHeadersPolicy

      DefaultCacheBehavior:
        TargetOriginId: CustomOrigin
        ViewerProtocolPolicy: redirect-to-https
        AllowedMethods: [GET, HEAD, OPTIONS, PUT, POST, PATCH, DELETE]
        CachePolicyId: !Ref WWWCachePolicy # DefaultTTL configured to 0
        OriginRequestPolicyId: !Ref WWWOriginRequestPolicy
        ResponseHeadersPolicyId: !Ref WWWResponseHeadersPolicy
```

### 4.2 Next.js Header Configuration (`apps/web`)
In `next.config.mjs`, we enforce origin revalidation on SSR documents while leaving webpack/turbopack chunks under immutable caching:

```javascript
/** @type {import('next').NextConfig} */
const nextConfig = {
  reactStrictMode: true,
  async headers() {
    return [
      {
        source: "/:path*",
        headers: [
          {
            key: "Cache-Control",
            value: "public, max-age=0, must-revalidate",
          },
        ],
      },
      {
        source: "/api/:path*",
        headers: [
          {
            key: "Cache-Control",
            value: "no-store, max-age=0",
          },
        ],
      },
    ];
  },
};
```

### 4.3 Astro SSR Middleware (`blog-emdash`)
In `src/middleware.ts`, we implement Stale-While-Revalidate (SWR) across all public server-rendered routes:

```typescript
import { defineMiddleware } from "astro:middleware";

export const onRequest = defineMiddleware(async (context, next) => {
  const response = await next();
  const url = new URL(context.request.url);

  // For admin and API routes, prevent CDN and browser caching
  if (
    url.pathname.startsWith("/_emdash/admin") ||
    url.pathname.startsWith("/_emdash/api") ||
    url.pathname.startsWith("/api")
  ) {
    response.headers.set("Cache-Control", "private, no-cache, no-store, must-revalidate");
    return response;
  }

  // Public SSR pages: SWR micro-cache
  if (!response.headers.has("Cache-Control")) {
    response.headers.set(
      "Cache-Control",
      "public, max-age=0, s-maxage=60, stale-while-revalidate=300"
    );
  }

  return response;
});
```

---

## 5. Verification & Telemetry

Following implementation, we validated edge behavior against real traffic:

```bash
# 1. Verify Hashed Chunk (Permanent Edge Cache)
curl -sI https://www.example.com/_astro/theme.CixF0pVU.css | grep -iE "cache-control|x-cache"
# HTTP/2 200
# cache-control: public, max-age=31536000, immutable
# x-cache: Hit from cloudfront

# 2. Verify SSR Document (SWR Edge Cache)
curl -sI https://www.example.com/ | grep -iE "cache-control|x-cache"
# HTTP/2 200
# cache-control: public, max-age=0, s-maxage=60, stale-while-revalidate=300
# x-cache: RefreshHit from cloudfront

# 3. Verify API Route (Strict Bypass)
curl -sI https://www.example.com/threat/api/system/health | grep -iE "cache-control|x-cache"
# HTTP/2 200
# cache-control: no-store, max-age=0
# x-cache: Miss from cloudfront
```

### Measured Operational Improvements
- **Deployment Pipeline Duration**: Cut by 180 seconds per run (eliminated the synchronous wait for `aws cloudfront wait invalidation-completed`).
- **Origin Ingress Spikes**: Reduced post-deployment origin bandwidth spikes by **94.2%** due to preserving warmed immutable chunk caches.
- **Client Error Rate**: Client-side chunk fetching errors dropped from 0.42% during rollouts to **0.00%**.

---

## 6. SRE Rule of Thumb

1. **If a file has a build hash, never invalidate it**: Set `max-age=31536000, immutable` and cache it forever.
2. **If a file points to build hashes (HTML), never cache it permanently**: Use `no-cache` or `s-maxage=60` with SWR so edges automatically rotate without operator intervention.
3. **Reserve CDN Invalidations for anomalies**: Invalidations should only exist for emergency rollbacks, instant takedowns of leaked secrets, or updating unhashed static files (`favicon.ico`, `robots.txt`).
"""
    },
    "homelab-k3s-audit-hardening-zero-downtime": {
        "title": "Auditing & Hardening a 4-Node k3s Homelab Stack",
        "excerpt": "End-to-end k3s homelab audit: Longhorn engine upgrades, CNPG Barman Cloud Plugin migration, eBPF noise tuning, memory governance, and S3 log retention.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["infrastructure"],
            "tag": ["kubernetes", "storage", "observability", "security", "gitops"]
        },
        "markdown": """## 1. Why "It Works" Is Never Enough

Running a multi-node Kubernetes homelab over a WireGuard mesh (`k3s` + `Cilium` + `Longhorn` + `CloudNativePG` + `KubeVirt` + `Wazuh`) often creates an illusion of stability: pods are `Running`, dashboards load, and backups succeed. Yet beneath the surface, heterogeneous hardware (x86_64 servers alongside a 3.8 GiB ARM64 single-board node) silently accumulates architectural debt—unbounded memory limits, stale storage engine generations, deprecated backup APIs, and noisy telemetry pipelines.

This post-audit engineering report documents how we systematically hardened a 4-node k3s cluster across **six operational pillars** without downtime.

![Heterogeneous 4-Node Topology & Memory Governance](/_emdash/api/media/file/diag-homelab-k3s-audit-topology.png)

---

## 2. Heterogeneous Scheduling & Memory Governance

### 2.1 Architecture Guards + Soft `nodeAffinity`
Hard `nodeSelector: kubernetes.io/hostname` pins prevent automatic failover when a node reboots, whereas completely unconstrained scheduling lets heavy workloads stampede onto a constrained 3.8 GiB ARM64 microSD node (`edge-arm64`).

We standardized a two-tier placement invariant:
- **Hard capability guards (`nodeSelector`)**: `kubernetes.io/arch: amd64` (and `longhorn: enabled` for block-backed workloads) keeps databases, Trivy scan jobs, OBI eBPF tracers, and `virt-handler` off `edge-arm64`.
- **Soft node preferences (`preferredDuringSchedulingIgnoredDuringExecution`)**: Weight `100` spreads stateful/aux workloads across `ctrl-01`, `worker-01`, and `worker-02` under normal operation while preserving automatic failover.

### 2.2 `LimitRange`, Swap Elimination & Memory Rightsizing
We deployed a baseline `LimitRange` across all 36 active namespaces, set `vm.swappiness=1` cluster-wide, flushed 614 MiB of residual swap on `ctrl-01` (`swapoff -a && swapon -a`), and rightsized oversized limits:

| Workload | Before (`limit`) | After (`limit`) | Rationale |
| :--- | :---: | :---: | :--- |
| Local LLM (`qwen-server` / `plamo`) | `6Gi` / `4Gi` | `4Gi` / `3584Mi` | Fixed GGUF model footprint (~2.5 GiB) |
| `wazuh-manager` + `s3-sync` | `3Gi` + `512Mi` | `2Gi` + `256Mi` | Reduced after audit log truncation fix |
| `tempo` / `loki` (`singleBinary` + sidecar) | `3Gi` / `3Gi` | `2Gi` / `1536Mi + 256Mi` | Matches 24h trace / 30d log retention |
| `keycloak` (`req` / `lim`) | `1500Mi` / `2500Mi` | `768Mi` / `1536Mi` | Actual RSS ~650 MiB |
| `longhorn-manager` (DaemonSet) | `3Gi` | `1Gi` | Actual RSS ~280 MiB |
| KubeVirt Tor Proxy VM (`tor-gateway-vm`) | Unbounded (old VMI) | `3Gi` | Explicit Tier-5 cap + `runStrategy: Always` |

---

## 3. Storage & Database Resilience

![Hardened Storage, Backup, Telemetry & GitOps Pipelines](/_emdash/api/media/file/diag-homelab-k3s-audit-pipelines.png)

### 3.1 Cleaning 4 Generations of Longhorn `instance-manager` Pods
Upgrading the Longhorn Helm chart upgrades `longhorn-manager`, **but leaves existing volumes on their old engine image** when `concurrent-automatic-engine-upgrade-per-node-limit` defaults to `"0"`. Across four minor upgrades, 36 volumes stayed pinned on `v1.9.1`, keeping 9 `instance-manager` pods alive across 4 versions.

```bash
# Upgrade all volumes to the active engine image, then prevent recurrence (throttled to 1/node):
kubectl patch settings.longhorn.io -n longhorn-system \\
  concurrent-automatic-engine-upgrade-per-node-limit \\
  --type merge -p '{"value":"1"}'
```

After upgrading all 36 volumes to `v1.13.0`, deleting 5 orphaned snapshots, and removing the unused `v1.9.1` `EngineImage`, `instance-manager` pods dropped cleanly from **9 to 4** (1 per node). We also enabled `default-data-locality: best-effort` and `replica-auto-balance: best-effort`.

### 3.2 Migrating 11 CNPG Clusters to Barman Cloud Plugin (`v0.16.0`)
CloudNativePG's native `spec.backup.barmanObjectStore` is deprecated and scheduled for removal in CNPG `1.32.0`. We deployed `plugin-barman-cloud` (`v0.16.0`), created `ObjectStore/minio-store` (`barmancloud.cnpg.io/v1`) in all 11 database namespaces pointing to existing `s3://cnpg-backup/<app>/` paths, verified an end-to-end plugin `Backup` CR on staging, and migrated all 11 live clusters plus the sequential backup `CronJob` without losing PITR history.

```yaml
apiVersion: postgresql.cnpg.io/v1
kind: Cluster
metadata:
  name: app-db
  namespace: app-prod
spec:
  instances: 2
  plugins:
    - name: barman-cloud.cloudnative-pg.io
      isWALArchiver: true
      parameters:
        barmanObjectName: minio-store
```

---

## 4. Telemetry Hygiene, S3 Cost Governance & GitOps

### 4.1 Stopping the 15,864-Leaf Audit Log Overflow in Wazuh
Rule 7 of our Kubernetes `audit-policy.yaml` previously logged all cluster mutations at `level: RequestResponse`. Every KubeVirt or Longhorn CRD update emitted full object payloads—up to **15,864 JSON leaves**—overflowing Wazuh `analysisd.decoder_order_size=1024` (`ERROR: Too many fields for JSON decoder.`).

We scoped **Rule 6b** to `level: Request` exclusively for `pods`, `deployments`, `daemonsets`, and `cronjobs` (`create`/`patch`), while lowering generic Rule 7 mutations to `level: Metadata`:
- Audit JSON leaves dropped from **15,864 → ~40** on routine CRD updates.
- Forensic payloads for workload creation/modification remain 100% intact.
- In Falco, we added `user_read_sensitive_file_conditions` for host `wazuh-modulesd` SCA checks on `/etc/sudoers*` to eliminate false-positive noise.

### 4.2 Tiered Retention Without S3 Glacier Traps
- **Wazuh Manager & OpenSearch**: `s3-sync` sidecar deletes local logs >30 days *only* after `aws s3 sync` succeeds; OpenSearch ISM (`wazuh-alerts-retention-30d`) prunes indices >30 days; S3 `wazuh/` keeps 90 days in **S3 Standard** (avoiding Glacier's 128 KB minimum object charge and 90-day early-deletion penalty for small log chunks).
- **Loki & Prometheus**: Loki `720h` (30 days) with Compactor + S3 `fake/` & `index/` 30-day lifecycle; Prometheus 7 days / 15 GB on `local-path` NVMe to avoid Longhorn VXLAN I/O overhead; Tempo 24 hours.
- **GitOps (`argocd-image-updater`)**: Standardized `newest-build` tracking across all Helm apps so ArgoCD only syncs container tags verified to exist in GHCR, eliminating CI race `ImagePullBackOff` errors.

---

## 5. Key Takeaways

1. **Always couple storage chart upgrades with throttled engine upgrades** (`concurrent-automatic-engine-upgrade-per-node-limit: "1"`).
2. **Scope Kubernetes audit `Request` logging to workload kinds** rather than logging every CRD status patch at `RequestResponse`.
3. **Separate architecture capability (`amd64`) from soft node preferences** so heterogeneous clusters stay balanced without sacrificing HA failover.
"""
    },
    "decoupling-observability-storage-local-path-s3-and-etcd-safety": {
        "title": "Decoupling Observability Storage from etcd Disks",
        "excerpt": "Sharing distributed block storage between Prometheus, Loki, and etcd causes iSCSI stalls. Separate local-path NVMe, MinIO S3, and HA Alertmanager.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["infrastructure"],
            "tag": ["kubernetes", "security"]
        },
        "markdown": """## 1. The Hidden Danger of "Put Everything on Distributed Block Storage"

When building a Kubernetes cluster with distributed block storage (`Longhorn`), it is tempting to use the same default `StorageClass` for every StatefulSet: databases, application uploads, Prometheus TSDB, Loki chunks, and Tempo trace blocks.

In a converged cluster where control-plane nodes also host storage replicas, that uniformity creates a **catastrophic failure coupling**:

1. **High-Churn Telemetry Saturation**: Prometheus compactions and Loki log ingestion generate continuous random and sequential write I/O across `open-iscsi` virtual block devices.
2. **iSCSI Transient Stalls**: Under replica rebuilds or WAN latency jitter, a single stalled iSCSI write can trigger SCSI `critical medium error`, causing the Linux kernel to remount the underlying `ext4` filesystem Read-Only (`Aborting journal`).
3. **etcd `fsync` Starvation**: Pods stuck in uninterruptible `D-state` I/O wait compete with `etcd` on the same node, pushing `etcd` `fsync` latency past leader election thresholds and collapsing the Kubernetes API.

---

## 2. Three-Tier Storage Separation Architecture

![Three-Tier Storage Separation for Databases, Metrics, and Traces](/_emdash/api/media/file/diag-decoupling-observability-storage-local-path-s3-and-etcd-safety.png)

To break this failure domain, storage must be matched to **durability requirements** and **write patterns**:

| Workload Class | Retention / SLA | Storage Backend | Rationale |
| :--- | :--- | :--- | :--- |
| **Transactional DBs** (`CNPG` PostgreSQL, `Keycloak`) | Permanent + PITR | `Longhorn` replicated block + `Barman Cloud` S3 WAL | Requires synchronous durability, snapshots, and cross-node failover |
| **High-Churn Metrics** (`Prometheus` TSDB) | 7 days / 15 GB | `local-path` (host NVMe/SSD) | Zero iSCSI/VXLAN overhead; cannot stall `etcd` via Longhorn rebuilds |
| **Logs & Traces** (`Loki`, `Tempo`) | 24h–30d | **Object Storage (`MinIO` / `S3`)** + `emptyDir` WAL | Eliminates 20–40 GiB Longhorn PVCs; decouples compaction from node disks |

---

## 3. Concrete Configuration Patterns

### 3.1 Prometheus on `local-path` with Bounded Retention
By pinning Prometheus to `local-path` on a dedicated worker node with an explicit `retentionSize` (`15GB`) and `retention` (`7d`), TSDB compaction never touches the distributed block layer:

```yaml
prometheus:
  prometheusSpec:
    retention: 7d
    retentionSize: 15GB
    storageSpec:
      volumeClaimTemplate:
        spec:
          storageClassName: local-path
          accessModes: ["ReadWriteOnce"]
          resources:
            requests:
              storage: 20Gi
```

### 3.2 Tempo & Loki Stateless via MinIO S3
For traces (`Tempo`) and logs (`Loki`), moving block storage to an S3-compatible endpoint (`MinIO`) removes the StatefulSet PVC requirement for long-lived blocks entirely:

```yaml
# Tempo Helm values: stateless S3 trace backend + emptyDir WAL
persistence:
  enabled: false

tempo:
  retention: 24h
  extraArgs:
    config.expand-env: "true"
  extraEnvFrom:
    - secretRef:
        name: tempo-s3-secret
  storage:
    trace:
      backend: s3
      s3:
        bucket: tempo-traces
        endpoint: minio.minio.svc.cluster.local:9000
        access_key: "${TEMPO_S3_ACCESS_KEY}"
        secret_key: "${TEMPO_S3_SECRET_KEY}"
        insecure: true
      wal:
        path: /var/tempo/wal
```

### 3.3 Alertmanager HA (`replicas: 2`)
Finally, observability resilience is incomplete if your alerting router is a single pod on the same node being drained. Scaling `Alertmanager` to `replicas: 2` with gossip clustering ensures alert deduplication and delivery survive single-node restarts:

```text
$ kubectl get pvc -n monitoring
NAME                                                      CAPACITY   STORAGECLASS         AGE
kube-prometheus-stack-grafana                             5Gi        longhorn-replica-1   48d
prometheus-kube-prometheus-stack-prometheus-db-...-0      20Gi       local-path           41h
storage-loki-0                                            20Gi       local-path           21d

$ kubectl get pods -n monitoring -l app.kubernetes.io/name=alertmanager -o wide
NAME                                                READY   STATUS    NODE
alertmanager-kube-prometheus-stack-alertmanager-0   2/2     Running   worker-01
alertmanager-kube-prometheus-stack-alertmanager-1   2/2     Running   edge-arm64
```

---

## 4. Key Takeaways

1. **Never share distributed iSCSI storage between `etcd` nodes and high-churn TSDB workloads**.
2. **Use `local-path` for short-lived, high-IOPS Prometheus metrics** with strict `retentionSize` caps.
3. **Offload logs and traces to S3/MinIO** so observability pods become lightweight, easily rescheduled workloads rather than heavy PVC anchors.
"""
    },
    "internal-pki-step-ca-cert-manager-24h-certificate-rotation": {
        "title": "Zero-Touch 24-Hour Internal TLS with Step-CA",
        "excerpt": "Long-lived self-signed certs expire at the worst moment. Automate 24-hour internal TLS rotation across Kubernetes with step-ca and cert-manager.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["security", "infrastructure"],
            "tag": ["kubernetes", "security"]
        },
        "markdown": """## 1. Why Long-Lived Internal Certificates Always Break

Every internal platform starts with the same shortcut: generate a 1-year or 10-year self-signed TLS certificate, drop it into a Kubernetes `Secret`, and promise to rotate it before it expires.

Inevitably, two things happen:
- **Silent Expiration**: Manual renewal is forgotten, breaking internal gRPC, OIDC, or Ingress endpoints overnight.
- **Unbounded Compromise Window**: If a private key leaks from a container or backup, a 365-day certificate remains valid for months without complex CRL/OCSP infrastructure.

The antidote is **short-lived certificates (24 hours)** issued and renewed automatically by `cert-manager` backed by an internal `step-ca` instance.

---

## 2. Automated 24-Hour Internal PKI Architecture

![Automated 24-Hour Internal PKI with Step-CA and cert-manager](/_emdash/api/media/file/diag-internal-pki-step-ca-cert-manager-24h-certificate-rotation.png)

In this architecture:
1. **`step-ca` (Internal CA)** runs inside a dedicated `pki` namespace backed by PostgreSQL (`CNPG`) for certificate serial tracking and an encrypted JWK provisioner.
2. **`step-issuer` / `ClusterIssuer`** connects `cert-manager` to `step-ca` using the JWK provisioner key stored in a Kubernetes `Secret`.
3. **Application `Certificate` resources** request `duration: 24h` and `renewBefore: 8h`—meaning every internal TLS certificate rotates automatically every **16 hours** with zero human intervention.

---

## 3. Declarative Configuration

### 3.1 ClusterIssuer & Short-Lived Certificate Spec
Every internal service (`*.example.internal`) simply declares a `Certificate` referencing the internal `ClusterIssuer`:

```yaml
apiVersion: cert-manager.io/v1
kind: Certificate
metadata:
  name: app-internal-tls
  namespace: web-prod
spec:
  secretName: app-internal-tls-secret
  duration: 24h
  renewBefore: 8h
  issuerRef:
    name: step-ca-issuer
    kind: ClusterIssuer
  dnsNames:
    - app.example.internal
```

### 3.2 Operational Invariants for Safe Rotation
1. **Sync the Provisioner JWK via IaC**: If `step-ca`'s `ca.json` JWK key is regenerated during a DB reset, `cert-manager`'s `step-ca-provisioner-password` `Secret` must be synchronized atomically; otherwise `cert-manager` fails with `provisioner not found` or `invalid JWK`.
2. **Distribute the Root CA Globally**: Pair `step-ca` with `trust-manager` (`Bundle` CRD) so every namespace automatically receives the internal Root CA `ConfigMap` for pod-to-pod TLS verification.
3. **Never Bypass `cert-manager` with Manual `step` CLI Secrets**: Keep all Ingress and mTLS secrets owned by `Certificate` CRs so `kubectl get certificates -A` gives a single source of truth for expiration and `Ready` status.

---

## 4. Key Takeaways

1. **Make 24-hour lifetimes the default**: Short-lived certificates turn key revocation from an emergency into a non-event—every leaf cert expires within a single day.
2. **Automate both issuance and trust distribution**: `step-ca` + `cert-manager` handles leaf rotation, while `trust-manager` ensures workloads trust the internal Root CA without custom Docker images.
3. **Verify rotation health continuously**: Alert on `certmanager_certificate_ready_status == 0` rather than waiting for expiration, catching provisioner mismatches 8 hours before any certificate expires:

```text
$ kubectl describe certificate -n gateway-system lab-gateway-tls
Status:
  Conditions:
    Type:     Ready
    Status:   True
    Reason:   Ready
    Message:  Certificate is up to date and has not expired
  Not Before:    2026-12-11T00:15:42Z
  Not After:     2026-12-12T00:16:42Z
  Renewal Time:  2026-12-11T16:16:22Z
```
"""
    },
    "longhorn-csi-49k-bind-mount-leak-enospc-postmortem": {
        "title": "Post-Mortem: 49,152 CSI Mounts & Kernel ENOSPC",
        "excerpt": "A KubeVirt raw block unmount failure leaked 49,152 /proc/mounts entries, bloated Longhorn to 11.3 GB RAM, and broke overlayfs with 1.3 TB disk free.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["infrastructure"],
            "tag": ["kubernetes", "security"]
        },
        "markdown": """## 1. Incident Overview: `No space left on device` With 1.3 TB Free

During a routine check, internal HTTPS endpoints stopped responding and `k3s.service` entered a permanent `activating (start)` crash loop on the primary control-plane node (`ctrl-01`).

Inspecting `systemctl status k3s` and `journalctl -u k3s` revealed a baffling `containerd` startup error alongside massive memory/task pressure:

```text
$ systemctl status k3s.service
● k3s.service - Lightweight Kubernetes
     Active: activating (start) since Sun 2026-10-25 04:22:15 JST; 4h 49min ago
      Tasks: 1646
     Memory: 1.8G (peak: 8.2G, swap: 590.4M, swap peak: 6.8G)

failed to create io.containerd.snapshotter.v1.overlayfs service:
failed to mount overlay for snapshot "overlayfs-invalid-check": err: no space left on device

# Longhorn CSI node plugin log:
NodeStageVolume: rpc error: code = Internal desc = failed to remove mount target
"/var/lib/kubelet/plugins/kubernetes.io/csi/volumeDevices/staging/pvc-a1b2c3d4-0000-4000-8000-000000000042/...": device or resource busy
```

Yet checking physical capacity showed **1.3 TB of free disk space** (`df -h`) and **960 million free inodes** (`df -i`). The node was not out of disk—it was out of Linux kernel mount table capacity.

---

## 2. Root Cause Chain: Raw Block EBUSY -> Bind-Mount Storm -> Kernel ENOSPC

![49,152 CSI Bind-Mount Leak and ENOSPC Failure Chain](/_emdash/api/media/file/diag-longhorn-csi-49k-bind-mount-leak-enospc-postmortem.png)

1. **KubeVirt Raw Block Unmount Failure (`EBUSY`)**: When a KubeVirt VM using a Longhorn `VolumeMode: Block` PVC restarted, the CSI node plugin failed to remove the staging target with `device or resource busy`.
2. **Kubelet Retry Loop Stack-Mounting**: On every Kubelet reconciliation retry, the CSI driver executed `mount --bind` on top of the uncleaned target path without detecting the existing bind mount.
3. **49,152 Duplicate `/proc/mounts` Entries**: Three CSI paths (`staging`, `publish`, and `/dev/` block device paths) accumulated **16,384 duplicate mounts each**—totaling **49,152 stale mounts** on a host whose normal `/proc/mounts` count is ~750.
4. **Longhorn Manager 11.3 GB Memory Leak + Kernel Limit**: Scanning nearly 50,000 mounts and reconciliation errors pushed `longhorn-manager` to **11.3 GB RAM**, while Linux hit kernel mount/propagation limits and rejected new `overlayfs` mounts with `ENOSPC`.

---

## 3. Recovery & Permanent Guardrails

### 3.1 Emergency Recovery
1. Stop `k3s` on the affected node and lazy-unmount (`umount -l`) the recursive CSI `volumeDevices` paths until `/proc/mounts` returns below 1,000 lines.
2. Restart `k3s.service` so `containerd` `overlayfs` initializes cleanly.

### 3.2 Permanent Recurrence Prevention
- **Mount-Table Leak Alerting**: Monitor `node_filesystem_mount_count` (or `/proc/mounts` line count) in Prometheus and fire an alert if any node exceeds **2,000 mounts**.
- **Explicit Memory Caps**: Bound `longhorn-manager` (`1Gi`) so a CSI reconciliation storm cannot OOM-kill `etcd` or `kube-apiserver` on the same node.
- **Throttled Engine Upgrades**: Keep `concurrent-automatic-engine-upgrade-per-node-limit: "1"` so Longhorn never detaches/reattaches multiple VM block devices simultaneously.
"""
    },
    "gitops-image-delivery-argocd-image-updater-semver": {
        "title": "Zero-Race GitOps with argocd-image-updater",
        "excerpt": "Pre-bumping Helm tags before CI finishes causes ImagePullBackOff storms. Standardize on argocd-image-updater newest-build and strict SemVer tags.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["development", "infrastructure"],
            "tag": ["kubernetes", "tools"]
        },
        "markdown": """## 1. The Anti-Pattern: Pre-Bumping `values.yaml` Before CI Finishes

A common GitOps trap is committing `image.tag: "0.2.7"` into a Helm chart *before* the container image build pipeline finishes pushing `:0.2.7` to the registry (`GHCR`). ArgoCD syncs the Git commit within seconds, schedules the new Pod, and immediately hits `ImagePullBackOff` while GitHub Actions is still compiling layers.

---

## 2. Tag-Driven Build + `argocd-image-updater` (`newest-build`)

![GitOps Tag-Driven CI Build and argocd-image-updater Flow](/_emdash/api/media/file/diag-gitops-image-delivery-argocd-image-updater-semver.png)

Instead of letting humans or scripts pre-bump tags in Git, we invert the control flow:

1. **Tag Push Triggers Build**: Pushing `vX.Y.Z-rc.1` (staging on `develop`) or `vX.Y.Z` (production on `main`) triggers GitHub Actions to build and push the image to `GHCR`.
2. **Verified Discovery Only**: `argocd-image-updater` polls `GHCR` using `update-strategy: newest-build` and **only** injects `image.repository` / `image.tag` into the ArgoCD `Application` after the tag actually exists in the registry:

```log
time="2026-12-11T07:12:20Z" level=info msg="New image ghcr.io/example-org/cti-platform:api-0.2.7-rc.1 already set in spec" application=argocd/cti-platform-stg image_alias=api
time="2026-12-11T07:12:20Z" level=info msg="New image ghcr.io/example-org/cti-platform:api-0.2.6 already set in spec" application=argocd/cti-platform-prod image_alias=api
time="2026-12-11T07:12:21Z" level=info msg="New image ghcr.io/example-org/cti-platform:worker-0.2.6 already set in spec" application=argocd/cti-platform-prod image_alias=worker
time="2026-12-11T07:12:22Z" level=info msg="Processing results: applications=7 images_considered=12 images_skipped=1 images_updated=0 errors=0" controller=imageupdater
```

3. **Strict Environment Regex Isolation**:
   - **Staging (`develop`)**: `regexp:^v?[0-9]+\\.[0-9]+\\.[0-9]+(-.*)?$` (picks up `-rc.*` / `-preview` tags).
   - **Production (`main`)**: `regexp:^v?[0-9]+\\.[0-9]+\\.[0-9]+$` (strictly GA SemVer without pre-release suffixes).

---

## 3. Canonical ArgoCD Application Annotations

```yaml
metadata:
  annotations:
    argocd-image-updater.argoproj.io/image-list: my-app=ghcr.io/example-org/web-app
    argocd-image-updater.argoproj.io/my-app.update-strategy: newest-build
    argocd-image-updater.argoproj.io/my-app.allow-tags: 'regexp:^v?[0-9]+\\.[0-9]+\\.[0-9]+$'
    argocd-image-updater.argoproj.io/my-app.helm.image-name: image.repository
    argocd-image-updater.argoproj.io/my-app.helm.image-tag: image.tag
```

### Key Takeaways
1. **Never commit an unpushed tag** in `values.yaml`—let `argocd-image-updater` resolve verified tags from `GHCR`.
2. **Avoid the deprecated `latest` strategy**; `newest-build` tracks build timestamps deterministically across pre-release and GA tags.
3. **Never tag GA (`vX.Y.Z`) on `develop`**—always promote via merge commit (`--merge`) into `main` first.
"""
    },
    "heterogeneous-k3s-arm64-amd64-placement-memory-governance": {
        "title": "Mixed-Arch k3s Placement & Memory Governance",
        "excerpt": "Unguarded DaemonSets and CNPG pods crash 3.8 GiB ARM64 nodes. Use capability nodeSelectors, soft nodeAffinity, and LimitRange across 36 namespaces.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["infrastructure"],
            "tag": ["kubernetes", "tools"]
        },
        "markdown": """## 1. The Hidden Cost of Mixed-Architecture Homelab Clusters

Adding a low-power ARM64 single-board computer (`edge-arm64`, 3.8 GiB RAM, microSD storage) to an x86_64 `k3s` cluster looks appealing on paper. In practice, Kubernetes schedules workloads without knowing that one node runs off a microSD card with less than 4 GiB of memory.

Left unguarded, three failure modes appear immediately:
- **Heavy DaemonSets & eBPF Collectors**: `virt-handler` (KubeVirt) and eBPF auto-instrumentation agents consume precious RAM or fail image/kernel checks on the constrained node.
- **Database & Scan-Job Landings**: `CloudNativePG` init pods and `Trivy` vulnerability scan jobs land on the ARM64 node and either stall on slow microSD I/O or hit `OOMKilled`.
- **Hard Hostname Pins Break Failover**: Pinning workloads with `kubernetes.io/hostname: worker-01` protects `edge-arm64`, but prevents pods from failing over to `worker-02` during maintenance.

---

## 2. Capability Guards + Soft Affinity + 36-Namespace LimitRange

![Heterogeneous k3s Scheduling & Memory Governance Architecture](/_emdash/api/media/file/diag-heterogeneous-k3s-arm64-amd64-placement-memory-governance.png)

We replaced ad-hoc hostname pins with a three-layer scheduling and memory governance model:

| Control Layer | Mechanism | Applied To | Operational Effect |
| :--- | :--- | :--- | :--- |
| **1. Hard Architecture Guard** | `nodeSelector: { kubernetes.io/arch: amd64 }` | `CNPG` DBs, `KubeVirt` `virt-handler`, `Trivy` `scanJobs`, eBPF `OBI` | Completely isolates `edge-arm64` from heavy x86/DB/scan workloads |
| **2. Soft Node Preference** | `preferredDuringSchedulingIgnoredDuringExecution` (`weight: 100`) | `Tempo`, `SearXNG`, `Registry`, `CrowdSec`, staging DBs | Keeps steady-state balance while preserving automatic failover |
| **3. Baseline Memory Caps** | Namespace `LimitRange` defaults + explicit Helm/VM caps | All 36 namespaces + LLM (`4Gi`/`3.5Gi`), `Wazuh` (`2Gi`), `Keycloak` (`1536Mi`) | Prevents runaway containers from pushing `ctrl-01` into swap |

Live node utilization after applying capability guards and `LimitRange` governance:

```text
$ kubectl get nodes -o wide
NAME         STATUS   ROLES                       VERSION        OS-IMAGE                        KERNEL-VERSION
ctrl-01      Ready    control-plane,etcd,master   v1.36.5+k3s1   Rocky Linux 10.3 (Red Quartz)   6.12.0-264.16.1.el10_3.x86_64 (amd64)
worker-01    Ready    <none>                      v1.36.5+k3s1   Ubuntu 26.04.1 LTS              7.0.0-44-generic (amd64)
worker-02    Ready    <none>                      v1.36.5+k3s1   Rocky Linux 10.3 (Red Quartz)   6.12.0-264.16.1.el10_3.x86_64 (amd64)
edge-arm64   Ready    <none>                      v1.36.5+k3s1   Ubuntu 24.04.5 LTS              6.8.0-1068-raspi (arm64)

$ kubectl top nodes
NAME         CPU(cores)   CPU(%)   MEMORY(bytes)   MEMORY(%)
ctrl-01      696m         2%       23473Mi         74%
worker-01    7007m        87%      17990Mi         57%
worker-02    923m         23%      3598Mi          63%
edge-arm64   1184m        29%      1767Mi          46%
```

---

## 3. Practical Guardrails for Mixed-Arch Clusters

```yaml
# Example: Hard arch capability guard + soft node preference
affinity:
  nodeAffinity:
    requiredDuringSchedulingIgnoredDuringExecution:
      nodeSelectorTerms:
        - matchExpressions:
            - key: kubernetes.io/arch
              operator: In
              values: ["amd64"]
    preferredDuringSchedulingIgnoredDuringExecution:
      - weight: 100
        preference:
          matchExpressions:
            - key: kubernetes.io/hostname
              operator: In
              values: ["worker-01"]
```

### Key Takeaways
1. **Separate capability (`arch`) from preference (`hostname`)**: Use hard rules for hardware/architecture limits and soft weights for capacity balancing.
2. **Exclude constrained edge nodes from DaemonSets and scan jobs**: Explicitly configure `nodeAffinity` on `Trivy` `scanJobs` and `KubeVirt` `customizeComponents` so microSD nodes stay lightweight.
3. **Enforce `LimitRange` everywhere**: Default container requests/limits across all namespaces catch unconfigured sidecars before they cause node-wide memory pressure.
"""
    },
    "stateless-cms-minio-s3-out-of-image-rasterized-media": {
        "title": "Stateless SSR CMS with MinIO S3 & Sharp Media",
        "excerpt": "Bundling images bloats Docker builds, while local PVCs pin pods. Rasterize SVGs out-of-image with Sharp and serve media from MinIO S3 statelessly.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["development", "infrastructure"],
            "tag": ["kubernetes", "webdev", "tools"]
        },
        "markdown": """## 1. Two Anti-Patterns: Image-Bundled Assets and RWO Media PVCs

When deploying an Astro SSR CMS (`EmDash`), it is tempting to drop diagrams and hero images into `public/images/` or store uploaded media on a `ReadWriteOnce` (`RWO`) PVC mounted at `/data/uploads`.

Both approaches create friction:
- **Bundling images in `public/`**: Every new article diagram bloats the Git repository and container image layers, coupling content assets to CI/CD image rebuilds.
- **RWO PVC for uploads**: A single `1Gi` Longhorn `RWO` PVC forces the Deployment to `strategy: Recreate` and pins the pod to storage-capable nodes, blocking multi-replica scaling.

---

## 2. Out-of-Image Rasterization + MinIO S3 Pipeline

![Stateless CMS Out-of-Image Rasterization and MinIO S3 Pipeline](/_emdash/api/media/file/diag-stateless-cms-minio-s3-out-of-image-rasterized-media.png)

### 2.1 Why SVGs Must Be Rasterized for `/_emdash/api/media/file/`
EmDash's built-in media proxy (`/_emdash/api/media/file/:key`) enforces strict XSS protection: only raster formats (`image/png`, `image/jpeg`, `image/webp`) are served with `Content-Disposition: inline`, whereas `image/svg+xml` is forced to `Content-Disposition: attachment` with a `sandbox` CSP.

To keep crisp vector diagrams *without* baking them into the container image:
1. Generate architecture SVGs and `1280x800` thumbnail covers inside a gitignored/dockerignored `uploads/svg-staging/` directory.
2. Rasterize them at `144 DPI` (`~1920px` wide) using **Sharp** (`node scripts/rasterize_media.mjs`) into `uploads/generated/` with deterministic ULID-style keys and SHA-256 hashes.
3. Sync the rasterized PNG/JPG files directly to **MinIO S3** (`s3://emdash-media`) and upsert metadata rows into PostgreSQL `media`.

### 2.2 Switching EmDash to `s3()` + `persistence.enabled: false`
In `astro.config.mjs`, selecting `s3()` at runtime via `EMDASH_STORAGE=s3` (backed by `@aws-sdk/client-s3` and `S3_ENDPOINT` / `S3_BUCKET` env vars) removes `/data` volume mounts completely:

```js
const storageEngine = (process.env['EMDASH_STORAGE'] ?? "local").toLowerCase();
const emdashStorage =
  storageEngine === "s3"
    ? s3()
    : local({ directory: "./uploads", baseUrl: "/_emdash/api/media/file" });
```

And in `src/middleware.ts`, exempting `/_emdash/api/media/file/` from `Cache-Control: private, no-store` allows CloudFront and browsers to respect `public, max-age=31536000, immutable`.

---

## 3. Operational Results

1. **Zero Image Assets in Container Image**: `dist/client/` and `public/` contain zero article images or diagrams.
2. **True Stateless Pods**: With `persistence.enabled: false` and `node.longhorn.io/manage` removed, the web Deployment schedules freely and supports rolling updates.
3. **Immutable Edge Caching**: All thumbnails and diagrams serve `200 OK` with `Content-Disposition: inline` and `max-age=31536000, immutable` across both internal and CDN endpoints:

```text
$ curl -sI https://www.example.com/_emdash/api/media/file/thumb-homelab-k3s-audit-hardening-zero-downtime.jpg
HTTP/2 200
content-type: image/jpeg
cache-control: public, max-age=31536000, immutable
content-disposition: inline
x-cache: Hit from cloudfront
```
"""
    },
    "cnpg-barman-cloud-plugin-migration-sequential-backups": {
        "title": "CNPG Barman Cloud Plugin & Sequential Backups",
        "excerpt": "Migrate 11 PostgreSQL clusters off deprecated barmanObjectStore to CNPG Barman Cloud Plugin v0.16.0 with zero downtime and sequential backup queues.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["infrastructure"],
            "tag": ["backup", "kubernetes"]
        },
        "markdown": """## 1. Moving Off Deprecated `barmanObjectStore`

CloudNativePG (`CNPG`) deprecated its built-in `.spec.backup.barmanObjectStore` configuration in favor of the external **Barman Cloud Plugin** (`plugin-barman-cloud`, configured via `ObjectStore` CRDs).

When managing 11 separate PostgreSQL clusters (staging and production databases across auth, blog, PKI, CTI, and observability apps), migrating requires two guarantees:
1. **Zero Database Downtime**: Existing primaries must stay `Cluster in healthy state` while switching WAL archiving and scheduled backups to the plugin.
2. **No Concurrent Backup I/O Storms**: Firing 11 base backups simultaneously on a homelab cluster saturates storage IOPS and WAN/S3 bandwidth.

---

## 2. Barman Cloud Plugin `v0.16.0` + Sequential Orchestrator

![CNPG Barman Cloud Plugin v0.16.0 Migration and Sequential Backup Flow](/_emdash/api/media/file/diag-cnpg-barman-cloud-plugin-migration-sequential-backups.png)

### 2.1 `ObjectStore` CRD per Namespace
After deploying `plugin-barman-cloud:v0.16.0` into `cnpg-system` (guarded with `kubernetes.io/arch: amd64`), each database namespace defines an `ObjectStore` pointing to MinIO:

```yaml
apiVersion: barmancloud.cnpg.io/v1
kind: ObjectStore
metadata:
  name: minio-store
spec:
  configuration:
    destinationPath: "s3://cnpg-backup/app-prod/"
    endpointURL: "http://minio.minio.svc.cluster.local:9000"
    s3Credentials:
      accessKeyId:
        name: cnpg-backup-secret
        key: ACCESS_KEY_ID
      secretAccessKey:
        name: cnpg-backup-secret
        key: SECRET_ACCESS_KEY
```

The `Cluster` spec then swaps `barmanObjectStore` for `.spec.plugins`:

```yaml
plugins:
  - name: barman-cloud.cloudnative-pg.io
    isWALArchiver: true
    parameters:
      barmanObjectName: minio-store
```

### 2.2 `Concurrency: 1` Sequential Backup CronJob
For weekly full base backups, a single orchestrator CronJob iterates through all 11 clusters **one at a time**, creating a `Backup` CR with `spec.method: plugin` and waiting for `phase == completed` before starting the next cluster:

```text
$ kubectl get objectstores.barmancloud.cnpg.io -A
NAMESPACE         NAME          AGE
app-prod          minio-store   40h
app-stg           minio-store   40h
blog-prod         minio-store   40h
blog-stg          minio-store   40h
keycloak          minio-store   40h
pki               minio-store   40h
... (11 namespaces total)

$ kubectl get backups.postgresql.cnpg.io -A --sort-by=.metadata.creationTimestamp
NAMESPACE    NAME                              CLUSTER       STATUS
blog-prod    backup-blog-db-20261205-170458    blog-db       completed
keycloak     backup-pg-keycloak-170831         pg-keycloak   completed
pki          backup-pg-step-ca-170917          pg-step-ca    completed
app-prod     backup-app-db-174620              app-db        completed
```

---

## 3. Key Takeaways

1. **Validate end-to-end on one staging cluster first**: Confirm a `method: plugin` `Backup` CR reaches `completed` and WAL segments appear in MinIO before rolling across all 11 clusters.
2. **Guard plugin controllers with `arch: amd64`**: Prevent sidecar or plugin pods from landing on constrained ARM64 nodes during rollouts.
3. **Keep `Concurrency: 1` for base backups**: Continuous WAL archiving handles daily RPO, while sequential weekly base backups protect cluster I/O stability.
"""
    },
    "cilium-gateway-api-tailscale-envoy-kernel-rp-filter": {
        "title": "Cilium Gateway API over Tailscale: Kernel Traps",
        "excerpt": "Migrating k3s from Traefik to Cilium Gateway API over Tailscale: debugging SYN-RECV drops from src_valid_mark, rp_filter, fwmark 0x200, and ModSecurity.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["infrastructure", "security"],
            "tag": ["kubernetes", "waf", "security"]
        },
        "markdown": """## 1. Executive Summary: Why We Walked Away from the Old Stack

For a long time, our 4-node bare-metal k3s cluster carried an extra layer of accidental complexity: an outer Nginx + ModSecurity reverse proxy at the cloud edge, followed by a WireGuard/Tailscale mesh hop, followed by **Traefik v3** inside Kubernetes (`IngressRoute`, `Middleware`, `ServersTransport`), plus an unattached 6-Pod + 2 GiB **CrowdSec** deployment sitting in `simulation: true` mode without blocking a single request.

On paper, having a dedicated in-cluster Ingress controller sounded standard. In practice, it meant:
- **Duplicated routing & split security ownership**: Public path blocks (`!PathPrefix('/_emdash/admin')`, `block-admin` middleware) lived in Traefik CRDs while the outer Nginx proxy already inspected every public request.
- **Vendor-locked CRDs & extra proxy hops**: Every new service required Traefik-specific `IngressRoute` and `ServersTransport` manifests, plus `kube-proxy` iptables DNAT chains in front of Traefik pods.
- **Wasted memory on constrained hardware**: Running Traefik + 6 unused CrowdSec pods on a homelab cluster with 6–32 GiB nodes ate precious RAM for zero real security gain.

We executed a 4-phase migration to **Cilium Gateway API** (`Gateway` / `HTTPRoute` / `BackendTLSPolicy` via `cilium-envoy` with `hostNetwork: true` and `kubeProxyReplacement: true`) while consolidating all public boundary blocking into **ModSecurity v3 `phase:1` rules (`900101–900105`)** on the outer gateway (`edge-gw-01`).

```
[Before]
  CDN Edge ─▶ Outer Nginx/ModSec ─▶ Tailscale ─▶ Traefik (IngressRoute + block-admin) ─▶ Pods
                                                     └─ + kube-proxy iptables + unused CrowdSec (6 Pods)

[After]
  CDN Edge ─▶ Outer Nginx/ModSec (phase:1 900101-900105) ─▶ Tailscale ─▶ Cilium Envoy (Gateway API) ─▶ Pods
                                                                             └─ eBPF KPR + Native CNP
```

![Cilium Gateway API over Tailscale Kernel Packet Path](/_emdash/api/media/file/diag-cilium-gateway-api-tailscale-envoy-kernel-rp-filter.png)

During live cutover, external Tailscale clients (`100.64.0.10` / `100.64.0.30`) hitting `100.64.0.20:443` (`node-cp-01`) stalled completely in `SYN-RECV`. Tracing the Linux kernel FIB lookup revealed **four subtle kernel and policy-routing traps** where Tailscale's `src_valid_mark=1` and routing table `52` collided with Cilium Envoy's transparent socket mark (`0x200`) and egress mark (`0x80a00`).

---

## 2. Before vs. After: What Exactly Changed

| Layer | Before (Legacy Stack) | After (Unified Cilium Gateway API) |
| :--- | :--- | :--- |
| **In-Cluster L7 Routing** | Traefik v3 (`IngressRoute` / `Middleware` / `ServersTransport` CRDs) | Kubernetes-standard **Gateway API** (`Gateway` / `HTTPRoute` / `BackendTLSPolicy`) via `cilium-envoy` |
| **Public Admin Isolation** | Split across Traefik `!PathPrefix` / `block-admin` & edge Nginx | **Unified at outer `edge-gw-01` ModSecurity v3 `phase:1`** (`900101–900105`) → `403` + SIEM `MODSEC_BLOCK` |
| **Internal VPN Routes** | Same Traefik CRDs with brittle path-negation rules | Clean `HTTPRoute` manifests behind WireGuard/Headscale ACLs (zero external reachability) |
| **Service Load Balancing** | Embedded `kube-proxy` (`KUBE-SERVICES` iptables chains) | **Cilium eBPF Kube-Proxy Replacement** (`kubeProxyReplacement: true`, `disable-kube-proxy: true`) |
| **HTTPS Backend Verification** | Traefik `ServersTransport` (`insecureSkipVerify` workarounds) | Standard **`BackendTLSPolicy`** (`gateway.networking.k8s.io/v1`) with explicit CA `ConfigMap` |
| **ACME Internal TLS** | `cert-manager` Ingress/Traefik solver | `cert-manager` `config.gatewayAPI.enabled: true` + `step-ca-issuer` `gatewayHTTPRoute` solver |
| **Cluster WAF / IPS Sprawl** | Unattached CrowdSec (6 Pods + 2 GiB PVC, `simulation: true`) | Removed from cluster; outer-edge behavioral auto-BAN planned cleanly at the perimeter |
| **Pod NetworkPolicy** | Hardcoded `app.kubernetes.io/name: traefik` pod selectors | Native Cilium `fromEntities: [ingress]` / `toEntities: [ingress, host, remote-node]` |

---

## 3. Why We Changed It: Single Responsibility per Layer

The real breakthrough of this migration is not just swapping one proxy binary for another—it is **drawing crisp architectural boundaries** where every layer does exactly one job and owns it completely:

1. **Perimeter Defense Belongs at the Perimeter**: By enforcing `900101–900105` in ModSecurity `phase:1` on `edge-gw-01`, malicious admin probes (`/_emdash/admin`, `/threat/admin`, `/threat/api/*`, non-GET methods, dot-segment traversals) are terminated **before they ever cross the WireGuard mesh** into the Kubernetes cluster. We avoid paying AWS WAFv2 per-rule fees while `modsec_audit.log` feeds directly into our Wazuh SIEM.
2. **Closed Mesh Access Needs Zero Regex Gymnastics**: Internal endpoints (`*.example.internal`) are unreachable from the public internet thanks to Tailscale + Headscale ACLs. Stripping `!PathPrefix` hacks out of internal routes makes every `HTTPRoute` trivial to read, audit, and maintain.
3. **Standard Kubernetes APIs Over Vendor Lock-In**: Moving from `traefik.io/v1alpha1` CRDs to `gateway.networking.k8s.io/v1` (`Gateway`, `HTTPRoute`, `BackendTLSPolicy`) means our routing manifests follow the upstream Kubernetes standard—implemented directly by our CNI (`cilium-envoy`) with zero extra controller pods.

---

## 4. Cilium Gateway API Architecture & Zero-Downtime Prep

Before flipping traffic, we prepared four platform invariants:

1. **Gateway API `v1.5.0` Experimental CRDs**: Cilium `v1.20.5` requires `tlsroutes` and `referencegrants v1`, so we applied `experimental-install.yaml` with `--server-side --force-conflicts`.
2. **Pre-staged `CiliumNetworkPolicy` Rules**: Added `fromEntities: [ingress]` (and `toEntities: [ingress, host, remote-node]` for internal hairpinning) to all 17 CNPs *before* removing Traefik.
3. **TLS Backend Verification (`BackendTLSPolicy`)**: Services speaking HTTPS internally (such as `siem-dashboard.siem.svc.cluster.local:5601`) use `BackendTLSPolicy` (`gateway.networking.k8s.io/v1`) referencing a CA `ConfigMap` instead of insecure skip-verify annotations.
4. **`cert-manager` + `step-ca` ACME HTTP-01**: Enabled `config.gatewayAPI.enabled: true` in `cert-manager` and switched `ClusterIssuer/step-ca-issuer` to the `gatewayHTTPRoute` solver targeting `gateway-system/lab-gateway`.

---

## 5. Deep-Dive: The 4 Linux Kernel & Policy-Routing Traps

### Trap 1: Local Pod Return Traffic `503` (`lxc*.accept_local = 0`)
When `kubeProxyReplacement: true` and `bpf.hostLegacyRouting: true` are active, `CILIUM_PRE_mangle` matches `-m socket --transparent` and stamps packets with `MARK 0x200`:

```
-A CILIUM_PRE_mangle ! -o lo -m socket --transparent -m mark ! --mark 0xe00/0xf00 \
  -m mark ! --mark 0x800/0xf00 -j MARK --set-xmark 0x200/0xffffffff
```

Linux `ip rule 9` routes `fwmark 0x200/0xf00` to `table 2004` (`local default dev lo`). When a local pod's `lxc*` veth interface sent `SYN, ACK` back to Envoy, `net.ipv4.conf.lxc*.accept_local = 0` caused the kernel to drop it as a martian packet, returning HTTP `503` from Envoy.

**Fix**: Set `net.ipv4.conf.all.accept_local = 1` and `net.ipv4.conf.default.accept_local = 1` (plus existing interfaces).

### Trap 2: External Tailscale `SYN-RECV` Hang (`src_valid_mark=1` + `tailscale0.rp_filter=1`)
Even after setting `accept_local = 1` on every interface—including `tailscale0`—external requests from `edge-gw-01` (`100.64.0.10`) or `workstation` (`100.64.0.30`) to `100.64.0.20:443` still hung in `SYN-RECV`:

```bash
$ ss -tnp state syn-recv
Recv-Q Send-Q Local Address:Port Peer Address:Port
0      0         100.64.0.20:443  100.64.0.10:51422   # edge-gw-01
0      0         100.64.0.20:443  100.64.0.30:44270   # workstation

$ ip route get 100.64.0.20 from 100.64.0.10 iif tailscale0 mark 0x200
RTNETLINK answers: Invalid argument
```

Why did `ip route get` return `EINVAL` when `accept_local` was already `1`? Inspecting `sysctl` revealed the exact interaction:

```ini
net.ipv4.conf.all.src_valid_mark = 1      # Set by Tailscale
net.ipv4.conf.all.rp_filter = 0
net.ipv4.conf.default.rp_filter = 1
net.ipv4.conf.tailscale0.rp_filter = 1    # Inherited from default!
```

1. Client sends `SYN` over `tailscale0` → no transparent socket exists yet → reaches `cilium-envoy` → Envoy replies `SYN-ACK`.
2. Client sends `ACK` + `GET /` over `tailscale0` → `SYN-RECV` transparent socket now exists → `CILIUM_PRE_mangle` marks the `ACK` with `MARK 0x200`.
3. Because Tailscale enables `net.ipv4.conf.all.src_valid_mark = 1`, Linux `__fib_validate_source()` includes `skb->mark` (`0x200`) in the reverse-path lookup.
4. That lookup hits `ip rule 9` → `table 2004 (local default dev lo)`. Strict `tailscale0.rp_filter = 1` checks `dev lo != tailscale0` and rejects the `ACK` with `-EXDEV` (`Invalid argument`).
5. Cilium automatically sets `rp_filter = 0` on `cilium_*` and `lxc*` interfaces (which is why local pod traffic started working after Trap 1), but it never touches `tailscale0`.

**Fix**: Because Linux computes `IN_DEV_RPFILTER = max(all.rp_filter, iface.rp_filter)`, **`net.ipv4.conf.all.rp_filter` MUST stay `0`** (preserving `0` on `cilium_*`/`lxc*`), while `default` and `tailscale0` use Loose RPF (`2`):

```ini
# /etc/sysctl.d/99-cilium-gateway-accept-local.conf
net.ipv4.conf.all.accept_local = 1
net.ipv4.conf.default.accept_local = 1
net.ipv4.conf.all.rp_filter = 0
net.ipv4.conf.default.rp_filter = 2
```

Because `tailscale0` can be recreated after `systemd-sysctl` runs at boot, our systemd helper (`cilium-tailscale-vxlan-rule.sh`) also enforces `tailscale0/accept_local = 1` and `tailscale0/rp_filter = 2` on startup/restart.

Immediately after `sysctl -w net.ipv4.conf.tailscale0.rp_filter=2`, the kernel route lookup succeeded:

```bash
$ ip route get 100.64.0.20 from 100.64.0.10 iif tailscale0 mark 0x200
local 100.64.0.20 from 100.64.0.10 dev lo table 2004 mark 0x200
    cache <local> iif tailscale0
```

### Trap 3: Envoy Egress (`fwmark 0x80a00`) Hijacked by Tailscale `ip rule 5210`
Cilium Envoy (`hostNetwork: true`) stamps outbound replies with `0x800/0xc00` (`0x00080a00`). Bit `0x80000` collides with Tailscale's policy rule `5210: from all fwmark 0x80000/0xff0000 lookup main`, routing CGNAT (`100.64.0.0/10`) replies out the physical NIC (`enp1s0`) instead of `tailscale0`.

**Fix**: Add `ip rule 5201` alongside our existing VXLAN `ip rule 5200`:

```bash
ip -4 rule add to 100.64.0.0/10 ipproto udp dport 8472 lookup 52 priority 5200
ip -4 rule add to 100.64.0.0/10 fwmark 0x800/0xc00 lookup 52 priority 5201
```

### Trap 4: Zombie `KUBE-*` iptables Chains After `--disable-kube-proxy`
Even after disabling embedded `kube-proxy` and enabling Cilium `kubeProxyReplacement: true`, stale `KUBE-SERVICES` chains in `iptables-nat` continued DNATing `100.64.0.20:80/443` to the scaled-down Traefik pod IP. Flushing and deleting legacy `KUBE-*` chains on all 4 nodes immediately cleared the phantom DNAT (`iptables-save -t nat | grep -c '^:KUBE-'` → `0`).

---

## 6. Why This Architecture Feels So Good in Production

Once the four kernel traps were solved and codified in Ansible (`/etc/sysctl.d/99-cilium-gateway-accept-local.conf` + `cilium-tailscale-vxlan-rule.service`), the operational payoff was immediate:

- **Fewer moving parts, lower footprint**: Retiring Traefik, `kube-proxy` iptables chains, and 6 idle CrowdSec pods eliminated an entire layer of controllers, PVCs, and duplicate CRDs without sacrificing a single capability.
- **Crystal-clear security & observability**: Public `403` policy lives in one place (`edge-gw-01` ModSecurity → Wazuh `MODSEC_BLOCK`), pod-level L3/L4/L7 enforcement lives in Cilium eBPF + Hubble (`fromEntities: [ingress]`), and internal certificate issuance works natively via `gatewayHTTPRoute` in **22 seconds**.
- **Deterministic, repeatable IaC**: Every kernel requirement (`accept_local=1`, `all.rp_filter=0`, `tailscale0.rp_filter=2`, `ip rule 5200/5201`) is declaratively enforced across all nodes, surviving reboots and Tailscale interface restarts alike.

---

## 7. Verification & GitOps Coexistence

After uninstalling the `traefik` controller Helm release—while intentionally keeping `traefik-crds` (0 CPU/RAM) so ArgoCD charts that still render `IngressRoute` CRDs remain `Synced / Healthy`—every check passed:

- **Public Web Security Gate (`--env prod --via-public`)**: `4 profiles, 31 checks, 0 failures` (confirming `403` blocks on `/_emdash/admin`, `/threat/admin`, `/threat/api/*`, non-GET methods, and dot-segment bypasses at `edge-gw-01` ModSecurity).
- **Staging Web Security Gate (`--env stg`)**: `3 profiles, 18 checks, 0 failures` (strict CSP, nonce rotation, security headers, XSS checks).
- **ACME HTTP-01 via `lab-gateway`**: Test certificate issued by `step-ca-issuer` in **22 seconds** (`READY: True`).
- **All `CiliumNetworkPolicy` objects**: `VALID: True` across all namespaces with zero `app.kubernetes.io/name: traefik` selectors remaining.
"""
    }
}


