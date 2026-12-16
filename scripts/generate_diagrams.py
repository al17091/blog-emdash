#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Generate 21 anonymized engineering SVG diagrams + 16 bespoke 16:10 thumbnail covers into uploads/svg-staging/."""

import html
import os

STAGING_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "uploads", "svg-staging"))
OUT_DIR = os.path.join(STAGING_DIR, "diagrams")
THUMB_DIR = os.path.join(STAGING_DIR, "thumbnails")

C_BG = "#0f172a"
C_CARD = "#1e293b"
C_CARD2 = "#162032"
C_BORDER = "#334155"
C_TEXT = "#f8fafc"
C_MUTED = "#94a3b8"
C_CYAN = "#38bdf8"
C_INDIGO = "#818cf8"
C_GREEN = "#34d399"
C_AMBER = "#fbbf24"
C_RED = "#f87171"


def esc(s: str) -> str:
    return html.escape(str(s), quote=True)


def svg_wrap(w: int, h: int, title: str, subtitle: str, body: str) -> str:
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="100%" role="img" aria-label="{esc(title)}">
  <defs>
    <marker id="arr-cyan" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
      <path d="M0,1 L7,4 L0,7 Z" fill="{C_CYAN}"/>
    </marker>
    <marker id="arr-green" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
      <path d="M0,1 L7,4 L0,7 Z" fill="{C_GREEN}"/>
    </marker>
    <marker id="arr-amber" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
      <path d="M0,1 L7,4 L0,7 Z" fill="{C_AMBER}"/>
    </marker>
    <marker id="arr-red" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
      <path d="M0,1 L7,4 L0,7 Z" fill="{C_RED}"/>
    </marker>
    <marker id="arr-indigo" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">
      <path d="M0,1 L7,4 L0,7 Z" fill="{C_INDIGO}"/>
    </marker>
    <linearGradient id="bg-grad" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0%" stop-color="#0f172a"/>
      <stop offset="100%" stop-color="#111827"/>
    </linearGradient>
  </defs>
  <rect width="{w}" height="{h}" rx="14" fill="url(#bg-grad)" stroke="{C_BORDER}" stroke-width="1.5"/>
  <text x="32" y="42" font-family="Inter, system-ui, -apple-system, sans-serif" font-size="20" font-weight="700" fill="{C_TEXT}">{esc(title)}</text>
  <text x="32" y="66" font-family="Inter, system-ui, -apple-system, sans-serif" font-size="13" fill="{C_MUTED}">{esc(subtitle)}</text>
  <line x1="32" y1="80" x2="{w - 32}" y2="80" stroke="{C_BORDER}" stroke-width="1"/>
  {body}
