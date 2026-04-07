#!/usr/bin/env python3
"""
generate-values.py
──────────────────
Reads existing raw Kubernetes manifest files and generates a Helm values.yaml.
Does NOT modify any existing files.

Expected structure:
  k8s-services/
  ├── generate-values.py
  └── <service>/<env>/<component>/   ← e.g. event_tracker/prod/backend/
        ├── deployment.yaml
        ├── service.yaml
        ├── hpa.yaml
        ├── gateway.yaml
        └── virtualservice.yaml

Output:
  helm-values/<service>/<env>/<component>/values.yaml

Usage:
  python generate-values.py                              # all services
  python generate-values.py --service event_tracker     # one service
  python generate-values.py --env prod                  # one env
  python generate-values.py --component backend         # one component
  python generate-values.py --dry-run                   # preview only
  python generate-values.py --exclude backup-7thAPR     # skip a folder
"""

import argparse
import sys
from pathlib import Path

try:
    import yaml
except ImportError:
    print("ERROR: PyYAML not installed. Run:  pip install pyyaml")
    sys.exit(1)


# ─────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────

def load_all(filepath):
    """Load a YAML file that may contain multiple --- separated docs."""
    docs = []
    if not Path(filepath).exists():
        return docs
    with open(filepath) as f:
        for doc in yaml.safe_load_all(f):
            if doc:
                docs.append(doc)
    return docs


def find_doc(docs, kind):
    for doc in docs:
        if isinstance(doc, dict) and doc.get("kind", "").lower() == kind.lower():
            return doc
    return None


# ─────────────────────────────────────────────
# Parsers
# ─────────────────────────────────────────────

def parse_deployment(path):
    docs      = load_all(path)
    dep       = find_doc(docs, "Deployment")
    if not dep:
        return {}

    meta      = dep.get("metadata", {})
    spec      = dep.get("spec", {})
    pod_spec  = spec.get("template", {}).get("spec", {})
    containers = pod_spec.get("containers", [{}])
    c         = containers[0] if containers else {}

    img = c.get("image", "")
    repo, tag = (img.rsplit(":", 1) if ":" in img else (img, "latest"))

    def probe_path(p): return p.get("httpGet", {}).get("path", "/health")
    def probe_port(p): return p.get("httpGet", {}).get("port", 8080)

    rp = c.get("readinessProbe", {})
    lp = c.get("livenessProbe", {})

    return {
        "namespace":          meta.get("namespace", ""),
        "nameOverride":       meta.get("labels", {}).get("app", ""),
        "fullnameOverride":   meta.get("name", ""),
        "replicaCount":       spec.get("replicas", 1),
        "serviceAccountName": pod_spec.get("serviceAccountName", ""),
        "image": {
            "repository": repo,
            "tag":        tag,
            "pullPolicy": c.get("imagePullPolicy", "IfNotPresent"),
        },
        "resources":    c.get("resources", {}),
        "readinessProbe": {
            "enabled":             True,
            "path":                probe_path(rp),
            "port":                probe_port(rp),
            "httpHeaders":         [],
            "initialDelaySeconds": rp.get("initialDelaySeconds", 60),
            "periodSeconds":       rp.get("periodSeconds", 10),
            "timeoutSeconds":      rp.get("timeoutSeconds", 5),
            "failureThreshold":    rp.get("failureThreshold", 6),
        },
        "livenessProbe": {
            "enabled":             True,
            "path":                probe_path(lp),
            "port":                probe_port(lp),
            "httpHeaders":         [],
            "initialDelaySeconds": lp.get("initialDelaySeconds", 60),
            "periodSeconds":       lp.get("periodSeconds", 20),
            "timeoutSeconds":      lp.get("timeoutSeconds", 5),
            "failureThreshold":    lp.get("failureThreshold", 3),
        },
        "containerPorts": [
            {"name": p.get("name", "http"), "port": p.get("containerPort", 8080)}
            for p in c.get("ports", [{"containerPort": 8080}])
        ],
        "env":      c.get("env", []),
        "envFrom":  c.get("envFrom", []),
        "affinity": pod_spec.get("affinity", {}),
    }


