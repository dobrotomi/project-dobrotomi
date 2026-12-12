# ==============================================================================
# Infrastructure as Code (Terraform / OpenTofu)
# Provisions isolated namespaces, ResourceQuotas, NetworkPolicies, and platform tooling
# ==============================================================================

resource "kubernetes_namespace" "env" {
  for_each = var.environments

  metadata {
    name = each.value.namespace
    labels = {
      "app.kubernetes.io/part-of"    = "fxguard"
      "app.kubernetes.io/managed-by" = "terraform"
      "environment"                  = each.key
    }
  }
}

resource "kubernetes_resource_quota" "env_quota" {
  for_each = var.environments

  metadata {
    name      = "fxguard-${each.key}-quota"
    namespace = kubernetes_namespace.env[each.key].metadata[0].name
  }

  spec {
    hard = {
      "requests.cpu"    = each.value.requests_cpu
      "requests.memory" = each.value.requests_mem
      "limits.cpu"      = each.value.limits_cpu
      "limits.memory"   = each.value.limits_mem
      "pods"            = tostring(each.value.max_pods)
    }
  }
}

resource "kubernetes_network_policy" "default_allow_internal" {
  for_each = var.environments

  metadata {
    name      = "fxguard-${each.key}-netpol"
    namespace = kubernetes_namespace.env[each.key].metadata[0].name
  }

  spec {
    pod_selector {
      match_labels = {
        "app.kubernetes.io/part-of" = "fxguard"
      }
    }

    policy_types = ["Ingress"]

    ingress {
      from {
        namespace_selector {
          match_labels = {
            "environment" = each.key
          }
        }
      }
      from {
        namespace_selector {
          match_labels = {
            "kubernetes.io/metadata.name" = "monitoring"
          }
        }
      }
    }
  }
}

resource "helm_release" "fxguard" {
  for_each = var.enable_helm_release ? var.environments : {}

  name            = "fxguard-${each.key}"
  namespace       = kubernetes_namespace.env[each.key].metadata[0].name
  chart           = "${path.module}/../../deploy/helm/fxguard"
  atomic          = true
  cleanup_on_fail = true

  values = [
    file("${path.module}/../../deploy/helm/fxguard/values.yaml"),
    file("${path.module}/../../deploy/helm/fxguard/${each.value.values_file}")
  ]

  set {
    name  = "image.tag"
    value = each.value.app_image_tag
  }
}
