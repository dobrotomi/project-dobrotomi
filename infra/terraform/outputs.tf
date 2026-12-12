output "provisioned_namespaces" {
  description = "List of isolated Kubernetes namespaces managed by Terraform"
  value       = [for ns in kubernetes_namespace.env : ns.metadata[0].name]
}

output "resource_quotas" {
  description = "Map of environment to ResourceQuota names"
  value       = { for k, rq in kubernetes_resource_quota.env_quota : k => rq.metadata[0].name }
}