</svg>
'''


def card(x, y, w, h, title, lines, accent=C_CYAN, fill=C_CARD, badge_text=None):
    parts = [
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="{fill}" stroke="{accent}" stroke-width="1.5"/>',
        f'<rect x="{x}" y="{y}" width="{w}" height="6" rx="3" fill="{accent}" opacity="0.85"/>',
        f'<text x="{x + 14}" y="{y + 28}" font-family="Inter, system-ui, sans-serif" font-size="14" font-weight="700" fill="{C_TEXT}">{esc(title)}</text>',
    ]
    if badge_text:
        bw = max(56, len(badge_text) * 7 + 16)
        bx = x + w - bw - 10
        parts.append(f'<rect x="{bx}" y="{y + 12}" width="{bw}" height="20" rx="10" fill="{accent}" opacity="0.18"/>')
        parts.append(f'<text x="{bx + bw/2}" y="{y + 26}" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="11" font-weight="600" fill="{accent}">{esc(badge_text)}</text>')
    cy = y + 50
    for ln in lines:
        parts.append(f'<text x="{x + 14}" y="{cy}" font-family="Inter, system-ui, sans-serif" font-size="12" fill="{C_MUTED}">{esc(ln)}</text>')
        cy += 18
    return "\n  ".join(parts)


def arrow(x1, y1, x2, y2, color=C_CYAN, marker="arr-cyan", label="", dashed=False, lx=None, ly=None):
    dash = ' stroke-dasharray="6,4"' if dashed else ""
    out = f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="2"{dash} marker-end="url(#{marker})"/>'
    if label:
        tx = lx if lx is not None else (x1 + x2) / 2
        ty = ly if ly is not None else (y1 + y2) / 2 - 7
        out += f'\n  <text x="{tx}" y="{ty}" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="11" fill="{color}">{esc(label)}</text>'
    return out


def flow_diagram(title, subtitle, steps, footer="", w=960, h=360):
    """Generic clean horizontal 3-to-5 stage pipeline diagram."""
    n = len(steps)
    margin = 32
    gap = 28
    cw = int((w - 2 * margin - gap * (n - 1)) / n)
    ch = 165
    y = 105
    parts = []
    for i, st in enumerate(steps):
        x = margin + i * (cw + gap)
        parts.append(card(x, y, cw, ch, st["title"], st["lines"], accent=st.get("color", C_CYAN), badge_text=st.get("badge")))
        if i < n - 1:
            parts.append(arrow(x + cw + 2, y + ch / 2, x + cw + gap - 2, y + ch / 2,
                               color=st.get("arrow_color", C_CYAN), marker=st.get("marker", "arr-cyan"),
                               label=st.get("arrow_label", "")))
    if footer:
        parts.append(f'<rect x="32" y="{h - 62}" width="{w - 64}" height="40" rx="8" fill="{C_CARD2}" stroke="{C_BORDER}"/>')
        parts.append(f'<text x="{w/2}" y="{h - 38}" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="12" fill="{C_GREEN}">{esc(footer)}</text>')
    return svg_wrap(w, h, title, subtitle, "\n  ".join(parts))


def compare_diagram(title, subtitle, left, right, footer="", w=960, h=400):
    """Before/After or Anti-Pattern vs Idiomatic comparison diagram."""
    parts = [
        card(32, 102, 420, 210, left["title"], left["lines"], accent=left.get("color", C_RED), badge_text=left.get("badge", "BEFORE")),
        arrow(458, 207, 502, 207, color=C_GREEN, marker="arr-green", label="FIX"),
        card(508, 102, 420, 210, right["title"], right["lines"], accent=right.get("color", C_GREEN), badge_text=right.get("badge", "AFTER")),
    ]
    if footer:
        parts.append(f'<rect x="32" y="{h - 64}" width="{w - 64}" height="42" rx="8" fill="{C_CARD2}" stroke="{C_BORDER}"/>')
        parts.append(f'<text x="{w/2}" y="{h - 39}" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="12" fill="{C_CYAN}">{esc(footer)}</text>')
    return svg_wrap(w, h, title, subtitle, "\n  ".join(parts))


def _motif_svg(motif: str, accent: str) -> str:
    """Clean geometric vector motif for the right side of 1280x800 thumbnail covers."""
    if motif == "mesh":
        # Node/packet mesh for Cilium/Traefik/Networking
        nodes = [(955, 250), (1120, 210), (1165, 385), (1015, 495), (900, 390), (1060, 345)]
        edges = [(0, 1), (1, 2), (2, 3), (3, 4), (4, 0), (0, 5), (1, 5), (2, 5), (3, 5), (4, 5)]
        parts = [f'<circle cx="1040" cy="360" r="185" fill="{accent}" opacity="0.06" stroke="{accent}" stroke-width="1" stroke-dasharray="6,6"/>']
        for a, b in edges:
            x1, y1 = nodes[a]
            x2, y2 = nodes[b]
            parts.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{accent}" stroke-width="2" opacity="0.55"/>')
        for idx, (nx, ny) in enumerate(nodes):
            r = 22 if idx == 5 else 15
            parts.append(f'<circle cx="{nx}" cy="{ny}" r="{r}" fill="#0f172a" stroke="{accent}" stroke-width="2.5"/>')
            parts.append(f'<circle cx="{nx}" cy="{ny}" r="{6 if idx == 5 else 4}" fill="{accent}"/>')
        return "\n  ".join(parts)
    if motif == "shield":
        # Concentric security layers + lock core
        return "\n  ".join([
            f'<circle cx="1045" cy="365" r="175" fill="{accent}" opacity="0.06"/>',
            f'<path d="M1045,195 L1175,248 L1175,368 C1175,455 1118,515 1045,548 C972,515 915,455 915,368 L915,248 Z" fill="#0f172a" stroke="{accent}" stroke-width="2.5" opacity="0.9"/>',
            f'<path d="M1045,235 L1138,274 L1138,364 C1138,430 1096,476 1045,502 C994,476 952,430 952,364 L952,274 Z" fill="{accent}" opacity="0.12" stroke="{accent}" stroke-width="1.5" stroke-dasharray="5,5"/>',
            f'<rect x="1015" y="348" width="60" height="48" rx="8" fill="#1e293b" stroke="{accent}" stroke-width="2"/>',
            f'<path d="M1028,348 L1028,330 C1028,318 1062,318 1062,330 L1062,348" fill="none" stroke="{accent}" stroke-width="2.5"/>',
            f'<circle cx="1045" cy="372" r="6" fill="{accent}"/>',
        ])
    if motif == "stack":
        # Stacked storage/VM/backup layers
        return "\n  ".join([
            f'<circle cx="1045" cy="365" r="175" fill="{accent}" opacity="0.06"/>',
            f'<rect x="910" y="220" width="270" height="68" rx="12" fill="#0f172a" stroke="{accent}" stroke-width="2"/>',
            f'<rect x="930" y="244" width="120" height="10" rx="5" fill="{accent}" opacity="0.7"/>',
            f'<circle cx="1148" cy="254" r="8" fill="{accent}"/>',
            f'<rect x="910" y="316" width="270" height="68" rx="12" fill="#0f172a" stroke="{accent}" stroke-width="2"/>',
            f'<rect x="930" y="340" width="150" height="10" rx="5" fill="{accent}" opacity="0.5"/>',
            f'<circle cx="1148" cy="350" r="8" fill="{accent}" opacity="0.75"/>',
            f'<rect x="910" y="412" width="270" height="68" rx="12" fill="#0f172a" stroke="{accent}" stroke-width="2"/>',
            f'<rect x="930" y="436" width="95" height="10" rx="5" fill="{accent}" opacity="0.35"/>',
            f'<circle cx="1148" cy="446" r="8" fill="{accent}" opacity="0.5"/>',
            f'<line x1="1045" y1="288" x2="1045" y2="316" stroke="{accent}" stroke-width="2" stroke-dasharray="4,3"/>',
            f'<line x1="1045" y1="384" x2="1045" y2="412" stroke="{accent}" stroke-width="2" stroke-dasharray="4,3"/>',
        ])
    # Default: "pulse" (telemetry/tracing/orchestration)
    return "\n  ".join([
        f'<circle cx="1045" cy="365" r="175" fill="{accent}" opacity="0.06"/>',
        f'<rect x="895" y="235" width="300" height="250" rx="16" fill="#0f172a" stroke="{accent}" stroke-width="2"/>',
        f'<line x1="920" y1="275" x2="1170" y2="275" stroke="{C_BORDER}" stroke-width="1"/>',
        f'<circle cx="928" cy="255" r="5" fill="{C_RED}"/>',
        f'<circle cx="946" cy="255" r="5" fill="{C_AMBER}"/>',
        f'<circle cx="964" cy="255" r="5" fill="{C_GREEN}"/>',
        f'<polyline points="920,415 965,415 990,340 1020,445 1055,310 1090,395 1125,365 1170,365" fill="none" stroke="{accent}" stroke-width="3.5" stroke-linejoin="round" stroke-linecap="round"/>',
        f'<rect x="920" y="300" width="90" height="12" rx="6" fill="{accent}" opacity="0.25"/>',
        f'<rect x="920" y="452" width="160" height="8" rx="4" fill="{C_BORDER}"/>',
    ])


def thumbnail_svg(badge: str, title_lines: list, subtitle: str, tags: list, accent: str, motif: str) -> str:
    """Render a clean 1280x800 (16:10) dark-slate editorial thumbnail cover."""
    w, h = 1280, 800
    parts = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" width="{w}" height="{h}">',
        "<defs>",
        '  <linearGradient id="t-bg" x1="0" y1="0" x2="1" y2="1">',
        '    <stop offset="0%" stop-color="#0b1120"/>',
        '    <stop offset="100%" stop-color="#111827"/>',
        "  </linearGradient>",
        f'  <radialGradient id="t-glow" cx="0.82" cy="0.45" r="0.48">',
        f'    <stop offset="0%" stop-color="{accent}" stop-opacity="0.22"/>',
        f'    <stop offset="100%" stop-color="{accent}" stop-opacity="0"/>',
        "  </radialGradient>",
        '  <pattern id="t-grid" width="40" height="40" patternUnits="userSpaceOnUse">',
        '    <path d="M 40 0 L 0 0 0 40" fill="none" stroke="#1e293b" stroke-width="1"/>',
        "  </pattern>",
        "</defs>",
        f'<rect width="{w}" height="{h}" fill="url(#t-bg)"/>',
        f'<rect width="{w}" height="{h}" fill="url(#t-grid)" opacity="0.65"/>',
        f'<rect width="{w}" height="{h}" fill="url(#t-glow)"/>',
        f'<rect x="0" y="0" width="{w}" height="6" fill="{accent}"/>',
        _motif_svg(motif, accent),
    ]

    # Category pill
    bw = max(140, len(badge) * 11 + 36)
    parts.append(f'<rect x="72" y="92" width="{bw}" height="38" rx="19" fill="{accent}" opacity="0.16" stroke="{accent}" stroke-width="1.5"/>')
    parts.append(f'<text x="{72 + bw / 2}" y="116" text-anchor="middle" font-family="Ubuntu Sans, DejaVu Sans, sans-serif" font-size="16" font-weight="700" letter-spacing="1.2" fill="{accent}">{esc(badge.upper())}</text>')

    # Headline (max 3 lines, left column width <= 760px)
    ty = 215
    for line in title_lines[:3]:
        parts.append(f'<text x="72" y="{ty}" font-family="Ubuntu Sans, DejaVu Sans, sans-serif" font-size="52" font-weight="700" fill="{C_TEXT}">{esc(line)}</text>')
        ty += 68

    # Subtitle
    sy = ty + 24
    parts.append(f'<text x="72" y="{sy}" font-family="Ubuntu Sans, DejaVu Sans, sans-serif" font-size="24" fill="{C_MUTED}">{esc(subtitle)}</text>')

    # Bottom divider + tag pills
    parts.append(f'<line x1="72" y1="640" x2="820" y2="640" stroke="{C_BORDER}" stroke-width="1.5"/>')
    tx = 72
    for tag in tags[:3]:
        tw = max(100, len(tag) * 11 + 32)
        parts.append(f'<rect x="{tx}" y="672" width="{tw}" height="40" rx="8" fill="#1e293b" stroke="{C_BORDER}" stroke-width="1.5"/>')
        parts.append(f'<text x="{tx + tw / 2}" y="698" text-anchor="middle" font-family="Ubuntu Mono, DejaVu Sans Mono, monospace" font-size="16" fill="{C_TEXT}">{esc(tag)}</text>')
        tx += tw + 16

    parts.append("</svg>")
    return "\n".join(parts)


def build_all():
    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(THUMB_DIR, exist_ok=True)
    files = {}

    # 1-2. NEW Article: homelab-k3s-audit-hardening
    files["homelab-k3s-audit-topology.svg"] = svg_wrap(
        960, 440,
        "4-Node Heterogeneous k3s Topology & Memory Governance",
        "Architecture guards (amd64), soft nodeAffinity (weight 100), CoreDNS/Alertmanager HA, and swap elimination",
        "\n  ".join([
            card(32, 100, 215, 220, "ctrl-01", [
                "Control Plane | 30Gi / 28vCPU",
                "• etcd + k3s API (defrag 296MB)",
                "• Local LLM (4Gi / 3.5Gi)",
                "• Wazuh SIEM + Tempo (2Gi)",
                "• Router VM (3Gi cap)",
                "• Swap flushed: 614Mi -> 0B",
            ], accent=C_INDIGO, badge_text="amd64"),
            card(262, 100, 215, 220, "worker-01", [
                "Primary | 31Gi / 8vCPU",
                "• Prometheus (15GB local)",
                "• Loki (1536Mi + 256Mi)",
                "• Research VMs + CoreDNS #1",
                "• CNPG Primaries + Registry",
                "• Image GC: 70% / 55%",
            ], accent=C_CYAN, badge_text="amd64"),
            card(492, 100, 215, 220, "worker-02", [
                "Auxiliary | 5.5Gi / 4vCPU",
                "• CoreDNS #2 (HPA min: 2)",
                "• Alertmanager #2 + Registry",
                "• CrowdSec LAPI (soft aff.)",
                "• Staging DBs (soft aff.)",
                "• Longhorn sched: disabled",
            ], accent=C_GREEN, badge_text="amd64"),
            card(722, 100, 206, 220, "edge-arm64", [
                "Constrained | 3.8Gi / SD",
                "• No OBI / virt-handler",
                "• No Trivy scanJobs",
                "• No CNPG database pods",
                "• MagicDNS-only resolv.conf",
                "• Lightweight agents only",
            ], accent=C_AMBER, badge_text="arm64"),
            f'<rect x="32" y="344" width="896" height="72" rx="10" fill="{C_CARD2}" stroke="{C_BORDER}"/>',
            f'<text x="48" y="372" font-family="Inter, sans-serif" font-size="13" font-weight="700" fill="{C_GREEN}">Key Governance Invariants Applied Across All 36 Namespaces:</text>',
            f'<text x="48" y="396" font-family="JetBrains Mono, monospace" font-size="12" fill="{C_MUTED}">LimitRange defaults + explicit Helm/VM caps | Hard arch=amd64 + Soft hostname affinity | Best-effort Longhorn data locality</text>',
        ])
    )

    files["homelab-k3s-audit-pipelines.svg"] = flow_diagram(
        "Hardened Storage, Backup, Telemetry & GitOps Pipelines",
        "Zero-downtime upgrades, automated Barman Cloud Plugin backups, 40-leaf audit logs, and verified GHCR tags",
        [
            {"title": "Longhorn v1.13", "badge": "STORAGE", "color": C_CYAN, "arrow_label": "Auto-1",
             "lines": ["36 vols upgraded v1.9->v1.13", "9 -> 4 instance-managers", "auto-engine-upgrade-limit: 1", "best-effort locality & balance"]},
            {"title": "CNPG Barman Plugin", "badge": "BACKUP", "color": C_INDIGO, "arrow_label": "S3 WAL",
             "lines": ["11 DB clusters migrated", "plugin-barman-cloud v0.16.0", "ObjectStore CRs -> MinIO", "Sequential backup CronJob"]},
            {"title": "Audit + Wazuh + S3", "badge": "SIEM", "color": C_GREEN, "arrow_label": "30d/90d",
             "lines": ["Request on pods/deploy/ds", "15,864 -> 40 JSON leaves", "OpenSearch ISM 30d delete", "S3 Standard 90d (no Glacier)"]},
            {"title": "ArgoCD Image Updater", "badge": "GITOPS", "color": C_AMBER, "arrow_label": "Sync",
             "lines": ["newest-build strategy", "Verified GHCR tags only", "Eliminates ImagePullBackOff", "CI builds before ArgoCD sync"]},
        ],
        footer="Result: 0 Hubble POLICY_DENIED drops | 0 Wazuh JSON decoder errors | 100% healthy CNPG & Longhorn volumes",
        h=350
    )

    # 3-21. Existing 19 Engineering Articles
    files["defense-in-depth-waf-ips-architecture.svg"] = flow_diagram(
        "Multi-Tier Defense: Coraza WAF, CrowdSec IPS & Wazuh SIEM",
        "Edge WASM inspection, shared LAPI bouncer blocking, and centralized security telemetry",
        [
            {"title": "External Traffic", "badge": "EDGE", "color": C_RED, "arrow_label": "HTTPS",
             "lines": ["Public client requests", "TLS terminated at Traefik", "TLS 1.3 + strict headers"]},
            {"title": "Coraza WASM WAF", "badge": "L7", "color": C_AMBER, "arrow_label": "Allow",
             "lines": ["OWASP CRS v4 ruleset", "SQLi / XSS / RCE scoring", "JSON audit log emitted"]},
            {"title": "CrowdSec Bouncer", "badge": "IPS", "color": C_CYAN, "arrow_label": "Pass",
             "lines": ["Traefik plugin -> LAPI", "Dynamic IP ban decisions", "Community blocklists"]},
            {"title": "Wazuh SIEM", "badge": "DETECT", "color": C_GREEN, "arrow_label": "",
             "lines": ["Aggregates WAF + Hubble", "Correlates k8s audit + Falco", "Alerts via OpenSearch"]},
        ],
        footer="Defense-in-Depth: Malicious payloads blocked at Layer 7 before ever reaching backend pods"
    )

    files["traefik-v3-coraza-wasm-segv-troubleshooting.svg"] = compare_diagram(
        "Fixing Coraza WAF WASM SEGV Crash-Loops in Traefik v3",
        "Isolating Wazero/WASM memory pressure and rule compilation crashes at the ingress proxy",
        {"title": "Unbounded WASM Runtime (SEGV)", "badge": "CRASH", "color": C_RED, "lines": [
            "• Default CRS regex compilation spikes heap",
            "• Concurrent requests exhaust WASM linear memory",
            "• Runtime panics with SIGSEGV (exit 2)",
            "• Traefik pod enters CrashLoopBackOff",
            "• All cluster ingress routes go offline",
        ]},
        {"title": "Tuned CRS + Memory Guardrails", "badge": "STABLE", "color": C_GREEN, "lines": [
            "• Pre-warmed / trimmed CRS rule exclusions",
            "• Explicit Traefik pod memory limits & probes",
            "• DetectionOnly -> staged Active enforcement",
            "• Decoupled CrowdSec bouncer fallback",
            "• Zero SEGV restarts under load tests",
        ]},
        footer="Outcome: Zero Traefik SEGV crash-loops with full OWASP CRS inspection active"
    )

    files["k8s-audit-wazuh-json-decoder-order-size.svg"] = compare_diagram(
        "Ingesting Kubernetes Audit Logs into Wazuh SIEM",
        "Solving 64KB truncation and Wazuh analysisd decoder_order_size=1024 overflows",
        {"title": "RequestResponse Flood (Dropped)", "badge": "ERROR", "color": C_RED, "lines": [
            "• Rule 7 RequestResponse logs full Node/CRD JSON",
            "• Single event reaches 15,864 JSON leaves",
            "• Exceeds decoder_order_size (default 256 / 1024)",
            "• Logs: ERROR: Too many fields for JSON decoder",
            "• Critical RBAC/Pod audit events silently lost",
        ]},
        {"title": "Scoped Metadata + Request Policy", "badge": "CLEAN", "color": C_GREEN, "lines": [
            "• Rule 6b: Request for pods/deploy/ds/cronjobs",
            "• Rule 7: Metadata for generic CRDs & Nodes",
            "• Event leaves drop 15,864 -> ~40 fields",
            "• local_internal_options decoder_order_size=1024",
            "• 0 decoder errors; 100% security rule coverage",
        ]},
        footer="Preserves forensic payload on workload creation while eliminating 100% of JSON decoder drops"
    )

    files["multus-cni-cached-delegates-cosmetic-error.svg"] = flow_diagram(
        "Resolving Multus CNI Delegate Caching Errors in Kubernetes",
        "Why kubelet logs cached delegate errors during pod teardown and how CNI ordering resolves it",
        [
            {"title": "Pod Teardown", "badge": "DEL", "color": C_AMBER, "arrow_label": "CNI DEL",
             "lines": ["Kubelet invokes Multus DEL", "Primary CNI = Cilium", "Secondary = Bridge NAD"]},
            {"title": "Stale Delegate Cache", "badge": "RACE", "color": C_RED, "arrow_label": "Missing",
             "lines": ["Cache dir /var/lib/cni/multus", "Delegate file already removed", "Logs cosmetic CNI DEL error"]},
            {"title": "Idempotent CNI Cleanup", "badge": "FIX", "color": C_GREEN, "arrow_label": "",
             "lines": ["Aligned CNI bin sync", "Verified Cilium + Multus chain", "Clean pod GC with 0 errors"]},
        ],
        footer="Result: Clean kubelet CNI lifecycle across all worker and hypervisor nodes"
    )

    files["antigravity-notion-mcp-integration-guide.svg"] = flow_diagram(
        "Connecting Notion API to Antigravity AI via MCP",
        "Lazy vs eager tool invocation, schema validation, and rate-limited knowledge lake synchronization",
        [
            {"title": "Antigravity Agent", "badge": "CLIENT", "color": C_INDIGO, "arrow_label": "JSON-RPC",
             "lines": ["Reads operational context", "Triggers MCP tools on demand", "Maintains token budget"]},
            {"title": "Notion MCP Server", "badge": "BRIDGE", "color": C_CYAN, "arrow_label": "HTTPS",
             "lines": ["Lazy-loads database schemas", "Batches block appends", "Handles pagination & retries"]},
            {"title": "Notion Workspace", "badge": "STORE", "color": C_GREEN, "arrow_label": "",
             "lines": ["Tech Data Lake & Wiki", "Incident Changelog DB", "Blog Drafts & CTI Hub"]},
        ],
        footer="Automated bidirectional knowledge sync without bloating the agent context window"
    )

    files["cnpg-minio-s3-gdrive-backup-pipeline.svg"] = flow_diagram(
        "Automated PostgreSQL Backups: CloudNativePG & S3",
        "3-2-1 backup architecture using Barman Cloud Plugin v0.16.0, MinIO S3, and encrypted off-site sync",
        [
            {"title": "CNPG Cluster + Sidecar", "badge": "PRIMARY", "color": C_CYAN, "arrow_label": "WAL + Base",
             "lines": ["PostgreSQL 18 + Barman sidecar", "ObjectStore CR (minio-store)", "Gzip-compressed WAL stream"]},
            {"title": "In-Cluster MinIO", "badge": "TIER 1", "color": C_INDIGO, "arrow_label": "Rclone",
             "lines": ["S3-compatible object store", "Sequential CronJob orchestrator", "Instant PITR recovery window"]},
            {"title": "Off-Site Cloud Mirror", "badge": "3-2-1", "color": C_GREEN, "arrow_label": "",
             "lines": ["Client-side Rclone crypt", "Daily automated sync", "Zero plaintext credentials"]},
        ],
        footer="Outcome: Continuous WAL archiving + encrypted 3-2-1 off-site resilience across all 11 DB clusters"
    )

    files["wazuh-opensearch-attack-reporting-ip-defang.svg"] = flow_diagram(
        "Automated Threat Reports & IP Defanging in Python",
        "Querying OpenSearch 24h attacker histograms, defanging IOCs safely, and publishing summaries",
        [
            {"title": "Wazuh Indexer", "badge": "SIEM", "color": C_INDIGO, "arrow_label": "DSL Query",
             "lines": ["OpenSearch wazuh-alerts-*", "30d ISM retention policy", "Aggregates top srcip & rules"]},
            {"title": "Python Defanger", "badge": "SANITIZE", "color": C_AMBER, "arrow_label": "Markdown",
             "lines": ["198.51.100.4 -> 198.51.100[.]4", "http:// -> hxxp://", "Prevents accidental clicks"]},
            {"title": "Executive Report", "badge": "OUTPUT", "color": C_GREEN, "arrow_label": "",
             "lines": ["24h attacker histogram", "MITRE ATT&CK summary", "Delivered safely to ops"]},
        ],
        footer="Zero clickable malicious IOCs in daily automated security digests"
    )

    files["cascading-failure-network-time-etcd-storage.svg"] = flow_diagram(
        "Post-Mortem: 4-Stage Cascading Cluster Failure",
        "How Tailscale MTU drops triggered NTP drift, etcd leader loss, and Longhorn volume degradation",
        [
            {"title": "1. MTU / VXLAN Drop", "badge": "NET", "color": C_AMBER, "arrow_label": "Latency",
             "lines": ["Overlay MTU mismatch", "Packet fragmentation/loss", "Inter-node RTT spikes"]},
            {"title": "2. NTP / Clock Drift", "badge": "TIME", "color": C_RED, "arrow_label": "Timeout",
             "lines": ["Chrony sync delayed", "TLS & lease skew", "Health probes fail"]},
            {"title": "3. etcd Compaction", "badge": "CP", "color": C_RED, "arrow_label": "Stall",
             "lines": ["DB size bloats -> slow fsync", "API server timeouts", "Controller loops stall"]},
            {"title": "4. Hardening Fix", "badge": "FIXED", "color": C_GREEN, "arrow_label": "",
             "lines": ["PMTUD + tcp_mtu_probing=1", "Scheduled etcd defrag", "Longhorn best-effort locality"]},
        ],
        footer="Resolved: etcd 493MB -> 296MB, PMTUD enabled, and zero cascading probe timeouts"
    )

    files["cilium-tailscale-routing-loop-mtu-investigation.svg"] = compare_diagram(
        "Debugging Cilium eBPF & Tailscale Routing Loops",
        "Eliminating blackholed VXLAN packets over WireGuard tunnels via policy routing and PMTUD",
        {"title": "Asymmetric Tunnel Loop (1500B)", "badge": "DROPPED", "color": C_RED, "lines": [
            "• Pod VXLAN packet exceeds Tailscale MTU",
            "• Host routes VXLAN back into wrong iface",
            "• TCP stalls after TLS ClientHello",
            "• Hubble shows silent tail-call drops",
        ]},
        {"title": "Policy Routing + PMTUD Always", "badge": "FLOWING", "color": C_GREEN, "lines": [
            "• Cilium pmtuDiscovery: always",
            "• net.ipv4.tcp_mtu_probing = 1",
            "• Explicit Tailscale VXLAN routing table",
            "• Full-throughput cross-node pod traffic",
        ]},
        footer="Zero MTU stalls across heterogeneous WireGuard-meshed Kubernetes nodes"
    )

    files["traefik-v3-cross-namespace-404-resolution.svg"] = compare_diagram(
        "Fixing Cross-Namespace 404s in Traefik v3",
        "Navigating Traefik v3's allowCrossNamespace default security boundary for shared middlewares",
        {"title": "Default Zero-Trust Block (404)", "badge": "404", "color": C_RED, "lines": [
            "• IngressRoute in namespace app-a",
            "• References Middleware/Service in kube-system",
            "• Traefik v3 blocks cross-ns by default",
            "• Route silently skipped -> HTTP 404",
        ]},
        {"title": "Explicit Cross-Namespace Allowance", "badge": "200 OK", "color": C_GREEN, "lines": [
            "• Enable --providers.kubernetescrd.allowCrossNamespace",
            "• Or co-locate TLS secrets & middlewares per ns",
            "• Verify IngressRoute status & TLS secret match",
            "• Immediate 200 OK + valid cert-manager TLS",
        ]},
        footer="Eliminated silent IngressRoute 404s while keeping Cilium NetworkPolicies strict"
    )

    files["internal-ca-injection-trust-manager-kyverno-pivot.svg"] = compare_diagram(
        "Kubernetes PKI: Moving from Kyverno to trust-manager",
        "Replacing mutation-race ConfigMap syncs with cert-manager trust-manager Bundles",
        {"title": "Kyverno Mutate/Generate Races", "badge": "LEGACY", "color": C_AMBER, "lines": [
            "• Generate rules lag behind new namespaces",
            "• Mutating webhooks race with ArgoCD sync",
            "• Complex policy maintenance on upgrades",
        ]},
        {"title": "cert-manager trust-manager Bundle", "badge": "NATIVE", "color": C_GREEN, "lines": [
            "• Single Bundle CR distributes internal Root CA",
            "• Auto-syncs ConfigMap to all matching namespaces",
            "• Zero webhook contention during pod creation",
        ]},
        footer="Unified internal TLS trust distribution across all application namespaces"
    )

    files["kubevirt-multus-l2-policy-routing.svg"] = svg_wrap(
        960, 380,
        "KubeVirt Multus L2 & Linux Policy Routing (ip rule pref 5200)",
        "Preventing asymmetric routing traps on dual-homed research VMs",
        "\n  ".join([
            card(32, 102, 260, 185, "eth0: Pod Network (Masquerade)", [
                "• Default k3s CNI / Cilium",
                "• Handles Kubernetes Services",
                "• Control-plane & DNS access",
            ], accent=C_CYAN, badge_text="NIC 1"),
            card(350, 102, 260, 185, "eth1: Multus L2 Bridge NAD", [
                "• Isolated research VLAN/bridge",
                "• Routes through VPN gateway",
                "• Separate routing table 200",
            ], accent=C_INDIGO, badge_text="NIC 2"),
            card(668, 102, 260, 185, "Policy Rule (pref 5200)", [
                "• ip rule from <eth1> lookup 200",
                "• Placed before Tailscale 5270",
                "• Zero asymmetric packet drops",
            ], accent=C_GREEN, badge_text="KERNEL"),
            arrow(294, 195, 348, 195, color=C_CYAN, marker="arr-cyan"),
            arrow(612, 195, 666, 195, color=C_GREEN, marker="arr-green"),
            f'<rect x="32" y="310" width="896" height="42" rx="8" fill="{C_CARD2}" stroke="{C_BORDER}"/>',
            f'<text x="480" y="336" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="12" fill="{C_GREEN}">Cloud-Init enforces persistent ip rule pref 5200 so return traffic never leaks onto eth0</text>',
        ])
    )

    files["searxng-tor-socks5-onion-search-integration.svg"] = flow_diagram(
        "Private OSINT: SearXNG with Tor SOCKS5h Routing",
        "Preventing DNS leaks by delegating hostname resolution over SOCKS5h to an isolated Tor proxy",
        [
            {"title": "SearXNG Pod", "badge": "QUERY", "color": C_CYAN, "arrow_label": "SOCKS5h",
             "lines": ["Meta-search aggregator", "Uses socks5h:// (remote DNS)", "Never queries CoreDNS for .onion"]},
            {"title": "Tor Proxy VM/Pod", "badge": "ONION", "color": C_INDIGO, "arrow_label": "Tor Circuit",
             "lines": ["Resolves .onion & clearnet", "Egress isolated via Cilium CNP", "No direct LAN/pod access"]},
            {"title": "Clearnet / .onion", "badge": "TARGET", "color": C_GREEN, "arrow_label": "",
             "lines": ["Zero ISP DNS leakage", "Anonymized research egress", "Aggregated JSON/HTML results"]},
        ],
        footer="Key Invariant: socks5h:// ensures DNS resolution happens inside the Tor exit/circuit, not locally"
    )

    files["reverse-proxy-nextjs-stream-truncation-content-length-bug.svg"] = compare_diagram(
        "Fixing Truncated Next.js Streams Behind Traefik v3",
        "How UTF-16 String.length vs Buffer.byteLength caused premature Content-Length truncation",
        {"title": "UTF-16 Character Count Mismatch", "badge": "BUG", "color": C_RED, "lines": [
            "• Multi-byte UTF-8 JSON (e.g. Japanese text)",
            "• App sets Content-Length: body.length",
            "• String.length < actual UTF-8 byte length",
            "• Traefik cuts stream mid-JSON -> parse error",
        ]},
        {"title": "Exact Buffer.byteLength(body, 'utf8')", "badge": "FIXED", "color": C_GREEN, "lines": [
            "• Compute Buffer.byteLength(payload, 'utf8')",
            "• Or omit Content-Length for chunked transfer",
            "• Traefik forwards 100% of multi-byte payload",
            "• Regression guarded by unit tests",
        ]},
        footer="Lesson: HTTP Content-Length counts octets (bytes), never JavaScript UTF-16 code units"
    )

    files["traefik-ingressroute-tls-port-80-drop-behavior.svg"] = compare_diagram(
        "Traefik v3 Port 80 Drop Pitfalls & HTTPS Redirect",
        "Using global EntryPoint redirection without breaking ACME HTTP-01 challenges",
        {"title": "Per-Route Redirect Anti-Pattern", "badge": "DROP", "color": C_RED, "lines": [
            "• IngressRoute attaches entryPoints: [websecure]",
            "• Port 80 (web) has no matching router -> 404/drop",
            "• Duplicate RedirectScheme middlewares everywhere",
        ]},
        {"title": "Global EntryPoint HTTP->HTTPS Redirect", "badge": "IDIOMATIC", "color": C_GREEN, "lines": [
            "• web EntryPoint redirects -> websecure (:443)",
            "• Traefik automatically excludes /.well-known/acme-challenge",
            "• IngressRoutes stay clean on websecure only",
        ]},
        footer="Clean L7 routing: Zero per-route redirect boilerplate and uninterrupted cert-manager renewals"
    )

    files["kubevirt-storage-tuning-block-datavolume-longhorn.svg"] = compare_diagram(
        "Tuning KubeVirt Disks with RAW Block on Longhorn",
        "Eliminating the double-filesystem penalty via volumeMode: Block and single-replica locality",
        {"title": "Filesystem Image (Double FS)", "badge": "SLOW", "color": C_AMBER, "lines": [
            "• Guest ext4 -> qcow2/raw file -> Host ext4 -> Longhorn",
            "• Extra journaling & page-cache duplication",
            "• 2x synchronous replication over VXLAN",
        ]},
        {"title": "RAW Block DataVolume + Locality", "badge": "FAST", "color": C_GREEN, "lines": [
            "• volumeMode: Block bypasses host filesystem",
            "• longhorn-replica-1 + dataLocality: best-effort",
            "• Direct virtio-blk I/O -> dramatic IOPS gain",
        ]},
        footer="Result: Near-native NVMe throughput for ephemeral/stateless research VMs"
    )

    files["grafana-tempo-ebpf-obi-distributed-tracing.svg"] = flow_diagram(
        "Zero-Code Tracing: Grafana Tempo & eBPF OBI",
        "Capturing HTTP/gRPC spans at the Linux kernel boundary without modifying application binaries",
        [
            {"title": "App Pods (Zero SDK)", "badge": "APP", "color": C_CYAN, "arrow_label": "Syscalls",
             "lines": ["Go, Node.js, Python, Rust", "No OpenTelemetry SDK needed", "Standard socket read/write"]},
            {"title": "OBI eBPF DaemonSet", "badge": "KERNEL", "color": C_INDIGO, "arrow_label": "OTLP gRPC",
             "lines": ["amd64 nodes only (1536Mi cap)", "eBPF uprobes/kprobes capture", "Extracts traceparent & latency"]},
            {"title": "Grafana Tempo + Loki", "badge": "TRACE", "color": C_GREEN, "arrow_label": "",
             "lines": ["24h trace retention (2Gi cap)", "Trace-to-Logs correlation", "Visual latency flamegraphs"]},
        ],
        footer="Full distributed tracing coverage across polyglot services with zero code instrumentation"
    )

    files["k3s-cpu-slm-deepseek-vs-qwen25-gemini-flash-lite-cost-balance.svg"] = svg_wrap(
        960, 390,
        "Self-Hosting SLMs on CPU-Only k3s: Hybrid FinOps Architecture",
        "Routing routine summarization/translation locally (Qwen2.5-3B / PLaMo) and complex reasoning to cloud APIs",
        "\n  ".join([
            card(32, 102, 260, 190, "LiteLLM Gateway", [
                "• Unified OpenAI-compatible API",
                "• Model routing by task tier",
                "• Rate limits & fallback logic",
            ], accent=C_INDIGO, badge_text="ROUTER"),
            card(350, 102, 270, 190, "Local CPU SLMs (ctrl-01)", [
                "• Qwen2.5-3B-Instruct (4Gi cap)",
                "• PLaMo-Translate-2B (3.5Gi cap)",
                "• $0 marginal token cost",
                "• Zero external data egress",
            ], accent=C_GREEN, badge_text="LOCAL"),
            card(678, 102, 250, 190, "Cloud Frontier Fallback", [
                "• Gemini Flash-Lite / Pro",
                "• Reserved for deep reasoning",
                "• Avoids CPU timeout stalls",
            ], accent=C_AMBER, badge_text="CLOUD"),
            arrow(294, 170, 348, 170, color=C_GREEN, marker="arr-green", label="80%"),
            arrow(294, 225, 348, 225, color=C_AMBER, marker="arr-amber", label="20% ->", dashed=True),
            f'<rect x="32" y="316" width="896" height="44" rx="8" fill="{C_CARD2}" stroke="{C_BORDER}"/>',
            f'<text x="480" y="343" text-anchor="middle" font-family="JetBrains Mono, monospace" font-size="12" fill="{C_CYAN}">Why Qwen2.5-3B wins on CPU: No verbose &lt;think&gt; token loops that stall llama.cpp threads</text>',
        ])
    )

    files["stop-invalidating-cdn-caches-on-deploy.svg"] = compare_diagram(
        "Stop Invalidating CDN Caches on Deploy",
        "Decoupling HTML entrypoints from content-hashed static assets to eliminate edge thundering herds",
        {"title": "Wildcard /* Cache Purge on Deploy", "badge": "ANTI-PATTERN", "color": C_RED, "lines": [
            "• Every deploy runs CreateInvalidation /*",
            "• Stale HTML + new JS chunks collide -> 404",
            "• 100% cache miss storm hits origin server",
            "• Extra invalidation cost & slow cold loads",
        ]},
        {"title": "3-Tier Lifecycle + Immutable Assets", "badge": "IDIOMATIC", "color": C_GREEN, "lines": [
            "• Hashed JS/CSS: max-age=31536000, immutable",
            "• HTML / SSR: short TTL + stale-while-revalidate",
            "• Media / Uploads: versioned keys, long TTL",
            "• Zero wildcard purges; instant atomic rollouts",
        ]},
        footer="Result: >95% edge cache hit ratio maintained across continuous deployments"
    )

    files["why-authn-alone-loses-to-cve-fatigue-network-control-global-edge.svg"] = flow_diagram(
        "Three Orthogonal Defense Planes: Global Edge, Network Mesh & AuthN/AuthZ",
        "Shrinking internet reachability and lateral blast radius so CVEs become calm, scheduled maintenance",
        [
            {"title": "1. Global Edge", "badge": "EDGE", "color": C_CYAN, "arrow_label": "TLS", "lines": [
                "• CloudFront TLS & WAF",
                "• Blocks /_admin -> 403/404",
                "• Origin-secret verification",
                "• Absorbs bot/scan noise",
            ]},
            {"title": "2. Mesh & eBPF", "badge": "ACL", "color": C_GREEN, "marker": "arr-green", "arrow_color": C_GREEN, "arrow_label": "L3/L4", "lines": [
                "• Headscale/WG role ACLs",
                "• *.example.internal only",
                "• Cilium default-deny pods",
                "• Strict DB/S3 port egress",
            ]},
            {"title": "3. App Auth", "badge": "OIDC", "color": C_INDIGO, "marker": "arr-indigo", "arrow_color": C_INDIGO, "arrow_label": "OK", "lines": [
                "• Keycloak OIDC + RBAC",
                "• Executes AFTER filtering",
                "• Protects tenant state",
                "• Zero public admin login",
            ]},
            {"title": "4. CVE Triage", "badge": "OPS", "color": C_AMBER, "lines": [
                "• Public CRIT: 24h fix",
                "• Internal-only: weekly",
                "• Unfixable: reachability",
                "• No 2 AM panic patching",
            ]},
        ],
        footer="Result: AuthN/AuthZ becomes the inner lock while Global Edge + Network Control neutralize CVE reachability"
    )

    files["silent-tcp-drop-444-vs-domain-waf-403-edge-defense.svg"] = compare_diagram(
        "Edge Enforcement: Silent HTTP 444 vs. Domain WAF HTTP 403",
        "Wazuh acts strictly as Detect/SIEM while inline proxies drop raw-IP scanners silently",
        {"title": "Raw-IP / Non-CDN Probes", "badge": "DROP 444", "color": C_AMBER, "lines": [
            "• Host != origin.example.com",
            "• Missing X-Edge-Secret header",
            "• Nginx executes return 444",
            "• Immediate TCP close, 0 bytes",
            "• Logged quietly (no alert storm)",
        ]},
        {"title": "Domain-Targeted Payloads", "badge": "WAF 403", "color": C_GREEN, "lines": [
            "• Valid CDN origin + domain Host",
            "• ModSecurity v3 + OWASP CRS v4",
            "• Request-level HTTP 403 block",
            "• Never bans CDN edge PoP IPs",
            "• High-signal Wazuh SIEM alert",
        ]},
        footer="Outcome: Zero CDN collateral outages, zero operator lockouts, and high-signal SIEM alerts"
    )

    files["decoupling-observability-storage-local-path-s3-and-etcd-safety.svg"] = flow_diagram(
        "Three-Tier Storage Separation for Cluster & Observability Stability",
        "Isolating etcd from high-churn TSDB writes and offloading logs/traces to MinIO S3",
        [
            {"title": "1. Transactional", "badge": "LONGHORN", "color": C_INDIGO, "arrow_label": "PITR", "lines": [
                "• CNPG PostgreSQL & Keycloak",
                "• Replicated block storage",
                "• Barman Cloud S3 WAL",
                "• Strict fsync durability",
            ]},
            {"title": "2. Metrics TSDB", "badge": "NVME", "color": C_CYAN, "arrow_label": "7d Cap", "lines": [
                "• Prometheus on local-path",
                "• Zero iSCSI/VXLAN overhead",
                "• Bounded 15GB / 7d cap",
                "• Cannot stall etcd nodes",
            ]},
            {"title": "3. Logs & Traces", "badge": "MINIO S3", "color": C_GREEN, "marker": "arr-green", "arrow_color": C_GREEN, "arrow_label": "HA", "lines": [
                "• Tempo & Loki on S3 buckets",
                "• Stateless emptyDir WAL",
                "• No 20Gi Longhorn PVCs",
                "• Alertmanager replicas: 2",
            ]},
        ],
        footer="Result: Longhorn rebuilds never trigger etcd quorum loss or observability I/O deadlocks"
    )

    files["internal-pki-step-ca-cert-manager-24h-certificate-rotation.svg"] = flow_diagram(
        "Zero-Touch 24-Hour Internal PKI Rotation Pipeline",
        "Automated short-lived TLS lifecycle via step-ca, cert-manager, and trust-manager",
        [
            {"title": "1. Step-CA Core", "badge": "PKI", "color": C_AMBER, "arrow_label": "JWK", "lines": [
                "• Internal Root/Intermediate",
                "• CNPG PostgreSQL backend",
                "• Encrypted JWK provisioner",
                "• Isolated pki namespace",
            ]},
            {"title": "2. cert-manager", "badge": "ROTATE", "color": C_CYAN, "arrow_label": "16h", "lines": [
                "• ClusterIssuer: step-ca",
                "• Certificate duration: 24h",
                "• Auto-renewBefore: 8h",
                "• Zero manual cert edits",
            ]},
            {"title": "3. Workloads", "badge": "TRUST", "color": C_GREEN, "marker": "arr-green", "arrow_color": C_GREEN, "lines": [
                "• *.example.internal TLS",
                "• trust-manager CA bundle",
                "• Hot-reloaded by Traefik",
                "• 24h max blast radius",
            ]},
        ],
        footer="Result: Zero expired-cert outages and a strict 24-hour cryptographic exposure window"
    )

    files["longhorn-csi-49k-bind-mount-leak-enospc-postmortem.svg"] = flow_diagram(
        "49,152 Stale CSI Bind Mounts -> Kernel ENOSPC Post-Mortem",
        "How an EBUSY unmount on a Raw Block PVC cascaded into a node-wide containerd failure",
        [
            {"title": "1. EBUSY Fail", "badge": "VM", "color": C_AMBER, "arrow_label": "Retry", "lines": [
                "• Raw Block VM PVC restart",
                "• CSI NodeStage target busy",
                "• Unmount aborted (EBUSY)",
                "• Kubelet retries endlessly",
            ]},
            {"title": "2. Mount Storm", "badge": "49K", "color": C_RED, "marker": "arr-red", "arrow_color": C_RED, "arrow_label": "OOM", "lines": [
                "• CSI stacks mount --bind",
                "• 16,384x across 3 paths",
                "• 49,152 /proc/mounts rows",
                "• Longhorn Mgr hits 11.3GB",
            ]},
            {"title": "3. ENOSPC", "badge": "DOWN", "color": C_RED, "marker": "arr-red", "arrow_color": C_RED, "arrow_label": "Fix", "lines": [
                "• Kernel mount limit hit",
                "• overlayfs rejects start",
                "• k3s stuck activating",
                "• 1.3 TB disk still free",
            ]},
            {"title": "4. Guardrail", "badge": "SAFE", "color": C_GREEN, "marker": "arr-green", "arrow_color": C_GREEN, "lines": [
                "• umount -l cleanup",
                "• Alert > 2,000 mounts",
                "• longhorn-mgr cap: 1Gi",
                "• Engine upgrade limit: 1",
            ]},
        ],
        footer="Lesson: Monitor /proc/mounts count and cap CSI manager memory to isolate block storms"
    )

    files["gitops-image-delivery-argocd-image-updater-semver.svg"] = flow_diagram(
        "Tag-Driven GitOps Image Delivery (Zero CI Race)",
        "Decoupling Git commits from GHCR image availability via argocd-image-updater newest-build",
        [
            {"title": "1. Tag Push", "badge": "GIT", "color": C_CYAN, "arrow_label": "CI/CD", "lines": [
                "• develop: vX.Y.Z-rc.1",
                "• main: vX.Y.Z (GA only)",
                "• Never pre-bump values",
                "• Signed tag triggers CD",
            ]},
            {"title": "2. GHCR Push", "badge": "BUILD", "color": C_INDIGO, "marker": "arr-indigo", "arrow_color": C_INDIGO, "arrow_label": "Poll", "lines": [
                "• GitHub Actions builds",
                "• Pushes verified digest",
                "• SemVer + latest metadata",
                "• Image ready in registry",
            ]},
            {"title": "3. Updater", "badge": "SYNC", "color": C_GREEN, "marker": "arr-green", "arrow_color": C_GREEN, "lines": [
                "• Strategy: newest-build",
                "• Regex isolates STG/PROD",
                "• Injects verified tag",
                "• Zero ImagePullBackOff",
            ]},
        ],
        footer="Invariant: ArgoCD only deploys container tags verified to exist in GHCR"
    )

    files["wazuh-siem-cloud-gateway-ssh-bruteforce-detection.svg"] = flow_diagram(
        "Wazuh SIEM Detection of Cloud Edge SSH Brute-Force",
        "Cross-cloud log correlation over WireGuard catches exposed firewall rules within seconds",
        [
            {"title": "1. Edge Probe", "badge": "SCAN", "color": C_RED, "marker": "arr-red", "arrow_color": C_RED, "arrow_label": "auth.log", "lines": [
                "• Botnet sweeps TCP/22",
                "• Leftover 0.0.0.0/0 rule",
                "• Key-only auth holds line",
                "• Invalid-user sshd logs",
            ]},
            {"title": "2. Wazuh SIEM", "badge": "DETECT", "color": C_AMBER, "marker": "arr-amber", "arrow_color": C_AMBER, "arrow_label": "Alert", "lines": [
                "• Agent ships via WireGuard",
                "• Level 10 rule correlated",
                "• Instant operator alert",
                "• Zero blind-spot exposure",
            ]},
            {"title": "3. Lock Down", "badge": "FIXED", "color": C_GREEN, "marker": "arr-green", "arrow_color": C_GREEN, "lines": [
                "• Drop 0.0.0.0/0:22 rule",
                "• Restrict to 100.64.0.0/10",
                "• Host UFW + Cloud FW sync",
                "• Continuous audit active",
            ]},
        ],
        footer="Result: Centralized SIEM turns accidental cloud firewall drift into an immediate, low-impact fix"
    )

    files["homelab-miniature-soc-alert-nexus-auto-remediation.svg"] = flow_diagram(
        "Miniature SOC: Alert Nexus & Circuit-Broken Auto-Remediation",
        "Normalizing Prometheus, Wazuh, and recovery events into Notion with safe retry bounds",
        [
            {"title": "1. Telemetry", "badge": "SRC", "color": C_CYAN, "arrow_label": "Hook", "lines": [
                "• Alertmanager HA (k8s)",
                "• Wazuh SIEM (WAF/OS)",
                "• Self-healing watchdogs",
                "• CTI feed triggers",
            ]},
            {"title": "2. Alert Nexus", "badge": "HUB", "color": C_INDIGO, "marker": "arr-indigo", "arrow_color": C_INDIGO, "arrow_label": "Route", "lines": [
                "• FastAPI deduplication",
                "• Severity normalization",
                "• Notion Incident DB sync",
                "• Concise Discord digest",
            ]},
            {"title": "3. Guardrails", "badge": "SAFE", "color": C_AMBER, "marker": "arr-amber", "arrow_color": C_AMBER, "lines": [
                "• Bounded auto-restarts",
                "• Circuit Breaker trips",
                "• Halts PVC/pod loops",
                "• Escalates to operator",
            ]},
        ],
        footer="Result: Routine single-fault recovery is automated while systemic loops halt safely"
    )

    files["heterogeneous-k3s-arm64-amd64-placement-memory-governance.svg"] = flow_diagram(
        "Mixed-Arch k3s Scheduling & 36-Namespace Memory Governance",
        "Protecting constrained ARM64 nodes with capability guards while keeping amd64 failover flexible",
        [
            {"title": "1. Arch Guard", "badge": "HARD", "color": C_AMBER, "arrow_label": "amd64", "lines": [
                "• nodeSelector: arch=amd64",
                "• Blocks CNPG & Trivy jobs",
                "• Blocks OBI & virt-handler",
                "• Protects 3.8Gi edge-arm64",
            ]},
            {"title": "2. Soft Affinity", "badge": "SOFT", "color": C_CYAN, "arrow_label": "w=100", "lines": [
                "• preferred hostname weight",
                "• Balances worker-01 / 02",
                "• Allows drain failover",
                "• Zero stuck Pending pods",
            ]},
            {"title": "3. Memory Caps", "badge": "36 NS", "color": C_GREEN, "marker": "arr-green", "arrow_color": C_GREEN, "lines": [
                "• LimitRange in 36 NS",
                "• LLM / Wazuh / Tempo caps",
                "• Swappiness=1 (0B swap)",
                "• Stable ctrl-01 headroom",
            ]},
        ],
        footer="Result: Heterogeneous hardware coexists without OOM storms or single-node pinning"
    )

    files["stateless-cms-minio-s3-out-of-image-rasterized-media.svg"] = flow_diagram(
        "Stateless CMS Pipeline: Out-of-Image Sharp Rasterization + MinIO S3",
        "Eliminating image-bundled containers and RWO PVCs via build-outside rasterization and S3",
        [
            {"title": "1. SVG Stage", "badge": "HOST", "color": C_INDIGO, "arrow_label": "Sharp", "lines": [
                "• Diagrams & 1280x800 cards",
                "• Stored in ignored uploads/",
                "• Zero files in public/",
                "• Zero bloat in Docker img",
            ]},
            {"title": "2. Rasterize", "badge": "PNG", "color": C_CYAN, "arrow_label": "S3", "lines": [
                "• 144 DPI PNG + 88% JPEG",
                "• Avoids SVG attachment CSP",
                "• Deterministic ULID keys",
                "• SHA-256 content hashes",
            ]},
            {"title": "3. Stateless", "badge": "MINIO", "color": C_GREEN, "marker": "arr-green", "arrow_color": C_GREEN, "lines": [
                "• Synced to s3://emdash",
                "• persistence.enabled=false",
                "• Inline + immutable CDN",
                "• RollingUpdate enabled",
            ]},
        ],
        footer="Result: Clean container images, zero RWO PVCs, and instant immutable edge caching"
    )

    files["separating-human-1password-and-ai-container-git-signing-keys.svg"] = compare_diagram(
        "Two-Identity Git Signing: Host 1Password vs. Container AI Key",
        "Maintaining strict cryptographic commit/tag provenance without stalling on desktop lock prompts",
        {"title": "Host Machine (Human)", "badge": "1PASSWORD", "color": C_CYAN, "lines": [
            "• Desktop 1Password SSH agent",
            "• Interactive biometric approval",
            "• Used for manual human work",
            "• Stalls if workstation locked",
            "• Registered in allowed_signers",
        ]},
        {"title": "Workspace Container (AI)", "badge": "SCOPED KEY", "color": C_GREEN, "lines": [
            "• Dedicated id_ed25519_ai_agent",
            "• IdentityAgent none (no stall)",
            "• commit.gpgsign & tag.gpgsign",
            "• Scoped, independently revocable",
            "• PR-gated main branch rules",
        ]},
        footer="Outcome: 100% signed commits & tags with clear human vs. AI audit attribution"
    )

    files["cnpg-barman-cloud-plugin-migration-sequential-backups.svg"] = flow_diagram(
        "CNPG Barman Cloud Plugin v0.16.0 & Sequential Backup Flow",
        "Zero-downtime migration from deprecated barmanObjectStore across 11 PostgreSQL clusters",
        [
            {"title": "1. Plugin", "badge": "v0.16", "color": C_INDIGO, "arrow_label": "CRD", "lines": [
                "• plugin-barman-cloud",
                "• Guarded with arch=amd64",
                "• ObjectStore per namespace",
                "• Replaces barmanObjectStore",
            ]},
            {"title": "2. WAL Stream", "badge": "PITR", "color": C_CYAN, "arrow_label": "Weekly", "lines": [
                "• Continuous WAL to MinIO",
                "• Zero DB restart needed",
                "• All 11 clusters healthy",
                "• Minute-level recovery",
            ]},
            {"title": "3. Sequential", "badge": "C=1", "color": C_GREEN, "marker": "arr-green", "arrow_color": C_GREEN, "lines": [
                "• Single CronJob queue",
                "• Backup CR method: plugin",
                "• Waits for each completion",
                "• Zero I/O backup storms",
            ]},
        ],
        footer="Result: All 11 CNPG clusters backed up via Barman Plugin without I/O contention"
    )

    files["cilium-gateway-api-tailscale-envoy-kernel-rp-filter.svg"] = svg_wrap(
        960, 470,
        "Cilium Gateway API over Tailscale: Boundary & 4 Kernel Traps",
        "Unified edge ModSecurity v3 (phase:1) + Cilium Envoy (hostNetwork: true) datapath and Linux RPF fixes",
        "\n  ".join([
            card(28, 102, 162, 130, "1. CDN Edge", ["TLS termination", "Public entrypoint", "www.example.com"], C_INDIGO, badge_text="HTTPS"),
            arrow(190, 167, 224, 167, C_CYAN, "arr-cyan", "443"),
            card(224, 102, 220, 130, "2. Outer Proxy", ["ModSecurity v3 phase:1", "Rules 900101-900105", "403 Admin/Method Block"], C_AMBER, badge_text="WAF"),
            arrow(444, 167, 480, 167, C_CYAN, "arr-cyan", "VPN"),
            card(480, 102, 220, 130, "3. Cilium Envoy", ["hostNetwork: true (80/443)", "Gateway / HTTPRoute", "BackendTLSPolicy"], C_CYAN, badge_text="L7"),
            arrow(700, 167, 736, 167, C_GREEN, "arr-green", "eBPF"),
            card(736, 102, 196, 130, "4. Pod Workloads", ["CNP: fromEntities", "  - ingress", "Zero Traefik CRDs"], C_GREEN, badge_text="CNP"),

            '<text x="32" y="266" font-family="Inter, system-ui, sans-serif" font-size="13" font-weight="700" fill="#f8fafc">The 4 Linux Kernel &amp; Policy-Routing Traps Solved During Cutover</text>',

            card(28, 282, 214, 148, "Trap 1: Local Pod 503", ["lxc* accept_local = 0", "drops MARK 0x200 replies", "Fix: all/default = 1"], C_RED, badge_text="T1"),
            card(258, 282, 214, 148, "Trap 2: SYN-RECV Hang", ["all.src_valid_mark = 1 +", "tailscale0.rp_filter = 1", "Fix: all=0, tailscale0=2"], C_RED, badge_text="T2"),
            card(488, 282, 214, 148, "Trap 3: Envoy Egress", ["fwmark 0x80a00 hits", "Tailscale rule 5210", "Fix: ip rule 5201 -> 52"], C_AMBER, badge_text="T3"),
            card(718, 282, 214, 148, "Trap 4: Zombie DNAT", ["Old KUBE-SERVICES", "chains survive disable", "Fix: Flush KUBE-*"], C_INDIGO, badge_text="T4"),
        ])
    )

    files["nemesiis-cve-2026-142748-internal-iis-lateral-movement.svg"] = flow_diagram(
        "NemesIIS (CVE-2026-142748): Lateral Movement Behind the Perimeter",
        "Why internal classic ASP.NET / IIS servers (Windows Server 2016-2025) become the real pivot to AD",
        [
            {"title": "1. Entry Vector", "badge": "FOOTHOLD", "color": C_AMBER, "arrow_label": "Pivot", "lines": [
                "• Infected endpoint in LAN",
                "• Or compromised Linux edge",
                "• Bypasses external WAF",
                "• Scans internal 80/443",
            ]},
            {"title": "2. Internal IIS", "badge": "CVE", "color": C_RED, "marker": "arr-red", "arrow_color": C_RED, "arrow_label": "RCE", "lines": [
                "• Win Server 2016-2025",
                "• Classic ASP.NET enabled",
                "• Patch deferred (internal)",
                "• Single-request RCE (9.8)",
            ]},
            {"title": "3. Domain Blast", "badge": "AD", "color": C_INDIGO, "marker": "arr-indigo", "arrow_color": C_INDIGO, "arrow_label": "Mitigate", "lines": [
                "• Domain-joined IIS host",
                "• Steals machineKey / creds",
                "• Fast AD lateral spread",
                "• Fix: Patch + L4 segment",
            ]},
        ],
        footer="Defense: Same emergency patch SLA for internal IIS + East-West HTTP micro-segmentation"
    )

    thumbs = {
        "traefik-v3-coraza-wasm-segv-troubleshooting": thumbnail_svg(
            "Security / WAF",
            ["Debugging Traefik v3", "Coraza WASM", "Worker SEGV"],
            "ABI tuning and concurrency bounds for stable WAF filtering",
            ["traefik-v3", "coraza-wasm", "security"],
            C_AMBER, "shield"
        ),
        "k8s-audit-wazuh-json-decoder-order-size": thumbnail_svg(
            "Security / SIEM",
            ["Taming Kubernetes", "Audit Log Floods", "in Wazuh SIEM"],
            "Drop 15,864 JSON leaves to 40 with pinpoint Request auditing",
            ["k8s-audit", "wazuh", "opensearch"],
            C_AMBER, "shield"
        ),
        "multus-cni-cached-delegates-cosmetic-error": thumbnail_svg(
            "Kubernetes / CNI",
            ["Dissecting Multus CNI", "Cached Delegates", "Cleanup Errors"],
            "When benign CNI teardown logs signal no datapath fault",
            ["multus", "cilium", "cni"],
            C_GREEN, "mesh"
        ),
        "antigravity-notion-mcp-integration-guide": thumbnail_svg(
            "AI / Automation",
            ["Bidirectional Knowledge", "Sync with MCP", "and Notion"],
            "Automating runbooks and architecture notes from the CLI",
            ["mcp", "automation", "knowledge-ops"],
            C_INDIGO, "pulse"
        ),
        "cnpg-minio-s3-gdrive-backup-pipeline": thumbnail_svg(
            "Data / Disaster Recovery",
            ["3-Tier PostgreSQL", "WAL & Snapshot", "Backup Pipeline"],
            "CNPG Barman Cloud Plugin to MinIO S3 and encrypted offsite",
            ["cnpg", "barman-cloud", "postgresql"],
            C_CYAN, "stack"
        ),
        "wazuh-opensearch-attack-reporting-ip-defang": thumbnail_svg(
            "Security / SecOps",
            ["Automating Attack", "Summaries Safely", "with IP Defanging"],
            "Rendering threat reports without clickable IOC hazards",
            ["secops", "opensearch", "defang"],
            C_AMBER, "shield"
        ),
        "cascading-failure-network-time-etcd-storage": thumbnail_svg(
            "Postmortem / SRE",
            ["Anatomy of a", "Cascading Cluster", "Outage & Recovery"],
            "NTP drift, etcd fsync latency, and Longhorn recovery order",
            ["postmortem", "etcd", "longhorn"],
            C_RED, "pulse"
        ),
        "cilium-tailscale-routing-loop-mtu-investigation": thumbnail_svg(
            "Networking / eBPF",
            ["Breaking Cilium &", "Tailscale MTU", "Routing Loops"],
            "Packet-level diagnosis across VXLAN and WireGuard overlays",
            ["cilium", "ebpf", "mtu"],
            C_GREEN, "mesh"
        ),
        "traefik-v3-cross-namespace-404-resolution": thumbnail_svg(
            "Ingress / Kubernetes",
            ["Fixing Traefik v3", "Cross-Namespace", "404 Routing"],
            "AllowCrossNamespace RBAC & ReferenceGrant verification",
            ["traefik-v3", "ingressroute", "k3s"],
            C_GREEN, "mesh"
        ),
        "internal-ca-injection-trust-manager-kyverno-pivot": thumbnail_svg(
            "Security / PKI",
            ["Zero-Touch Internal", "CA Distribution", "via Kyverno"],
            "Dynamic PEM bundle injection across pods and workloads",
            ["pki", "kyverno", "trust-manager"],
            C_AMBER, "shield"
        ),
        "kubevirt-multus-l2-policy-routing": thumbnail_svg(
            "Virtualization / Net",
            ["Dual-Homed KubeVirt", "VMs with Multus", "Policy Routing"],
            "Source-based ip rule separation for VLAN and pod CIDRs",
            ["kubevirt", "multus", "l2-routing"],
            C_GREEN, "mesh"
        ),
        "searxng-tor-socks5-onion-search-integration": thumbnail_svg(
            "Privacy / Networking",
            ["Routing Search", "Queries Through", "Tor SOCKS5 Egress"],
            "Isolated .onion metasearch egress with Cilium NetworkPolicy",
            ["searxng", "tor", "network-policy"],
            C_GREEN, "shield"
        ),
        "reverse-proxy-nextjs-stream-truncation-content-length-bug": thumbnail_svg(
            "Web / Proxy",
            ["Fixing Next.js", "Stream Truncation", "Behind Proxies"],
            "Eliminating premature Content-Length mismatches on SSR",
            ["nextjs", "traefik", "streaming"],
            C_CYAN, "pulse"
        ),
        "traefik-ingressroute-tls-port-80-drop-behavior": thumbnail_svg(
            "Ingress / TLS",
            ["Eliminating Silent", "Port-80 Drops", "on IngressRoute"],
            "Explicit TLS termination and HTTP redirect middleware order",
            ["traefik", "tls", "http-redirect"],
            C_GREEN, "mesh"
        ),
        "kubevirt-storage-tuning-block-datavolume-longhorn": thumbnail_svg(
            "Storage / KubeVirt",
            ["Tuning KubeVirt VM", "Block I/O on", "Longhorn Volumes"],
            "VolumeMode Block + virtio-scsi queues for stable VM IOPS",
            ["kubevirt", "longhorn", "storage"],
            C_CYAN, "stack"
        ),
        "grafana-tempo-ebpf-obi-distributed-tracing": thumbnail_svg(
            "Observability / eBPF",
            ["Zero-Code Tracing", "with eBPF OBI", "and Grafana Tempo"],
            "Kernel-level HTTP/gRPC spans across heterogeneous nodes",
            ["ebpf", "tempo", "opentelemetry"],
            C_INDIGO, "pulse"
        ),
        "why-authn-alone-loses-to-cve-fatigue-network-control-global-edge": thumbnail_svg(
            "Security / Architecture",
            ["Why AuthN Alone", "Loses to CVE Fatigue"],
            "Global edge boundaries, mesh ACLs, and calm vulnerability triage",
            ["security", "zero-trust", "cve-triage"],
            C_AMBER, "shield"
        ),
        "silent-tcp-drop-444-vs-domain-waf-403-edge-defense": thumbnail_svg(
            "Edge / WAF",
            ["Silent 444 Drops", "vs. Domain WAF 403"],
            "Eliminating alert fatigue and CDN lockouts at the edge gateway",
            ["waf", "nginx-444", "wazuh"],
            C_AMBER, "shield"
        ),
        "decoupling-observability-storage-local-path-s3-and-etcd-safety": thumbnail_svg(
            "Storage / Reliability",
            ["Decoupling Metrics", "and Trace Storage", "from etcd Disks"],
            "Separating local-path NVMe, MinIO S3, and Alertmanager HA",
            ["prometheus", "tempo-s3", "etcd"],
            C_CYAN, "stack"
        ),
        "internal-pki-step-ca-cert-manager-24h-certificate-rotation": thumbnail_svg(
            "PKI / Automation",
            ["Zero-Touch 24-Hour", "Internal TLS", "Rotation"],
            "Automated short-lived certificates with step-ca and cert-manager",
            ["step-ca", "cert-manager", "pki"],
            C_GREEN, "shield"
        ),
        "longhorn-csi-49k-bind-mount-leak-enospc-postmortem": thumbnail_svg(
            "Postmortem / Storage",
            ["49,152 Stale Mounts", "and Kernel ENOSPC", "With 1.3 TB Free"],
            "Debugging a KubeVirt Raw Block CSI bind-mount loop and OOM",
            ["longhorn", "kubevirt", "postmortem"],
            C_RED, "stack"
        ),
        "gitops-image-delivery-argocd-image-updater-semver": thumbnail_svg(
            "GitOps / Delivery",
            ["Zero-Race GitOps", "with argocd-image-", "updater & SemVer"],
            "Decoupling Helm chart syncs from GHCR build timing",
            ["argocd", "gitops", "semver"],
            C_CYAN, "pulse"
        ),
        "wazuh-siem-cloud-gateway-ssh-bruteforce-detection": thumbnail_svg(
            "SIEM / Incident",
            ["Catching an Edge", "SSH Brute-Force", "via Homelab SIEM"],
            "Cross-cloud Wazuh log correlation over WireGuard tunnels",
            ["wazuh", "siem", "ssh"],
            C_AMBER, "shield"
        ),
        "homelab-miniature-soc-alert-nexus-auto-remediation": thumbnail_svg(
            "SecOps / Platform",
            ["Miniature SOC:", "Alert Nexus & Safe", "Auto-Remediation"],
            "Normalizing alerts to Notion with circuit-broken recovery",
            ["alert-nexus", "notion", "secops"],
            C_INDIGO, "pulse"
        ),
        "heterogeneous-k3s-arm64-amd64-placement-memory-governance": thumbnail_svg(
            "Kubernetes / Governance",
            ["Mixed-Arch k3s", "Placement & Memory", "Governance"],
            "Guarding constrained ARM64 nodes across 36 namespaces",
            ["k3s", "arm64", "limitrange"],
            C_CYAN, "mesh"
        ),
        "stateless-cms-minio-s3-out-of-image-rasterized-media": thumbnail_svg(
            "Platform / Storage",
            ["Stateless SSR CMS", "with Out-of-Image", "MinIO S3 Media"],
            "Sharp SVG rasterization and zero-PVC Kubernetes rollout",
            ["emdash", "minio-s3", "stateless"],
            C_GREEN, "stack"
        ),
        "separating-human-1password-and-ai-container-git-signing-keys": thumbnail_svg(
            "Security / DevOps",
            ["Human 1Password vs.", "Scoped AI Container", "Git Signing Keys"],
            "Keeping cryptographic provenance without blocking automation",
            ["ssh-signing", "gitops", "security"],
            C_AMBER, "shield"
        ),
        "cnpg-barman-cloud-plugin-migration-sequential-backups": thumbnail_svg(
            "Data / PostgreSQL",
            ["CNPG Barman Cloud", "Plugin v0.16.0 &", "Sequential Backups"],
            "Zero-downtime migration across 11 clusters without I/O storms",
            ["cnpg", "barman-plugin", "backup"],
            C_CYAN, "stack"
        ),
        "cilium-gateway-api-tailscale-envoy-kernel-rp-filter": thumbnail_svg(
            "Networking / Kernel",
            ["Cilium Gateway API", "over Tailscale:", "4 Kernel Traps"],
            "Debugging SYN-RECV drops, src_valid_mark, rp_filter, and fwmark 0x200",
            ["cilium", "gateway-api", "tailscale"],
            C_CYAN, "mesh"
        ),
        "nemesiis-cve-2026-142748-internal-iis-lateral-movement": thumbnail_svg(
            "Security / Architecture",
            ["NemesIIS: Why", "Internal IIS Is", "the Real Threat"],
            "CVE-2026-142748 lateral movement behind the perimeter to Active Directory",
            ["nemesiis", "iis", "lateral-movement"],
            C_AMBER, "shield"
        ),
    }

    for fname, content in files.items():
        path = os.path.join(OUT_DIR, f"diag-{fname}")
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
    for slug, content in thumbs.items():
        path = os.path.join(THUMB_DIR, f"thumb-{slug}.svg")
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
    print(f"Generated {len(files)} diagram SVGs in {OUT_DIR} and {len(thumbs)} thumbnail SVGs in {THUMB_DIR}")


if __name__ == "__main__":
    build_all()
