#!/usr/bin/env bash
# Install the ingress-nginx controller on a kind cluster and wait until it can really be used. CI and every drill
# of .github/workflows/drills.yml call this.
#
# A Ready controller pod is not enough: the admission webhook that validates Ingress objects is reached through its own
# Service, which can lag a moment behind the pod. Installing the chart in that gap fails with "failed calling webhook".
#
# ingress-nginx is retired: v1.15.1 gets no more security fixes. That is accepted for these throw-away clusters only.
# What a cluster that lives longer needs: docs/engineering/ingress-controller.md
set -euo pipefail

VERSION="${INGRESS_NGINX_VERSION:-controller-v1.15.1}"

kubectl apply -f "https://raw.githubusercontent.com/kubernetes/ingress-nginx/${VERSION}/deploy/static/provider/kind/deploy.yaml"
kubectl wait --namespace ingress-nginx --for=condition=ready pod \
  --selector=app.kubernetes.io/component=controller --timeout=180s

ready=""
for _ in $(seq 1 60); do
  ready=$(kubectl get endpointslices --namespace ingress-nginx \
    -l kubernetes.io/service-name=ingress-nginx-controller-admission \
    -o jsonpath='{.items[*].endpoints[?(@.conditions.ready==true)].addresses[0]}')
  [ -n "$ready" ] && break
  sleep 2
done
[ -n "$ready" ] || { echo "the admission webhook has no ready endpoint" >&2; exit 1; }
echo "admission webhook endpoint ready: $ready"