def parse_service(path):
    docs   = load_all(path)
    svc    = find_doc(docs, "Service")
    sa     = find_doc(docs, "ServiceAccount")
    result = {}

    if svc:
        ports = svc.get("spec", {}).get("ports", [{}])
        p = ports[0] if ports else {}
        result["service"] = {
            "name":       svc.get("metadata", {}).get("name", ""),
            "type":       svc.get("spec", {}).get("type", "ClusterIP"),
            "port":       p.get("port", 80),
            "targetPort": p.get("targetPort", 8080),
        }

    if sa:
        result["serviceAccount"] = {
            "create":      True,
            "name":        sa.get("metadata", {}).get("name", ""),
            "automount":   sa.get("automountServiceAccountToken", True),
            "annotations": sa.get("metadata", {}).get("annotations", {}),
        }

    return result


def parse_hpa(path):
    docs = load_all(path)
    hpa  = find_doc(docs, "HorizontalPodAutoscaler")
    pdb  = find_doc(docs, "PodDisruptionBudget")

    if not hpa:
        return {"autoscaling": {"enabled": False}}

    spec    = hpa.get("spec", {})
    metrics = spec.get("metrics", [])

    cpu_target = mem_target = None
    for m in metrics:
        if m.get("type") == "Resource":
            name   = m.get("resource", {}).get("name", "")
            target = m.get("resource", {}).get("target", {})
            if name == "cpu":
                cpu_target = target.get("averageUtilization")
            elif name == "memory":
                mem_target = target.get("averageUtilization")

    result = {
        "autoscaling": {
            "enabled":                           True,
            "name":                              hpa.get("metadata", {}).get("name", ""),
            "minReplicas":                       spec.get("minReplicas", 1),
            "maxReplicas":                       spec.get("maxReplicas", 5),
            "targetCPUUtilizationPercentage":    cpu_target or 80,
            "targetMemoryUtilizationPercentage": mem_target or 80,
            "behavior":                          spec.get("behavior", {}),
        }
    }

    if pdb:
        result["pdb"] = {
            "enabled":      True,
            "minAvailable": pdb.get("spec", {}).get("minAvailable", 1),
        }

    return result


def parse_gateway(path):
    docs = load_all(path)
    gw   = find_doc(docs, "Gateway")
    if not gw:
        return {"gateway": {"enabled": False}}

    meta    = gw.get("metadata", {})
    spec    = gw.get("spec", {})
    servers = spec.get("servers", [])

    hosts, tls_cred = [], ""
    for s in servers:
        for h in s.get("hosts", []):
            if h not in hosts:
                hosts.append(h)
        tls_cred = tls_cred or s.get("tls", {}).get("credentialName", "")

    return {
        "gateway": {
            "enabled":       True,
            "name":          meta.get("name", ""),
            "selector":      spec.get("selector", {"istio": "ingressgateway"}),
            "servers":       servers,
            "hosts":         hosts,
            "tlsCredential": tls_cred,
        }
    }


def parse_virtualservice(path):
    docs = load_all(path)
    vs   = find_doc(docs, "VirtualService")
    if not vs:
        return {"virtualService": {"enabled": False}}

    meta = vs.get("metadata", {})
    spec = vs.get("spec", {})

    return {
        "virtualService": {
            "enabled":  True,
            "name":     meta.get("name", ""),
            "hosts":    spec.get("hosts", []),
            "gateways": spec.get("gateways", []),
            "http":     spec.get("http", []),
        }
    }


# ─────────────────────────────────────────────
# Build merged values dict
# ─────────────────────────────────────────────

