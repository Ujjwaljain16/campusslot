# The ingress controller is retired

[ingress-nginx was retired](https://www.kubernetes.io/blog/2025/11/11/ingress-nginx-retirement/) in March 2026: no releases, no bug fixes and no security fixes. This project still uses it, at `controller-v1.15.1`.

For the clusters of CI and the drills that is acceptable. They live for minutes, take no traffic from outside, and hold no data. A cluster that stays up and can be reached needs a maintained controller.

## What depends on it

| Part | Where | What it needs from a replacement |
|---|---|---|
| Installation | `scripts/install-ingress-kind.sh` for CI and all drills, the Minikube addon on a laptop | One file to change |
| Routing of `/`, `/api` and `/docs` | `templates/ingress.yaml` | Nothing special: a plain Ingress |
| The traffic split of the canary | `trafficRouting.nginx` of the Argo Rollout | A traffic router that Argo Rollouts supports, for example its Gateway API plugin |
| The request limit | `ingress.requestsPerSecond`, an annotation | An equivalent policy |
| The sign-in | `auth.*`, annotations | An equivalent external authorisation, which must overwrite `X-Auth-Request-Email` |
| The network policy | `networkPolicy.ingressNamespace` | The namespace of the new controller |

## The way out

The Gateway API with a maintained implementation. The canary is the part that decides the choice, and the reason why this is not a change of one line: the split has to be proven again with the drills of phase 1 and phase 6, because their numbers were measured through ingress-nginx.

Tracked in [issue 63](https://github.com/Ujjwaljain16/campusslot/issues/63).
