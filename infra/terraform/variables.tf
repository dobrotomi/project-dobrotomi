variable "kubeconfig_path" {
  description = "Path to local kubeconfig file for Kind/k3d/Minikube cluster"
  type        = string
  default     = "~/.kube/config"
}

variable "kube_context" {
  description = "Kubernetes context name (e.g. kind-fxguard or k3d-fxguard)"
  type        = string
  default     = "kind-fxguard"
}

variable "environments" {
  description = "Isolated application environments with dedicated quotas and resource profiles"
  type = map(object({
    namespace     = string
    requests_cpu  = string
    requests_mem  = string
    limits_cpu    = string
    limits_mem    = string
    max_pods      = number
    values_file   = string
    app_image_tag = string
  }))
  default = {
    dev = {
      namespace     = "fxguard-dev"
      requests_cpu  = "1"
      requests_mem  = "1Gi"
      limits_cpu    = "2"
      limits_mem    = "2Gi"
      max_pods      = 15
      values_file   = "values-dev.yaml"
      app_image_tag = "1.1.0"
    }
    prod = {
      namespace     = "fxguard-prod"
      requests_cpu  = "2"
      requests_mem  = "2Gi"
      limits_cpu    = "4"
      limits_mem    = "4Gi"
      max_pods      = 30
      values_file   = "values-prod.yaml"
      app_image_tag = "1.1.0"
    }
  }
}

variable "enable_helm_release" {
  description = "Whether Terraform directly provisions the Helm release (false when delegated to ArgoCD GitOps)"
  type        = bool
  default     = false
}
