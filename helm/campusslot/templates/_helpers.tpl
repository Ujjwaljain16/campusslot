{{/* Chart name, truncated to the 63 characters Kubernetes allows. */}}
{{- define "campusslot.name" -}}
{{- default .Chart.Name .Values.nameOverride | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{/* Fully qualified name used as a prefix for every resource. */}}
{{- define "campusslot.fullname" -}}
{{- if .Values.fullnameOverride -}}
{{- .Values.fullnameOverride | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- $name := default .Chart.Name .Values.nameOverride -}}
{{- if contains $name .Release.Name -}}
{{- .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- else -}}
{{- printf "%s-%s" .Release.Name $name | trunc 63 | trimSuffix "-" -}}
{{- end -}}
{{- end -}}
{{- end -}}

{{/* Labels shared by every resource. */}}
{{- define "campusslot.labels" -}}
helm.sh/chart: {{ printf "%s-%s" .Chart.Name .Chart.Version | replace "+" "_" | trunc 63 | trimSuffix "-" }}
app.kubernetes.io/name: {{ include "campusslot.name" . }}
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/version: {{ .Chart.AppVersion | quote }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
{{- end -}}

{{/* Labels that select the pods of one component. Call with (dict "root" . "component" "backend"). */}}
{{- define "campusslot.selectorLabels" -}}
app.kubernetes.io/name: {{ include "campusslot.name" .root }}
app.kubernetes.io/instance: {{ .root.Release.Name }}
app.kubernetes.io/component: {{ .component }}
{{- end -}}

{{/* Image references. The tag is mandatory so "latest" can never be deployed by accident. */}}
{{- define "campusslot.backendImage" -}}
{{- printf "%s:%s" .Values.backend.image.repository (required "backend.image.tag is required: pass the commit SHA with --set backend.image.tag=<sha>" .Values.backend.image.tag) -}}
{{- end -}}

{{- define "campusslot.frontendImage" -}}
{{- printf "%s:%s" .Values.frontend.image.repository (required "frontend.image.tag is required: pass the commit SHA with --set frontend.image.tag=<sha>" .Values.frontend.image.tag) -}}
{{- end -}}

{{/* Name of the Secret that holds DATABASE_URL. */}}
{{- define "campusslot.databaseSecretName" -}}
{{- default (printf "%s-database" (include "campusslot.fullname" .)) .Values.database.existingSecret -}}
{{- end -}}

{{/* Name of the CloudNativePG Cluster, when the operator runs the database (postgres.operator.enabled). */}}
{{- define "campusslot.pgClusterName" -}}
{{- printf "%s-pg" (include "campusslot.fullname" .) -}}
{{- end -}}

{{/* The host that the backend and the jobs connect to: the read-write Service of the operator's cluster, which always
points at the current primary, or the Service of the single pod StatefulSet. */}}
{{- define "campusslot.databaseHost" -}}
{{- if .Values.postgres.operator.enabled -}}
{{- printf "%s-rw" (include "campusslot.pgClusterName" .) -}}
{{- else -}}
{{- printf "%s-postgres" (include "campusslot.fullname" .) -}}
{{- end -}}
{{- end -}}

{{/* Hardened container defaults: no privilege escalation, no capabilities, read-only filesystem. */}}
{{- define "campusslot.containerSecurityContext" -}}
allowPrivilegeEscalation: false
readOnlyRootFilesystem: true
runAsNonRoot: true
capabilities:
  drop:
    - ALL
{{- end -}}

{{/* The egress rule of a pod that calls the database: the pods of this release, or an address outside the cluster. */}}
{{- define "campusslot.databaseEgress" -}}
{{- if .Values.postgres.enabled -}}
- to:
    - podSelector:
        matchLabels:
          {{- include "campusslot.selectorLabels" (dict "root" . "component" "postgres") | nindent 10 }}
  ports:
    - { protocol: TCP, port: 5432 }
{{- else -}}
{{- $external := .Values.networkPolicy.externalDatabase -}}
- to:
    - ipBlock:
        cidr: {{ required "networkPolicy.externalDatabase.cidr is required when the database is outside the cluster (postgres.enabled=false): without it the policies would cut it off" $external.cidr }}
  ports:
    - { protocol: TCP, port: {{ $external.port }} }
{{- end -}}
{{- end -}}
