Generate Helm Values from Kubernetes Manifests

generate-values.py reads existing raw Kubernetes manifests and automatically generates Helm values.yaml files. It is read-only — it does not modify your source files.

Table of Contents
Features
Directory Structure
Installation
Usage
Command-Line Options
How It Works
Examples
Notes
Features
Generates values.yaml for Deployments, Services, HPA, Gateway, and VirtualService manifests.
Automatically splits environment variables into plain values and valueFrom references.
Handles probes, container ports, affinity, autoscaling, and PodDisruptionBudget.
Adds informative section comments in the generated YAML.
Supports filtering by service, environment, or component.
Can perform a dry-run to preview output without writing files.
Directory Structure

The script expects your Kubernetes manifests to follow this structure:

k8s-services/
├── generate-values.py
└── <service>/<env>/<component>/   # e.g., event_tracker/prod/backend/
      ├── deployment.yaml
      ├── service.yaml
      ├── hpa.yaml
      ├── gateway.yaml
      └── virtualservice.yaml

The generated Helm values will be written to:

helm-values/<service>/<env>/<component>/values.yaml
Installation
Clone the repo (or copy the script into your k8s-services directory).
Install dependencies:
pip install pyyaml
Make the script executable (optional):
chmod +x generate-values.py
Usage
python generate-values.py                     # Generate values for all services
python generate-values.py --service <name>    # Only for a specific service
python generate-values.py --env <env>         # Only for a specific environment
python generate-values.py --component <comp>  # Only for a specific component
python generate-values.py --dry-run           # Preview YAML in stdout
python generate-values.py --exclude backup-7thAPR  # Skip specific folders
Command-Line Options
Option	Description
--root	Root of the k8s-services repo (default: .)
--output	Output directory (default: helm-values)
--service	Only process this service
--env	Only process this environment
--component	Only process this component
--exclude	Comma-separated top-level dirs to skip (default: backup-7thAPR)
--dry-run	Print output to stdout instead of writing files
How It Works
The script recursively discovers all deployment.yaml files under the root directory.
It optionally filters by service, environment, or component.
Parses the manifests to extract configuration:
Deployment, Service, ServiceAccount, HPA, Gateway, VirtualService
Container image, resources, probes, ports, env vars, affinity, autoscaling
Generates a values.yaml with structured sections and explanatory comments.
Writes the file to helm-values/<service>/<env>/<component>/values.yaml or prints it to stdout (--dry-run).
Examples

Generate all Helm values:

python generate-values.py

Preview values for event_tracker service in prod environment:

python generate-values.py --service event_tracker --env prod --dry-run

Exclude a backup folder:

python generate-values.py --exclude backup-7thAPR