def build_values(component_dir):
    d = Path(component_dir)

    dep = parse_deployment(d / "deployment.yaml")
    svc = parse_service(d / "service.yaml")
    hpa = parse_hpa(d / "hpa.yaml")
    gw  = parse_gateway(d / "gateway.yaml")
    vs  = parse_virtualservice(d / "virtualservice.yaml")

    values = {}

    values["namespace"]        = dep.get("namespace", "")
    values["nameOverride"]     = dep.get("nameOverride", "")
    values["fullnameOverride"] = dep.get("fullnameOverride", "")
    values["deployment"]       = {"enabled": True, "replicaCount": dep.get("replicaCount", 1)}
    values["statefulset"]      = {"enabled": False}
    values["image"]            = dep.get("image", {})
    values["resources"]        = dep.get("resources", {})
    values["readinessProbe"]   = dep.get("readinessProbe", {})
    values["livenessProbe"]    = dep.get("livenessProbe", {})
    values["containerPorts"]   = dep.get("containerPorts", [])
    values["affinity"]         = dep.get("affinity", {})

    # split env into plain vars vs valueFrom
    env_plain, env_valuefrom = {}, []
    for e in dep.get("env", []):
        if "valueFrom" in e:
            env_valuefrom.append(e)
        elif "value" in e:
            env_plain[e["name"]] = e["value"]

    values["env"] = {
        "enabled":   True,
        "variables": env_plain,
        "valueFrom": env_valuefrom,
    }

    ef          = dep.get("envFrom", [])
    secret_refs = [e["secretRef"] for e in ef if "secretRef" in e]
    values["envFrom"] = {
        "secretRef": {
            "enabled": bool(secret_refs),
            "name":    secret_refs[0].get("name", "") if secret_refs else "",
        }
    }

    values["service"] = svc.get("service", {})
    values["serviceAccount"] = svc.get("serviceAccount", {
        "create":      True,
        "name":        dep.get("serviceAccountName", ""),
        "automount":   True,
        "annotations": {},
    })

    values["autoscaling"] = hpa.get("autoscaling", {"enabled": False})
    if "pdb" in hpa:
        values["pdb"] = hpa["pdb"]

    values["secretsStore"] = {
        "enabled":             False,
        "secretProviderClass": "",
        "mountPath":           "/mnt/secrets-store",
    }

    values["gateway"]        = gw.get("gateway", {"enabled": False})
    values["virtualService"] = vs.get("virtualService", {"enabled": False})
    values["keda"]           = {"enabled": False}

    return values


# ─────────────────────────────────────────────
# YAML writer with section comments
# ─────────────────────────────────────────────

def commented_dump(values):
    sections = [
        ("namespace",        "Namespace where all resources will be deployed"),
        ("nameOverride",     "App label — must match Deployment/Service/HPA selectors"),
        ("fullnameOverride", "Deployment name"),
        ("deployment",       "Deployment configuration"),
        ("statefulset",      "StatefulSet — disabled for stateless services"),
        ("service",          "Service configuration"),
        ("autoscaling",      "Horizontal Pod Autoscaler (HPA)"),
        ("pdb",              "PodDisruptionBudget"),
        ("image",            "Container image configuration"),
        ("env",              "Environment variables"),
        ("envFrom",          "envFrom — mount entire secrets as env"),
        ("serviceAccount",   "ServiceAccount configuration"),
        ("containerPorts",   "Container port configuration"),
        ("affinity",         "Node scheduling / affinity rules"),
        ("readinessProbe",   "Readiness probe"),
        ("livenessProbe",    "Liveness probe"),
        ("resources",        "CPU and memory requests/limits"),
        ("secretsStore",     "Secrets Store CSI + SecretProviderClass"),
        ("gateway",          "Istio Gateway"),
        ("virtualService",   "Istio VirtualService — routing rules"),
        ("keda",             "KEDA — event-driven autoscaling"),
    ]

    lines = []
    for key, comment in sections:
        if key not in values:
            continue
        lines.append(f"#{'-'*49}")
        lines.append(f"# {comment}")
        lines.append(f"#{'-'*49}")
        lines.append(yaml.dump({key: values[key]}, default_flow_style=False).rstrip())
        lines.append("")

    return "\n".join(lines)


# ─────────────────────────────────────────────
# Discovery
# Looks for deployment.yaml files, then checks
# siblings for the other manifests.
# Pattern: <service>/<env>/<component>/deployment.yaml
# Skips: excluded folders, folders without service.yaml
# ─────────────────────────────────────────────

def discover(root, exclude_dirs, filter_service, filter_env, filter_component):
    root  = Path(root)
    found = []

    for dep_path in sorted(root.rglob("deployment.yaml")):
        component_dir = dep_path.parent
        parts = component_dir.relative_to(root).parts

        # skip hidden / git dirs
        if any(p.startswith(".") for p in parts):
            continue

        # skip explicitly excluded top-level dirs
        if parts[0] in exclude_dirs:
            continue

        # we need exactly 3 levels: service / env / component
        if len(parts) != 3:
            continue

        service, env, component = parts

        if filter_service   and service   != filter_service:   continue
        if filter_env       and env       != filter_env:       continue
        if filter_component and component != filter_component: continue

        # must have at least deployment.yaml — others are optional
        if not (component_dir / "deployment.yaml").exists():
            continue

        found.append({
            "service":       service,
            "env":           env,
            "component":     component,
            "component_dir": component_dir,
        })

    return found


# ─────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        description="Generate Helm values.yaml from K8s manifests. Never modifies source files."
    )
    parser.add_argument("--root",      default=".",           help="Root of k8s-services repo (default: .)")
    parser.add_argument("--output",    default="helm-values", help="Output directory (default: ./helm-values)")
    parser.add_argument("--service",   default=None,          help="Only process this service (e.g. event_tracker)")
    parser.add_argument("--env",       default=None,          help="Only process this env (e.g. prod)")
    parser.add_argument("--component", default=None,          help="Only process this component (e.g. backend)")
    parser.add_argument("--exclude",   default="backup-7thAPR", help="Comma-separated top-level dirs to skip (default: backup-7thAPR)")
    parser.add_argument("--dry-run",   action="store_true",   help="Print to stdout, no files written")
    return parser.parse_args()


def main():
    args         = parse_args()
    root         = Path(args.root).resolve()
    exclude_dirs = [x.strip() for x in args.exclude.split(",") if x.strip()]

    if not root.exists():
        print(f"ERROR: '{root}' does not exist.")
        sys.exit(1)

    entries = discover(root, exclude_dirs, args.service, args.env, args.component)

    if not entries:
        print("No matching service/env/component directories found.")
        print(f"Searched: {root}")
        print(f"Excluded: {exclude_dirs}")
        sys.exit(1)

    print(f"Found {len(entries)} deployment(s):\n")
    for e in entries:
        print(f"  {e['service']}/{e['env']}/{e['component']}  →  {e['component_dir']}")
    print()

    ok = err = 0

    for e in entries:
        label = f"{e['service']}/{e['env']}/{e['component']}"
        try:
            values  = build_values(e["component_dir"])
            content = commented_dump(values)

            if args.dry_run:
                print(f"\n{'='*60}")
                print(f"# values.yaml — {label}")
                print(f"{'='*60}\n")
                print(content)
            else:
                out_dir  = Path(args.output) / e["service"] / e["env"] / e["component"]
                out_dir.mkdir(parents=True, exist_ok=True)
                out_file = out_dir / "values.yaml"
                with open(out_file, "w") as f:
                    f.write(content)
                print(f"  [OK]  {out_file}")

            ok += 1

        except Exception as ex:
            import traceback
            print(f"  [ERR] {label}: {ex}")
            traceback.print_exc()
            err += 1

    if not args.dry_run:
        print(f"\nDone — {ok} generated, {err} failed.")
        print("Source files were NOT modified.")


if __name__ == "__main__":
    main()
